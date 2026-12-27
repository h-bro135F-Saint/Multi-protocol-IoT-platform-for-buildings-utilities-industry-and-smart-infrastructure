// The board inside QEMU, which has the chip's processor, clock and serial lines but not its sensors, and cannot write flash. A
// second serial line stands in for the sensors ("A 12" adds 12 pulses to meter A), and part of the memory for the flash.
#include <string.h>

#include "board.h"
#include "stm32.h"

static inputs in = {.loop_ua = 12000, .leak_ohm = 100000, .supply_mv = 24000, .board_dc = 315};
static char line[16];
static unsigned used;

uint32_t port_size(enum region r) { return r <= STORE_B ? 4096 : 40960; }
const uint8_t *port_at(enum region r) { return (const uint8_t *)(0x20000000u + (r <= STORE_B ? 4096u * r : 8192u + 40960u * (r - ACTIVE))); }

bool port_erase(enum region r) {
    memset((void *)port_at(r), 0xFF, port_size(r));
    return true;
}

bool port_program(enum region r, uint32_t offset, const void *data, uint32_t size) {
    if (offset % 4 || size % 4 || offset + size > port_size(r)) return false;
    uint8_t *to = (uint8_t *)port_at(r) + offset;
    for (uint32_t i = 0; i < size; i++) to[i] &= ((const uint8_t *)data)[i];
    return true;
}

void port_read(inputs *out) { *out = in; }
void sensors_start(void) { USART1(0x0C) = 1u << 13 | 1u << 2; }

void sensors_poll(void) {
    while (USART1(0x00) & 0x20) {
        char c = (char)USART1(0x04);
        if (c != '\n') {
            if (used < sizeof line - 1) line[used++] = c;
            continue;
        }
        uint32_t v = 0;
        for (unsigned i = 2; i < used; i++) v = v * 10 + (uint32_t)(line[i] - '0');
        used = 0;
        switch (line[0]) {
            case 'A': in.pulses[0] = (uint16_t)(in.pulses[0] + v); break;
            case 'B': in.pulses[1] = (uint16_t)(in.pulses[1] + v); break;
            case 'L': in.loop_ua = (uint16_t)v; break;
            case 'K': in.leak_ohm = v; break;
            case 'V': in.supply_mv = (uint16_t)v; break;
            case 'S': in.service = v; break;
            default: break;
        }
    }
}
