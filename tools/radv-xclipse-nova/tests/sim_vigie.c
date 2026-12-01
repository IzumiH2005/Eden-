/* Simulation of the Vigie controller (radv_xclipse_vigie.c, included unchanged) on a model of the GPU and of a
 * game, to measure what it costs and what it decides before it reaches a phone.
 *
 * GPU model: the detector history of the shaders (layers kept, duplicates that are not committed, the reset after
 * a gap, the tile slot of the middle frame B written only when three layers are kept), its timestamps, and a one
 * frame latency before the host sees a run.
 * Game model: frame time T0 with a slow scene component, white noise and spikes; GPU-bound, so the GPU time a
 * frame adds shows in the present interval LAG frames later. Flicker events (weight 0.3..1, one tile each) with a
 * probability that drifts with the scene; each remedy removes a share of them and costs some ms a frame.
 *
 * Output per scenario (averaged over seeds): added ms a frame (detector + remedies) over the whole session and in
 * the worst 10 s, share of the time spent testing, remedies kept, remedies found too costly, time to the find. */
#define os_time_get_nano sim_time_ns
#ifndef CTL
#define CTL "radv_xclipse_vigie.c"
#endif
#include CTL

#include <getopt.h>

static int64_t sim_now;
int64_t
sim_time_ns(void)
{
   return sim_now;
}

VkResult
radv_bo_create(struct radv_device *device, struct vk_object_base *object, uint64_t size, unsigned alignment,
               enum radeon_bo_domain domain, enum radeon_bo_flag flags, unsigned priority, uint64_t address,
               bool is_internal, struct radeon_winsys_bo **out_bo)
{
   return VK_ERROR_OUT_OF_DEVICE_MEMORY;
}

void
radv_bo_destroy(struct radv_device *device, struct vk_object_base *object, struct radeon_winsys_bo *bo)
{
}

/* ---- random ---- */
static uint64_t rs;
static uint64_t
rnd64(void)
{
   uint64_t z = (rs += 0x9e3779b97f4a7c15ull);
   z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
   z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
   return z ^ (z >> 31);
}
static double
uni(void)
{
   return (rnd64() >> 11) * (1.0 / 9007199254740992.0);
}
static double
gauss(void)
{
   double u = uni(), v = uni();
   if (u < 1e-300)
      u = 1e-300;
   return sqrt(-2 * log(u)) * cos(2 * M_PI * v);
}

struct model {
   const char *name;
   double T0;            /* ms a frame */
   double sd_slow, sd_white; /* share of T0 */
   double spike_p, spike_f;
   int lag;              /* frames between a frame's GPU time and the present interval it lengthens */
   double t_det;         /* ms a detector run */
   double pdup;          /* share of presents that repeat the frame before */
   double q;             /* flicker events a frame (mean) */
   double drift;         /* sd of the slow scene factor of q */
   double ebg;           /* mean background energy a measured frame */
   double eff[5];        /* share of the events each remedy removes */
   double cost[5];       /* ms a frame each remedy costs */
   double minutes;
   double onset_s;       /* q is 0.01 (no flicker) before this time */
};

struct result {
   double add_ms, add_worst10, test_share, find_s, det_ms, rem_ms, search_s;
   uint32_t base, costly;
   unsigned searches, found;
};

#define W 2340
#define H 1080

static void
run(const struct model *m, uint64_t seed, struct result *out)
{
   rs = seed * 0x2545f4914f6cdd1dull + 1;
   struct radv_physical_device *pdev = calloc(1, sizeof(*pdev));
   struct radv_device *dev = calloc(1, sizeof(*dev));
   dev->vk.physical = &pdev->vk;
   pdev->info.clock_crystal_freq = 100000; /* kHz */

   sim_now = 1000000000ll;
   radv_xclipse_vigie_init(dev);
   struct radv_xclipse_vigie *g = &dev->xclipse_vigie;

   /* resources as radv_xclipse_vigie_resources() makes them, on plain memory */
   const uint32_t w = W / 8, h = H / 8, tw = DIV_ROUND_UP(w, 8), th = DIV_ROUND_UP(h, 8);
   g->res.w = w;
   g->res.h = h;
   g->res.slot_bytes = (4 + 3 * tw * th) * 4;
   const size_t host_size = RADV_XCLIPSE_VIGIE_CTL_BYTES + RADV_XCLIPSE_VIGIE_RING * (size_t)g->res.slot_bytes;
   uint32_t *map = calloc(1, host_size);
   map[0] = 3;
   for (unsigned s = 0; s < RADV_XCLIPSE_VIGIE_RING; s++)
      map[(RADV_XCLIPSE_VIGIE_CTL_BYTES + s * g->res.slot_bytes) / 4] = UINT32_MAX;
   g->host_map = map;
   g->groups = tw * th;
   g->have_res = true;
   g->rho_runs = g->runs;

   const unsigned frames = (unsigned)(m->minutes * 60000.0 / m->T0);
   float *add = calloc(frames + 8, sizeof(float));
   float *energy = calloc(frames + 8, sizeof(float));
   uint8_t *dup = calloc(frames + 8, 1);

   /* GPU detector history */
   uint32_t count = 0, newest = 3, serial = 0, lp[4] = {0};
   struct pend {
      bool any;
      uint32_t serial, slot_hdr[4];
      bool tiles;
      uint32_t b;
      uint64_t t0, t1;
      uint32_t p;
   } pend[2] = {0};

   double slow = 0, qs = 0, sum_add = 0, sum_det = 0, sum_rem = 0;
   unsigned test_frames = 0, searches = 0;
   uint32_t prev_test = 0;
   double find_s = -1, search_s = -1, win = 0, worst = 0;
   const unsigned win_n = (unsigned)(10000.0 / m->T0);
   uint64_t gpu_clock = 0;

   for (unsigned k = 0; k < frames; k++) {
      /* ---- record frame k ---- */
      const uint32_t remedy = p_atomic_read(&g->remedy);
      uint32_t pw;
      const bool det = radv_xclipse_vigie_gate(dev, &pw);

      double qf = 1;
      for (unsigned i = 0; i < 5; i++)
         if (remedy & (1u << i))
            qf *= 1 - m->eff[i];
      qs = 0.995 * qs + sqrt(1 - 0.995 * 0.995) * gauss();
      const double tq = (sim_now - 1000000000ll) / 1e9;
      const double qk = (tq < m->onset_s ? 0.01 : m->q) * qf * CLAMP(exp(m->drift * qs - 0.5 * m->drift * m->drift), 0.0, 4.0);
      /* events: Poisson(qk), weight 0.3..1 each */
      double e = 0, L = exp(-qk), pp = uni();
      unsigned nev = 0;
      while (pp > L && nev < 8) {
         pp *= uni();
         nev++;
      }
      for (unsigned i = 0; i < nev; i++)
         e += 0.3 + 0.7 * uni();
      double bg = -m->ebg * log(MAX2(uni(), 1e-12));
      energy[k] = e + MIN2(bg, 1.0);
      dup[k] = k && uni() < m->pdup;

      double a = 0, dms = 0;
      if (det) {
         dms = m->t_det * (1 + 0.1 * gauss());
         a += dms;
      }
      for (unsigned i = 0; i < 5; i++)
         if (remedy & (1u << i))
            a += m->cost[i] * (1 + 0.2 * gauss());
      add[k] = a;
      sum_add += a;
      sum_det += dms;
      sum_rem += a - dms;
      win += a;
      if (k >= win_n)
         win -= add[k - win_n];
      if (k >= win_n)
         worst = MAX2(worst, win / win_n);

      /* the detector on the GPU: what S2 and S6 leave in the host map, seen one frame later */
      struct pend *pd = &pend[k & 1];
      memset(pd, 0, sizeof(*pd));
      if (det) {
         const bool reset = pw & RADV_XCLIPSE_VIGIE_RESET_BIT;
         if (reset)
            count = 0;
         const bool commit = count == 0 || !dup[k];
         pd->any = true;
         pd->p = pw & ~RADV_XCLIPSE_VIGIE_RESET_BIT;
         pd->t0 = gpu_clock + 1000;
         pd->t1 = pd->t0 + (uint64_t)(dms * pdev->info.clock_crystal_freq);
         if (commit) {
            newest = (newest + 1) & 3;
            const uint32_t ncount = MIN2(count + 1, 3);
            serial++;
            lp[newest] = k;
            const uint32_t b = lp[(newest + 3) & 3];
            pd->serial = serial;
            pd->slot_hdr[0] = serial;
            pd->slot_hdr[1] = b;
            pd->slot_hdr[2] = ncount == 3 ? g->groups : UINT32_MAX;
            pd->slot_hdr[3] = k;
            pd->tiles = ncount == 3;
            pd->b = b;
            count = ncount;
         }
      }

      /* ---- frame k presented ---- */
      slow = 0.99 * slow + sqrt(1 - 0.99 * 0.99) * gauss();
      double t = m->T0 * (1 + m->sd_slow * slow + m->sd_white * gauss());
      if (uni() < m->spike_p)
         t += m->T0 * m->spike_f;
      if (k >= (unsigned)m->lag)
         t += add[k - m->lag];
      t = MAX2(t, 1.0);
      sim_now += (int64_t)(t * 1e6);
      gpu_clock += (uint64_t)(t * pdev->info.clock_crystal_freq);

      /* the GPU has finished frame k - 1 */
      struct pend *done = &pend[(k + 1) & 1];
      if (k && done->any) {
         uint64_t *ts = (uint64_t *)((char *)map + RADV_XCLIPSE_VIGIE_TS_OFF + (done->p & 7) * 16);
         ts[0] = done->t0;
         ts[1] = done->t1;
         if (done->serial) {
            uint32_t *slot = map + (RADV_XCLIPSE_VIGIE_CTL_BYTES + (done->serial & 7) * g->res.slot_bytes) / 4;
            memcpy(slot, done->slot_hdr, 16);
            if (done->tiles) {
               uint32_t *pk = slot + 4, *mp = slot + 4 + g->groups, *mn = slot + 4 + 2 * g->groups;
               memset(pk, 0, 12 * g->groups);
               /* the energy of B, split in tiles of at most 1 that do not touch each other */
               double rest = energy[done->b];
               for (unsigned i = 0; rest > 1e-4 && i < 8; i++) {
                  const uint32_t tile = (2 * i) % tw + 2 * tw * ((2 * i) / tw);
                  const float pf = 0.2f, wgt = (float)MIN2(rest, 1.0);
                  memcpy(&pk[tile], &pf, 4);
                  mn[tile] = (uint32_t)(wgt * RADV_XCLIPSE_VIGIE_M0 * RADV_XCLIPSE_VIGIE_FIX);
                  mp[tile] = 0;
                  rest -= wgt;
               }
            }
            map[4] = done->serial;
         }
      }

      radv_xclipse_vigie_frame(dev);

      if (g->test) {
         test_frames++;
         if (!prev_test)
            searches += g->step == 1 || (g->step && !(prev_test));
      }
      if (search_s < 0 && g->test)
         search_s = (sim_now - 1000000000ll) / 1e9 - m->onset_s;
      if (find_s < 0 && g->base)
         find_s = (sim_now - 1000000000ll) / 1e9;
      prev_test = g->test;
   }

   out->add_ms = sum_add / frames;
   out->det_ms = sum_det / frames;
   out->rem_ms = sum_rem / frames;
   out->add_worst10 = worst;
   out->test_share = (double)test_frames / frames;
   out->find_s = find_s;
   out->search_s = search_s;
   out->base = g->base;
   out->costly = g->costly;
   out->searches = searches;
   out->found = g->base != 0;
   free(add);
   free(energy);
   free(dup);
   free(map);
   mtx_destroy(&g->mtx);
   free(dev);
   free(pdev);
}

static void
scenario(const struct model *m, unsigned seeds)
{
   double add = 0, worst = 0, test = 0, find = 0, det = 0, rem = 0, srch = 0;
   unsigned nsrch = 0, nfind = 0, kept[32] = {0}, costly[5] = {0};
   for (unsigned s = 0; s < seeds; s++) {
      struct result r;
      run(m, s + 1, &r);
      add += r.add_ms;
      det += r.det_ms;
      rem += r.rem_ms;
      worst = MAX2(worst, r.add_worst10);
      test += r.test_share;
      if (r.search_s >= 0) {
         srch += r.search_s;
         nsrch++;
      }
      if (r.find_s >= 0) {
         find += r.find_s;
         nfind++;
      }
      kept[r.base & 31]++;
      for (unsigned i = 0; i < 5; i++)
         costly[i] += !!(r.costly & (1u << i));
   }
   printf("%-34s added %5.2f ms (%4.1f %%: detector %4.2f, remedies %4.2f), worst 10 s %5.2f ms, testing %4.1f %%",
          m->name, add / seeds, 100 * add / seeds / m->T0, det / seeds, rem / seeds, worst, 100 * test / seeds);
   if (nfind)
      printf(", found %u/%u in %.0f s", nfind, seeds, find / nfind);
   if (m->onset_s > 0 && nsrch)
      printf(", searched %.0f s after the onset", srch / nsrch);
   printf("\n      kept:");
   for (unsigned b = 0; b < 32; b++)
      if (kept[b]) {
         char n[32];
         vigie_remedy_names(b, n, sizeof(n));
         printf(" %s x%u", n, kept[b]);
      }
   printf("; too costly:");
   for (unsigned i = 0; i < 5; i++)
      if (costly[i])
         printf(" r%u x%u", i + 1, costly[i]);
   printf("\n");
   fflush(stdout);
}

int
main(int argc, char **argv)
{
   const unsigned seeds = argc > 1 ? atoi(argv[1]) : 10;
   const double minutes = argc > 2 ? atof(argv[2]) : 30;
   const double tdet = argc > 3 ? atof(argv[3]) : 2.0;
   const char *only = argc > 4 ? argv[4] : NULL;
   if (!getenv("SIM_LOG"))
      freopen("/dev/null", "w", stderr);
   setenv("RADV_XCLIPSE_VIGIE", "auto", 1);

   /* R1 barriers, R2 passes, R3 command buffer flushes, R4 no fast clears, R5 no binning */
   const struct model base = {
      .T0 = 25, .sd_slow = 0.08, .sd_white = 0.05, .spike_p = 0.01, .spike_f = 0.5, .lag = 1, .t_det = tdet,
      .pdup = 0.1, .q = 0.25, .drift = 0.6, .ebg = 0.02, .cost = {3.0, 2.0, 5.0, 0.2, 1.5}, .minutes = minutes,
   };
   struct model sc[16];
   unsigned n = 0;
#define ADD(nm, ...)                                                                                              \
   do {                                                                                                          \
      sc[n] = base;                                                                                              \
      sc[n].name = nm;                                                                                           \
      struct model *mm = &sc[n++];                                                                               \
      __VA_ARGS__;                                                                                               \
   } while (0)
   ADD("A no flicker", mm->q = 0.01);
   ADD("B flicker, no remedy works", (void)0);
   ADD("C r4 removes 80 %, 0.2 ms", mm->eff[3] = 0.8);
   ADD("D r5 removes 80 %, 1.5 ms (> budget)", mm->eff[4] = 0.8);
   ADD("E r1 removes 80 %, 3 ms (> budget)", mm->eff[0] = 0.8);
   ADD("F r2 removes 80 %, 0.4 ms", mm->eff[1] = 0.8; mm->cost[1] = 0.4);
   ADD("G r4 40 % + r5 40 %, 0.2 + 0.3 ms", mm->eff[3] = 0.4; mm->eff[4] = 0.4; mm->cost[4] = 0.3);
   ADD("H r4 removes 30 %", mm->eff[3] = 0.3);
   ADD("I no remedy works, 60 fps", mm->T0 = 16.7);
   ADD("J r4 80 %, 2 frames of latency", mm->eff[3] = 0.8; mm->lag = 2);
   ADD("K r4 80 %, 40 % repeated frames", mm->eff[3] = 0.8; mm->pdup = 0.4);
   ADD("L r4 80 %, flicker from 5 min on", mm->eff[3] = 0.8; mm->onset_s = 300);
   ADD("M r4 80 %, weak flicker from 5 min", mm->eff[3] = 0.8; mm->q = 0.12; mm->onset_s = 300);
   ADD("N r4 80 %, 0.6 ms (near the budget)", mm->eff[3] = 0.8; mm->cost[3] = 0.6);
   ADD("O r2 80 %, 1.2 ms (1.6 budgets)", mm->eff[1] = 0.8; mm->cost[1] = 1.2);
   for (unsigned i = 0; i < n; i++)
      if (!only || strchr(only, sc[i].name[0]))
         scenario(&sc[i], seeds);
   return 0;
}
