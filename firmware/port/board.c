#include "board.h"

#include "stm32.h"

static volatile uint32_t ms;
static volatile uint8_t ring[512];
static volatile uint16_t head, tail;
static uint16_t reason;

uint32_t port_ms(void) { return ms; }
void port_dog(void) { IWDG(0) = 0xAAAA; }
void board_tick(void) { ms++; }

void board_byte(void) {
    uint32_t s = USART2(0x00);
    uint8_t c = (uint8_t)USART2(0x04);  // reading it also clears an overrun
    if (s & 0x20) {
        uint16_t next = (uint16_t)((head + 1) % sizeof ring);
        if (next != tail) {
            ring[head] = c;
            head = next;
        }
    }
}

void board_baud(uint32_t baud) { USART2(0x08) = (CLOCK + baud / 2) / baud; }

void board_start(uint32_t baud, uint8_t stop_bits) {
    // The watchdog cannot be stopped again. 20 s is longer than the slowest erase of a program area.
    IWDG(0) = 0x5555;
    IWDG(4) = 6;
    IWDG(8) = 2500;
    IWDG(0) = 0xCCCC;
    reason = (uint16_t)(RCC(0x74) >> 25);
    RCC(0x74) |= 1u << 24;

    RCC(0x30) |= 0x7;                                    // ports A, B, C
    RCC(0x40) |= 1u << 17 | 1u << 1 | 1u << 2;           // USART2, TIM3, TIM4
    RCC(0x44) |= 1u << 8 | 1u << 4;                      // ADC1, USART1
    // PA2 and PA3 are the serial line, PA8 turns the RS-485 driver to sending, PC12 is the lamp.
    GPIO('A', 0x18) = 1u << (8 + 16);
    GPIO('A', 0x00) = (GPIO('A', 0x00) & ~(0xFu << 4 | 3u << 16)) | 0xAu << 4 | 1u << 16;
    GPIO('A', 0x20) = (GPIO('A', 0x20) & ~(0xFFu << 8)) | 0x77u << 8;
    GPIO('C', 0x00) = (GPIO('C', 0x00) & ~(3u << 24)) | 1u << 24;
    board_baud(baud);
    USART2(0x10) = stop_bits == 2 ? 2u << 12 : 0;
    USART2(0x0C) = 1u << 13 | 1u << 5 | 1u << 3 | 1u << 2;
    NVIC_ENABLE(38);

    SYSTICK(4) = CLOCK / 1000 - 1;
    SYSTICK(8) = 0;
    SYSTICK(0) = 7;
    __asm volatile("cpsie i");
}

int board_get(void) {
    if (head == tail) return -1;
    uint8_t c = ring[tail];
    tail = (uint16_t)((tail + 1) % sizeof ring);
    return c;
}

void board_send(const uint8_t *data, size_t size) {
    GPIO('A', 0x18) = 1u << 8;
    while (size--) {
        while (!(USART2(0x00) & 0x80)) {}
        USART2(0x04) = *data++;
    }
    while (!(USART2(0x00) & 0x40)) {}                    // the last bit has to be out before the line is let go
    GPIO('A', 0x18) = 1u << (8 + 16);
}

void board_led(bool on) { GPIO('C', 0x18) = on ? 1u << (12 + 16) : 1u << 12; }
uint16_t board_restart_reason(void) { return reason; }

void board_restart(void) {
    __asm volatile("dsb");
    AIRCR = 0x05FA0004;
    for (;;) {}
}

void board_jump(const uint8_t *vectors) {
    __asm volatile("cpsid i");
    SYSTICK(0) = 0;
    USART2(0x0C) = 0;
    REG(0xE000E180u + 4) = 1u << (38 - 32);
    REG(0xE000E280u + 4) = 1u << (38 - 32);
    VTOR = (uint32_t)vectors;
    const uint32_t *v = (const uint32_t *)vectors;
    __asm volatile("msr msp, %0\n dsb\n isb\n bx %1" : : "r"(v[0]), "r"(v[1]));
    for (;;) {}
}
