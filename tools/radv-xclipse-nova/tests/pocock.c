/* Pocock constant c: P(max_k B(t_k)/sqrt(t_k) > c) = alpha, t_k = k/K, by Monte Carlo + bisection. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
static uint64_t s = 88172645463325252ull;
static double u(void){ s ^= s << 13; s ^= s >> 7; s ^= s << 17; return (s >> 11) * (1.0 / 9007199254740992.0); }
static double g(void){ double a = u(), b = u(); if (a < 1e-300) a = 1e-300; return sqrt(-2*log(a))*cos(2*M_PI*b); }
int main(int argc, char **argv) {
   int K = atoi(argv[1]); double alpha = atof(argv[2]); int N = 400000;
   double *mx = malloc(N * sizeof(double));
   for (int i = 0; i < N; i++) { double B = 0, m = -1e9; for (int k = 1; k <= K; k++) { B += g(); double z = B / sqrt(k); if (z > m) m = z; } mx[i] = m; }
   double lo = 1, hi = 4;
   for (int it = 0; it < 40; it++) { double c = 0.5*(lo+hi); int n = 0; for (int i = 0; i < N; i++) n += mx[i] > c; if ((double)n/N > alpha) lo = c; else hi = c; }
   printf("K %d alpha %.3f: c %.3f\n", K, alpha, 0.5*(lo+hi));
}
