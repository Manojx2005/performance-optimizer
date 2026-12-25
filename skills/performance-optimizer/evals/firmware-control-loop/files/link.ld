ENTRY(Reset)
MEMORY { ROM (rx) : ORIGIN = 0, LENGTH = 4M  RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 4M }
SECTIONS {
  .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) KEEP(*(.init)) KEEP(*(.fini)) } > ROM
  .ARM.exidx : { *(.ARM.exidx*) } > ROM
  .init_array : { __init_array_start = .; KEEP(*(.init_array*)) __init_array_end = .; __fini_array_start = .; __fini_array_end = .; __preinit_array_start = .; __preinit_array_end = .; } > ROM
  .data : { *(.data*) } > RAM
  .bss : { __bss_start__ = .; *(.bss*) *(COMMON) __bss_end__ = .; } > RAM
  end = .; _end = .; __end__ = .;
}
