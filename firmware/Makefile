# make KEY=../keys/device.pub      both programs for the board, in build/board, and for the emulator, in build/emulator
# make host                        the library that the tests use
CROSS ?= arm-none-eabi-
KEY ?=
B := build
CORE := core/util.c core/store.c core/image.c core/update.c core/node.c lib/monocypher/monocypher.c lib/monocypher/monocypher-ed25519.c
CHIP := main.c port/start.c port/board.c $(CORE)
WARN := -std=gnu11 -Wall -Wextra -Werror -Wno-unused-parameter
ARM := -mcpu=cortex-m4 -mthumb -Os -ffreestanding -fno-builtin -ffunction-sections -fdata-sections -nostdlib -Wl,--gc-sections,--no-warn-rwx-segments -T link.ld -g
P = -Wl,--defsym=PROGRAM=$(1),--defsym=PROGRAM_SIZE=$(2),--defsym=RAM=$(3),--defsym=RAM_SIZE=$(4)

all: board emulator
host: $(B)/host.so
board: $(B)/board/boot.elf $(B)/board/app.bin
emulator: $(B)/emulator/boot.elf $(B)/emulator/app.bin $(B)/emulator/broken.bin

$(B)/host.so: $(CORE) port/host.c $(wildcard core/*.h port/*.h)
	@mkdir -p $(@D)
	$(CC) $(WARN) -g -fPIC -shared -fsanitize=undefined -fno-sanitize-recover=undefined -o $@ $(CORE) port/host.c

# The public half of the signing key goes into the boot program. The private half is never needed here.
$(B)/key.c: $(KEY) FORCE
	@test -n "$(KEY)" || { echo "Give the public key: make KEY=... (python tools/node.py new-key makes one)"; exit 1; }
	@mkdir -p $(@D)
	@{ echo '#include <stdint.h>'; echo 'const uint8_t image_key[32] = {'; od -An -v -tx1 $(KEY) | sed 's/ \(..\)/0x\1,/g'; echo '};'; } > $@.new
	@cmp -s $@.new $@ && rm $@.new || mv $@.new $@
FORCE:

DEPS := $(CHIP) link.ld $(wildcard core/*.h port/*.h)
$(B)/board/boot.elf: $(DEPS) port/sensors.c $(B)/key.c
	@mkdir -p $(@D)
	$(CROSS)gcc $(WARN) $(ARM) -DBOOT $(call P,0x08000000,0x8000,0x20000000,0x20000) -o $@ $(CHIP) port/sensors.c $(B)/key.c -lgcc
$(B)/board/app.elf: $(DEPS) port/sensors.c $(B)/key.c
	@mkdir -p $(@D)
	$(CROSS)gcc $(WARN) $(ARM) $(call P,0x08020200,0x1FE00,0x20000000,0x20000) -o $@ $(CHIP) port/sensors.c $(B)/key.c -lgcc
$(B)/emulator/boot.elf: $(DEPS) port/emulator.c $(B)/key.c
	@mkdir -p $(@D)
	$(CROSS)gcc $(WARN) $(ARM) -DBOOT $(call P,0x08000000,0x8000,0x10000000,0x10000) -o $@ $(CHIP) port/emulator.c $(B)/key.c -lgcc
$(B)/emulator/app.elf $(B)/emulator/broken.elf: $(DEPS) port/emulator.c $(B)/key.c
	@mkdir -p $(@D)
	$(CROSS)gcc $(WARN) $(ARM) $(EXTRA) $(call P,0x20002200,0x9E00,0x10000000,0x10000) -o $@ $(CHIP) port/emulator.c $(B)/key.c -lgcc
$(B)/emulator/broken.elf: EXTRA := -DBROKEN
%.bin: %.elf
	$(CROSS)objcopy -O binary $< $@
	@$(CROSS)size $<

clean:
	rm -rf $(B)
.PHONY: all host board emulator clean FORCE
