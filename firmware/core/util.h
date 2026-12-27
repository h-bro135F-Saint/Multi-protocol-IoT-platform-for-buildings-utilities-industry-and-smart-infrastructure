#pragma once
#include <stddef.h>
#include <stdint.h>

uint16_t crc16(const uint8_t *data, size_t size);                  // Modbus
uint32_t crc32(uint32_t crc, const uint8_t *data, size_t size);    // as in zip; begin with 0
static inline uint16_t be16(const uint8_t *p) { return (uint16_t)(p[0] << 8 | p[1]); }
static inline void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
