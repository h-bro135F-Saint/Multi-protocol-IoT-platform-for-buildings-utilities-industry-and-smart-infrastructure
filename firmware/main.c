// Both programs: the boot program (-DBOOT), which chooses, checks and starts, and the device's own.
#include <string.h>

#include "core/image.h"
#include "core/node.h"
#include "core/store.h"
#include "core/update.h"
#include "port/board.h"

static void serve(bool recovery) {
    static uint8_t frame[260], answer[260];
    size_t size = 0;
    uint32_t heard = 0;
    uint16_t speed = 0;
    node_start(recovery, board_restart_reason());
    for (;;) {
        if (speed != node_settings.baud_100) {
            speed = node_settings.baud_100;
            board_baud(speed * 100u);
        }
#ifdef BROKEN  // for the tests: a program that is signed, starts, and then fails
        if (port_ms() > 300) *(volatile uint32_t *)0xFFFFFFF0u = 0;
#endif
        sensors_poll();
        node_step();
        for (int c; (c = board_get()) >= 0; heard = port_ms())
            if (size < sizeof frame) frame[size++] = (uint8_t)c;
        // A frame ends with a silence of 3.5 characters of 11 bits, and never less than 2 ms.
        uint32_t quiet = 2 + 385u / speed;
        if (size && port_ms() - heard > quiet) {
            size_t n = node_answer(frame, size, answer);
            if (n) board_send(answer, n);
            size = 0;
            if (node_restart_wanted) board_restart();
        }
        if (node_restart_wanted && !size) board_restart();
        // On: fine. Blinking slowly: needs a person. Fast: recovery.
        board_led(recovery ? port_ms() / 125 % 2 : port_ms() / 1000 % 2 || !node_wants_help());
    }
}

int main(void) {
    board_start(9600, 1);
#ifdef BOOT
    sensors_start();
    if (store_open() && boot_choose()) board_jump(port_at(ACTIVE) + IMAGE_HEAD);
    serve(true);
#else
    sensors_start();
    serve(false);
#endif
}
