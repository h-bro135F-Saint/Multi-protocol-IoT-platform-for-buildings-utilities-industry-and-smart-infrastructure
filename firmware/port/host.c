// The hardware as the tests see it. Flash behaves like the real kind: erasing sets every bit, writing only clears bits. The
// power can be cut after any number of steps, also in the middle of a word.
#include <setjmp.h>
#include <string.h>

#include "../core/image.h"
#include "../core/node.h"
#include "../core/store.h"
#include "../core/update.h"

#define SLOT 8192u
#define AREA 512u
static uint8_t flash[5][SLOT];
static uint32_t now_ms, steps_left, steps_done;
static jmp_buf cut;
inputs host_in;
uint8_t host_key[32];
extern const uint8_t image_key[32] __attribute__((alias("host_key")));

uint32_t port_ms(void) { return now_ms; }
void port_read(inputs *in) { *in = host_in; }
uint32_t port_size(enum region r) { return r <= STORE_B ? AREA : SLOT; }
const uint8_t *port_at(enum region r) { return flash[r]; }
void port_dog(void) {}

static bool power(void) {
    steps_done++;
    return !steps_left || --steps_left;
}

bool port_erase(enum region r) {
    if (!power()) {
        memset(flash[r], 0xFF, port_size(r) / 2);
        longjmp(cut, 1);
    }
    memset(flash[r], 0xFF, port_size(r));
    return true;
}

bool port_program(enum region r, uint32_t offset, const void *data, uint32_t size) {
    if (offset % 4 || size % 4 || offset + size > port_size(r)) return false;
    for (uint32_t i = 0; i < size; i += 4) {
        uint8_t *to = flash[r] + offset + i;
        const uint8_t *from = (const uint8_t *)data + i;
        bool on = power();
        for (int b = 0; b < (on ? 4 : 2); b++) to[b] &= from[b];
        if (!on) longjmp(cut, 1);
    }
    return true;
}

// Called by the tests ------------------------------------------------------------------------------------------------------
void host_new(void) { memset(flash, 0xFF, sizeof flash); now_ms = 0; }
void host_load(int r, const uint8_t *data, uint32_t size) { memset(flash[r], 0xFF, SLOT); memcpy(flash[r], data, size); }
const uint8_t *host_flash(int r) { return flash[r]; }
uint32_t host_steps(void) { return steps_done; }

// 0 to 1: the answer. -1: the power went.
#define POWERED(expression) do { steps_left = steps; steps_done = 0; if (setjmp(cut)) return -1; int r_ = (expression); steps_left = 0; return r_; } while (0)
int host_boot(uint32_t steps) { POWERED(store_open() && boot_choose()); }
int host_put(int k, const void *data, uint32_t size, uint32_t steps) { POWERED(store_put((enum kind)k, data, size)); }
int host_get(int k, void *out, uint32_t size) { return store_open() && store_get((enum kind)k, out, size); }
int host_stage(void) { return update_stage(); }
int host_confirm(void) { return update_confirm(); }
void host_state(uint8_t *out) { update_record u; update_get(&u); memcpy(out, &u, sizeof u); }
void host_start(int recovery) { node_start(recovery, 0); }
void host_run(uint32_t ms) { while (ms--) { now_ms++; node_step(); } }
void host_jump(uint32_t ms) { now_ms += ms; node_step(); }
int host_restart_wanted(void) { return node_restart_wanted; }
