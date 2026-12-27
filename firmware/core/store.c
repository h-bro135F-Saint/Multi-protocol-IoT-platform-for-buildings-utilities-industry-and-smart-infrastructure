#include "store.h"

#include <string.h>

#include "../port/port.h"
#include "util.h"

#define MAGIC 0x4E535431u
#define HEAD 12u  // of an area: magic, generation, check

typedef struct {
    uint16_t kind, size;
    uint32_t check;
} label;

static enum region now;
static uint32_t generation, end;
static uint32_t newest[KINDS];  // where the newest record of each kind begins, 0 for none

static uint32_t word(enum region r, uint32_t at) {
    uint32_t v;
    memcpy(&v, port_at(r) + at, 4);
    return v;
}

static uint32_t check_of(const label *l, const void *data) {
    uint32_t c = crc32(0, (const uint8_t *)l, 4);
    return crc32(c, data, l->size);
}

static uint32_t age(enum region r) {
    uint32_t g = word(r, 4);
    return word(r, 0) == MAGIC && word(r, 8) == ~g ? g : 0;
}

static void scan(void) {
    uint32_t size = port_size(now);
    memset(newest, 0, sizeof newest);
    for (end = HEAD; end + sizeof(label) <= size;) {
        label l;
        memcpy(&l, port_at(now) + end, sizeof l);
        if (l.kind == 0xFFFF && l.size == 0xFFFF && l.check == 0xFFFFFFFF) return;
        if (!l.kind || l.kind >= KINDS || l.size > RECORD_MOST || l.size % 4 || end + sizeof l + l.size > size ||
            l.check != check_of(&l, port_at(now) + end + sizeof l)) {
            end = size;  // cut off while writing: nothing may be added behind it, so the next record changes areas
            return;
        }
        newest[l.kind] = end;
        end += sizeof l + l.size;
    }
}

static bool add(enum region r, uint32_t at, enum kind k, const void *data, uint32_t size) {
    label l = {(uint16_t)k, (uint16_t)size, 0};
    l.check = check_of(&l, data);
    return port_program(r, at, &l, sizeof l) && port_program(r, at + sizeof l, data, size) &&
           !memcmp(port_at(r) + at, &l, sizeof l) && !memcmp(port_at(r) + at + sizeof l, data, size);
}

static bool seal(enum region r, uint32_t g) {
    uint32_t head[3] = {MAGIC, g, ~g};
    return port_program(r, 0, head, sizeof head) && age(r) == g;
}

bool store_open(void) {
    uint32_t a = age(STORE_A), b = age(STORE_B);
    now = b > a ? STORE_B : STORE_A;
    generation = b > a ? b : a;
    if (!generation) {
        if (!port_erase(STORE_A) || !seal(STORE_A, 1)) return false;
        generation = 1;
    }
    scan();
    return true;
}

bool store_get(enum kind k, void *out, uint32_t size) {
    if (!newest[k]) return false;
    label l;
    memcpy(&l, port_at(now) + newest[k], sizeof l);
    if (l.size != size) return false;
    memcpy(out, port_at(now) + newest[k] + sizeof l, size);
    return true;
}

static bool blank(uint32_t from, uint32_t size) {
    for (uint32_t i = 0; i < size; i += 4)
        if (word(now, from + i) != 0xFFFFFFFF) return false;
    return true;
}

bool store_put(enum kind k, const void *data, uint32_t size) {
    uint32_t need = sizeof(label) + size;
    if (end + need <= port_size(now) && blank(end, need)) {
        if (add(now, end, k, data, size)) {
            newest[k] = end;
            end += need;
            return true;
        }
    }
    enum region next = now == STORE_A ? STORE_B : STORE_A;
    if (!port_erase(next)) return false;
    uint32_t at = HEAD;
    for (int i = 1; i < KINDS; i++) {
        if (i == (int)k || !newest[i]) continue;
        label l;
        memcpy(&l, port_at(now) + newest[i], sizeof l);
        if (!add(next, at, (enum kind)i, port_at(now) + newest[i] + sizeof l, l.size)) return false;
        at += sizeof l + l.size;
    }
    if (!add(next, at, k, data, size) || !seal(next, generation + 1)) return false;
    now = next;
    generation++;
    scan();
    return true;
}
