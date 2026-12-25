/* Vibration monitor. Must finish filter_block() inside 1 ms at 1 kHz block rate. Cortex-M4F. */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define TAPS 32
#define BLOCK 64
#define SYST_CSR (*(volatile uint32_t *)0xE000E010)
#define SYST_RVR (*(volatile uint32_t *)0xE000E014)
#define SYST_CVR (*(volatile uint32_t *)0xE000E018)

static int16_t adc[BLOCK];
static float out[BLOCK];
static float history[TAPS];

static float coeff(int k) {
  return 0.54 - 0.46 * cos(2 * 3.14159265358979 * k / (TAPS - 1));
}

void filter_block(void) {
  for (int n = 0; n < BLOCK; n++) {
    memmove(&history[1], &history[0], (TAPS - 1) * sizeof(float));
    history[0] = adc[n] / 32768.0;
    float acc = 0;
    for (int k = 0; k < TAPS; k++) acc += coeff(k) * history[k];
    out[n] = acc;
  }
}

int main(void) {
  for (int i = 0; i < BLOCK; i++) adc[i] = (int16_t)((i * 7919) % 20000 - 10000);
  SYST_RVR = 0xFFFFFF; SYST_CVR = 0; SYST_CSR = 5;
  uint32_t t0 = SYST_CVR;
  filter_block();
  uint32_t t1 = SYST_CVR;
  double sum = 0;
  for (int i = 0; i < BLOCK; i++) sum += out[i];
  printf("ticks=%lu checksum=%.4f\n", (unsigned long)((t0 - t1) & 0xFFFFFF), sum);
  return 0;
}
