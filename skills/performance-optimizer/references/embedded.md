# Embedded and firmware (組み込み)

Microcontrollers, RTOS, bare metal, Arduino/ESP32/STM32/nRF/RP2040/AVR, embedded Linux. Here "fast" usually means one of four things. Ask or infer which, because the fixes conflict:

| Goal | Metric | Typical limit |
|---|---|---|
| Meet a deadline | **Worst-case** time and jitter, not average | ISR or control-loop period |
| Fit | Flash and RAM bytes, stack high-water mark | Part size |
| Last longer | Average current (µA), time awake | Battery |
| Respond sooner | Interrupt latency, boot time | Spec |

Contents: [Measure](#measure-without-an-os) · [Order](#what-usually-wins) · [Arithmetic](#arithmetic) · [Memory](#flash-and-ram) · [Interrupts, DMA](#interrupts-dma-rtos) · [Power](#power) · [Compiler](#compiler-and-linker) · [Platforms](#platform-notes) · [Embedded Linux](#embedded-linux) · [Safety](#do-not-break)

## Measure without an OS

`bench.py` and `flame.py` run on the host, so on a target use:

- **Cycle counter.** Cortex-M3 and up: DWT.
```c
CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;   /* some M7 parts also need DWT->LAR = 0xC5ACCE55 */
DWT->CYCCNT = 0; DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
uint32_t t0 = DWT->CYCCNT;  work();  uint32_t cycles = DWT->CYCCNT - t0;
```
  Cortex-M0/M0+ has no CYCCNT: use SysTick (24-bit, counts **down**, wraps) or a timer. RISC-V: `rdcycle`/`mcycle`. ESP32: `esp_cpu_get_cycle_count()`, `esp_timer_get_time()`. AVR: Timer1.
- **GPIO toggle + logic analyzer or scope.** Tiny overhead, shows jitter and ISR nesting. Best for deadlines.
- **RTOS trace**: SEGGER SystemView, Tracealyzer, Zephyr tracing, FreeRTOS `vTaskGetRunTimeStats()`, `uxTaskGetStackHighWaterMark()`.
- **Sampling**: PC sampling over SWO/ITM or a J-Link/Ozone session gives a statistical profile. Convert samples to folded stacks and `flame.py` will read them.
- **Size**: `arm-none-eabi-size`, `nm --print-size --size-sort`, `bloaty`, `puncover`, the linker `.map`, `-fstack-usage`.
- **Current**: Nordic PPK2, Joulescope, Otii. Multimeters miss short peaks.

Record **min, max and mean** over many runs, and trigger the worst case deliberately: cold cache, interrupts firing, longest input.

**No hardware here?** Build it, inspect size and disassembly, then run the pure-logic part in an emulator:
```bash
arm-none-eabi-objdump -d fw.elf --disassemble=FUNC | grep -E '__aeabi_|<(cos|sin|pow|memmove|printf)'   # hidden software math and library calls
qemu-system-arm -M mps2-an386 -nographic -semihosting -icount shift=0 -kernel fw.elf                       # Cortex-M4F
```
With `-icount`, QEMU is deterministic and approximately counts **instructions, not cycles**. It models no flash wait states, bus contention or caches. Use it to compare versions, never to claim that a deadline is met. Say that a real-board measurement is still needed, and give the user the exact snippet to flash. Renode simulates whole boards with peripherals.

## What usually wins

1. **Accidental software floating point.** On an FPU that only has single precision (M4F, M33, ESP32), one `double` literal turns a line into library calls. Look for `__aeabi_d*`, `cos` instead of `cosf`, `1.0` instead of `1.0f`. Add `-Wdouble-promotion -Wfloat-conversion`, and check that the FPU is enabled in both compiler flags and startup.
2. **Work repeated per sample** that could be a `const` table computed at build time.
3. **CPU waiting or copying**: busy-wait on I2C/SPI/UART/ADC, byte-by-byte copies → DMA or interrupts.
4. **`printf` and logging** in the hot path. A 115200-baud line takes ~87 µs per character. Use deferred/binary logs (defmt, Zephyr dictionary logging) or SEGGER RTT.
5. **Clock, wait states, prefetch and cache** never configured, leaving the part on its slow internal oscillator.
6. Optimization left at `-O0`/`-Og` in the release build.

Example from testing this skill: a 32-tap FIR block on an emulated Cortex-M4F. `double` → `float` cut executed instructions 21x, a `const` table 5x more, and removing the per-sample `memmove` 3.9x more. `-O3` then changed nothing, and `-Ofast -funroll-loops` was *slower* than `-O3 -funroll-loops`.

## Arithmetic

- No FPU: fixed point (Q15/Q31), scaled integers. Check range and saturation, and document the scale.
- Division is slow, and absent in hardware on M0/M0+ and AVR. Use multiply-by-reciprocal, shifts for powers of two, or decrement-and-compare instead of `%`.
- Use native width (`uint_fast8_t` or 32-bit locals on ARM; 8-bit on AVR).
- CMSIS-DSP / CMSIS-NN, ESP-DSP and vendor libraries use SIMD (`SMLAD`, Helium) already. Prefer them over hand-written assembly.
- Lookup table + interpolation for sin/log/thermistor curves. Hardware helpers: CORDIC, FMAC, CRC, crypto, 2D blitter.

## Flash and RAM

- `const` data stays in flash. On AVR it needs `PROGMEM` (or `__flash`).
- Newlib-nano (`--specs=nano.specs`), no float `printf` unless needed, no `iostream`, no exceptions/RTTI in C++ (`-fno-exceptions -fno-rtti`), `-ffunction-sections -fdata-sections -Wl,--gc-sections`, LTO.
- Buffers: size from measurement, share via `union`/pools when lifetimes do not overlap. Order struct fields to remove padding.
- Prefer static allocation. A heap fragments over weeks of uptime.
- Stack: measure the high-water mark, keep margin, count nested ISRs.
- Rust: `opt-level = "z"`/`"s"`, `panic = "abort"`, `defmt` over `core::fmt`. MicroPython: `const()`, preallocated buffers, `@micropython.native`/`viper`, `mpy-cross`, or move the loop to C.

## Interrupts, DMA, RTOS

- ISRs: capture, clear, signal, exit. No blocking, `printf`, `malloc` or long loops. Defer to a task.
- Priorities follow deadlines (shorter period = higher priority). Sum the utilization, and look for priority inversion (use mutexes with inheritance).
- Shorten critical sections, since their longest one adds directly to worst-case latency.
- DMA with circular/double buffer and half-transfer interrupt for streams. On cached cores (M7, A-class) clean/invalidate the cache, or put buffers in non-cacheable memory, aligned to the cache line.
- Block on events rather than polling. Direct-to-task notifications are lighter than queues or semaphores in FreeRTOS. Pass pointers, not big structs. Fewer tasks means less stack and switching.
- Tickless idle to avoid pointless wake-ups.

## Power

- Average current = Σ(current × time) / period. Often "run fast, then sleep deeply" wins, but measure it.
- Deepest sleep mode that keeps the needed wake source. Gate unused clocks, set unused pins to a defined state, power sensors only while sampling, check pull-ups and regulators.
- Radio dominates in wireless devices: batch data, lengthen connection/advertising intervals, use peripheral latency.
- FIFO + interrupt in the sensor, so the MCU sleeps through N samples.

## Compiler and linker

- `-O2` for hot files, `-Os`/`-Oz` for the rest, set per file or per function. Unrolling costs flash, so check both numbers.
- Correct `-mcpu`, `-mfpu`, `-mfloat-abi=hard` across **all** objects.
- Hot code and ISRs in RAM/ITCM, hot data in DTCM/CCM when flash wait states dominate (`__attribute__((section(".ramfunc")))`, `IRAM_ATTR`).
- `volatile` only for registers and ISR-shared flags. It blocks optimization, and does not make access atomic.
- Run the timing again after any compiler or flag change. Code that depended on being slow (delay loops, missing barriers) will break.

## Platform notes

- **STM32**: flash latency, prefetch, I/D cache enabled; LL drivers or direct registers in hot paths, as HAL calls carry overhead; CubeMX clock tree.
- **ESP32**: code runs from external flash through a cache, so a miss stalls. `CONFIG_COMPILER_OPTIMIZATION_PERF`, 240 MHz, QIO/80 MHz flash if the module supports it, `IRAM_ATTR` for hot or ISR code, pin tasks to cores, no `double`, Wi-Fi in IRAM options.
- **nRF**: EasyDMA + PPI/DPPI to link peripherals without the CPU, constant-latency versus low-power mode.
- **RP2040/RP2350**: XIP cache misses → `__not_in_flash_func`; PIO for bit-banged protocols; second core; the M0+ in RP2040 has no FPU.
- **AVR/Arduino**: `digitalWrite` is many times slower than a direct port write; `F()` for strings; avoid `String` and `delay()`.
- **FPGA/HLS**: read timing and utilization reports first, then pipeline (II=1), partition memories, stream between stages.

## Embedded Linux

Use profiling.md as usual (`perf`, `ftrace`, `trace-cmd`), cross-built with symbols. Boot: `systemd-analyze blame`, `initcall_debug`, trim kernel and U-Boot delay, defer services. Latency: PREEMPT_RT, `cyclictest`, `SCHED_FIFO`, `mlockall`, isolated CPUs. Storage: avoid eMMC/SD write amplification, use tmpfs for logs. Android/automotive HMIs: also native-apps.md.

## Do not break

- Never remove or weaken a watchdog, brown-out check, CRC, bounds check, safety interlock or motor/heater limit for speed.
- Certified or safety-related code (ISO 26262, IEC 61508, IEC 62304, DO-178C, MISRA): a change can require re-verification. Say so, and get approval first.
- Do not flash hardware, change option bytes or fuses, or alter clock/voltage beyond the datasheet without explicit permission. Some of these brick the board.
- Fixed-point or `float` conversions change numeric results. Compare old and new outputs over the full input range and report the largest error.
