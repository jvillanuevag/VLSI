import struct
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, First, RisingEdge


# =============================================================================
# Ensamblador mínimo RV32I para generar el programa de prueba sin errores
# =============================================================================
def enc_u(imm20, rd, opcode):
    return ((imm20 & 0xFFFFF) << 12) | ((rd & 0x1F) << 7) | (opcode & 0x7F)


def enc_i(imm12, rs1, funct3, rd, opcode):
    return (
        ((imm12 & 0xFFF) << 20)
        | ((rs1 & 0x1F) << 15)
        | ((funct3 & 0x7) << 12)
        | ((rd & 0x1F) << 7)
        | (opcode & 0x7F)
    )


def enc_r(funct7, rs2, rs1, funct3, rd, opcode=0x33):
    return (
        ((funct7 & 0x7F) << 25)
        | ((rs2 & 0x1F) << 20)
        | ((rs1 & 0x1F) << 15)
        | ((funct3 & 0x7) << 12)
        | ((rd & 0x1F) << 7)
        | (opcode & 0x7F)
    )


def enc_s(imm12, rs2, rs1, funct3, opcode=0x23):
    imm = imm12 & 0xFFF
    return (
        (((imm >> 5) & 0x7F) << 25)
        | ((rs2 & 0x1F) << 20)
        | ((rs1 & 0x1F) << 15)
        | ((funct3 & 0x7) << 12)
        | ((imm & 0x1F) << 7)
        | (opcode & 0x7F)
    )


def enc_j(imm21, rd, opcode=0x6F):
    imm = imm21 & 0x1FFFFF
    return (
        (((imm >> 20) & 1) << 31)
        | (((imm >> 1) & 0x3FF) << 21)
        | (((imm >> 11) & 1) << 20)
        | (((imm >> 12) & 0xFF) << 12)
        | ((rd & 0x1F) << 7)
        | (opcode & 0x7F)
    )


# Programa de verificación del banco de registros OpenRAM 1rw (32x32):
#  1. Escritura rápida en EXECUTE:       x1 = 0x1234564B  (lui + addi)
#  2. Protección de x0:                  addi x0, x1, 0x123; add x2, x0, x1 -> x2 = 0x1234564B
#  3. Lectura secuencial rs1 -> rs2:     x3 = 0x100; add x4, x1, x3 -> 0x1234574B;
#                                        sub x5, x4, x3 -> 0x1234564B
#  4. Escritura lenta SHIFT (WAIT):      slli x6, x3, 4 -> x6 = 0x00001000
#  5. Escritura lenta LOAD via SPI RAM:  sw x1, 0(0x00010000); lw x8, 0(0x00010000) -> x8 = 0x1234564B
#  6. Salida por UART física:            envía byte 0 de x8 ('K' = 0x4B) por UART TX
PROGRAM_WORDS = [
    enc_i(0, 0, 0, 0, 0x13),              # 0x00: nop
    enc_u(0x12345, 1, 0x37),              # 0x04: lui  x1, 0x12345
    enc_i(0x64B, 1, 0, 1, 0x13),          # 0x08: addi x1, x1, 0x64B  -> x1 = 0x1234564B
    enc_i(0x123, 1, 0, 0, 0x13),          # 0x0C: addi x0, x1, 0x123  (no debe alterar x0)
    enc_r(0x00, 1, 0, 0, 2),              # 0x10: add  x2, x0, x1     -> x2 = 0x1234564B
    enc_i(0x100, 0, 0, 3, 0x13),          # 0x14: addi x3, x0, 0x100  -> x3 = 0x00000100
    enc_r(0x00, 3, 1, 0, 4),              # 0x18: add  x4, x1, x3     -> x4 = 0x1234574B
    enc_r(0x20, 3, 4, 0, 5),              # 0x1C: sub  x5, x4, x3     -> x5 = 0x1234564B
    enc_i(4, 3, 1, 6, 0x13),              # 0x20: slli x6, x3, 4      -> x6 = 0x00001000 (SHIFT)
    enc_u(0x00010, 7, 0x37),              # 0x24: lui  x7, 0x00010    -> x7 = 0x00010000 (SPI RAM)
    enc_s(0, 1, 7, 2),                    # 0x28: sw   x1, 0(x7)      (escribe 0x1234564B en SPI RAM)
    enc_i(0, 7, 2, 8, 0x03),              # 0x2C: lw   x8, 0(x7)      -> x8 = 0x1234564B (LOAD)
    enc_u(0x00400, 9, 0x37),              # 0x30: lui  x9, 0x00400    -> x9 = 0x00400000 (UART)
    enc_s(8, 8, 9, 0),                    # 0x34: sb   x8, 8(x9)      (carga 'K' = 0x4B en UART)
    enc_i(8, 0, 0, 10, 0x13),             # 0x38: addi x10, x0, 8
    enc_s(16, 10, 9, 0),                  # 0x3C: sb   x10, 16(x9)    (tx_wr = 1)
    enc_s(16, 0, 9, 0),                   # 0x40: sb   x0, 16(x9)     (tx_wr = 0)
    enc_j(0, 0),                          # 0x44: j .                 (bucle infinito)
]
PROGRAM_BYTES = b"".join(struct.pack("<I", w) for w in PROGRAM_WORDS)


class SpiFlashModel:
    """Modelo SPI Flash Modo 0 (comando 0x03 + dirección de 24 bits)."""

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


class SpiRamModel:
    """Modelo SPI RAM/FRAM Modo 0 (soporta WREN 0x06, WRITE 0x02, READ 0x03)."""

    def __init__(self, dut):
        self.dut = dut
        self.mem = {}
        self.wel = False

    async def run(self):
        self.dut.ram_miso.value = 0
        while True:
            await FallingEdge(self.dut.spi_cs_ram_n)
            cmd = 0
            for _ in range(8):
                await RisingEdge(self.dut.spi_sck)
                cmd = (cmd << 1) | int(self.dut.spi_mosi.value)

            if cmd == 0x06:  # WREN
                self.wel = True
                await RisingEdge(self.dut.spi_cs_ram_n)
                continue

            addr = 0
            for _ in range(24):
                await RisingEdge(self.dut.spi_sck)
                addr = (addr << 1) | int(self.dut.spi_mosi.value)

            if cmd == 0x02:  # WRITE
                assert self.wel, "Error: WRITE a SPI RAM sin WREN (0x06) previo!"
                while not int(self.dut.spi_cs_ram_n.value):
                    byte_val = 0
                    for _ in range(8):
                        await First(
                            RisingEdge(self.dut.spi_sck),
                            RisingEdge(self.dut.spi_cs_ram_n),
                        )
                        if int(self.dut.spi_cs_ram_n.value):
                            break
                        byte_val = (byte_val << 1) | int(self.dut.spi_mosi.value)
                    else:
                        self.mem[addr] = byte_val
                        addr += 1
                        continue
                    break
                self.wel = False

            elif cmd == 0x03:  # READ
                while not int(self.dut.spi_cs_ram_n.value):
                    val = self.mem.get(addr, 0x00)
                    addr += 1
                    for bit in range(7, -1, -1):
                        await First(
                            FallingEdge(self.dut.spi_sck),
                            RisingEdge(self.dut.spi_cs_ram_n),
                        )
                        if int(self.dut.spi_cs_ram_n.value):
                            self.dut.ram_miso.value = 0
                            break
                        self.dut.ram_miso.value = (val >> bit) & 1
                    else:
                        continue
                    break
            else:
                raise AssertionError(f"Comando SPI RAM inesperado: 0x{cmd:02X}")


async def uart_rx_monitor(dut, received_bytes, clks_per_bit=208):
    """Decodifica UART 8N1 en dut.uart_tx (uart.v: divisor=14 -> 13*16 = 208 ciclos/bit)."""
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
        dut._log.info(f"[UART TX] Byte recibido: 0x{byte_val:02X} ('{ch}')")


async def x0_write_guard(dut):
    """Verifica en cada ciclo que nunca se escriba en la dirección 0 (x0) de la OpenRAM."""
    while True:
        await RisingEdge(dut.clk)
        if int(dut.rst_n.value) == 1:
            csb = int(dut.debug_rf_csb0.value)
            web = int(dut.debug_rf_web0.value)
            addr = int(dut.debug_rf_addr0.value)
            assert not (csb == 0 and web == 0 and addr == 0), (
                "VIOLACIÓN RISC-V: Se intentó escribir en x0 (addr0=0) de la OpenRAM!"
            )


@cocotb.test()
async def test_openram_regfile_1rw(dut):
    """Verifica el banco de registros OpenRAM 1rw (32x32) en FemtoRV32 + SPI compartido + UART."""
    dut.rst_n.value = 0
    dut.uart_rx.value = 1
    dut.flash_miso.value = 0
    dut.ram_miso.value = 0

    try:
        clock = Clock(dut.clk, 37038, unit="ps")  # ~27 MHz
    except TypeError:
        clock = Clock(dut.clk, 37038, units="ps")
    cocotb.start_soon(clock.start())

    flash = SpiFlashModel(dut, PROGRAM_BYTES)
    ram = SpiRamModel(dut)
    uart_bytes = []

    cocotb.start_soon(flash.run())
    cocotb.start_soon(ram.run())
    cocotb.start_soon(uart_rx_monitor(dut, uart_bytes, clks_per_bit=208))
    cocotb.start_soon(x0_write_guard(dut))

    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1

    # Esperar hasta recibir 'K' (0x4B) por UART
    for _ in range(30000):
        await RisingEdge(dut.clk)
        if len(uart_bytes) >= 1:
            break
    else:
        raise AssertionError(
            f"Timeout esperando UART; PC=0x{int(dut.debug_pc.value):06X}, "
            f"state=0x{int(dut.debug_state.value):02X}"
        )

    # Verificar todos los registros almacenados físicamente dentro de regfile_sram.mem[]
    x1 = int(dut.debug_x1.value)
    x2 = int(dut.debug_x2.value)
    x3 = int(dut.debug_x3.value)
    x4 = int(dut.debug_x4.value)
    x5 = int(dut.debug_x5.value)
    x6 = int(dut.debug_x6.value)
    x8 = int(dut.debug_x8.value)

    dut._log.info(
        f"[OPENRAM REGFILE] x1=0x{x1:08X} x2=0x{x2:08X} x3=0x{x3:08X} "
        f"x4=0x{x4:08X} x5=0x{x5:08X} x6=0x{x6:08X} x8=0x{x8:08X}"
    )

    assert x1 == 0x1234564B, f"x1 esperado 0x1234564B, obtenido 0x{x1:08X} (LUI/ADDI)"
    assert x2 == 0x1234564B, f"x2 esperado 0x1234564B, obtenido 0x{x2:08X} (protección x0)"
    assert x3 == 0x00000100, f"x3 esperado 0x00000100, obtenido 0x{x3:08X}"
    assert x4 == 0x1234574B, f"x4 esperado 0x1234574B, obtenido 0x{x4:08X} (ADD rs1+rs2)"
    assert x5 == 0x1234564B, f"x5 esperado 0x1234564B, obtenido 0x{x5:08X} (SUB rs1-rs2)"
    assert x6 == 0x00001000, f"x6 esperado 0x00001000, obtenido 0x{x6:08X} (SLLI en WAIT_ALU_OR_MEM)"
    assert x8 == 0x1234564B, f"x8 esperado 0x1234564B, obtenido 0x{x8:08X} (LW desde SPI RAM)"
    assert uart_bytes[0] == 0x4B, f"UART esperado 0x4B ('K'), obtenido {uart_bytes}"

    dut._log.info(
        "*** EXITO TOTAL: OpenRAM 1rw (32x32) como Register File verificada al 100% "
        "(LUI/ADDI, x0, ADD/SUB, SLLI, SW/LW SPI RAM y UART 'K')! ***"
    )
