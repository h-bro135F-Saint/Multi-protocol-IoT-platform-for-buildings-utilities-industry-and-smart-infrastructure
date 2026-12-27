// The device: turns inputs into readings, and answers for them on Modbus.
#pragma once
#include "../port/port.h"

typedef struct {  // as the registers 0 to 5, see registers in node.c
    uint16_t unit, baud_100, per_pulse[2], low_mm, high_mm;
} settings;

typedef struct {
    int32_t gain_ppm, offset_ua;
    uint32_t times;
} calibration;

typedef struct {
    uint32_t serial, made;  // made: the date of the factory test, as 20270131
} identity;

typedef struct {
    uint64_t tenths[2];     // of a litre
    uint32_t starts, reserved;
} counters;

enum status {
    LOOP_BROKEN = 1, LOOP_TOO_HIGH = 2, NOT_CALIBRATED = 4, STORE_FAILED = 8, ON_TRIAL = 16, SERVICE = 32, RECOVERY = 64, LEAK_CABLE = 128,
    NO_IDENTITY = 256
};

extern settings node_settings;
extern bool node_restart_wanted;

void node_start(bool recovery, uint16_t restart_reason);
bool node_wants_help(void);
void node_step(void);                                                // call often; does its work every 10 ms
size_t node_answer(const uint8_t *in, size_t size, uint8_t *out);    // one Modbus RTU frame; 0 for no answer. out: 256 bytes
