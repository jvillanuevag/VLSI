# OpenRAM en FemtoRV32 (Sky130): 1 Puerto (`1RW 32×32`) vs. 2 Puertos (`1RW1R 32×32`)

Este documento consolida la implementación, verificación y resultados obtenidos en este repositorio (`VLSI`, rama `bus-compartido-spi`), comparándolos con la colaboración en [`dvillamor0/femto_UN`](https://github.com/dvillamor0/femto_UN) donde el banco de registros se implementó en **2 puertos (`1RW1R`)**.

---

## 1. Comparación de área física real (Sky130 `.lef`)

| Macro OpenRAM | Repositorio | Puertos | Capacidad | Dimensiones (`.lef`) | Área total | Ahorro vs. `1RW1R` |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `sky130_sram_32x32_1rw1r` | `dvillamor0/femto_UN` | **2 (`1RW1R`)** | 32 × 32 (128 B) | `368.41 × 203.36 µm` | **`74,920 µm²`** | — |
| `sky130_sram_stack_32x32` | `dvillamor0/femto_UN` | 1 (`1RW`, mask) | 32 × 32 (128 B) | `310.68 × 160.50 µm` | **`49,864 µm²`** | `-33.4%` |
| **`sky130_sram_1rw_32x32`** | `VLSI` *(este repo)* | **1 (`1RW`)** | **32 × 32 (128 B)** | **`287.32 × 159.61 µm`** | **`45,859 µm²`** | **`-38.8%`** |

### Conclusiones clave
- **1 puerto (`1RW`) vs. 2 puertos (`1RW1R`):** la macro `sky130_sram_1rw_32x32` reduce el área en **38.8%** (`45,859 µm²` frente a `74,920 µm²`). En el banco de registros (`femtorv32_quark_un_irq_openram_rf.v`) serializa `rs1`/`rs2` en 2 ciclos (< 0.4% de impacto frente al tiempo de *fetch* desde SPI Flash).
- **Mini-pila OpenRAM `32×32` (`0x0001_0000`):** en [`femto_UN/src/femto.v`](femto_UN/src/femto.v), la macro `sky130_sram_1rw_32x32` actúa como pila del sistema (`sp = 0x10030`) y ejecuta `calculator.S` completo (`putstring → putchar`, `getchar`, `mult`, `bin_to_bcd → putchar`) con 371 accesos `push`/`pop` verificados (`8*9 = 0072`, `8*7 = 0056`, `3*4 = 0012`).

---

## 2. Archivos RTL incluidos (`femto_UN/src/`)
- [`femto_UN/src/femto.v`](femto_UN/src/femto.v) — SoC `tt_um_femto` / `femto` con mapa de memoria (`0x0000` Flash SPI, `0x0001` OpenRAM `32×32` pila, `0x0040` UART, `0x0041` SPI RAM / FRAM).
- [`femto_UN/src/Unified_SPI_Controller.v`](femto_UN/src/Unified_SPI_Controller.v) — Controlador SPI unificado (5 pines compartidos, modo 16 bits para FRAM `FM25V02A-G` y 24 bits para `spiram.v`).
- [`femto_UN/src/femtorv32_quark_un_irq.v`](femto_UN/src/femtorv32_quark_un_irq.v) — CPU RISC-V RV32I con soporte de interrupciones (`mtvec`, `mstatus`, `mepc`, `mcause`, `mret`).
- [`femto_UN/src/femtorv32_quark_un_irq_openram_rf.v`](femto_UN/src/femtorv32_quark_un_irq_openram_rf.v) — Variante del CPU con banco de registros sobre OpenRAM `1RW`.
- [`femto_UN/src/sky130_sram_1rw_32x32.v`](femto_UN/src/sky130_sram_1rw_32x32.v) y [`femto_UN/macros/sky130_sram_1rw_32x32/`](femto_UN/macros/sky130_sram_1rw_32x32/) — Modelo Verilog y vistas físicas OpenRAM (`.gds`, `.lef`, `.lib`, `.sp`).

### Esquemáticos RTL
![Esquemático RTL Unified_SPI_Controller](docs_simulaciones/rtl_unified_spi_controller.png)

![Esquemático RTL FemtoRV32 + OpenRAM](docs_simulaciones/rtl_femto_openram.svg)

---

## 3. Simulaciones verificadas

### A. Bus SPI compartido (`tb_Unified_SPI_Controller.v`)
Escritura y lectura `0xDEADBEEF` en SPI RAM compartiendo `SCK`, `MOSI` y `MISO` con la SPI Flash:
![Simulación Unified_SPI_Controller](docs_simulaciones/sim_unified_spi_controller.png)

### B. SoC + OpenRAM `32×32` + UART (`Hello World`)
Ejecución del SoC completo con accesos `csb0`/`web0` sobre `sky130_sram_1rw_32x32` y salida ASCII `Hello World`:
![Simulación UART y OpenRAM 32x32](docs_simulaciones/sim_uart_openram_32x32.png)

### C. Llamados a función en `calculator.S` con pila OpenRAM `32×32` (`make sim-calc`)
Verificación de `putstring`, `getchar`, `putchar`, `mult` y `bin_to_bcd` (`8*9 = 0072`, `8*7 = 0056`):
![Simulación calculator.S con pila OpenRAM 32x32](docs_simulaciones/sim_calculator_stack_32x32.png)

### D. Interrupciones por hardware (`make sim-irq` — 64/64 pulsos)
Verificación de la línea `interrupt_request` (`ui_in[3]`), `interrupt_request_sticky`, `interrupt_accepted`, salto `PC = 0x00004C` (`isr`), guardado `mepc = 0x0000C4`, conteo en `s2` (`registerFile[18]`) y retorno exacto con `mret`:
![Simulación interrupciones IRQ](docs_simulaciones/sim_interrupciones_irq.png)

---

## 4. PCB KiCad 10 para FRAM `FM25V02A-G` + Flash (`pcb_fram_femto/`)
Tarjeta de 2 capas (0 errores DRC, Gerbers en `pcb_fram_femto/pcb_fram_femto_gerbers.zip`) compatible mecánicamente con los PMOD de Tiny Tapeout Demo Board (`45.72 mm`):

| Vista Superior (`F.Cu`) | Vista Inferior (`B.Cu`) |
| :---: | :---: |
| ![PCB 3D Top](docs_simulaciones/pcb_fram_3d_top.png) | ![PCB 3D Bottom](docs_simulaciones/pcb_fram_3d_bottom.png) |

---

## 5. Documentación en PDF
- [`tinytapeout/Documentacion_Paso1_OpenRAM.pdf`](tinytapeout/Documentacion_Paso1_OpenRAM.pdf)
- [`tinytapeout/Documentacion_Tareas_2_3_4.pdf`](tinytapeout/Documentacion_Tareas_2_3_4.pdf)
