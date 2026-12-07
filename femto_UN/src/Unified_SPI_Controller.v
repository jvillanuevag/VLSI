/*
 * Unified_SPI_Controller.v
 * Controlador SPI Maestro Unificado para bus compartido (Flash + RAM)
 * Proyecto: tt_um_femto
 */

`default_nettype none

module Unified_SPI_Controller #(
    parameter CLK_DIV        = 2, // Base de tiempo para SCK: periodo SCK = 2 * CLK_DIV ciclos
    parameter RAM_ADDR_16BIT = 0  // 1 = FRAM FM25V02A-G (dir 16 bits / 2 bytes); 0 = FRAM 24 bits / 3 bytes
)(
    input  wire        clk,
    input  wire        resetn,

    // Banderas de selección de dispositivo (desde el decodificador de direcciones del SoC)
    input  wire        cs_flash,  // Bandera: 1 = acceso a Flash SPI
    input  wire        cs_ram,    // Bandera: 1 = acceso a RAM SPI

    // Interfaz con FemtoRV32
    input  wire [31:0] mem_addr,
    input  wire [31:0] mem_wdata,
    input  wire [3:0]  mem_wmask,
    input  wire        mem_rstrb,
    output reg  [31:0] mem_rdata,
    output wire        mem_busy,

    // Pines externos hacia el bus SPI compartido (5 pines)
    output reg         spi_cs_flash_n,
    output reg         spi_cs_ram_n,
    output reg         spi_sck,
    output wire        spi_mosi,
    input  wire        spi_miso
);

    // Peticiones al bus gobernadas por las banderas de selección (Chip Selects)
    wire rd = mem_rstrb & (cs_flash | cs_ram);
    wire wr = (|mem_wmask) & cs_ram;

    // Dirección SPI empaquetada en 24 bits según el dispositivo seleccionado:
    // - Flash: siempre 24 bits {mem_addr[23:2], 2'b00}
    // - RAM 16-bit (FM25V02A-G): 16 bits alineados a la izquierda {mem_addr[15:2], 2'b00, 8'h00}
    // - RAM 24-bit: 24 bits {8'h00, mem_addr[15:2], 2'b00}
    wire [23:0] ram_spi_addr = (RAM_ADDR_16BIT != 0) ? {mem_addr[15:2], 2'b00, 8'h00} :
                                                       {8'h00, mem_addr[15:2], 2'b00};
    wire [23:0] spi_addr     = cs_ram ? ram_spi_addr : {mem_addr[23:2], 2'b00};

    // FSM States
    localparam ST_IDLE       = 3'd0;
    localparam ST_WREN       = 3'd1;
    localparam ST_WREN_GAP   = 3'd2;
    localparam ST_CMD_ADDR   = 3'd3;
    localparam ST_TRANSFER   = 3'd4;
    localparam ST_DESELECT   = 3'd5;

    reg [2:0]  state;
    reg [5:0]  bit_cnt;
    reg [31:0] shift_out;
    reg [31:0] shift_in;
    reg [23:0] addr_reg;
    reg [31:0] wdata_reg;
    reg        is_write_op;
    reg        is_ram_op;

    // Último bit de ST_CMD_ADDR: 23 (8b cmd + 16b addr) para FM25V02A-G, o 31 (8b cmd + 24b addr)
    wire [5:0] cmd_addr_last_bit = ((RAM_ADDR_16BIT != 0) && is_ram_op) ? 6'd23 : 6'd31;

    // En Modo 0 (CPOL=0, CPHA=0), MOSI presenta siempre shift_out[31].
    // Al cargar shift_out, el bit está disponible antes del flanco de subida de SCK.
    assign spi_mosi = shift_out[31];

    // Divisor de reloj para SCK
    reg [3:0] clk_cnt;
    wire tick = (clk_cnt == CLK_DIV - 1);

    always @(posedge clk or negedge resetn) begin
        if (!resetn) begin
            clk_cnt <= 4'd0;
        end else if (state == ST_WREN || state == ST_CMD_ADDR || state == ST_TRANSFER) begin
            clk_cnt <= tick ? 4'd0 : clk_cnt + 4'd1;
        end else begin
            clk_cnt <= 4'd0;
        end
    end

    // Señal busy hacia el procesador:
    // Debe activarse inmediatamente cuando wr o rd se solicitan en ST_IDLE.
    assign mem_busy = (state != ST_IDLE) || wr || rd;

    always @(posedge clk or negedge resetn) begin
        if (!resetn) begin
            state          <= ST_IDLE;
            spi_cs_flash_n <= 1'b1;
            spi_cs_ram_n   <= 1'b1;
            spi_sck        <= 1'b0;
            bit_cnt        <= 6'd0;
            mem_rdata      <= 32'd0;
            shift_out      <= 32'd0;
            shift_in       <= 32'd0;
            addr_reg       <= 24'd0;
            wdata_reg      <= 32'd0;
            is_write_op    <= 1'b0;
            is_ram_op      <= 1'b0;
        end else begin
            case (state)

                // -------------------------------------------------------------
                // IDLE: Reposo del bus (Ambos CS en alto, SCK en 0)
                // -------------------------------------------------------------
                ST_IDLE: begin
                    spi_sck        <= 1'b0;
                    spi_cs_flash_n <= 1'b1;
                    spi_cs_ram_n   <= 1'b1;
                    bit_cnt        <= 6'd0;

                    if (wr) begin
                        // Escritura a RAM (requiere comando WREN 0x06 previo)
                        is_write_op  <= 1'b1;
                        is_ram_op    <= 1'b1;
                        addr_reg     <= spi_addr;
                        // Byte 0 (mem_wdata[7:0]) viaja primero en Little-Endian
                        wdata_reg    <= {mem_wdata[7:0], mem_wdata[15:8], mem_wdata[23:16], mem_wdata[31:24]};
                        spi_cs_ram_n <= 1'b0;
                        shift_out    <= 32'h06000000; // Comando 0x06 (WREN)
                        state        <= ST_WREN;
                    end else if (rd) begin
                        // Lectura (Flash o RAM según bandera activa)
                        is_write_op    <= 1'b0;
                        is_ram_op      <= cs_ram;
                        addr_reg       <= spi_addr;
                        spi_cs_ram_n   <= ~cs_ram;
                        spi_cs_flash_n <= ~cs_flash;
                        shift_out      <= {8'h03, spi_addr};
                        state          <= ST_CMD_ADDR;
                    end
                end

                // -------------------------------------------------------------
                // WREN: Envía 8 bits del comando WREN (0x06) a la RAM
                // -------------------------------------------------------------
                ST_WREN: begin
                    if (tick) begin
                        spi_sck <= ~spi_sck;
                        if (!spi_sck) begin
                            // Flanco de subida de SCK: el esclavo muestrea MOSI
                            // Nada que hacer aquí, bit_cnt se evalúa en flanco de bajada
                        end else begin
                            // Flanco de bajada de SCK: desplazar al siguiente bit
                            if (bit_cnt == 6'd7) begin
                                state   <= ST_WREN_GAP;
                                bit_cnt <= 6'd0;
                            end else begin
                                shift_out <= {shift_out[30:0], 1'b0};
                                bit_cnt   <= bit_cnt + 6'd1;
                            end
                        end
                    end
                end

                // -------------------------------------------------------------
                // WREN_GAP: Pausa con CS=1 para que la RAM enclave el permiso
                // -------------------------------------------------------------
                ST_WREN_GAP: begin
                    spi_sck      <= 1'b0;
                    spi_cs_ram_n <= 1'b1;
                    bit_cnt      <= bit_cnt + 6'd1;
                    if (bit_cnt >= 6'd3) begin
                        spi_cs_ram_n <= 1'b0; // Baja CS para iniciar WRITE
                        shift_out    <= {8'h02, addr_reg}; // Comando 0x02 + Dirección
                        bit_cnt      <= 6'd0;
                        state        <= ST_CMD_ADDR;
                    end
                end

                // -------------------------------------------------------------
                // CMD_ADDR: Envía 24 bits (FM25V02A-G) o 32 bits (Flash / RAM 24b)
                // -------------------------------------------------------------
                ST_CMD_ADDR: begin
                    if (tick) begin
                        spi_sck <= ~spi_sck;
                        if (!spi_sck) begin
                            // Flanco de subida de SCK: el esclavo muestrea MOSI
                        end else begin
                            // Flanco de bajada de SCK: desplazar o transicionar
                            if (bit_cnt == cmd_addr_last_bit) begin
                                bit_cnt   <= 6'd0;
                                state     <= ST_TRANSFER;
                                shift_out <= is_write_op ? wdata_reg : 32'd0;
                            end else begin
                                shift_out <= {shift_out[30:0], 1'b0};
                                bit_cnt   <= bit_cnt + 6'd1;
                            end
                        end
                    end
                end

                // -------------------------------------------------------------
                // TRANSFER: 32 bits para lectura (rd) o escritura (wr)
                // -------------------------------------------------------------
                ST_TRANSFER: begin
                    if (tick) begin
                        spi_sck <= ~spi_sck;
                        if (!spi_sck) begin
                            // Flanco de subida de SCK: Muestreo de MISO
                            if (!is_write_op) begin
                                shift_in <= {shift_in[30:0], spi_miso};
                            end
                        end else begin
                            // Flanco de bajada de SCK: Desplazamiento o fin
                            if (bit_cnt == 6'd31) begin
                                bit_cnt <= 6'd0;
                                state   <= ST_DESELECT;
                                if (!is_write_op) begin
                                    // Reorganizar a Little-Endian para FemtoRV32
                                    mem_rdata <= {
                                        shift_in[7:0],   // Byte 3
                                        shift_in[15:8],  // Byte 2
                                        shift_in[23:16], // Byte 1
                                        shift_in[31:24]  // Byte 0
                                    };
                                end
                            end else begin
                                if (is_write_op) begin
                                    shift_out <= {shift_out[30:0], 1'b0};
                                end
                                bit_cnt <= bit_cnt + 6'd1;
                            end
                        end
                    end
                end

                // -------------------------------------------------------------
                // DESELECT: Tiempo muerto t_CSD con CS=1 para liberar MISO
                // -------------------------------------------------------------
                ST_DESELECT: begin
                    spi_sck        <= 1'b0;
                    spi_cs_flash_n <= 1'b1;
                    spi_cs_ram_n   <= 1'b1;
                    bit_cnt        <= bit_cnt + 6'd1;
                    if (bit_cnt >= 6'd3) begin
                        state <= ST_IDLE;
                    end
                end

                default: state <= ST_IDLE;
            endcase
        end
    end

endmodule
