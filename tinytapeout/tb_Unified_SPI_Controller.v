`timescale 1ns / 1ps
`default_nettype none

module tb_Unified_SPI_Controller();

    reg        clk;
    reg        resetn;

    // CPU bus signals
    reg  [31:0] mem_addr;
    reg  [31:0] mem_wdata;
    reg  [3:0]  mem_wmask;
    reg        mem_rstrb;
    wire [31:0] mem_rdata;
    wire       mem_busy;

    // SPI bus
    wire spi_cs_flash_n;
    wire spi_cs_ram_n;
    wire spi_sck;
    wire spi_mosi;
    wire spi_miso;

    wire flash_miso;
    wire ram_miso;

    // Bus MISO compartido (multiplexado por Chip Select)
    assign spi_miso = (!spi_cs_flash_n) ? flash_miso :
                      (!spi_cs_ram_n)   ? ram_miso   : 1'b0;

    // Banderas de selección de dispositivo (provenientes del decodificador del SoC)
    wire cs_flash = (mem_addr[31:16] == 16'h0000);
    wire cs_ram   = (mem_addr[31:16] == 16'h0001);

    // Instancia del controlador unificado
    Unified_SPI_Controller #(
        .CLK_DIV(2)
    ) dut (
        .clk            (clk),
        .resetn         (resetn),
        .cs_flash       (cs_flash),
        .cs_ram         (cs_ram),
        .mem_addr       (mem_addr),
        .mem_wdata      (mem_wdata),
        .mem_wmask      (mem_wmask),
        .mem_rstrb      (mem_rstrb),
        .mem_rdata      (mem_rdata),
        .mem_busy       (mem_busy),
        .spi_cs_flash_n (spi_cs_flash_n),
        .spi_cs_ram_n   (spi_cs_ram_n),
        .spi_sck        (spi_sck),
        .spi_mosi       (spi_mosi),
        .spi_miso       (spi_miso)
    );

    // Modelo de SPI Flash
    spiflash flash0 (
        .csb (spi_cs_flash_n),
        .clk (spi_sck),
        .io0 (spi_mosi),
        .io1 (flash_miso),
        .io2 (),
        .io3 ()
    );

    // Modelo de SPI FRAM / RAM
    FRAM_SPI ram0 (
        .CSB (spi_cs_ram_n),
        .SCK (spi_sck),
        .SI  (spi_mosi),
        .SO  (ram_miso),
        .WPB (1'b1),
        .VDD (1'b1)
    );

    // Generador de reloj (25 MHz -> periodo 40 ns)
    always #20 clk = ~clk;

    // Tareas auxiliares para simular las peticiones de la CPU FemtoRV32
    task cpu_read(input [31:0] addr);
        begin
            @(posedge clk);
            mem_addr  <= addr;
            mem_rstrb <= 1'b1;
            mem_wmask <= 4'b0000;
            @(posedge clk);
            mem_rstrb <= 1'b0;
            // Esperar mientras el controlador esté ocupado
            while (mem_busy) @(posedge clk);
            @(posedge clk);
        end
    endtask

    task cpu_write(input [31:0] addr, input [31:0] data);
        begin
            @(posedge clk);
            mem_addr  <= addr;
            mem_wdata <= data;
            mem_wmask <= 4'b1111;
            mem_rstrb <= 1'b0;
            @(posedge clk);
            mem_wmask <= 4'b0000;
            // Esperar mientras el controlador esté ocupado
            while (mem_busy) @(posedge clk);
            @(posedge clk);
        end
    endtask

    initial begin
        $dumpfile("tb_Unified_SPI_Controller.vcd");
        $dumpvars(0, tb_Unified_SPI_Controller);

        clk       = 0;
        resetn    = 0;
        mem_addr  = 0;
        mem_wdata = 0;
        mem_wmask = 0;
        mem_rstrb = 0;

        #100;
        @(posedge clk);
        resetn = 1;
        #100;

        $display("=================================================");
        $display("   TESTBENCH: Unified SPI Controller (Flash + RAM)");
        $display("=================================================");

        // TEST 1: Lectura de instrucción desde FLASH (0x0000_0000)
        $display("\n[TEST 1] Leyendo palabra de Flash en direccion 0x0000_0000...");
        cpu_read(32'h0000_0000);
        $display(" -> Flash leida con exito! Dato recibido: 0x%08X", mem_rdata);

        // TEST 2: Escritura a RAM (0x0001_0010) con dato conocido 0xDEADBEEF
        $display("\n[TEST 2] Escribiendo 0xDEADBEEF en RAM en direccion 0x0001_0010...");
        cpu_write(32'h0001_0010, 32'hDEADBEEF);
        $display(" -> Escritura completada en bus SPI!");

        // TEST 3: Lectura desde RAM (0x0001_0010) para verificar lo escrito
        $display("\n[TEST 3] Leyendo de vuelta desde RAM en direccion 0x0001_0010...");
        cpu_read(32'h0001_0010);
        $display(" -> Dato leido de RAM: 0x%08X", mem_rdata);

        if (mem_rdata === 32'hDEADBEEF) begin
            $display("\n*** EXITO TOTAL: El dato leido coincide exactamente con 0xDEADBEEF! ***");
        end else begin
            $display("\n*** ERROR: Se esperaba 0xDEADBEEF pero se leyo 0x%08X ***", mem_rdata);
        end

        $display("=================================================\n");
        #200;
        $finish;
    end

endmodule