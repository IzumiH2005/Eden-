/* cube_amd constant folding: the v13 expression (nir_opcodes.py, patch 0015) against the previous
 * one. Identical for every non-NaN input; with a NaN the previous one left the face unset.
 * gcc -O1 -o cube_fold cube_fold.c -lm && ./cube_fold */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
typedef struct { float x, y, z, w; } v4;
static v4 old_f(float sx, float sy, float sz) {
   v4 dst; dst.w = 12345.0f; /* sentinel for "unset" */
   dst.x = dst.y = dst.z = 0.0;
   float absX = fabsf(sx), absY = fabsf(sy), absZ = fabsf(sz);
   if (absX >= absY && absX >= absZ) { dst.z = 2 * sx; }
   if (absY >= absX && absY >= absZ) { dst.z = 2 * sy; }
   if (absZ >= absX && absZ >= absY) { dst.z = 2 * sz; }
   if (sx >= 0 && absX >= absY && absX >= absZ) { dst.y = -sz; dst.x = -sy; dst.w = 0; }
   if (sx < 0 && absX >= absY && absX >= absZ) { dst.y = sz; dst.x = -sy; dst.w = 1; }
   if (sy >= 0 && absY >= absX && absY >= absZ) { dst.y = sx; dst.x = sz; dst.w = 2; }
   if (sy < 0 && absY >= absX && absY >= absZ) { dst.y = sx; dst.x = -sz; dst.w = 3; }
   if (sz >= 0 && absZ >= absX && absZ >= absY) { dst.y = sx; dst.x = -sy; dst.w = 4; }
   if (sz < 0 && absZ >= absX && absZ >= absY) { dst.y = -sx; dst.x = -sy; dst.w = 5; }
   return dst;
}
static v4 new_f(float sx, float sy, float sz) {
   v4 dst; dst.x = dst.y = dst.z = dst.w = 12345.0f;
   float absX = fabsf(sx), absY = fabsf(sy), absZ = fabsf(sz);
   if (absZ >= absX && absZ >= absY) {
      dst.x = -sy; dst.y = sz < 0 ? -sx : sx; dst.z = 2 * sz; dst.w = sz < 0 ? 5 : 4;
   } else if (absY >= absX) {
      dst.x = sy < 0 ? -sz : sz; dst.y = sx; dst.z = 2 * sy; dst.w = sy < 0 ? 3 : 2;
   } else {
      dst.x = -sy; dst.y = sx < 0 ? sz : -sz; dst.z = 2 * sx; dst.w = sx < 0 ? 1 : 0;
   }
   return dst;
}
int main(void) {
   float sp[] = {0.0f, -0.0f, 1.0f, -1.0f, 0.5f, -0.5f, 2.0f, -2.0f, INFINITY, -INFINITY,
                 1e-40f, -1e-40f, 3.4e38f, -3.4e38f, 1.0000001f, -0.99999994f};
   int n = sizeof(sp) / sizeof(sp[0]); long cnt = 0, bad = 0, unset = 0;
   for (int a = 0; a < n; a++) for (int b = 0; b < n; b++) for (int c = 0; c < n; c++) {
      v4 o = old_f(sp[a], sp[b], sp[c]), w = new_f(sp[a], sp[b], sp[c]); cnt++;
      if (memcmp(&o, &w, sizeof o)) { if (bad++ < 5) printf("diff %g %g %g\n", sp[a], sp[b], sp[c]); }
   }
   srand(1);
   for (long i = 0; i < 20000000; i++) {
      uint32_t u[3]; float f[3];
      for (int k = 0; k < 3; k++) { u[k] = ((uint32_t)rand() << 16) ^ (uint32_t)rand(); memcpy(&f[k], &u[k], 4);
         if (isnan(f[k])) f[k] = 1.0f; if (rand() % 4 == 0 && k) f[k] = (rand() & 1) ? f[0] : -f[0]; }
      v4 o = old_f(f[0], f[1], f[2]), w = new_f(f[0], f[1], f[2]); cnt++;
      if (memcmp(&o, &w, sizeof o)) { if (bad++ < 5) printf("diff %a %a %a\n", f[0], f[1], f[2]); }
   }
   printf("non-NaN cases %ld, differences %ld\n", cnt, bad);
   float q = NAN, nanin[][3] = {{q, q, q}, {q, 1, 2}, {1, q, 2}, {1, 2, q}, {-q, -1, 0}};
   for (int i = 0; i < 5; i++) {
      v4 o = old_f(nanin[i][0], nanin[i][1], nanin[i][2]), w = new_f(nanin[i][0], nanin[i][1], nanin[i][2]);
      printf("NaN case %d: old w=%s%g  new (%g %g %g %g)\n", i, o.w == 12345.0f ? "UNSET " : "", o.w == 12345.0f ? 0.0 : o.w, w.x, w.y, w.z, w.w);
   }
   return 0;
}
