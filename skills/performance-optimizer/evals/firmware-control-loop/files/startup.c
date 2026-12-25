#include <stdint.h>
#include <stdlib.h>
extern uint32_t _stack; extern void _start(void);
void Reset(void) { *(volatile uint32_t *)0xE000ED88 |= 0xF << 20; __asm volatile("dsb; isb"); _start(); }
void Fault(void) { for (;;) ; }
__attribute__((section(".vectors"), used)) void *const vectors[16] = { (void *)0x20400000, (void *)Reset, (void *)Fault, (void *)Fault };
