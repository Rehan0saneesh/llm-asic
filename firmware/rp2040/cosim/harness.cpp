// Co-simulation: firmware/rp2040/mos_bridge.c (unchanged) + Pico shim -> Verilator model of mos_caravel_core
// (VM_SRAM = 2, SRAM models). Wiring as in mos_bridge.c. Chip clock 25 MHz; the RP2040 side is ideal (instant GPIO).
// Prints the pseudo-terminal path: run host/mos_host.py --backend serial --port <path> against it.
#include "Vmos_caravel_core.h"
#include "verilated.h"
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <poll.h>
#include <pty.h>
#include <termios.h>
#include <unistd.h>
#include "pico/stdlib.h"
#undef printf

static Vmos_caravel_core *dut;
static int pty_m = -1;
static uint64_t cycles = 0;
static uint32_t gpo = 0;           // RP2040 output levels GP0..GP8, GP17..GP20

// RP2040 GPn -> chip io: GP0..5 -> io8..13, GP6 -> io14, GP7 -> io15, GP8 -> io25, GP17..20 -> io26..29
static void drive() {
    uint64_t io = 0;
    for (int b = 0; b < 6; b++) io |= (uint64_t)(gpo >> b & 1) << (8 + b);
    io |= (uint64_t)(gpo >> 6 & 1) << 14;
    io |= (uint64_t)(gpo >> 7 & 1) << 15;
    io |= (uint64_t)(gpo >> 8 & 1) << 25;
    for (int b = 0; b < 4; b++) io |= (uint64_t)(gpo >> (17 + b) & 1) << (26 + b);
    dut->io_in = io;
}
static void tick() {
    drive();
    dut->wb_clk_i = 0; dut->eval();
    dut->wb_clk_i = 1; dut->eval();
    cycles++;
}
extern "C" {
void cosim_gpio_put(uint pin, bool v) { gpo = v ? (gpo | 1u << pin) : (gpo & ~(1u << pin)); }
uint32_t cosim_gpio_get_all(void) {
    uint64_t io = dut->io_out;
    uint32_t r = gpo;
    for (int b = 0; b < 6; b++) r |= (uint32_t)(io >> (16 + b) & 1) << (9 + b);   // io16..21 -> GP9..14
    r |= (uint32_t)(io >> 22 & 1) << 15;                                           // busy -> GP15
    r |= (uint32_t)(io >> 23 & 1) << 16;                                           // done -> GP16
    return r;
}
bool cosim_gpio_get(uint pin) { return cosim_gpio_get_all() >> pin & 1; }
void cosim_advance_cycles(uint32_t n) { while (n--) tick(); }
void cosim_advance_us(uint32_t us) { cosim_advance_cycles(25 * us); }
int cosim_getchar_timeout_us(uint32_t us) {
    struct pollfd p = {pty_m, POLLIN, 0};
    if (poll(&p, 1, us / 1000) <= 0) return PICO_ERROR_TIMEOUT;   // host idle: the chip clock is irrelevant
    unsigned char c;
    return read(pty_m, &c, 1) == 1 ? c : PICO_ERROR_TIMEOUT;
}
int cosim_putchar_raw(int c) { unsigned char b = c; return write(pty_m, &b, 1) == 1 ? c : -1; }
int cosim_printf(const char *fmt, ...) {
    char buf[256]; va_list a; va_start(a, fmt); int n = vsnprintf(buf, sizeof buf, fmt, a); va_end(a);
    return write(pty_m, buf, n);
}
void cosim_flush(void) {}
int bridge_main(void);
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    dut = new Vmos_caravel_core;
    int s; char name[128];
    if (openpty(&pty_m, &s, name, nullptr, nullptr)) { perror("openpty"); return 1; }
    struct termios t; tcgetattr(s, &t); cfmakeraw(&t); tcsetattr(s, TCSANOW, &t);
    printf("%s\n", name); fflush(stdout);
    dut->wb_rst_i = 1; dut->wbs_stb_i = 0; dut->wbs_cyc_i = 0; dut->wbs_we_i = 0;
    for (int i = 0; i < 8; i++) tick();
    dut->wb_rst_i = 0;
    for (int i = 0; i < 8; i++) tick();
    return bridge_main();
}
