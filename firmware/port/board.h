// The parts that the board and the emulator share: clock, serial line, restart. See stm32.c.
#pragma once
#include "port.h"

void board_start(uint32_t baud, uint8_t stop_bits);
void board_baud(uint32_t baud);
int board_get(void);                                    // the next received byte, or -1
void board_send(const uint8_t *data, size_t size);
void board_restart(void) __attribute__((noreturn));
void board_jump(const uint8_t *vectors) __attribute__((noreturn));
uint16_t board_restart_reason(void);
void board_led(bool on);
void sensors_start(void);
void sensors_poll(void);
