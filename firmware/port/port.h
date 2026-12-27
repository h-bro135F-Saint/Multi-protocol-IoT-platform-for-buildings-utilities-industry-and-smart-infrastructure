// What the program needs from the hardware. Three versions exist: stm32.c for the board, emulator.c for the same board
// inside QEMU (only sensors and flash differ), and host.c for the tests on a computer.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum region { STORE_A, STORE_B, ACTIVE, STAGED, PREVIOUS };

typedef struct {
    uint16_t pulses[2];   // free running counts, which wrap
    uint16_t loop_ua;     // 4-20 mA input, before calibration
    uint32_t leak_ohm;    // resistance of the leak cable
    uint16_t supply_mv;
    int16_t board_dc;     // temperature of the chip in tenths of a degree
    bool service;         // the service jumper is in place
} inputs;

uint32_t port_ms(void);
void port_read(inputs *in);
uint32_t port_size(enum region r);
const uint8_t *port_at(enum region r);
bool port_erase(enum region r);
bool port_program(enum region r, uint32_t offset, const void *data, uint32_t size);  // offset and size in whole words
void port_dog(void);                                                                  // "still alive"
