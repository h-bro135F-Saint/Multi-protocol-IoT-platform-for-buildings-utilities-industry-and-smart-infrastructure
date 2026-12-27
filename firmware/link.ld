/* PROGRAM, RAM and their sizes come from the Makefile. */
ENTRY(reset)
SECTIONS {
  . = PROGRAM;
  .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) . = ALIGN(4); }
  data_from = .;
  .data RAM : AT(data_from) { data_begin = .; *(.data*) . = ALIGN(4); data_end = .; }
  .bss (NOLOAD) : { bss_begin = .; *(.bss*) *(COMMON) . = ALIGN(4); bss_end = .; }
  stack_top = RAM + RAM_SIZE;
  program_end = data_from + SIZEOF(.data);
  ASSERT(program_end - PROGRAM <= PROGRAM_SIZE, "the program does not fit")
  ASSERT(stack_top - bss_end >= 8192, "too little room for the stack")
  /DISCARD/ : { *(.ARM.*) *(.comment) }
}
