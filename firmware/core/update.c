#include "update.h"

#include <string.h>

#include "image.h"
#include "store.h"

void update_get(update_record *u) {
    if (!store_get(UPDATE, u, sizeof *u)) memset(u, 0, sizeof *u);
}

static bool set(update_record *u, enum update_state state, uint8_t result) {
    *u = (update_record){.state = (uint8_t)state, .result = result};
    return store_put(UPDATE, u, sizeof *u);
}

bool update_stage(void) {
    update_record u;
    image_head h;
    return image_shape(STAGED, &h) && set(&u, UPDATE_STAGED, RESULT_NONE);
}

bool update_confirm(void) {
    update_record u;
    update_get(&u);
    return u.state != UPDATE_TRIAL || set(&u, UPDATE_NONE, RESULT_INSTALLED);
}

static bool copy(enum region from, enum region to, const image_head *h) {
    uint32_t size = IMAGE_HEAD + h->size;
    if (!port_erase(to)) return false;
    for (uint32_t at = 0; at < size; at += 1024) {
        uint32_t n = size - at < 1024 ? size - at : 1024;
        if (!port_program(to, at, port_at(from) + at, n)) return false;
        port_dog();
    }
    return !memcmp(port_at(from), port_at(to), size);
}

bool boot_choose(void) {
    update_record u;
    image_head fresh, old;
    update_get(&u);
    if (u.state == UPDATE_STAGED) {
        if (!image_good(STAGED, &fresh)) set(&u, UPDATE_NONE, RESULT_REFUSED);
        // An older version may have a weakness that was mended since.
        else if (image_good(ACTIVE, &old) && fresh.version <= old.version) set(&u, UPDATE_NONE, RESULT_OLDER);
        else set(&u, UPDATE_SAVE_OLD, 0);
    }
    if (u.state == UPDATE_SAVE_OLD) {
        // Without a good program there is nothing to save, and what an earlier update saved is still the best to go back to.
        if (!image_good(ACTIVE, &old) || copy(ACTIVE, PREVIOUS, &old)) set(&u, UPDATE_INSTALL, 0);
        else set(&u, UPDATE_NONE, RESULT_REFUSED);
    }
    if (u.state == UPDATE_INSTALL) {
        if (image_good(STAGED, &fresh) && copy(STAGED, ACTIVE, &fresh)) set(&u, UPDATE_TRIAL, 0);
        else set(&u, UPDATE_GO_BACK, 0);
    }
    if (u.state == UPDATE_TRIAL) {
        if (u.tries >= TRIES) {
            set(&u, UPDATE_GO_BACK, 0);
        } else {
            u.tries++;
            store_put(UPDATE, &u, sizeof u);
        }
    }
    if (u.state == UPDATE_GO_BACK) {
        // With nothing to go back to, a program that keeps failing must not start again: recovery then waits for a new one.
        if (!image_good(PREVIOUS, &old) || !copy(PREVIOUS, ACTIVE, &old)) port_erase(ACTIVE);
        set(&u, UPDATE_NONE, RESULT_WENT_BACK);
    }
    return image_good(ACTIVE, &fresh);
}
