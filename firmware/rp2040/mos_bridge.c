// USB-C bridge for the MOS-NanoH chip (Raspberry Pi RP2040, Pico SDK).
// The PC sees a USB CDC serial port that speaks host/PROTOCOL.md; the RP2040 drives the chip's standalone GPIO
// mode (rtl/chip/caravel/mos_caravel_core.sv: io[25] = 1 selects it). Wiring (3.3 V on both sides):
//   RP2040 GP0..GP5  -> chip io[8..13]   token in (bit 0 on GP0)
//   RP2040 GP6       -> chip io[14]      start (rising edge)
//   RP2040 GP7       -> chip io[15]      sequence reset (rising edge)
//   RP2040 GP8       -> chip io[25]      GPIO mode select (held high)
//   RP2040 GP9..GP14 <- chip io[16..21]  next token out
//   RP2040 GP15      <- chip io[22]      busy
//   RP2040 GP16      <- chip io[23]      done (toggles once per token)
//   RP2040 GP17..20  -> chip io[26..29]  temperature tq / 4 (T = tq / 16; chips built with the sampler)
//   RP2040 GP21      -> chip clock pad   optional: chip clock from clk_gpout0 (125 MHz / CHIP_CLOCK_DIV)
//   GND              -- chip GND
// The chip's io pads must be configured as user-project pins (Caravel user_defines.v defaults, see
// rtl/chip/caravel/user_defines.v) so the chip works without management-core firmware.
#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/clocks.h"
#include "hardware/gpio.h"

#define PIN_TOK0   0
#define PIN_START  6
#define PIN_RESET  7
#define PIN_MODE   8
#define PIN_OUT0   9
#define PIN_BUSY   15
#define PIN_DONE   16
#define PIN_TEMP0  17
#define PIN_CLKOUT 21
#define CHIP_CLOCK_FROM_RP2040 1        // 0 if the chip has its own oscillator
// 125 MHz / 10 = 12.5 MHz meets timing in every corner (slow corner SS 100C 1.60 V: f_max ~14.5 MHz), ~181 tokens/s.
// Typical parts (TT) run at / 5 = 25 MHz, ~362 tokens/s: raise it after testing a part (rtl/chip/sky130/corners.tcl).
#ifndef CHIP_CLOCK_DIV
#define CHIP_CLOCK_DIV 10
#endif

// the chip synchronises its GPIO inputs with two flip-flops and holds commands until its next unit step
// (3 chip clocks): keep every level >= 1 us, plenty at chip clocks >= 10 MHz
#define SETTLE_US 1

static inline bool busy(void) { return gpio_get(PIN_BUSY); }
static inline bool done(void) { return gpio_get(PIN_DONE); }
static inline uint8_t next_tok(void) { return (gpio_get_all() >> PIN_OUT0) & 0x3f; }

static void pulse(uint pin) {
    gpio_put(pin, 1); sleep_us(SETTLE_US);
    gpio_put(pin, 0); sleep_us(SETTLE_US);
}

static void chip_reset(void) {
    while (busy()) tight_loop_contents();
    pulse(PIN_RESET);
    sleep_us(SETTLE_US);
    while (busy()) tight_loop_contents();   // VMEM clear: 3,786 unit steps (~0.5 ms at 25 MHz)
}

static uint8_t chip_feed(uint8_t tok) {
    while (busy()) tight_loop_contents();
    gpio_put_masked(0x3fu << PIN_TOK0, (uint32_t)(tok & 0x3f) << PIN_TOK0);
    sleep_us(SETTLE_US);
    bool d0 = done();
    pulse(PIN_START);
    while (busy() || done() == d0) tight_loop_contents();   // 69k chip clocks per token
    sleep_us(SETTLE_US);
    return next_tok();
}

static void chip_temp(uint8_t tq) {           // read by the chip at each token; set it between tokens
    gpio_put_masked(0xfu << PIN_TEMP0, (uint32_t)(tq >> 2) << PIN_TEMP0);
    sleep_us(SETTLE_US);
}

static int rd(void) {                         // blocking read of one byte from USB
    int c;
    while ((c = getchar_timeout_us(1000000)) == PICO_ERROR_TIMEOUT) tight_loop_contents();
    return c & 0xff;
}

int main(void) {
    stdio_init_all();
    stdio_set_translate_crlf(&stdio_usb, false);         // binary protocol
    for (uint p = 0; p < 9; p++) { gpio_init(p); gpio_set_dir(p, GPIO_OUT); gpio_put(p, 0); }
    for (uint p = 9; p < 17; p++) { gpio_init(p); gpio_set_dir(p, GPIO_IN); gpio_pull_down(p); }
    for (uint p = PIN_TEMP0; p < PIN_TEMP0 + 4; p++) { gpio_init(p); gpio_set_dir(p, GPIO_OUT); gpio_put(p, 0); }
#if CHIP_CLOCK_FROM_RP2040
    clock_gpio_init(PIN_CLKOUT, CLOCKS_CLK_GPOUT0_CTRL_AUXSRC_VALUE_CLK_SYS, CHIP_CLOCK_DIV);
#endif
    gpio_put(PIN_MODE, 1);
    sleep_ms(10);
    chip_reset();
    for (;;) {
        int c = rd();
        if (c == 'I') {
            printf("MOS-NanoH s98k proto 1 vocab 64 (rp2040 bridge)\n");
        } else if (c == 'R') {
            chip_reset(); putchar_raw('K');
        } else if (c == 'T') {
            chip_temp(rd()); putchar_raw('K');
        } else if (c == 'F') {
            putchar_raw(chip_feed(rd()));
        } else if (c == 'G') {
            int n = rd();
            uint8_t t = rd();
            while (n--) { t = chip_feed(t); putchar_raw(t); }
        } else {
            putchar_raw('?');
        }
        stdio_flush();
    }
}
