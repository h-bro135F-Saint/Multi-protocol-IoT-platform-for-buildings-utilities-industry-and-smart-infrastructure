// A program image: a header of 512 bytes, then the program. The signature covers both.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#include "../port/port.h"

#define IMAGE_MAGIC 0x45444F4Eu  // "NODE"
#define IMAGE_HEAD 512u
#define HARDWARE 1u

typedef struct {
    uint32_t magic;
    uint16_t layout, hardware;
    uint32_t version, size;      // size without the header
    uint8_t reserved[48];
    uint8_t signature[64];
} image_head;

extern const uint8_t image_key[32];                       // written into the boot program when it is built
bool image_shape(enum region r, image_head *h);           // sizes and names fit
bool image_good(enum region r, image_head *h);            // and the signature is ours
