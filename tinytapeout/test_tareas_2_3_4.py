import struct
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, First, RisingEdge


# =============================================================================
# Ensamblador mínimo RV32I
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


# Programa de prueba integral para Tareas 2, 3 y 4:
#  - Tarea 3: Pila (stack) en OpenRAM real (0x0001_0000), usando sp = 0x0001_0030
#             como calculator.S, con 2 niveles de llamadas anidadas (sw/lw ra, 0(sp)).
#  - Tareas 2 y 4: Variables en SPI RAM (0x0041_0000): var_a + var_b -> var_res.
#  - Salida final: Envía 'K' (0x4B) por UART (0x0040_0008).
PROGRAM_WORDS = [
    enc_i(0, 0, 0, 0, 0x13),              # 0x00: nop
    enc_u(0x00010, 2, 0x37),              # 0x04: lui  sp, 0x00010
    enc_i(0x030, 2, 0, 2, 0x13),          # 0x08: addi sp, sp, 0x030   (sp = 0x0001_0030, igual que calculator.S)
    enc_u(0x00410, 5, 0x37),              # 0x0C: lui  x5, 0x00410     (x5 = 0x0041_0000, base SPI RAM variables)
    enc_u(0x11223, 6, 0x37),              # 0x10: lui  x6, 0x11223
    enc_i(0x344, 6, 0, 6, 0x13),          # 0x14: addi x6, x6, 0x344   (x6 = 0x11223344)
    enc_s(0, 6, 5, 2),                    # 0x18: sw   x6, 0(x5)       (var_a en SPI RAM 0x0041_0000)
    enc_u(0x01122, 7, 0x37),              # 0x1C: lui  x7, 0x01122
    enc_i(0x307, 7, 0, 7, 0x13),          # 0x20: addi x7, x7, 0x307   (x7 = 0x01122307)
    enc_s(4, 7, 5, 2),                    # 0x24: sw   x7, 4(x5)       (var_b en SPI RAM 0x0041_0004)
    enc_j(0x24, 1),                       # 0x28: jal  ra, sub_outer   (salta a 0x4C, ra = 0x2C)
    enc_i(8, 5, 2, 10, 0x03),             # 0x2C: lw   x10, 8(x5)      (lee var_res = 0x1234564B desde SPI RAM)
    enc_u(0x00400, 11, 0x37),             # 0x30: lui  x11, 0x00400    (base UART)
    enc_s(8, 10, 11, 0),                  # 0x34: sb   x10, 8(x11)     (carga 'K' = 0x4B en UART)
    enc_i(8, 0, 0, 12, 0x13),             # 0x38: addi x12, x0, 8
    enc_s(16, 12, 11, 0),                 # 0x3C: sb   x12, 16(x11)    (tx_wr = 1)
    enc_s(16, 0, 11, 0),                  # 0x40: sb   x0, 16(x11)     (tx_wr = 0)
    enc_j(0, 0),                          # 0x44: j .                  (fin)
    enc_i(0, 0, 0, 0, 0x13),              # 0x48: nop
    # --- sub_outer (0x4C): guarda ra en OpenRAM[11] (0x0001_002C) y llama a sub_inner ---
    enc_i(-4, 2, 0, 2, 0x13),             # 0x4C: addi sp, sp, -4      (sp = 0x0001_002C)
    enc_s(0, 1, 2, 2),                    # 0x50: sw   ra, 0(sp)       (OpenRAM[11] = 0x0000002C)
    enc_j(0x14, 1),                       # 0x54: jal  ra, sub_inner   (salta a 0x68, ra = 0x58)
    enc_i(0, 2, 2, 1, 0x03),              # 0x58: lw   ra, 0(sp)       (restaura ra = 0x2C desde OpenRAM[11])
    enc_i(4, 2, 0, 2, 0x13),              # 0x5C: addi sp, sp, 4       (sp = 0x0001_0030)
    enc_i(0, 1, 0, 0, 0x67),              # 0x60: ret  (jalr x0, 0(ra))
    enc_i(0, 0, 0, 0, 0x13),              # 0x64: nop
    # --- sub_inner (0x68): guarda ra en OpenRAM[10] (0x0001_0028), suma variables en SPI RAM ---
    enc_i(-4, 2, 0, 2, 0x13),             # 0x68: addi sp, sp, -4      (sp = 0x0001_0028)
    enc_s(0, 1, 2, 2),                    # 0x6C: sw   ra, 0(sp)       (OpenRAM[10] = 0x00000058)
    enc_i(0, 5, 2, 13, 0x03),             # 0x70: lw   x13, 0(x5)      (lee var_a desde SPI RAM)
    enc_i(4, 5, 2, 14, 0x03),             # 0x74: lw   x14, 4(x5)      (lee var_b desde SPI RAM)
    enc_r(0x00, 14, 13, 0, 15),           # 0x78: add  x15, x13, x14   (0x1234564B)
    enc_s(8, 15, 5, 2),                   # 0x7C: sw   x15, 8(x5)      (guarda var_res en SPI RAM 0x0041_0008)
    enc_i(0, 2, 2, 1, 0x03),              # 0x80: lw   ra, 0(sp)       (restaura ra = 0x58 desde OpenRAM[10])
    enc_i(4, 2, 0, 2, 0x13),              # 0x84: addi sp, sp, 4       (sp = 0x0001_002C)
    enc_i(0, 1, 0, 0, 0x67),              # 0x88: ret  (jalr x0, 0(ra))
]
PROGRAM_BYTES = b"".join(struct.pack("<I", w) for w in PROGRAM_WORDS)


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


class SpiRamModel:
    def __init__(self, dut):
        self.dut = dut
        self.mem = {}
        self.wel = False
        self.write_count = 0
        self.read_count = 0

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
                assert self.wel, "WRITE a SPI RAM sin WREN (0x06) previo"
                self.write_count += 1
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
                self.read_count += 1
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
        dut._log.info(f"[UART TX] Byte recibido: 0x{byte_val:02X} ('{chr(byte_val)}')")


@cocotb.test()
async def test_openram_stack_and_spiram_vars(dut):
    """Verifica Tareas 2, 3 y 4: OpenRAM real como PILA (0x0001) + SPI RAM como VARIABLES (0x0041) + UART."""
    dut.rst_n.value = 0
    dut.uart_rx.value = 1
    dut.flash_miso.value = 0
    dut.ram_miso.value = 0

    try:
        clock = Clock(dut.clk, 37038, unit="ps")
    except TypeError:
        clock = Clock(dut.clk, 37038, units="ps")
    cocotb.start_soon(clock.start())

    flash = SpiFlashModel(dut, PROGRAM_BYTES)
    ram = SpiRamModel(dut)
    uart_bytes = []

    cocotb.start_soon(flash.run())
    cocotb.start_soon(ram.run())
    cocotb.start_soon(uart_rx_monitor(dut, uart_bytes, clks_per_bit=208))

    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1

    for _ in range(40000):
        await RisingEdge(dut.clk)
        if len(uart_bytes) >= 1:
            break
    else:
        raise AssertionError(f"Timeout; PC=0x{int(dut.debug_pc.value):06X}")

    sp_val = int(dut.debug_sp.value)
    x10_val = int(dut.debug_x10.value)
    w11_val = int(dut.debug_stack_w11.value)
    w10_val = int(dut.debug_stack_w10.value)

    dut._log.info(
        f"[VERIFICACION] sp=0x{sp_val:08X} | OpenRAM[11](0x1002C)=0x{w11_val:08X} | "
        f"OpenRAM[10](0x10028)=0x{w10_val:08X} | x10(var_res)=0x{x10_val:08X} | "
        f"SPI RAM writes={ram.write_count}, reads={ram.read_count}"
    )

    # Tarea 3: OpenRAM como pila (sp restaurado y direcciones de retorno guardadas en OpenRAM)
    assert sp_val == 0x00010030, f"sp esperado 0x00010030, obtenido 0x{sp_val:08X}"
    assert w11_val == 0x0000002C, f"OpenRAM[11] esperado ra=0x0000002C, obtenido 0x{w11_val:08X}"
    assert w10_val == 0x00000058, f"OpenRAM[10] esperado ra=0x00000058, obtenido 0x{w10_val:08X}"

    # Tareas 2 y 4: SPI RAM como memoria de variables en 0x0041_0000
    assert ram.write_count == 3, f"Se esperaban 3 escrituras en SPI RAM, ocurrieron {ram.write_count}"
    assert ram.read_count == 3, f"Se esperaban 3 lecturas en SPI RAM, ocurrieron {ram.read_count}"
    assert x10_val == 0x1234564B, f"var_res esperado 0x1234564B, obtenido 0x{x10_val:08X}"

    # Confirmación final por UART física
    assert uart_bytes[0] == 0x4B, f"UART esperado 'K' (0x4B), obtenido {uart_bytes}"

    dut._log.info(
        "*** EXITO TOTAL TAREAS 2, 3 y 4: OpenRAM como PILA (0x0001) + "
        "SPI RAM como VARIABLES (0x0041) + UART ('K') verificados al 100%! ***"
    )
