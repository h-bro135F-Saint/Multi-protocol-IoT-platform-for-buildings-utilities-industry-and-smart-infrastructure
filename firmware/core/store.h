// Small records that survive a power cut at any moment. Two flash areas take turns: records are added to one until it is
// full, then the newest of each kind move to the other, which counts only once its last word is written.
#pragma once
#include <stdbool.h>
#include <stdint.h>

enum kind { SETTINGS = 1, CALIBRATION, IDENTITY, COUNTERS, UPDATE, KINDS };
#define RECORD_MOST 32u

bool store_open(void);
bool store_get(enum kind k, void *out, uint32_t size);         // false if there is none of this size
bool store_put(enum kind k, const void *data, uint32_t size);  // size in whole words
