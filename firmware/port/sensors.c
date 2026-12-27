// The sensors and the flash of the real board. NOT YET RUN: this is the one file that needs a board to be tested on.
#include "board.h"
#include "stm32.h"

// Program areas of 128 KB, records in two sectors of 16 KB. The boot program has the first 32 KB.
static const uint32_t place[] = {0x08008000, 0x0800C000, 0x08020000, 0x08040000, 0x08060000};
static const uint8_t sector[] = {2, 3, 5, 6, 7};

uint32_t port_size(enum region r) { return r <= STORE_B ? 16384 : 131072; }
const uint8_t *port_at(enum region r) { return (const uint8_t *)place[r]; }

static bool flash_done(void) {
    while (FLASH(0x0C) & 1u << 16) {}
    bool ok = !(FLASH(0x0C) & 0xF2);
    FLASH(0x0C) = 0xF3;
    FLASH(0x10) = 1u << 31;
    return ok;
}

static void flash_open(void) {
    while (FLASH(0x0C) & 1u << 16) {}
    if (FLASH(0x10) & 1u << 31) {
        FLASH(0x04) = 0x45670123;
        FLASH(0x04) = 0xCDEF89AB;
    }
    FLASH(0x0C) = 0xF3;
}

bool port_erase(enum region r) {
    port_dog();
    flash_open();
    FLASH(0x10) = 2u << 8 | (uint32_t)sector[r] << 3 | 2;
    FLASH(0x10) |= 1u << 16;
    return flash_done();
}

bool port_program(enum region r, uint32_t offset, const void *data, uint32_t size) {
    if (offset % 4 || size % 4 || offset + size > port_size(r)) return false;
    const uint8_t *from = data;
    flash_open();
    FLASH(0x10) = 2u << 8 | 1;
    for (uint32_t i = 0; i < size; i += 4, from += 4) {
        REG(place[r] + offset + i) = from[0] | (uint32_t)from[1] << 8 | (uint32_t)from[2] << 16 | (uint32_t)from[3] << 24;
        __asm volatile("dsb");
        while (FLASH(0x0C) & 1u << 16) {}
    }
    return flash_done();
}

void sensors_start(void) {
    // Pulses: PA6 (TIM3) and PB6 (TIM4) count by themselves, also while the program waits for the flash.
    GPIO('A', 0x00) = (GPIO('A', 0x00) & ~(3u << 12)) | 2u << 12;
    GPIO('A', 0x20) = (GPIO('A', 0x20) & ~(0xFu << 24)) | 2u << 24;
    GPIO('B', 0x00) = (GPIO('B', 0x00) & ~(3u << 12)) | 2u << 12;
    GPIO('B', 0x20) = (GPIO('B', 0x20) & ~(0xFu << 24)) | 2u << 24;
    TIM3(0x18) = TIM4(0x18) = 0xF1;                      // input 1 with the longest filter
    TIM3(0x08) = TIM4(0x08) = 5u << 4 | 7;               // which is also the clock
    TIM3(0x2C) = TIM4(0x2C) = 0xFFFF;
    TIM3(0x00) = TIM4(0x00) = 3u << 8 | 1;
    // PA1 loop current, PA4 supply, PA5 leak cable. PC1 is the service jumper, to ground.
    GPIO('A', 0x00) |= 3u << 2 | 3u << 8 | 3u << 10;
    GPIO('C', 0x0C) = (GPIO('C', 0x0C) & ~(3u << 2)) | 1u << 2;
    ADC_CCR = 1u << 23;
    ADC1(0x0C) = 7u << 18;
    ADC1(0x10) = 7u << 3 | 7u << 12 | 7u << 15;
    ADC1(0x08) = 1;
}

void sensors_poll(void) {}

static uint32_t analog(uint32_t channel) {
    uint32_t sum = 0;
    for (int i = 0; i < 4; i++) {
        ADC1(0x34) = channel;
        ADC1(0x08) = 1u | 1u << 30;
        while (!(ADC1(0x00) & 2)) {}
        sum += ADC1(0x4C);
    }
    return sum / 4;
}

void port_read(inputs *in) {
    // Reference 3.300 V, 4095 steps. The loop current runs through 120 ohm.
    in->pulses[0] = (uint16_t)TIM3(0x24);
    in->pulses[1] = (uint16_t)TIM4(0x24);
    in->loop_ua = (uint16_t)(analog(1) * 3300000u / 4095u / 120u);
    in->supply_mv = (uint16_t)(analog(4) * 3300u * 11u / 4095u);             // 100 kOhm over 10 kOhm
    uint32_t v = analog(5);                                                  // 100 kOhm to 3.3 V, the cable to ground
    in->leak_ohm = v >= 4000 ? 10000000u : 100000u * v / (4095u - v);
    in->board_dc = (int16_t)(250 + ((int32_t)(analog(16) * 33000u / 4095u) - 7600) * 10 / 25);
    in->service = !(GPIO('C', 0x10) & 2);
}
