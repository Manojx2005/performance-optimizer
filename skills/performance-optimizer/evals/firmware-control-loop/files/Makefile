CC = arm-none-eabi-gcc
OPT ?= -O2
CFLAGS = -mcpu=cortex-m4 -mthumb -mfloat-abi=hard -mfpu=fpv4-sp-d16 -g $(OPT) -ffunction-sections -fdata-sections
fw.elf: main.c startup.c link.ld
	$(CC) $(CFLAGS) main.c startup.c -T link.ld --specs=rdimon.specs -Wl,--gc-sections -Wl,-Map=fw.map -lm -o $@
	arm-none-eabi-size $@
run: fw.elf
	qemu-system-arm -M mps2-an386 -nographic -semihosting -icount shift=0 -kernel fw.elf
