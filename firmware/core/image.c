#include "image.h"

#include <string.h>

#include "../lib/monocypher/monocypher-ed25519.h"

bool image_shape(enum region r, image_head *h) {
    memcpy(h, port_at(r), sizeof *h);
    return h->magic == IMAGE_MAGIC && h->layout == 1 && h->hardware == HARDWARE && h->size >= 256 && h->size % 4 == 0 &&
           h->size <= port_size(r) - IMAGE_HEAD;
}

bool image_good(enum region r, image_head *h) {
    if (!image_shape(r, h)) return false;
    uint8_t message[16 + 64];
    crypto_sha512_ctx c;
    crypto_sha512_init(&c);
    crypto_sha512_update(&c, port_at(r), 64);
    for (uint32_t done = 0; done < h->size; done += 4096) {  // in parts, so that the watchdog hears from us
        uint32_t n = h->size - done < 4096 ? h->size - done : 4096;
        crypto_sha512_update(&c, port_at(r) + IMAGE_HEAD + done, n);
        port_dog();
    }
    memcpy(message, "iot-node image 1", 16);
    crypto_sha512_final(&c, message + 16);
    return !crypto_ed25519_check(h->signature, image_key, message, sizeof message);
}
