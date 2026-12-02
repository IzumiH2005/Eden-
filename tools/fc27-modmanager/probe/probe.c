// FC 27 file-access probe (subsdk8): logs what the game reads, changes nothing it reads.
//
// At module init it points main's GOT slots for a few nn::fs functions at the wrappers below.
// That is a data write only: no instruction of the game is changed. Each wrapper calls the
// real function through this module's own import (bound by rtld on the console and in Eden,
// by the loader's HLE in Peanuts), then writes a line to sd:/fc27mods/_probe.log.
//
// Nothing here may run before the sdk's own init: the SD card, the mutex and the log file are
// set up at the first wrapped call.

typedef unsigned char u8;
typedef unsigned int u32;
typedef int s32;
typedef unsigned long u64;
typedef long s64;
typedef unsigned long size_t;
typedef u32 Result;

#define HID __attribute__((visibility("hidden")))
#define NOINL __attribute__((noinline))

// Build this probe was written against (FC 27 update v524288, main build id 464512b3...).
#define NNMAIN_OFF 0x9b0e10ul
#define MOD0_OFF   0xb9d9058u

typedef struct { void *h; } FileHandle;
typedef struct { void *h; } DirHandle;
typedef struct { s32 flags; } WriteOption;

// ---- real functions (this module's imports) ----
#define IMP(ret, name, sym, ...) extern ret name(__VA_ARGS__) __asm__(sym)
IMP(Result, r_OpenFile, "_ZN2nn2fs8OpenFileEPNS0_10FileHandleEPKci", FileHandle *, const char *, int);
IMP(Result, r_ReadFile, "_ZN2nn2fs8ReadFileENS0_10FileHandleElPvm", FileHandle, s64, void *, size_t);
IMP(Result, r_ReadFile2, "_ZN2nn2fs8ReadFileEPmNS0_10FileHandleElPvm", size_t *, FileHandle, s64, void *, size_t);
IMP(void, r_CloseFile, "_ZN2nn2fs9CloseFileENS0_10FileHandleE", FileHandle);
IMP(Result, r_GetFileSize, "_ZN2nn2fs11GetFileSizeEPlNS0_10FileHandleE", s64 *, FileHandle);
IMP(Result, r_GetEntryType, "_ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc", int *, const char *);
IMP(Result, r_OpenDirectory, "_ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci", DirHandle *, const char *, int);
IMP(Result, r_MountRom, "_ZN2nn2fs8MountRomEPKcPvm", const char *, void *, size_t);
IMP(Result, r_MountAddOnContent, "_ZN2nn2fs17MountAddOnContentEPKciPvm", const char *, int, void *, size_t);
IMP(Result, r_MountSdCard, "_ZN2nn2fs11MountSdCardEPKc", const char *);
IMP(Result, r_CreateDirectory, "_ZN2nn2fs15CreateDirectoryEPKc", const char *);
IMP(Result, r_CreateFile, "_ZN2nn2fs10CreateFileEPKcl", const char *, s64);
IMP(Result, r_DeleteFile, "_ZN2nn2fs10DeleteFileEPKc", const char *);
IMP(Result, r_WriteFile, "_ZN2nn2fs9WriteFileENS0_10FileHandleElPKvmRKNS0_11WriteOptionE", FileHandle, s64, const void *, size_t, const WriteOption *);
IMP(u64, r_GetSystemTick, "_ZN2nn2os13GetSystemTickEv", void);
IMP(s64, r_GetSystemTickFrequency, "_ZN2nn2os22GetSystemTickFrequencyEv", void);
IMP(void, r_InitializeMutex, "_ZN2nn2os15InitializeMutexEPNS0_9MutexTypeEbi", void *, _Bool, int);
IMP(void, r_LockMutex, "_ZN2nn2os9LockMutexEPNS0_9MutexTypeE", void *);
IMP(void, r_UnlockMutex, "_ZN2nn2os11UnlockMutexEPNS0_9MutexTypeE", void *);
IMP(void, r_SleepThread, "_ZN2nn2os11SleepThreadENS_8TimeSpanE", s64);
extern void nnMain(void);   // main's export: gives main's load address
#ifdef PROBE_HOST_TEST      // test_host.c supplies main's image and the fs/os functions
extern u8 *probe_test_nnmain;
#define NNMAIN_ADDR probe_test_nnmain
#define SP_READ(v) ((v) = (u64)__builtin_frame_address(0))
#define BARRIER() __atomic_thread_fence(__ATOMIC_SEQ_CST)
#else
#define NNMAIN_ADDR ((u8 *)&nnMain)
#define SP_READ(v) __asm__ volatile("mov %0, sp" : "=r"(v))
#define BARRIER() __asm__ volatile("dmb ish" ::: "memory")
#endif

// ---- freestanding helpers (the compiler may emit calls to these) ----
HID void *memset(void *d, int c, size_t n) { u8 *p = d; while (n--) *p++ = (u8)c; return d; }
HID void *memcpy(void *d, const void *s, size_t n) { u8 *p = d; const u8 *q = s; while (n--) *p++ = *q++; return d; }

// ---- state ----
static u8 *g_base;            // main's load address (0 if the build did not match)
static u64 g_mod0;            // main's MOD0 address: everything below it counts as main's code for "m+" labels
static volatile u32 g_state;  // 0 untouched, 1 setting up, 2 logging, 3 logging off (setup failed)
static _Alignas(16) u8 g_mutex[0x40];
static FileHandle g_log;
static s64 g_log_off;
static u64 g_t0, g_freq;
static char g_buf[4096];
static u32 g_len;
static u32 g_swapped, g_seq;

#define MOUNT "fc27sd"
#define LOGDIR MOUNT ":/fc27mods"
#define LOGPATH LOGDIR "/_probe.log"

// ---- line building (no printf) ----
typedef struct { char b[640]; u32 n; } Line;
static void ls(Line *l, const char *s) { while (*s && l->n < sizeof l->b - 2) l->b[l->n++] = *s++; }
static void lsn(Line *l, const char *s, u32 max) { while (max-- && *s && l->n < sizeof l->b - 2) l->b[l->n++] = *s++; }
static void lx(Line *l, u64 v) {
    char t[17]; int i = 16; t[i] = 0;
    do { t[--i] = "0123456789abcdef"[v & 15]; v >>= 4; } while (v);
    ls(l, "0x"); ls(l, t + i);
}
static void ld(Line *l, s64 v) {
    char t[24]; int i = 23; t[i] = 0; u64 u = v < 0 ? (u64)-v : (u64)v;
    do { t[--i] = (char)('0' + u % 10); u /= 10; } while (u);
    if (v < 0) t[--i] = '-';
    ls(l, t + i);
}
static void laddr(Line *l, u64 a) {
    if (g_base && a >= (u64)g_base && a < g_mod0) { ls(l, "m+"); lx(l, a - (u64)g_base); }
    else lx(l, a);
}
static void lstamp(Line *l) {
    u64 ms = g_freq ? (r_GetSystemTick() - g_t0) * 1000 / (u64)g_freq : 0;
    ld(l, (s64)ms); ls(l, "ms #"); ld(l, g_seq++); ls(l, " ");
}

// Frame-pointer walk from the wrapper: the first entry is the call site in the game.
// Every frame must sit above the current sp, within 1 MiB of it, and above the previous one.
static inline __attribute__((always_inline)) void lbt(Line *l) {
    u64 sp; SP_READ(sp);
    u64 *fp = (u64 *)__builtin_frame_address(0);
    ls(l, " bt");
    for (int n = 0; n < 7; n++) {
        u64 f = (u64)fp;
        if (!f || (f & 15) || f < sp || f - sp > 0x100000) break;
        ls(l, " "); laddr(l, fp[1]);
        u64 *next = (u64 *)fp[0];
        if ((u64)next <= f) break;
        fp = next;
    }
}

// ---- log file ----
static void flush_locked(void) {
    if (!g_len || g_state != 2) { g_len = 0; return; }
    WriteOption o = { 1 };   // flush on write: the log survives a crash
    if (r_WriteFile(g_log, g_log_off, g_buf, g_len, &o) == 0) g_log_off += g_len;
    g_len = 0;
}

static void emit(Line *l);
static void header(void);

static void setup(void) {
    u32 z = 0;
    if (__atomic_compare_exchange_n(&g_state, &z, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        r_InitializeMutex(g_mutex, 0, 0);
        g_freq = (u64)r_GetSystemTickFrequency();
        g_t0 = r_GetSystemTick();
        u32 st = 3;
        if (r_MountSdCard(MOUNT) == 0) {
            r_CreateDirectory(LOGDIR);
            r_DeleteFile(LOGPATH);
            if (r_CreateFile(LOGPATH, 0) == 0 && r_OpenFile(&g_log, LOGPATH, 2 | 4) == 0) st = 2;   // write | append
        }
        __atomic_store_n(&g_state, st, __ATOMIC_RELEASE);
        if (st == 2) header();
        return;
    }
    while (__atomic_load_n(&g_state, __ATOMIC_ACQUIRE) == 1) r_SleepThread(1000000);   // 1 ms
}

static void emit(Line *l) {
    if (__atomic_load_n(&g_state, __ATOMIC_ACQUIRE) < 2) setup();
    if (g_state != 2) return;
    l->b[l->n++] = '\n';
    r_LockMutex(g_mutex);
    if (g_len + l->n > sizeof g_buf) flush_locked();
    memcpy(g_buf + g_len, l->b, l->n); g_len += l->n;
    flush_locked();   // every line at once: a hang or crash loses nothing, and the volume is small (reads are sampled)
    r_UnlockMutex(g_mutex);
}

static void begin(Line *l, const char *what) {
    l->n = 0;
    if (__atomic_load_n(&g_state, __ATOMIC_ACQUIRE) < 2) setup();
    lstamp(l); ls(l, what);
}

// First lines of the log, written at the first wrapped call (the log cannot be opened earlier).
static void header(void) {
    Line l; l.n = 0;
    ls(&l, "fc27 probe 1: main at "); lx(&l, (u64)g_base); ls(&l, ", "); ld(&l, g_swapped); ls(&l, " GOT slots redirected, tick freq "); ld(&l, (s64)g_freq);
    emit(&l);
}

// ---- per-handle read statistics, reported at CloseFile ----
typedef struct { void *h; char path[160]; u64 reads, bytes, maxend; u32 shown; } Open;
#define NOPEN 512
static Open g_open[NOPEN];

static Open *slot_find(void *h, int make) {
    u32 i = (u32)(((u64)h >> 3) * 2654435761u) % NOPEN;
    for (u32 k = 0; k < NOPEN; k++, i = (i + 1) % NOPEN) {
        if (g_open[i].h == h) return &g_open[i];
        if (!g_open[i].h) { if (!make) return 0; g_open[i].h = h; return &g_open[i]; }
    }
    return 0;
}

static inline __attribute__((always_inline)) void note_read(FileHandle f, s64 off, size_t want, size_t got, Result r) {
    if (g_state > 2 || !f.h) return;
    if (g_state < 2) setup();
    if (g_state != 2) return;
    r_LockMutex(g_mutex);
    Open *o = slot_find(f.h, 0);
    u32 show = 0;
    if (o) {
        o->reads++; o->bytes += got;
        if (got && (u64)off + got > o->maxend) o->maxend = (u64)off + got;
        show = o->shown < 4 ? ++o->shown : 0;
    }
    r_UnlockMutex(g_mutex);
    if (!show && !r) return;
    Line l; begin(&l, "read  h="); lx(&l, (u64)f.h);
    ls(&l, " off="); lx(&l, (u64)off); ls(&l, " size="); lx(&l, want);
    if (got != want) { ls(&l, " got="); lx(&l, got); }
    if (r) { ls(&l, " rc="); lx(&l, r); }
    if (o) { ls(&l, " "); lsn(&l, o->path, 160); }
    lbt(&l);
    emit(&l);
}

// ---- wrappers ----
HID NOINL Result w_OpenFile(FileHandle *out, const char *path, int mode) {
    Result r = r_OpenFile(out, path, mode);
    Line l; begin(&l, "open  "); lsn(&l, path, 400);
    ls(&l, " mode="); ld(&l, mode); ls(&l, " rc="); lx(&l, r);
    if (!r) {
        ls(&l, " h="); lx(&l, (u64)out->h);
        s64 sz = -1;
        if (r_GetFileSize(&sz, *out) == 0) { ls(&l, " size="); lx(&l, (u64)sz); }
        if (g_state == 2) {
            r_LockMutex(g_mutex);
            Open *o = slot_find(out->h, 1);
            if (o) { u32 i = 0; while (i < sizeof o->path - 1 && path[i]) { o->path[i] = path[i]; i++; } o->path[i] = 0; o->reads = o->bytes = o->maxend = 0; o->shown = 0; }
            r_UnlockMutex(g_mutex);
        }
    }
    lbt(&l);
    emit(&l);
    return r;
}

HID NOINL Result w_ReadFile(FileHandle f, s64 off, void *buf, size_t size) {
    Result r = r_ReadFile(f, off, buf, size);
    note_read(f, off, size, r ? 0 : size, r);
    return r;
}

HID NOINL Result w_ReadFile2(size_t *got, FileHandle f, s64 off, void *buf, size_t size) {
    Result r = r_ReadFile2(got, f, off, buf, size);
    note_read(f, off, size, r ? 0 : *got, r);
    return r;
}

HID NOINL void w_CloseFile(FileHandle f) {
    Open copy; int have = 0;
    if (g_state == 2) {
        r_LockMutex(g_mutex);
        Open *o = slot_find(f.h, 0);
        if (o) {
            copy = *o; have = 1;
            // Remove with backward shift so later probes in the same run still find their entries.
            u32 i = (u32)(o - g_open), j = i;
            for (;;) {
                g_open[i].h = 0;
                for (;;) {
                    j = (j + 1) % NOPEN;
                    if (!g_open[j].h) goto done;
                    u32 k = (u32)(((u64)g_open[j].h >> 3) * 2654435761u) % NOPEN;
                    if (i <= j ? (i < k && k <= j) : (i < k || k <= j)) continue;
                    break;
                }
                g_open[i] = g_open[j]; i = j;
            }
        done:;
        }
        r_UnlockMutex(g_mutex);
    }
    r_CloseFile(f);
    Line l; begin(&l, "close h="); lx(&l, (u64)f.h);
    if (have) {
        ls(&l, " reads="); ld(&l, (s64)copy.reads); ls(&l, " bytes="); lx(&l, copy.bytes);
        ls(&l, " maxend="); lx(&l, copy.maxend); ls(&l, " "); lsn(&l, copy.path, 160);
    }
    emit(&l);
}

HID NOINL Result w_GetEntryType(int *type, const char *path) {
    Result r = r_GetEntryType(type, path);
    Line l; begin(&l, "stat  "); lsn(&l, path, 400);
    ls(&l, " rc="); lx(&l, r); if (!r) { ls(&l, " type="); ld(&l, *type); }
    lbt(&l);
    emit(&l);
    return r;
}

HID NOINL Result w_OpenDirectory(DirHandle *out, const char *path, int mode) {
    Result r = r_OpenDirectory(out, path, mode);
    Line l; begin(&l, "dir   "); lsn(&l, path, 400);
    ls(&l, " mode="); ld(&l, mode); ls(&l, " rc="); lx(&l, r);
    lbt(&l);
    emit(&l);
    return r;
}

HID NOINL Result w_MountRom(const char *name, void *cache, size_t size) {
    Result r = r_MountRom(name, cache, size);
    Line l; begin(&l, "mount rom "); lsn(&l, name, 32);
    ls(&l, " cache="); lx(&l, size); ls(&l, " rc="); lx(&l, r);
    lbt(&l);
    emit(&l);
    return r;
}

HID NOINL Result w_MountAddOnContent(const char *name, int index, void *cache, size_t size) {
    Result r = r_MountAddOnContent(name, index, cache, size);
    Line l; begin(&l, "mount aoc "); lsn(&l, name, 32);
    ls(&l, " index="); ld(&l, index); ls(&l, " rc="); lx(&l, r);
    lbt(&l);
    emit(&l);
    return r;
}

// ---- init: GOT swap in main ----
typedef struct { s64 tag; u64 val; } Dyn;
typedef struct { u64 off, info; s64 add; } Rela;
typedef struct { u32 name; u8 info, other; unsigned short shndx; u64 value, size; } Sym;

static int streq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }

static struct { const char *sym; void *fn; u32 hits; } g_wrap[] = {
    { "_ZN2nn2fs8OpenFileEPNS0_10FileHandleEPKci", (void *)w_OpenFile, 0 },
    { "_ZN2nn2fs8ReadFileENS0_10FileHandleElPvm", (void *)w_ReadFile, 0 },
    { "_ZN2nn2fs8ReadFileEPmNS0_10FileHandleElPvm", (void *)w_ReadFile2, 0 },
    { "_ZN2nn2fs9CloseFileENS0_10FileHandleE", (void *)w_CloseFile, 0 },
    { "_ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc", (void *)w_GetEntryType, 0 },
    { "_ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci", (void *)w_OpenDirectory, 0 },
    { "_ZN2nn2fs8MountRomEPKcPvm", (void *)w_MountRom, 0 },
    { "_ZN2nn2fs17MountAddOnContentEPKciPvm", (void *)w_MountAddOnContent, 0 },
};
#define NWRAP (sizeof g_wrap / sizeof g_wrap[0])

static u8 *at(u64 v) { return v >= (u64)g_base ? (u8 *)v : g_base + v; }   // dynamic values: offsets, or addresses if a loader rewrote them

HID void probe_init(void) {
    u8 *base = NNMAIN_ADDR - NNMAIN_OFF;
    if (*(u32 *)(base + 4) != MOD0_OFF || *(u32 *)(base + MOD0_OFF) != 0x30444f4du) return;   // another build: stay idle
    g_base = base;
    g_mod0 = (u64)base + MOD0_OFF;
    Dyn *d = (Dyn *)(base + MOD0_OFF + *(s32 *)(base + MOD0_OFF + 4));
    u64 jmprel = 0, pltsz = 0, symtab = 0, strtab = 0;
    for (; d->tag; d++) {
        if (d->tag == 23) jmprel = d->val;
        else if (d->tag == 2) pltsz = d->val;
        else if (d->tag == 6) symtab = d->val;
        else if (d->tag == 5) strtab = d->val;
    }
    if (!jmprel || !symtab || !strtab) return;
    Rela *r = (Rela *)at(jmprel);
    Sym *sy = (Sym *)at(symtab);
    const char *st = (const char *)at(strtab);
    for (u64 i = 0; i < pltsz / sizeof(Rela); i++) {
        if ((u32)r[i].info != 1026) continue;   // R_AARCH64_JUMP_SLOT
        const char *nm = st + sy[r[i].info >> 32].name;
        for (u32 k = 0; k < NWRAP; k++)
            if (streq(nm, g_wrap[k].sym)) { *(void **)(base + r[i].off) = g_wrap[k].fn; g_wrap[k].hits++; g_swapped++; }
    }
    BARRIER();
}
