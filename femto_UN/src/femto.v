/* verilator lint_off SYNCASYNCNET */
module tt_um_femto(
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // Register the reset on the negative edge of clock for safety.
  reg resetn;
  /* verilator lint_on SYNCASYNCNET */
  always @(negedge clk) resetn <= rst_n;
  /* verilator lint_off UNDRIVEN */

    femto femto0( 
        .clk               (clk), 
        .resetn            (resetn), 
        .spi_mosi          (uo_out[0]), // MOSI compartido
        .spi_sck           (uo_out[1]), // SCK compartido
        .spi_cs_flash_n    (uo_out[2]), // CS Flash
        .spi_cs_ram_n      (uo_out[3]), // CS RAM
        .mem_busy_debug    (uo_out[4]), // Señal de depuración (mem_busy)
        .debug_out         (uo_out[5]), // Señal de depuración (RAM access)
        .LEDS              (uo_out[6]),
        .TXD               (uo_out[7]),

        .spi_miso          (ui_in[0]),  // MISO compartido
        .RXD               (ui_in[2]),
        .interrupt_request (ui_in[3])
    );

    wire _unused = &{ena, uio_oe[7:0], uio_in[7:0], uio_out[7:0], ui_in[1], ui_in[7:4], 1'b0};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;

/* verilator lint_on UNDRIVEN */
endmodule

module femto (
   input         clk,    // system clock 
   input         resetn, // reset button
   input         interrupt_request,

   // Bus SPI Compartido
   output        spi_mosi,
   output        spi_sck,
   output        spi_cs_flash_n,
   output        spi_cs_ram_n,
   input         spi_miso,

   // Salidas de depuración en pines liberados
   output        mem_busy_debug,
   output        debug_out,

   output wire   LEDS,   // system LEDs
   input         RXD,    // UART receive
   output        TXD     // UART transmit
);
   wire [31:0] mem_address;
   reg  [31:0] mem_rdata;
   wire        mem_rstrb;
   wire [31:0] mem_wdata;
   wire [3:0]  mem_wmask;

   wire spi_mem_busy;
   wire [31:0] spi_rdata;

   FemtoRV32 CPU(
      .clk(clk),
      .reset(resetn),		 
      .mem_addr(mem_address),
      .mem_rdata(mem_rdata),
      .mem_rstrb(mem_rstrb),
      .mem_wdata(mem_wdata),
      .mem_wmask(mem_wmask),
      .mem_rbusy(spi_mem_busy),
      .mem_wbusy(spi_mem_busy),
      .interrupt_request(interrupt_request)
   );

   Unified_SPI_Controller #(
      .CLK_DIV(2)
   ) spi_ctrl (
      .clk            (clk),
      .resetn         (resetn),
      .cs_flash       (cs[0]),        // 0x0000: Flash SPI (programa)
      .cs_ram         (cs[4]),        // 0x0041: SPI RAM (variables)
      .mem_addr       (mem_address),
      .mem_wdata      (mem_wdata),
      .mem_wmask      (mem_wmask),
      .mem_rstrb      (mem_rstrb),
      .mem_rdata      (spi_rdata),
      .mem_busy       (spi_mem_busy),
      .spi_cs_flash_n (spi_cs_flash_n),
      .spi_cs_ram_n   (spi_cs_ram_n),
      .spi_sck        (spi_sck),
      .spi_mosi       (spi_mosi),
      .spi_miso       (spi_miso)
   );

   // ============== OpenRAM 32x32 como PILA (Stack en 0x0001_0000) =======
   wire [32:0] stack_dout_raw;
   wire [31:0] stack_dout = stack_dout_raw[31:0];
   wire        stack_csb0 = ~(cs[6] & (mem_rstrb | wr));

   sky130_sram_1rw_32x32 stack_sram (
      .clk0       (clk),
      .csb0       (stack_csb0),
      .web0       (~wr),
      .spare_wen0 (1'b0),
      .addr0      ({1'b0, mem_address[6:2]}),
      .din0       ({1'b0, mem_wdata}),
      .dout0      (stack_dout_raw)
   );

   assign mem_busy_debug = spi_mem_busy;
   assign debug_out      = cs[4]; // 1 cuando se accede a SPI RAM (variables en 0x0041)

   wire [31:0] uart_dout;
   wire wr = |mem_wmask;

   peripheral_uart #(
      .clk_freq(27000000),    // 27000000 for gowin
      .baud(115200)            // 57600 for gowin
   ) per_uart(
      .clk(clk), 
      .rst(!resetn), 
      .d_in(mem_wdata[7:0]), 
      .cs(cs[5]), 
      .addr(mem_address[4:0]), 
      .wr(wr), 
      .d_out(uart_dout), 
      .uart_tx(TXD), 
      .uart_rx(RXD), 
      .ledout(LEDS)
   ); 

   // ============== Chip_Select (Address decoder) ======================== 
   reg [6:0] cs;
   always @* begin
      case (mem_address[31:16])
         16'h0000: cs = 7'b0000001; // Flash SPI (programa)
         16'h0040: cs = 7'b0100000; // UART
         16'h0041: cs = 7'b0010000; // SPI RAM (variables)
         16'h0001: cs = 7'b1000000; // OpenRAM (pila / stack)
         default:  cs = 7'b0000001;
      endcase
   end

   // ============== MUX de lectura ====================================== 
   always @* begin
      case (cs)
         7'b1000000: mem_rdata = stack_dout; // 0x0001: OpenRAM (pila)
         7'b0100000: mem_rdata = uart_dout;  // 0x0040: UART
         7'b0010000: mem_rdata = spi_rdata;  // 0x0041: SPI RAM (variables)
         default:    mem_rdata = spi_rdata;  // 0x0000: Flash SPI (programa)
      endcase
   end

`ifdef BENCH
   always @(posedge clk) begin
      if(cs[5] & wr ) begin
         $write("%c", mem_wdata[7:0] );
         $fflush(32'h8000_0001);
      end
   end
`endif

endmodule
