// What runs before main: vectors, memory, and the few functions the compiler expects to exist.
#include <stddef.h>
#include <stdint.h>

extern uint32_t stack_top, data_from, data_begin, data_end, bss_begin, bss_end;
int main(void);
void board_tick(void);
void board_byte(void);
void board_restart(void);

void reset(void) {
    uint32_t *from = &data_from;
    for (uint32_t *to = &data_begin; to < &data_end;) *to++ = *from++;
    for (uint32_t *to = &bss_begin; to < &bss_end;) *to++ = 0;
    main();
    board_restart();
}

// Any fault starts the device again.
__attribute__((section(".vectors"), used)) void (*const vectors[16 + 82])(void) = {
    [0] = (void (*)(void))&stack_top, [1] = reset, [2] = board_restart, [3] = board_restart, [4] = board_restart, [5] = board_restart,
    [6] = board_restart, [11] = board_restart, [12] = board_restart, [14] = board_restart, [15] = board_tick, [16 + 38] = board_byte};

void *memcpy(void *restrict to, const void *restrict from, size_t n) {
    uint8_t *t = to;
    const uint8_t *f = from;
    while (n--) *t++ = *f++;
    return to;
}
void *memset(void *to, int v, size_t n) {
    uint8_t *t = to;
    while (n--) *t++ = (uint8_t)v;
    return to;
}
int memcmp(const void *a, const void *b, size_t n) {
    const uint8_t *x = a, *y = b;
    for (; n--; x++, y++)
        if (*x != *y) return *x - *y;
    return 0;
}
