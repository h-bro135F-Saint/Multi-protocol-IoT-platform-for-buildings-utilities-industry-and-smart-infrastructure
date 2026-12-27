#include "node.h"

#include <string.h>

#include "image.h"
#include "store.h"
#include "update.h"
#include "util.h"

#define SAVE_EVERY_MS 600000u     // the counts of ten minutes are the most that a power cut can take, if the warning before it fails
#define SUPPLY_FAILS_MV 8000u
#define PROVE_AFTER_MS 5000u      // how long a new program has to work before it stays
#define PROVE_BEFORE_MS 600000u
#define SERVICE_MS 900000u        // the jumper counts for 15 minutes, in case someone forgets it
#define WET_OHM 20000u
#define DRY_OHM 30000u
#define BROKEN_OHM 300000u        // the cable ends in 100 kOhm, so an open line is a broken one

settings node_settings;
bool node_restart_wanted;

static const settings DEFAULTS = {.unit = 1, .baud_100 = 96, .per_pulse = {10, 10}, .low_mm = 0, .high_mm = 5000};
static calibration cal;
static identity id;
static counters count;
static inputs in;
static bool recovery, stored, counted, dipped, wet, asked;
static uint16_t last[2], reason;
static uint32_t stepped, saved_at, began, service_since;
static bool service_seen;
static uint16_t loop[5];
static uint32_t loops;
static int64_t smooth;            // 1/256 microampere, before calibration
static int32_t point_raw;         // reading at the first calibration point, -1 for none yet
static uint32_t image_size, image_check;
static bool receiving;

static bool put(enum kind k, const void *data, uint32_t size) {
    bool ok = store_put(k, data, size);
    stored = ok;
    return ok;
}

static bool save_counts(void) {
    if (!put(COUNTERS, &count, sizeof count)) return false;
    counted = false;
    saved_at = port_ms();
    return true;
}

void node_start(bool in_recovery, uint16_t restart_reason) {
    recovery = in_recovery;
    reason = restart_reason;
    stored = store_open();
    if (!store_get(SETTINGS, &node_settings, sizeof node_settings)) node_settings = DEFAULTS;
    if (!store_get(CALIBRATION, &cal, sizeof cal)) cal = (calibration){0};
    if (!store_get(IDENTITY, &id, sizeof id)) id = (identity){0};
    if (!store_get(COUNTERS, &count, sizeof count)) count = (counters){0};
    port_read(&in);
    last[0] = in.pulses[0];
    last[1] = in.pulses[1];
    loops = 0;
    point_raw = -1;
    counted = dipped = wet = asked = receiving = service_seen = node_restart_wanted = false;
    began = stepped = saved_at = port_ms();
    if (!recovery) {
        count.starts++;
        save_counts();
    }
}

static uint16_t middle(void) {
    uint16_t v[5];
    memcpy(v, loop, sizeof v);
    for (int i = 1; i < 5; i++)
        for (int j = i; j && v[j] < v[j - 1]; j--) {
            uint16_t t = v[j];
            v[j] = v[j - 1];
            v[j - 1] = t;
        }
    return v[2];
}

static int32_t loop_raw(void) { return (int32_t)((smooth + 128) / 256); }

static int32_t loop_ua(void) {
    int32_t raw = loop_raw();
    int32_t v = raw + (int32_t)((int64_t)raw * cal.gain_ppm / 1000000) + cal.offset_ua;
    return v < 0 ? 0 : v > 65535 ? 65535 : v;
}

static uint16_t status(void) {
    update_record u;
    update_get(&u);
    int32_t ua = loop_ua();
    return (uint16_t)((ua < 3600 ? LOOP_BROKEN : 0) | (ua > 21000 ? LOOP_TOO_HIGH : 0) | (cal.times ? 0 : NOT_CALIBRATED) |
                      (stored ? 0 : STORE_FAILED) | (u.state == UPDATE_TRIAL ? ON_TRIAL : 0) |
                      (service_seen && in.service && port_ms() - service_since < SERVICE_MS ? SERVICE : 0) | (recovery ? RECOVERY : 0) |
                      (in.leak_ohm > BROKEN_OHM ? LEAK_CABLE : 0) | (id.serial ? 0 : NO_IDENTITY));
}

bool node_wants_help(void) {
    return status() & (LOOP_BROKEN | LOOP_TOO_HIGH | NOT_CALIBRATED | STORE_FAILED | LEAK_CABLE | NO_IDENTITY);
}

void node_step(void) {
    uint32_t t = port_ms();
    if (t - stepped < 10) return;
    stepped = t;
    port_dog();
    port_read(&in);
    if (in.service && !service_seen) service_since = t;
    service_seen = in.service;
    if (recovery) return;

    for (int i = 0; i < 2; i++) {
        uint16_t n = (uint16_t)(in.pulses[i] - last[i]);
        last[i] = in.pulses[i];
        count.tenths[i] += (uint64_t)n * node_settings.per_pulse[i];
        counted |= n;
    }
    // The capacitor holds the board up for some milliseconds after the supply is gone. Once is enough for each time.
    bool failing = in.supply_mv < SUPPLY_FAILS_MV;
    if (counted && ((failing && !dipped) || t - saved_at >= SAVE_EVERY_MS)) save_counts();
    dipped = failing;

    loop[loops % 5] = in.loop_ua;
    loops++;
    if (loops < 5) smooth = (int64_t)in.loop_ua * 256;                          // the first answers need a value too
    else if (loops == 5) smooth = (int64_t)middle() * 256;
    else smooth += ((int64_t)middle() * 256 - smooth) / 32;                     // settles to 1% in about 1.5 s
    wet = in.leak_ohm < (wet ? DRY_OHM : WET_OHM);

    if (status() & ON_TRIAL) {
        if (asked && stored && t - began >= PROVE_AFTER_MS) update_confirm();
        else if (t - began >= PROVE_BEFORE_MS) node_restart_wanted = true;      // counts as a failed try
    }
}

// Readings, function 4 ---------------------------------------------------------------------------------------------------
//  0 program version, major in the high byte     8 leak: 1 wet, 0 dry             16-17 serial number
//  1 status, see enum status                     9 leak cable broken: 1           18 times calibrated
//  2-3 water meter A, litres                    10 supply voltage, 0.01 V         19 result of the last update
//  4-5 water meter B, litres                    11 board temperature, 0.1 °C      20 anything that needs a person: 1
//  6 input current, microampere                 12-13 seconds since the start     21 day of the factory test, high word
//  7 level, mm; 65535 while unknown             14 starts, 15 why the last one    22 the same, low word
#define READINGS 23u

static uint16_t half(uint32_t v, bool low) { return (uint16_t)(low ? v : v >> 16); }

static uint16_t reading(uint32_t at) {
    uint16_t s = status();
    uint32_t litres = at >= 2 && at <= 5 ? (uint32_t)(count.tenths[(at - 2) / 2] / 10) : 0;
    int32_t ua = loop_ua();
    switch (at) {
        case 0: {
            image_head h;
            return image_shape(ACTIVE, &h) ? (uint16_t)(h.version >> 16) : 0;
        }
        case 1: return s;
        case 2: case 4: return half(litres, false);
        case 3: case 5: return half(litres, true);
        case 6: return (uint16_t)ua;
        case 7: {
            if (s & (LOOP_BROKEN | LOOP_TOO_HIGH)) return 0xFFFF;
            int32_t low = node_settings.low_mm, high = node_settings.high_mm;
            int32_t mm = low + (int32_t)((int64_t)(ua - 4000) * (high - low) / 16000);
            return (uint16_t)(mm < 0 ? 0 : mm);
        }
        case 8: return wet;
        case 9: return !!(s & LEAK_CABLE);
        case 10: return in.supply_mv / 10;
        case 11: return (uint16_t)in.board_dc;
        case 12: case 13: return half((port_ms() - began) / 1000, at == 13);
        case 14: return (uint16_t)count.starts;
        case 15: return reason;
        case 16: case 17: return half(id.serial, at == 17);
        case 18: return (uint16_t)cal.times;
        case 19: {
            update_record u;
            update_get(&u);
            return u.result;
        }
        case 20: return node_wants_help();
        default: return half(id.made, at == 22);
    }
}

// Settings, functions 3, 6 and 16 ----------------------------------------------------------------------------------------
//  0 Modbus address 1-247                        10-11 the dial of meter A now, litres (write only, likewise 12-13 for B)
//  1 speed in 100 bit/s                          20 restart: 1
//  2, 3 tenths of a litre per pulse, A and B     30, 31 calibrate: the true current now in microampere, first low, then high
//  4, 5 millimetres at 4 mA and at 20 mA         40-43 serial number and day of the factory test (once)
//  100-103 begin an update: size, crc32 of the whole file    104 finish it: 1    110-... offset in words, then up to 64 words
//
// Every write needs the service jumper, so nobody can change a device over the wire alone. In recovery an update does not.
enum { FINE = 0, NO_FUNCTION = 1, NO_ADDRESS = 2, BAD_VALUE = 3, FAILED = 4 };

static bool good_settings(const settings *s) {
    static const uint16_t speeds[] = {24, 48, 96, 192, 384, 576, 1152};
    bool speed = false;
    for (unsigned i = 0; i < sizeof speeds / sizeof *speeds; i++) speed |= s->baud_100 == speeds[i];
    return s->unit >= 1 && s->unit <= 247 && speed && s->per_pulse[0] && s->per_pulse[1] && s->low_mm < 50000 && s->high_mm < 50000 &&
           s->low_mm != s->high_mm;
}

static int calibrate(uint32_t which, uint16_t truth) {
    int32_t raw = loop_raw();
    // A wrong wire or a wrong reference must not be stored as a correction.
    if (truth < 3500 || truth > 22000 || loops < 200 || raw - truth > truth / 20 || truth - raw > truth / 20) return BAD_VALUE;
    static uint16_t first;
    if (which == 0) {
        first = truth;
        point_raw = raw;
        return FINE;
    }
    if (point_raw < 0 || raw - point_raw < 8000) return BAD_VALUE;
    calibration c = {.times = cal.times + 1};
    c.gain_ppm = (int32_t)((int64_t)(truth - first) * 1000000 / (raw - point_raw)) - 1000000;
    c.offset_ua = truth - raw - (int32_t)((int64_t)raw * c.gain_ppm / 1000000);
    point_raw = -1;
    if (!put(CALIBRATION, &c, sizeof c)) return FAILED;
    cal = c;
    return FINE;
}

static int write(uint32_t at, uint32_t n, const uint8_t *p) {
    bool update = at >= 100;
    if (!(status() & SERVICE) && !(recovery && update)) return NO_FUNCTION;
    if (recovery && !update && at != 20) return NO_ADDRESS;
    uint32_t wide = n == 2 || n == 4 || at >= 110 ? (uint32_t)be16(p) << 16 | be16(p + 2) : 0;

    if (at + n <= 6) {
        settings s = node_settings;
        uint16_t *all = (uint16_t *)&s;
        for (uint32_t i = 0; i < n; i++) all[at + i] = be16(p + 2 * i);
        if (!good_settings(&s)) return BAD_VALUE;
        if (!put(SETTINGS, &s, sizeof s)) return FAILED;
        node_settings = s;
        return FINE;
    }
    if ((at == 10 || at == 12) && n == 2) {
        count.tenths[(at - 10) / 2] = (uint64_t)wide * 10;
        return save_counts() ? FINE : FAILED;
    }
    if (at == 20 && n == 1) {
        if (be16(p) != 1) return BAD_VALUE;
        if (!recovery) save_counts();
        node_restart_wanted = true;
        return FINE;
    }
    if ((at == 30 || at == 31) && n == 1) return calibrate(at - 30, be16(p));
    if (at == 40 && n == 4) {
        identity new = {wide, (uint32_t)be16(p + 4) << 16 | be16(p + 6)};
        if (id.serial || !new.serial) return BAD_VALUE;
        if (!put(IDENTITY, &new, sizeof new)) return FAILED;
        id = new;
        return FINE;
    }
    if (at == 100 && n == 4) {
        if (wide <= IMAGE_HEAD || wide > port_size(STAGED) || wide % 4) return BAD_VALUE;
        update_record u;
        update_get(&u);
        if (u.state != UPDATE_NONE) return FAILED;  // the program on trial has to prove itself first
        receiving = port_erase(STAGED);
        image_size = wide;
        image_check = (uint32_t)be16(p + 4) << 16 | be16(p + 6);
        return receiving ? FINE : FAILED;
    }
    if (at == 104 && n == 1) {
        if (!receiving || be16(p) != 1) return BAD_VALUE;
        receiving = false;
        if (crc32(0, port_at(STAGED), image_size) != image_check) return BAD_VALUE;
        if (!update_stage()) return BAD_VALUE;
        if (!recovery) save_counts();
        node_restart_wanted = true;
        return FINE;
    }
    if (at == 110 && n >= 4 && n % 2 == 0 && n <= 2 + 2 * 32) {
        uint32_t offset = wide * 4, size = 2 * n - 4;
        uint32_t words[32];
        if (!receiving || wide >= image_size / 4 || offset + size > image_size) return BAD_VALUE;
        memcpy(words, p + 4, size);
        // The answer to an earlier try may have been lost, so the same part may come twice.
        if (!memcmp(port_at(STAGED) + offset, words, size)) return FINE;
        return port_program(STAGED, offset, words, size) && !memcmp(port_at(STAGED) + offset, words, size) ? FINE : FAILED;
    }
    return NO_ADDRESS;
}

size_t node_answer(const uint8_t *q, size_t size, uint8_t *out) {
    if (size < 8 || size > 256 || crc16(q, size) || q[0] != node_settings.unit) return 0;
    uint8_t function = q[1];
    uint32_t at = be16(q + 2), n = be16(q + 4);
    size_t length = 0;
    int problem = NO_FUNCTION;
    if ((function == 3 || function == 4) && size == 8) {
        problem = !n || n > 125 ? BAD_VALUE : at + n > (function == 4 ? READINGS : 6u) ? NO_ADDRESS : FINE;
        if (!problem) {
            out[2] = (uint8_t)(2 * n);
            for (uint32_t i = 0; i < n; i++) put16(out + 3 + 2 * i, function == 4 ? reading(at + i) : ((uint16_t *)&node_settings)[at + i]);
            length = 3 + 2 * n;
            asked = true;
        }
    } else if (function == 6 && size == 8) {
        problem = write(at, 1, q + 4);
    } else if (function == 16 && size >= 11) {
        problem = !n || n > 123 || q[6] != 2 * n || size != 9 + 2 * n ? BAD_VALUE : write(at, n, q + 7);
    }
    out[0] = q[0];
    out[1] = function;
    if (problem) {
        out[1] |= 0x80;
        out[2] = (uint8_t)problem;
        length = 3;
    } else if (!length) {
        memcpy(out + 2, q + 2, 4);
        length = 6;
    }
    uint16_t c = crc16(out, length);
    out[length] = (uint8_t)c;
    out[length + 1] = (uint8_t)(c >> 8);
    return length + 2;
}
