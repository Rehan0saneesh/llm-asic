// Caravel management-core firmware for the MOS-NanoH user project: serves host/PROTOCOL.md on the management UART
// (mprj_io[6] TX, mprj_io[5] RX) and talks to the chip over Wishbone (rtl/chip/caravel/mos_caravel_core.sv):
//   0x3000_0000 W token in · 0x04 W bit0 sequence reset · 0x08 R status {pos, .., gpio_mode, done, busy} · 0x0C R next token · 0x10 W temperature
// Build inside ChipFoundry's caravel_user_project (verilog/dv/<test>/ layout, their Makefile and riscv toolchain);
// written against caravel_mgmt_soc_litex's defs.h / csr.h.
#include <defs.h>

#define MOS ((volatile uint32_t *)0x30000000)
#define MOS_BUSY() (MOS[2] & 1)
// LiteX UART: RXEMPTY flag; reading RXTX gives the head byte, writing the RX event bit to EV_PENDING pops it
#define reg_uart_rxempty    (*(volatile uint32_t *)CSR_UART_RXEMPTY_ADDR)
#define reg_uart_ev_pending (*(volatile uint32_t *)CSR_UART_EV_PENDING_ADDR)

static int uart_rd(void) {
    while (reg_uart_rxempty) {}
    int c = reg_uart_data & 0xff;
    reg_uart_ev_pending = 2;
    return c;
}

static void uart_wr(int c) {
    while (reg_uart_txfull) {}
    reg_uart_data = c;
}

static void chip_reset(void) {
    while (MOS_BUSY()) {}
    MOS[1] = 1;                     // busy covers the held command, so polling right away is safe
    while (MOS_BUSY()) {}
}

static int chip_feed(int tok) {
    while (MOS_BUSY()) {}
    MOS[0] = tok & 0x3f;
    while (MOS_BUSY()) {}
    return MOS[3] & 0x3f;
}

void main(void) {
    reg_wb_enable = 1;              // Wishbone to the user project
    // UART on the management pins; the chip's GPIO-mode pins stay user pins (io[25] low = Wishbone mode)
    reg_mprj_io_6 = GPIO_MODE_MGMT_STD_OUTPUT;
    reg_mprj_io_5 = GPIO_MODE_MGMT_STD_INPUT_NOPULL;
    reg_mprj_xfer = 1;
    while (reg_mprj_xfer == 1) {}
    reg_uart_enable = 1;
    chip_reset();                   // the SRAM is undefined at power-up
    const char *id = "MOS-NanoH s98k proto 1 vocab 64 (caravel uart)\n";
    for (;;) {
        int c = uart_rd();
        if (c == 'I') {
            for (const char *p = id; *p; p++) uart_wr(*p);
        } else if (c == 'R') {
            chip_reset(); uart_wr('K');
        } else if (c == 'T') {
            MOS[4] = uart_rd(); uart_wr('K');
        } else if (c == 'F') {
            uart_wr(chip_feed(uart_rd()));
        } else if (c == 'G') {
            int n = uart_rd(), t = uart_rd();
            while (n--) { t = chip_feed(t); uart_wr(t); }
        } else {
            uart_wr('?');
        }
    }
}
