#pragma once
#include "pico/stdlib.h"
#define CLOCKS_CLK_GPOUT0_CTRL_AUXSRC_VALUE_CLK_SYS 0
static inline void clock_gpio_init(uint pin, uint src, float div) { (void)pin; (void)src; (void)div; }
