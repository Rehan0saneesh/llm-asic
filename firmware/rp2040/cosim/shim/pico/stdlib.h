// Co-simulation shim for the Pico SDK calls mos_bridge.c uses: GPIO and time advance the Verilator model of the
// chip (harness.cpp), stdio goes to a pseudo-terminal. Only what mos_bridge.c needs.
#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
typedef unsigned int uint;
#define PICO_ERROR_TIMEOUT (-1)
#define GPIO_OUT 1
#define GPIO_IN 0
#ifdef __cplusplus
extern "C" {
#endif
void cosim_gpio_put(uint pin, bool v);
bool cosim_gpio_get(uint pin);
uint32_t cosim_gpio_get_all(void);
void cosim_advance_us(uint32_t us);
void cosim_advance_cycles(uint32_t n);
int cosim_getchar_timeout_us(uint32_t us);
int cosim_putchar_raw(int c);
int cosim_printf(const char *fmt, ...);
void cosim_flush(void);
#ifdef __cplusplus
}
#endif
static inline void stdio_init_all(void) {}
struct stdio_driver { int dummy; };
static struct stdio_driver stdio_usb;
static inline void stdio_set_translate_crlf(struct stdio_driver *d, bool on) { (void)d; (void)on; }
static inline void gpio_init(uint p) { (void)p; }
static inline void gpio_set_dir(uint p, int d) { (void)p; (void)d; }
static inline void gpio_pull_down(uint p) { (void)p; }
static inline void gpio_put(uint p, bool v) { cosim_gpio_put(p, v); }
static inline bool gpio_get(uint p) { return cosim_gpio_get(p); }
static inline uint32_t gpio_get_all(void) { return cosim_gpio_get_all(); }
static inline void gpio_put_masked(uint32_t mask, uint32_t val) {
    for (uint p = 0; p < 30; p++) if (mask >> p & 1) cosim_gpio_put(p, val >> p & 1);
}
static inline void sleep_us(uint32_t us) { cosim_advance_us(us); }
static inline void sleep_ms(uint32_t ms) { cosim_advance_us(1000 * ms); }
static inline void tight_loop_contents(void) { cosim_advance_cycles(1); }
static inline int getchar_timeout_us(uint32_t us) { return cosim_getchar_timeout_us(us); }
static inline int putchar_raw(int c) { return cosim_putchar_raw(c); }
static inline void stdio_flush(void) { cosim_flush(); }
#define printf cosim_printf
