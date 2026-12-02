// Host test for probe.c (x86-64 or any host): loads main's decoded image, runs probe_init on it,
// then plays the game's side by calling through the GOT slots probe_init rewrote.
//   cc -O1 -g -fno-omit-frame-pointer -DPROBE_HOST_TEST probe.c test_host.c -lpthread -o t
//   ./t main.bin <log> <got off OpenFile> <ReadFile> <ReadFile2> <CloseFile> <GetEntryType> <MountRom>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t Result;
typedef struct { void *h; } FH;
uint8_t *probe_test_nnmain;
void probe_init(void);
static const char *logpath; static FILE *logf;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t next_h = 0x1000;
#define L(sym) __asm__(sym)
Result t_open(FH *o, const char *p, int m) L("_ZN2nn2fs8OpenFileEPNS0_10FileHandleEPKci");
Result t_open(FH *o, const char *p, int m) {
    if (strstr(p, "_probe.log")) { o->h = (void *)1; return 0; }
    if (strstr(p, "missing")) return 0x202;
    pthread_mutex_lock(&mu); o->h = (void *)(next_h += 0x30); pthread_mutex_unlock(&mu); return 0;
}
Result t_read(FH f, int64_t off, void *b, size_t n) L("_ZN2nn2fs8ReadFileENS0_10FileHandleElPvm");
Result t_read(FH f, int64_t off, void *b, size_t n) { return off > 0x100000 ? 0x2ee202 : 0; }
Result t_read2(size_t *g, FH f, int64_t off, void *b, size_t n) L("_ZN2nn2fs8ReadFileEPmNS0_10FileHandleElPvm");
Result t_read2(size_t *g, FH f, int64_t off, void *b, size_t n) { *g = n / 2; return 0; }
void t_close(FH f) L("_ZN2nn2fs9CloseFileENS0_10FileHandleE");
void t_close(FH f) {}
Result t_size(int64_t *s, FH f) L("_ZN2nn2fs11GetFileSizeEPlNS0_10FileHandleE");
Result t_size(int64_t *s, FH f) { *s = 0x123456; return 0; }
Result t_stat(int *t, const char *p) L("_ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc");
Result t_stat(int *t, const char *p) { *t = 1; return 0; }
Result t_dir(void *o, const char *p, int m) L("_ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci");
Result t_dir(void *o, const char *p, int m) { return 0; }
Result t_rom(const char *n, void *c, size_t s) L("_ZN2nn2fs8MountRomEPKcPvm");
Result t_rom(const char *n, void *c, size_t s) { return 0; }
Result t_aoc(const char *n, int i, void *c, size_t s) L("_ZN2nn2fs17MountAddOnContentEPKciPvm");
Result t_aoc(const char *n, int i, void *c, size_t s) { return 0; }
Result t_sd(const char *n) L("_ZN2nn2fs11MountSdCardEPKc");
Result t_sd(const char *n) { return strcmp(n, "fc27sd") ? 1 : 0; }
Result t_mkdir(const char *p) L("_ZN2nn2fs15CreateDirectoryEPKc");
Result t_mkdir(const char *p) { return 0; }
Result t_create(const char *p, int64_t s) L("_ZN2nn2fs10CreateFileEPKcl");
Result t_create(const char *p, int64_t s) { if (strcmp(p, "fc27sd:/fc27mods/_probe.log")) return 1; logf = fopen(logpath, "w+"); return logf ? 0 : 1; }
Result t_del(const char *p) L("_ZN2nn2fs10DeleteFileEPKc");
Result t_del(const char *p) { return 0; }
Result t_write(FH f, int64_t off, const void *b, size_t n, const int *opt) L("_ZN2nn2fs9WriteFileENS0_10FileHandleElPKvmRKNS0_11WriteOptionE");
Result t_write(FH f, int64_t off, const void *b, size_t n, const int *opt) {
    if (f.h != (void *)1 || *opt != 1) abort();
    fseek(logf, off, SEEK_SET); fwrite(b, 1, n, logf); fflush(logf); return 0;
}
uint64_t t_tick(void) L("_ZN2nn2os13GetSystemTickEv");
uint64_t t_tick(void) { static uint64_t t; return __atomic_add_fetch(&t, 1000, __ATOMIC_RELAXED); }
int64_t t_freq(void) L("_ZN2nn2os22GetSystemTickFrequencyEv");
int64_t t_freq(void) { return 19200000; }
void t_mi(void *m, _Bool r, int l) L("_ZN2nn2os15InitializeMutexEPNS0_9MutexTypeEbi");
void t_mi(void *m, _Bool r, int l) { pthread_mutex_init(m, 0); }
void t_ml(void *m) L("_ZN2nn2os9LockMutexEPNS0_9MutexTypeE");
void t_ml(void *m) { pthread_mutex_lock(m); }
void t_mu(void *m) L("_ZN2nn2os11UnlockMutexEPNS0_9MutexTypeE");
void t_mu(void *m) { pthread_mutex_unlock(m); }
void t_sleep(int64_t ns) L("_ZN2nn2os11SleepThreadENS_8TimeSpanE");
void t_sleep(int64_t ns) { struct timespec t = {0, ns}; nanosleep(&t, 0); }
void nnMain(void) {}

static uint8_t *img; static uint64_t g[6];
typedef Result (*open_t)(FH *, const char *, int); typedef Result (*read_t)(FH, int64_t, void *, size_t);
typedef Result (*read2_t)(size_t *, FH, int64_t, void *, size_t); typedef void (*close_t)(FH);
typedef Result (*stat_t)(int *, const char *); typedef Result (*rom_t)(const char *, void *, size_t);
#define SLOT(i) (*(void **)(img + g[i]))
static void *worker(void *arg) {
    long id = (long)arg; char p[64]; FH hs[200]; int n = 0;
    for (int i = 0; i < 200; i++) {
        snprintf(p, sizeof p, "rom:/Data/Win32/t%ld_%d.cas", id, i);
        if (((open_t)SLOT(0))(&hs[n], p, 1) == 0) n++;
        char b[16]; ((read_t)SLOT(1))(hs[n - 1], i * 16, b, 16);
        if (i % 3 == 0) { size_t got; ((read2_t)SLOT(2))(&got, hs[n - 1], 0, b, 16); }
        if (i % 2) ((close_t)SLOT(3))(hs[--n]);   // close half as we go, the rest at the end
    }
    while (n) ((close_t)SLOT(3))(hs[--n]);
    return 0;
}
int main(int argc, char **argv) {
    if (argc != 9) return 2;
    FILE *f = fopen(argv[1], "rb"); fseek(f, 0, SEEK_END); long sz = ftell(f); rewind(f);
    img = aligned_alloc(0x1000, (sz + 0xfff) & ~0xfffl); if (fread(img, 1, sz, f) != (size_t)sz) return 3; fclose(f);
    logpath = argv[2];
    for (int i = 0; i < 6; i++) g[i] = strtoull(argv[3 + i], 0, 16);
    void *before[6]; for (int i = 0; i < 6; i++) before[i] = SLOT(i);
    probe_test_nnmain = img + 0x9b0e10;
    probe_init();
    for (int i = 0; i < 6; i++) if (SLOT(i) == before[i]) { printf("slot %d not redirected\n", i); return 4; }
    ((rom_t)SLOT(5))("rom", 0, 0x10000);
    int t; ((stat_t)SLOT(4))(&t, "rom:/Data/layout.toc");
    FH m; ((open_t)SLOT(0))(&m, "rom:/missing", 1);
    FH a; ((open_t)SLOT(0))(&a, "rom:/Data/initfs_NX", 1); char b[8];
    for (int i = 0; i < 6; i++) ((read_t)SLOT(1))(a, i * 8, b, 8);
    ((read_t)SLOT(1))(a, 0x200000, b, 8);
    ((close_t)SLOT(3))(a);
    pthread_t th[4]; for (long i = 0; i < 4; i++) pthread_create(&th[i], 0, worker, (void *)i);
    for (int i = 0; i < 4; i++) pthread_join(th[i], 0);
    ((stat_t)SLOT(4))(&t, "rom:/end");   // more than a second of ticks since the last flush: flushes
    printf("ok\n"); return 0;
}
