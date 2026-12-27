// The few registers of the STM32F405 that are used, from its reference manual RM0090.
#pragma once
#include <stdint.h>

#define REG(address) (*(volatile uint32_t *)(address))
#define RCC(o) REG(0x40023800u + (o))
#define GPIO(port, o) REG(0x40020000u + 0x400u * (uint32_t)((port) - 'A') + (o))
#define USART1(o) REG(0x40011000u + (o))
#define USART2(o) REG(0x40004400u + (o))
#define TIM3(o) REG(0x40000400u + (o))
#define TIM4(o) REG(0x40000800u + (o))
#define ADC1(o) REG(0x40012000u + (o))
#define ADC_CCR REG(0x40012304u)
#define FLASH(o) REG(0x40023C00u + (o))
#define IWDG(o) REG(0x40003000u + (o))
#define SYSTICK(o) REG(0xE000E010u + (o))
#define VTOR REG(0xE000ED08u)
#define AIRCR REG(0xE000ED0Cu)
#define NVIC_ENABLE(n) REG(0xE000E100u + 4u * ((n) / 32u)) = 1u << ((n) % 32u)
#define CLOCK 16000000u  // the chip's own oscillator; there is no need for more
