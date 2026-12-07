`timescale 1ns/1ps

module tt_um_femto_cocotb (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        uart_rx,
    output wire        uart_tx,
    input  wire        flash_miso,
    input  wire        ram_miso,
    output wire        spi_mosi,
    output wire        spi_sck,
    output wire        spi_cs_flash_n,
    output wire        spi_cs_ram_n,
    output wire [23:0] debug_pc,
    output wire [29:0] debug_instr,
    output wire [3:0]  debug_state,
    output wire [31:0] debug_sp,
    output wire [31:0] debug_x10,
    output wire [31:0] debug_stack_w11,
    output wire [31:0] debug_stack_w10
);

wire [7:0] ui_in;
wire [7:0] uo_out;
wire [7:0] uio_out;
wire [7:0] uio_oe;

// Bus MISO compartido multiplexado por Chip Select activo en bajo
wire spi_miso = (!spi_cs_flash_n) ? flash_miso :
                (!spi_cs_ram_n)   ? ram_miso   : 1'b0;

assign ui_in          = {4'b0000, 1'b0, uart_rx, 1'b0, spi_miso};
assign spi_mosi       = uo_out[0];
assign spi_sck        = uo_out[1];
assign spi_cs_flash_n = uo_out[2];
assign spi_cs_ram_n   = uo_out[3];
assign uart_tx        = uo_out[7];

// Señales de depuración (CPU + OpenRAM Pila en 0x0001_0000)
assign debug_pc        = dut.femto0.CPU.PC;
assign debug_instr     = dut.femto0.CPU.instr;
assign debug_state     = dut.femto0.CPU.state;
assign debug_sp        = dut.femto0.CPU.registerFile[2];           // sp (x2)
assign debug_x10       = dut.femto0.CPU.registerFile[10];          // a0 (x10)
assign debug_stack_w11 = dut.femto0.stack_sram.mem[11][31:0];      // 0x0001_002C
assign debug_stack_w10 = dut.femto0.stack_sram.mem[10][31:0];      // 0x0001_0028

tt_um_femto dut (
    .ui_in(ui_in),
    .uo_out(uo_out),
    .uio_in(8'h00),
    .uio_out(uio_out),
    .uio_oe(uio_oe),
    .ena(1'b1),
    .clk(clk),
    .rst_n(rst_n)
);

endmodule
