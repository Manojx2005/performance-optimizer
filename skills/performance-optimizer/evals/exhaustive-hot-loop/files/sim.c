#include <stdio.h>
#include <stdlib.h>
#include <math.h>
typedef struct { char name[32]; double x, y, z, vx, vy, vz, mass; int id, alive; char tag[24]; } Particle;
#define N 3000
#define STEPS 12
int main(void) {
  Particle **p = malloc(N * sizeof *p);
  srand(1);
  for (int i = 0; i < N; i++) {
    p[i] = calloc(1, sizeof(Particle));
    p[i]->x = rand() / (double)RAND_MAX; p[i]->y = rand() / (double)RAND_MAX; p[i]->z = rand() / (double)RAND_MAX;
    p[i]->mass = 1.0 + rand() / (double)RAND_MAX; p[i]->id = i; p[i]->alive = 1;
  }
  for (int s = 0; s < STEPS; s++) {
    for (int i = 0; i < N; i++) {
      double ax = 0, ay = 0, az = 0;
      for (int j = 0; j < N; j++) {
        if (i == j || !p[j]->alive) continue;
        double dx = p[j]->x - p[i]->x, dy = p[j]->y - p[i]->y, dz = p[j]->z - p[i]->z;
        double d = sqrt(pow(dx, 2) + pow(dy, 2) + pow(dz, 2) + 0.01);
        ax += p[j]->mass * dx / pow(d, 3); ay += p[j]->mass * dy / pow(d, 3); az += p[j]->mass * dz / pow(d, 3);
      }
      p[i]->vx += ax * 1e-6; p[i]->vy += ay * 1e-6; p[i]->vz += az * 1e-6;
    }
    for (int i = 0; i < N; i++) { p[i]->x += p[i]->vx; p[i]->y += p[i]->vy; p[i]->z += p[i]->vz; }
  }
  double e = 0;
  for (int i = 0; i < N; i++) e += p[i]->mass * (p[i]->vx * p[i]->vx + p[i]->vy * p[i]->vy + p[i]->vz * p[i]->vz);
  printf("%.12e\n", e);
}
