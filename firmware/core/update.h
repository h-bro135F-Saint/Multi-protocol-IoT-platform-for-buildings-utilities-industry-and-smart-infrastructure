// Changing the program. The old one stays until the new one has proved itself, and a power cut at any moment is survived.
#pragma once
#include <stdbool.h>
#include <stdint.h>

enum update_state { UPDATE_NONE, UPDATE_STAGED, UPDATE_SAVE_OLD, UPDATE_INSTALL, UPDATE_TRIAL, UPDATE_GO_BACK };
enum update_result { RESULT_NONE, RESULT_INSTALLED, RESULT_REFUSED, RESULT_OLDER, RESULT_WENT_BACK };
#define TRIES 3u

typedef struct {
    uint8_t state, tries, result, reserved;
} update_record;

bool boot_choose(void);            // true: the active program may start. false: there is none, stay in recovery
bool update_stage(void);           // the staged image is complete; it is installed at the next start
void update_get(update_record *u);
bool update_confirm(void);         // the program on trial works
