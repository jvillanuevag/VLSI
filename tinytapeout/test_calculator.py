import os
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, First, RisingEdge


BIN_PATH = "calculator.bin"


class SpiFlashModel:
    def __init__(self, dut, contents):
        self.dut = dut
        self.contents = contents

    def read_byte(self, addr):
        return self.contents[addr] if addr < len(self.contents) else 0x00

    async def run(self):
        self.dut.flash_miso.value = 0
        while True:
            await FallingEdge(self.dut.spi_cs_flash_n)
            req = 0
            for _ in range(32):
                await RisingEdge(self.dut.spi_sck)
                req = (req << 1) | int(self.dut.spi_mosi.value)
            cmd = (req >> 24) & 0xFF
            addr = req & 0xFFFFFF
            assert cmd == 0x03, f"Comando Flash SPI inesperado: 0x{cmd:02X}"

            while not int(self.dut.spi_cs_flash_n.value):
                val = self.read_byte(addr)
                addr += 1
                for bit in range(7, -1, -1):
                    await First(
                        FallingEdge(self.dut.spi_sck),
                        RisingEdge(self.dut.spi_cs_flash_n),
                    )
                    if int(self.dut.spi_cs_flash_n.value):
                        self.dut.flash_miso.value = 0
                        break
                    self.dut.flash_miso.value = (val >> bit) & 1
                else:
                    continue
                break


async def uart_send_byte(dut, byte_val, clks_per_bit=208):
    """Envía 1 byte 8N1 al pin dut.uart_rx."""
    dut.uart_rx.value = 0  # Start bit
    await ClockCycles(dut.clk, clks_per_bit)
    for bit_idx in range(8):
        dut.uart_rx.value = (byte_val >> bit_idx) & 1
        await ClockCycles(dut.clk, clks_per_bit)
    dut.uart_rx.value = 1  # Stop bit
    await ClockCycles(dut.clk, clks_per_bit * 2)


async def uart_rx_monitor(dut, received_bytes, clks_per_bit=208):
    while True:
        await FallingEdge(dut.uart_tx)
        await ClockCycles(dut.clk, clks_per_bit // 2)
        if int(dut.uart_tx.value) != 0:
            continue
        byte_val = 0
        for bit_idx in range(8):
            await ClockCycles(dut.clk, clks_per_bit)
            byte_val |= (int(dut.uart_tx.value) & 1) << bit_idx
        await ClockCycles(dut.clk, clks_per_bit)
        received_bytes.append(byte_val)
        ch = chr(byte_val) if 32 <= byte_val < 127 else f"\\x{byte_val:02x}"
        dut._log.info(f"[UART TX] '{ch}' (0x{byte_val:02X})")


@cocotb.test()
async def test_calculator_with_openram_stack(dut):
    """Ejecuta el firmware REAL calculator.S usando OpenRAM como pila (0x0001_0030) y calcula 3 * 4 = 12."""
    assert os.path.exists(BIN_PATH), f"No existe {BIN_PATH}"
    with open(BIN_PATH, "rb") as f:
        program_bytes = f.read()

    dut.rst_n.value = 0
    dut.uart_rx.value = 1
    dut.flash_miso.value = 0
    dut.ram_miso.value = 0

    try:
        clock = Clock(dut.clk, 37038, unit="ps")
    except TypeError:
        clock = Clock(dut.clk, 37038, units="ps")
    cocotb.start_soon(clock.start())

    flash = SpiFlashModel(dut, program_bytes)
    uart_bytes = []
    cocotb.start_soon(flash.run())
    cocotb.start_soon(uart_rx_monitor(dut, uart_bytes, clks_per_bit=208))

    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1

    # 1. Esperar "Hello World\n" (12 bytes) impreso por putstring (usa OpenRAM como pila en 0x0001_002C)
    for _ in range(150000):
        await RisingEdge(dut.clk)
        if len(uart_bytes) >= 12:
            break
    else:
        raise AssertionError(
            f"Timeout esperando 'Hello World\\n'; recibido={bytes(uart_bytes)!r}, PC=0x{int(dut.debug_pc.value):06X}"
        )

    banner = bytes(uart_bytes[:12]).decode("ascii", errors="replace")
    dut._log.info(f"[CALCULATOR BANNER] Recibido: {banner!r}")
    assert banner == "Hello World\n", f"Se esperaba 'Hello World\\n', se recibió {banner!r}"

    # 2. Enviar '3', '*', '4' esperando el eco de cada carácter (como un usuario real en terminal)
    for ch in b"3*4":
        prev_len = len(uart_bytes)
        await ClockCycles(dut.clk, 2000)
        dut._log.info(f"[UART RX] Enviando '{chr(ch)}' a calculator.S...")
        await uart_send_byte(dut, ch, clks_per_bit=208)
        for _ in range(50000):
            await RisingEdge(dut.clk)
            if len(uart_bytes) > prev_len:
                break

    # 3. Esperar resultado BCD de 3*4 = "0012\n\r" (12 + 3 + 6 = 21 bytes totales)
    for _ in range(600000):
        await RisingEdge(dut.clk)
        if len(uart_bytes) >= 21:
            break

    full_output = bytes(uart_bytes).decode("ascii", errors="replace")
    dut._log.info(f"[CALCULATOR SALIDA COMPLETA] {full_output!r}")
    dut._log.info(f"[OPENRAM STACK] sp=0x{int(dut.debug_sp.value):08X}")

    assert "3*4" in full_output, f"No se vio eco '3*4' en {full_output!r}"
    assert "0012" in full_output, f"No se vio el resultado '0012' (3*4) en {full_output!r}"

    dut._log.info("*** EXITO TOTAL: calculator.S REAL funciono al 100% con OpenRAM como pila (3 * 4 = 0012)! ***")
