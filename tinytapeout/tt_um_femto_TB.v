`timescale 1ns / 1ps
module tt_um_femto_TB();
// Testbench uses a 10 MHz clock
// Want to interface to 115200 baud UART
// 25000000 / 115200 = 217 Clocks Per Bit.
parameter tck              = 40;
parameter c_BIT_PERIOD     = 8680;
wire VPWR = 1'b1;
wire VGND = 1'b0;

  reg  CLK;
  reg  i;
  reg  RESET; 
  wire LEDS;
  reg  RXD = 1'b0;
  reg  interrupt_request = 1'b0;

  wire TXD;
  wire spi_cs;
  wire spi_cs_n_ram;
  wire spi_clk;
  wire spi_mosi;
  wire spi_miso;
  wire ram_so;
  wire mem_busy_debug;
  wire debug_out;
  wire ena = 1'b1;      // diseño habilitado, como en el chip real
  wire reset_n = 1'b1;  // VDD siempre alimentado


tt_um_femto uut(
    .clk    (CLK),
    .ena    (ena),
    .rst_n  (RESET),
`ifndef BENCH
    .VPWR   (VPWR),
    .VGND   (VGND),
`endif
    .ui_in  ({4'b0000, interrupt_request, RXD, 1'b0, spi_miso}),
    .uo_out ({TXD, LEDS, debug_out, mem_busy_debug, spi_cs_n_ram, spi_cs, spi_clk, spi_mosi}));


  // Takes in input byte and serializes it 
  task UART_WRITE_BYTE;
    input [7:0] i_Data;
    integer     ii;
    begin

      // Send Start Bit
      RXD <= 1'b0;
      #(c_BIT_PERIOD);
      #1000;
      // Send Data Byte
      for (ii=0; ii<8; ii=ii+1)
        begin
          RXD <= i_Data[ii];
          #(c_BIT_PERIOD);
        end

      // Send Stop Bit
      RXD <= 1'b1;
      #(c_BIT_PERIOD);
     end
  endtask // UART_WRITE_BYTE

 spiflash flash0(
	.csb(spi_cs),
	.clk(spi_clk),
	.io0(spi_mosi), // MOSI
	.io1(spi_miso)  // MISO (tri-state en flash)
);


  FRAM_SPI flashram0(
   .CSB(spi_cs_n_ram),     // Chip Select (activo en bajo)
   .SCK(spi_clk),          // SPI Clock compartido
   .SI(spi_mosi),          // MOSI compartido
   .SO(ram_so),            // Salida de RAM
   .VDD(reset_n),
   .WPB(1'b1)
  );

  // Búfer tri-state para emular el comportamiento real del pin MISO de la RAM
  assign spi_miso = (!spi_cs_n_ram) ? ram_so : 1'bz;
  pullup(spi_miso);




initial         CLK <= 0;
always #(tck/2) CLK <= ~CLK;


   reg[4:0] prev_LEDS = 0;
   initial begin
	 if(LEDS != prev_LEDS) begin
	    $display("LEDS = %b",LEDS);
	 end
	 prev_LEDS <= LEDS;
	
   end
   
   
       integer idx; 
   initial begin

    $dumpfile("tt_um_femto_TB.vcd");
    $dumpvars(0, uut);
    $dumpvars(1, flash0);
`ifdef SIM
    for(idx = 0; idx < 32; idx = idx +1)  $dumpvars(0, tt_um_femto_TB.uut.femto0.CPU.registerFile[idx]);
    for(idx = 0; idx < 32; idx = idx +1)  $dumpvars(0, tt_um_femto_TB.uut.femto0.stack_sram.mem[idx]);
    for(idx = 0; idx < 64; idx = idx +1)  $dumpvars(0, tt_um_femto_TB.flashram0.mem[idx]);
`endif

    #0   RXD   = 1;
    #0   RESET = 0;
    #80  RESET = 0;
  #160 RESET = 1;


    // Esperar a que el CPU ejecute csrw mtvec / csrsi mstatus, 8 (~2500 ciclos)
    repeat (3000) @(posedge CLK);
    for (idx=0; idx<64; idx=idx+1) begin
      @(posedge CLK);
      interrupt_request = 1;
      @(posedge CLK);
      interrupt_request = 0;
      repeat (1000) @(posedge CLK);
    end 
    #(tck*100000)
    UART_WRITE_BYTE(8'h38);
    #(tck*8000)

    UART_WRITE_BYTE(8'h2A);    // Operator *
    #(tck*8000)   

    UART_WRITE_BYTE(8'h39);
    #(tck*550000)

    UART_WRITE_BYTE(8'h38);
    #(tck*8000)

    UART_WRITE_BYTE(8'h2A);    // Operator *
    #(tck*8000)   

    UART_WRITE_BYTE(8'h37);
    #(tck*450000) $finish;
 end

endmodule

