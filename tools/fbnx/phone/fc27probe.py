#!/usr/bin/env python3
"""fc27probe: reads EA SPORTS FC 27's Frostbite data where it is, on the phone (Termux), from Peanuts Native's .nup (or a dump folder), and writes the
small parts modding work needs, so nothing of the 31.8 GB game has to leave the phone but them.

  python fc27probe.py tables <game.nup | dump folder> <out folder>
      the package list, listing.tsv (every RomFS file, its size and how the .nup stores it), Data/layout.toc, Patch/layout.toc, every superbundle .toc
  python fc27probe.py index <game.nup | dump folder> <out folder>
      index.tsv.gz: every bundle's manifest (stored uncompressed in the cas files): each ebx / res / chunk with its name or GUID, size, res type and
      where its stored bytes are (cas file, offset, stored size). Reads the cas files forward, one pass each.
  python fc27probe.py all <game.nup | dump folder> <out folder>
      tables and index (one thread per core), then modding.zip holding both: what Peanuts Nova's "Analyse for modding" runs
  python fc27probe.py extract <game.nup | dump folder> <out folder> <regex>
      the stored bytes (still Oodle-compressed blocks) of every ebx / res whose name matches regex, and of the chunks their bundles list, as found in
      index.tsv.gz (made first when out has none): items/<kind>/<name>.blocks, each matching bundle's manifest (items/manifest/), items.tsv,
      and every RomFS file whose path (Data/..., Patch/...) matches, up to 64 MiB each: files/<path>
  python fc27probe.py kit <game.nup | dump folder> <out folder>
      kit.zip, what building mods needs from the game, made once per game update: tables.zip and index.tsv.gz (made first when out has none),
      spans.bin with spans.tsv.gz (the stored bytes of every ebx, every res but meshes and other heavy types, every bundle's manifest, and the
      legacy files: the chunks the ChunkFileCollector ebx name, found by decoding them with ooz), legacy.tsv, legacy/ (the decoded collectors and
      their manifests), every small RomFS file but the .cas and .toc (files/<path>), README.txt

The .nup is read with Peanuts Native's own reader (nup.py, beside this file, GPL-3.0-or-later), which needs a zstd module: Python 3.14's
compression.zstd, else `pip install backports.zstd`. Frostbite formats after Peanuts Native's dm/gfx/tools/frostbite.py. The kit decodes Oodle blocks with ooz
(github.com/powzix/ooz, GPL-3.0) built as libooz.so exporting `int ooz_decompress(src, src_len, dst, dst_len)`: $FBNX_OOZ, libooz.so beside this file, or the
APK's (lib/arm64-v8a/libooz.so); without it the kit has no legacy files.
"""
import gzip, os, re, struct, sys, zipfile

TOC_MAGIC, TOC_BODY, BUNDLE_MAGIC = bytes.fromhex("00d1ce01"), 0x22C, 0x9D798ED6


# ---- the game's RomFS: a .nup package (its highest update: a full RomFS) or a dump folder's romfs
class Source:
    def __init__(self, path):
        self.path = path
        if os.path.isdir(path):
            cands = [os.path.join(path, "romfs")] + [os.path.join(path, "updates", v, "romfs") for v in sorted(os.listdir(os.path.join(path, "updates")), key=int)] \
                if os.path.isdir(os.path.join(path, "updates")) else [os.path.join(path, "romfs"), os.path.join(path, "base", "romfs")]
            self.root = next((c for c in reversed(cands) if os.path.isdir(c)), None)
            if not self.root: sys.exit(f"{path}: no romfs folder")
            self.nup = None; self.desc = f"folder {self.root}"
        else:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import nup
            self.nup = nup.Nup(path)
            pk = self.nup.default()
            self.desc = f"{path}: {pk!r} ({', '.join(repr(p) for p in self.nup.packages)})"
            self.romfs = self.nup.find("romfs", ("pkg", pk.index))
            self.exefs = self.nup.find("exefs", ("pkg", pk.index)) if pk.exefs != 0xFFFFFFFF else None

    def files(self):
        """[(path under romfs/, size, how it is stored)]"""
        out = []
        if self.nup is None:
            for dp, _, fs in os.walk(self.root):
                for f in fs:
                    p = os.path.join(dp, f); out.append((os.path.relpath(p, self.root).replace(os.sep, "/"), os.path.getsize(p), "file"))
            return sorted(out)
        for rel, _, fs in self.nup.walk(self.romfs):
            for f in fs:
                k = self.nup.find(f"{rel}/{f}" if rel else f, self.romfs)
                size, _, stored, _, codec = self.nup.record(k)
                out.append((f"{rel}/{f}" if rel else f, size, "raw" if codec == 0 else f"zstd {stored}"))
        return sorted(out)

    def open(self, rel):
        if self.nup is None: return open(os.path.join(self.root, rel), "rb")
        return self.nup.open(self.nup.find(rel, self.romfs))

    def read(self, rel):
        with self.open(rel) as f: return f.read()

    def exists(self, rel):
        try: self.open(rel).close(); return True
        except (FileNotFoundError, OSError): return False


# ---- Frostbite
def _leb(d, p):
    v = s = 0
    while True:
        b = d[p]; p += 1; v |= (b & 0x7F) << s; s += 7
        if not b & 0x80: return v, p

def dbobject(d, p):
    t = d[p]; p += 1; name = None
    if not t & 0x80:
        e = d.index(b"\0", p); name = d[p:e].decode(errors="replace"); p = e + 1
    k = t & 0x1F
    if k in (1, 2):
        n, p = _leb(d, p); end = p + n; items = []
        while p < end and d[p]: it, p = dbobject(d, p); items.append(it)
        return (name, dict(items) if k == 2 else [v for _, v in items]), end
    if k == 7: n, p = _leb(d, p); return (name, d[p:p + n - 1].decode(errors="replace")), p + n
    if k == 19: n, p = _leb(d, p); return (name, bytes(d[p:p + n])), p + n
    fixed = {6: ("<?", 1), 8: ("<i", 4), 9: ("<q", 8), 0xB: ("<f", 4), 0xC: ("<d", 8)}
    if k in fixed: return (name, struct.unpack_from(fixed[k][0], d, p)[0]), p + fixed[k][1]
    if k in (0xF, 0x10): n = 16 if k == 0xF else 20; return (name, bytes(d[p:p + n])), p + n
    raise ValueError(f"DbObject: type {t:#x} at {p - 1:#x}")

def install_chunks(src):
    (_, lay), _ = dbobject(src.read("Data/layout.toc"), TOC_BODY)
    return {c["persistentIndex"] & 0xFFFFFFFF: c["name"] for c in lay["installManifest"]["installChunks"]}

def toc_bundles(d, what="toc"):
    if d[:4] != TOC_MAGIC: raise ValueError(f"{what}: not a Frostbite toc")
    if len(d) < TOC_BODY + 0x20: return []
    B = TOC_BODY; bo, nb = struct.unpack_from(">II", d, B + 4)
    out = []
    for i in range(nb):
        _, sz, off = struct.unpack_from(">IIQ", d, B + bo + 16 * i)
        s = B + off
        fo, n, p = struct.unpack_from(">III", d, s + 8)
        p += s; fo += s; cas, ents = None, []
        for k in range(n):
            if d[fo + k] & 0x80 or cas is None: cas = bytes(d[p:p + 8]); p += 8
            ents.append((cas,) + struct.unpack_from(">II", d, p)); p += 8
        out.append(ents)
    return out

def cas_rel(cid, chunks):
    pi, n = struct.unpack_from(">IH", cid, 2)
    return f"{'Patch' if cid[1] else 'Data'}/NX/{chunks[pi]}/cas_{n:02d}.cas"

def manifest(d):
    hl = struct.unpack_from(">I", d, 0)[0]; magic, tot, ne, nr, nc, so = struct.unpack_from("<6I", d, 4)
    if magic != BUNDLE_MAGIC: raise ValueError("no bundle manifest")
    h = 4; p = h + 0x20 + 20 * tot
    ebx = [struct.unpack_from("<II", d, p + 8 * i) for i in range(ne)]; p += 8 * ne
    res = [struct.unpack_from("<II", d, p + 8 * i) for i in range(nr)]; p += 8 * nr
    types = struct.unpack_from(f"<{nr}I", d, p); p += 4 * nr + 24 * nr
    ch = [struct.unpack_from("<16sII", d, p + 24 * i) for i in range(nc)]
    def name(o):
        a = h + so + o; return bytes(d[a:d.find(b"\0", a)]).decode(errors="replace")
    return [(name(a), s) for a, s in ebx], [(name(a), s, t) for (a, s), t in zip(res, types)], ch

def tocs(src):
    return [f for f, _, _ in src.files() if f.endswith(".toc") and f.split("/")[1:2] == ["NX"]]


# ---- steps
def cmd_tables(src, out):
    os.makedirs(out, exist_ok=True)
    files = src.files()
    with open(os.path.join(out, "listing.tsv"), "w") as f:
        f.write(f"# {src.desc}\n")
        for p, s, how in files: f.write(f"{p}\t{s}\t{how}\n")
    want = ["Data/layout.toc", "Patch/layout.toc"] + tocs(src)
    with zipfile.ZipFile(os.path.join(out, "tables.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(out, "listing.tsv"), "listing.tsv")
        for rel in want:
            if src.exists(rel): z.writestr("romfs/" + rel, src.read(rel))
    print(f"{len(files)} files; {len(want)} tables -> {os.path.join(out, 'tables.zip')}")

def cmd_index(src, out):
    os.makedirs(out, exist_ok=True)
    chunks = install_chunks(src)
    jobs = {}   # cas file -> [(offset, size, toc, bundle index, entries)]
    for t in tocs(src):
        for bi, ents in enumerate(toc_bundles(src.read(t), t)):
            cid, off, size = ents[0]
            jobs.setdefault(cas_rel(cid, chunks), []).append((off, size, t, bi, ents))
    n = 0
    with gzip.open(os.path.join(out, "index.tsv.gz"), "wt") as o:
        o.write("toc\tbundle\tkind\tname\tsize\ttype\tcas\toffset\tstored\n")
        for cas in sorted(jobs):
            js = sorted(jobs[cas]); print(f"{cas}: {len(js)} manifests", flush=True)
            with src.open(cas) as f:
                for off, size, t, bi, ents in js:
                    f.seek(off); m = f.read(size)
                    try: ebx, res, ch = manifest(m)
                    except ValueError: o.write(f"{t}\t{bi}\tbad\t\t{size}\t\t{cas}\t{off}\t{size}\n"); continue
                    items = [("ebx", nm, s, "") for nm, s in ebx] + [("res", nm, s, f"{ty:08x}") for nm, s, ty in res] + [("chunk", g.hex(), ls, "") for g, lo, ls in ch]
                    for (kind, nm, s, ty), (c, eo, es) in zip(items, ents[1:]):
                        o.write(f"{t}\t{bi}\t{kind}\t{nm}\t{s}\t{ty}\t{cas_rel(c, chunks)}\t{eo}\t{es}\n")
                    n += 1
    print(f"{n} bundles -> {os.path.join(out, 'index.tsv.gz')}")

def cmd_all(src, out):
    """tables, then the index read with one thread per core (each cas file its own stream; zstd and pread run outside the GIL), then one zip of both"""
    import concurrent.futures, time
    t0 = time.time()
    cmd_tables(src, out)
    chunks = install_chunks(src)
    jobs = {}
    for t in tocs(src):
        for bi, ents in enumerate(toc_bundles(src.read(t), t)):
            cid, off, size = ents[0]
            jobs.setdefault(cas_rel(cid, chunks), []).append((off, size, t, bi, ents))
    total = sum(len(v) for v in jobs.values()); done = [0]
    print(f"progress 0 {total} index", flush=True)
    def one(cas):
        lines = []
        with src.open(cas) as f:
            for off, size, t, bi, ents in sorted(jobs[cas]):
                f.seek(off); m = f.read(size)
                try: ebx, res, ch = manifest(m)
                except ValueError: lines.append(f"{t}\t{bi}\tbad\t\t{size}\t\t{cas}\t{off}\t{size}\n"); continue
                items = [("ebx", nm, s, "") for nm, s in ebx] + [("res", nm, s, f"{ty:08x}") for nm, s, ty in res] + [("chunk", g.hex(), ls, "") for g, lo, ls in ch]
                for (kind, nm, s, ty), (c, eo, es) in zip(items, ents[1:]):
                    lines.append(f"{t}\t{bi}\t{kind}\t{nm}\t{s}\t{ty}\t{cas_rel(c, chunks)}\t{eo}\t{es}\n")
        return cas, lines, len(jobs[cas])
    workers = max(1, os.cpu_count() or 1)
    with gzip.open(os.path.join(out, "index.tsv.gz"), "wt") as o, concurrent.futures.ThreadPoolExecutor(workers) as ex:
        o.write("toc\tbundle\tkind\tname\tsize\ttype\tcas\toffset\tstored\n")
        for cas, lines, n in ex.map(one, sorted(jobs, key=lambda c: -len(jobs[c]))):
            o.writelines(lines); done[0] += n
            print(f"progress {done[0]} {total} index {cas}", flush=True)
    with zipfile.ZipFile(os.path.join(out, "modding.zip"), "w", zipfile.ZIP_STORED) as z:
        z.write(os.path.join(out, "tables.zip"), "tables.zip"); z.write(os.path.join(out, "index.tsv.gz"), "index.tsv.gz")
    print(f"done: {total} bundles, {workers} threads, {time.time() - t0:.0f} s -> {os.path.join(out, 'modding.zip')}", flush=True)


def cmd_extract(src, out, rx):
    """streams index.tsv.gz twice (it has millions of rows: never all in memory); runs `all` first when out has no index"""
    rx = re.compile(rx); idx = os.path.join(out, "index.tsv.gz")
    if not os.path.isfile(idx):
        print("no index.tsv.gz yet: reading the game's archives first", flush=True); cmd_all(src, out)
    def rows():
        with gzip.open(idx, "rt") as f:
            next(f)
            for l in f: yield l.rstrip("\n").split("\t")
    hit = set()
    for r in rows():
        if r[2] in ("ebx", "res") and rx.search(r[3]): hit.add((r[0], r[1]))
    want = [r for r in rows() if (r[0], r[1]) in hit and (r[2] == "chunk" or rx.search(r[3]))]
    print(f"{len(hit)} bundles, {len(want)} items match", flush=True)
    seen, total = set(), len(want)
    with zipfile.ZipFile(os.path.join(out, "items.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for i, r in enumerate(sorted(want, key=lambda r: (r[6], int(r[7])))):
            key = (r[2], r[3])
            if key not in seen:
                seen.add(key)
                with src.open(r[6]) as f:
                    f.seek(int(r[7])); z.writestr(f"items/{r[2]}/{r[3].replace('/', '~')}.blocks", f.read(int(r[8])))
            if i % 20 == 0: print(f"progress {i} {total} extract", flush=True)
        chunks = install_chunks(src); tocd = {}
        for t, bi in sorted(hit):
            if t not in tocd: tocd[t] = toc_bundles(src.read(t), t)
            cid, off, size = tocd[t][int(bi)][0]
            with src.open(cas_rel(cid, chunks)) as f:
                f.seek(off); z.writestr(f"items/manifest/{t.replace('/', '~')}~{bi}.bin", f.read(size))
        nf = 0
        for rel, size, _ in src.files():   # RomFS files the expression names too (by their path: Data/..., Patch/...), up to 64 MiB each
            if rx.search(rel) and (rel.startswith("Data/") or rel.startswith("Patch/")) and size <= 64 << 20:
                z.writestr(f"files/{rel}", src.read(rel)); nf += 1
        print(f"{nf} RomFS files", flush=True)
        z.writestr("items.tsv", "".join("\t".join(r) + "\n" for r in want))
        z.writestr("regex.txt", rx.pattern)
    print(f"progress {total} {total} extract", flush=True)
    print(f"{len(seen)} items, {len(hit)} manifests -> {os.path.join(out, 'items.zip')}", flush=True)


# ---- the modding kit
HEAVY_RES = {"70c5cb3e", "49b156d4", "af105ca1", "4088bf7e", "f17ddabd", "675fa1b1", "ed27dbda", "85ac783d", "3568e2b7"}   # meshes, morphs, cloth, ... (5 GB)
COLLECTOR_RX = re.compile(r"(^|/)chunkfiles/|filecollector", re.I)
KIND = ("ebx", "res", "manifest", "legacy")
_ooz = None

def ooz():
    """ooz_decompress through ctypes, or None"""
    global _ooz
    if _ooz is None:
        import ctypes
        _ooz = False
        for p in (os.environ.get("FBNX_OOZ"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "libooz.so"), "libooz.so"):
            if not p: continue
            try: _ooz = ctypes.CDLL(p); break
            except OSError: pass
    return _ooz or None

def blocks(d, want=None):
    """a stored item's bytes: blocks {u32 BE size (low 24 bits), u8 codec (0 stored, 0x19 Oodle), u8 0x70 | stored size bits 16-19, u16 BE stored size}"""
    import ctypes
    o, out = 0, bytearray()
    while o + 8 <= len(d) and (want is None or len(out) < want):
        if not any(d[o:o + 8]): break   # padding after the last block
        n = struct.unpack_from(">I", d, o)[0] & 0xFFFFFF; codec, hi = d[o + 4], d[o + 5]
        c = (hi & 0xF) << 16 | struct.unpack_from(">H", d, o + 6)[0]
        if hi & 0xF0 != 0x70: raise ValueError(f"bad block at {o:#x}")
        blk = bytes(d[o + 8:o + 8 + c])
        if codec == 0: out += blk[:n]
        elif codec == 0x19:
            dst = ctypes.create_string_buffer(n + 64)
            if ooz().ooz_decompress(blk, len(blk), dst, n) != n: raise ValueError(f"ooz failed at {o:#x}")
            out += dst.raw[:n]
        else: raise ValueError(f"codec {codec:#x} at {o:#x}")
        o += 8 + c
    return bytes(out)

def toc_chunks(d):
    """the superbundle's own chunk table: {GUID (16 bytes, as manifests and ebx write it): (cas id, offset, stored size)}"""
    if d[:4] != TOC_MAGIC or len(d) < TOC_BODY + 0x40: return {}
    h = struct.unpack_from(">16I", d, TOC_BODY); out = {}
    for k in range(h[5]):
        e = TOC_BODY + h[4] + 20 * k
        v, = struct.unpack_from(">I", d, e + 16); r = TOC_BODY + h[6] + 4 * (v & 0xFFFFFF)
        out[bytes(d[e:e + 16][::-1])] = (bytes(d[r:r + 8]),) + struct.unpack_from(">II", d, r + 8)
    return out

def guids_in(d, known):
    """the known GUIDs d holds, either byte order, in order of first appearance"""
    out = {}
    for i in range(len(d) - 15):
        w = d[i:i + 16]
        if w in known: out.setdefault(w, i)
        elif w[::-1] in known: out.setdefault(w[::-1], i)
    return list(out)

def rss():
    """this process's resident memory in MiB (Linux), or -1"""
    try:
        with open("/proc/self/status") as f:
            for l in f:
                if l.startswith("VmRSS:"): return int(l.split()[1]) >> 10
    except OSError: pass
    return -1

def cmd_kit(src, out):
    """Memory stays low (a phone's low-memory killer ends the process without a word): the decoded legacy files go to a folder beside the kit, not to RAM,
    the reads in flight are held under READ_CAP bytes, and a span above BIG is copied in pieces"""
    import concurrent.futures, time, collections, shutil
    t0 = time.time(); idx = os.path.join(out, "index.tsv.gz")
    READ_CAP, BIG, PIECE = 64 << 20, 8 << 20, 4 << 20
    legdir = os.path.join(out, "kit-legacy"); shutil.rmtree(legdir, ignore_errors=True); os.makedirs(legdir)
    def keep(name, d):   # a decoded legacy file, on disk until it goes in the zip
        fn = os.path.join(legdir, f"{len(leg_files)}.bin")
        with open(fn, "wb") as f: f.write(d)
        leg_files[name] = fn
    if not os.path.isfile(idx) or not os.path.isfile(os.path.join(out, "tables.zip")):
        print("no index.tsv.gz yet: reading the game's archives first", flush=True); cmd_all(src, out)
    chunks = install_chunks(src); cas_names, cas_ix = [], {}
    def ci(c):
        if c not in cas_ix: cas_ix[c] = len(cas_names); cas_names.append(c)
        return cas_ix[c]
    # every span as one int: cas << 74 | offset << 34 | stored << 2 | kind (sorted, it is in reading order)
    spans, ref, collectors, stat, seen_col = [], {}, [], collections.Counter(), set()
    with gzip.open(idx, "rt") as f:
        next(f)
        for l in f:
            r = l.rstrip("\n").split("\t")
            if r[2] == "ebx": k = 0
            elif r[2] == "res" and r[5] not in HEAVY_RES: k = 1
            else: continue
            spans.append(ci(r[6]) << 74 | int(r[7]) << 34 | int(r[8]) << 2 | k)
            if k == 0 and COLLECTOR_RX.search(r[3]) and (r[6], r[7]) not in seen_col:
                seen_col.add((r[6], r[7])); collectors.append((r[3], r[6], int(r[7]), int(r[8])))
    collectors.sort(key=lambda c: (not c[0].startswith("core/chunkfiles/"), c[0]))
    print(f"{len(spans)} ebx and res rows, {len(collectors)} file collectors", flush=True)
    G = {}   # every superbundle chunk: GUID -> (cas file, offset, stored size); Patch after Data, so a patched chunk wins
    for t in tocs(src):
        d = src.read(t)
        for bi, ents in enumerate(toc_bundles(d, t)):
            cid, off, size = ents[0]; key = ci(cas_rel(cid, chunks)) << 74 | off << 34 | size << 2 | 2
            spans.append(key); ref[key] = f"{t}~{bi}"
        for g, (cid, off, size) in toc_chunks(d).items():
            try: G[g] = (cas_rel(cid, chunks), off, size)
            except KeyError: pass
    print(f"{len(G)} superbundle chunks", flush=True)
    # legacy files: the GUIDs the collectors name (their manifest chunks), then the GUIDs those name (the files' chunks)
    leg_rows, leg_files, cap = [], {}, 2 << 30
    lib = ooz()
    if not lib: print("WARNING: no Oodle decoder (libooz.so): the kit has no legacy files", flush=True)
    else:
        def fetch(cas, off, size):
            with src.open(cas) as f: f.seek(off); return f.read(size)
        ok = 0
        for name, cas, off, size in collectors[:50]:
            try: blocks(fetch(cas, off, size)); ok += 1
            except Exception: pass
        print(f"ooz: {ok} / {min(50, len(collectors))} collectors decode", flush=True)
        level, seen, tot = collections.deque(), set(), 0; tick = [0.0]
        def lnote(i, n):   # the legacy step's progress (its total grows as manifests name more chunks)
            if time.time() - tick[0] > 2: tick[0] = time.time(); print(f"progress {i} {max(n, 1)} legacy", flush=True)
        for ci_, (name, cas, off, size) in enumerate(collectors):
            lnote(ci_, len(collectors))
            try: d = blocks(fetch(cas, off, size))
            except Exception as e: print(f"{name} ({cas} @{off}): {e}", flush=True); continue
            if d: keep(f"legacy/ebx/{name.replace('/', '~')}~{off}.ebx", d)
            for g in guids_in(d, G):
                if g not in seen: seen.add(g); level.append((g, 1, name))
        # the cap goes to what modding needs first: the core collector (the squad database and the
        # locale tables), then each collector's Patch chunks (they override the base ones), and the
        # cfc_gamemodes UI pictures (minifaces, crests) last
        def rank(col): return (0 if col.endswith("core/chunkfiles/chunkfilecollector") else
                               1 if "/saga" in col or "/launch/" in col or "/muse/" in col else 2)
        col_of, n_done, ranked = {}, 0, False
        while level:
            if level[0][1] == 2 and not ranked:   # every manifest is read: order the files' chunks
                level = collections.deque(sorted(level, key=lambda e: (rank(col_of.get(e[2], "")), not G[e[0]][0].startswith("Patch"), G[e[0]][2])))
                ranked = True
            g, lv, parent = level.popleft(); n_done += 1; lnote(n_done, n_done + len(level))
            if lv == 1: col_of[g.hex()] = parent
            cas, off, size = G[g]
            if size > 256 << 20 or tot + size > cap: leg_rows.append((g.hex(), lv, parent, cas, off, size, "skipped (size)")); continue
            tot += size; key = ci(cas) << 74 | off << 34 | size << 2 | 3; spans.append(key); ref[key] = g.hex()
            note = ""
            if lv == 1:
                try:
                    d = blocks(fetch(cas, off, size), want=32 << 20)
                    note = f"decoded {len(d)}"
                    if len(d) <= 16 << 20:
                        keep(f"legacy/chunk/{g.hex()}.bin", d)
                        for g2 in guids_in(d, G):
                            if g2 not in seen: seen.add(g2); level.append((g2, 2, g.hex()))
                except Exception as e: note = f"not decoded: {e}"
            leg_rows.append((g.hex(), lv, parent, cas, off, size, note))
            d = None
        print(f"legacy: {len(collectors)} collectors, {sum(1 for r in leg_rows if r[1] == 1)} manifests, {sum(1 for r in leg_rows if r[1] == 2)} file chunks, {tot >> 20} MiB", flush=True)
    G = collectors = seen_col = None; d = None
    print(f"memory: {rss()} MiB", flush=True)
    # cas files the index names but this game does not have (an install chunk left out, like a commentary language: commentaryfull_dut_nl)
    missing = set()
    for i, c in enumerate(cas_names):
        try: src.open(c).close()
        except FileNotFoundError: missing.add(i)
    if missing:
        n0 = len(spans); spans = [s for s in spans if s >> 74 not in missing]
        print(f"missing: {len(missing)} cas files not in the game, {n0 - len(spans)} spans left out ({', '.join(sorted({cas_names[i].rsplit('/', 1)[0] for i in missing})[:8])})", flush=True)
    spans.sort()
    uniq, last = [], None
    for s in spans:
        if s >> 34 != last: uniq.append(s); last = s >> 34
    spans = uniq; total = len(spans)
    for s in spans: stat[KIND[s & 3]] += (s >> 2) & 0xFFFFFFFF
    print("kit: " + ", ".join(f"{k} {v >> 20} MiB" for k, v in stat.items()), flush=True)
    print(f"progress 0 {total} kit", flush=True)
    batches, cur, cur_n = [], [], 0   # reading jobs: runs of one cas file, about 8 MiB each; a span above BIG is a job of its own
    for s in spans:
        n = (s >> 2) & 0xFFFFFFFF
        if cur and (cur[0] >> 74 != s >> 74 or cur_n + n > BIG or n > BIG): batches.append(cur); cur, cur_n = [], 0
        cur.append(s); cur_n += n
    if cur: batches.append(cur)
    def size_of(batch): return sum((s >> 2) & 0xFFFFFFFF for s in batch)
    def read(batch):
        if len(batch) == 1 and (batch[0] >> 2) & 0xFFFFFFFF > BIG: return batch, None   # copied in pieces by the writer
        out = []
        with src.open(cas_names[batch[0] >> 74]) as f:
            for s in batch:
                f.seek((s >> 34) & 0xFFFFFFFFFF); out.append(f.read((s >> 2) & 0xFFFFFFFF))
        return batch, out
    zp = os.path.join(out, "kit.zip"); tsv = os.path.join(out, "spans.tsv.gz"); done = pos = 0
    workers = max(1, min(8, os.cpu_count() or 1))
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        with z.open("spans.bin", "w", force_zip64=True) as w, gzip.open(tsv, "wt") as t, concurrent.futures.ThreadPoolExecutor(workers) as ex:
            t.write("kind\tcas\toffset\tstored\tpos\tref\n")
            pend = collections.deque(); it = iter(batches); held = [0]; last_note = [0.0, time.time()]
            def fill():
                while len(pend) < 2 * workers and (not pend or held[0] < READ_CAP):
                    b = next(it, None)
                    if b is None: return
                    n = size_of(b) if not (len(b) == 1 and size_of(b) > BIG) else 0
                    held[0] += n; pend.append((n, ex.submit(read, b)))
            def note(force=False):
                if force or time.time() - last_note[0] > 2:
                    last_note[0] = time.time(); print(f"progress {done} {total} kit", flush=True)
                    if last_note[0] - last_note[1] > 60: last_note[1] = last_note[0]; print(f"memory: {rss()} MiB, {pos >> 20} MiB written", flush=True)
            fill()
            while pend:
                n, fut = pend.popleft(); batch, datas = fut.result(); held[0] -= n; fill()
                if datas is None:   # one big span, in pieces
                    s = batch[0]; size = (s >> 2) & 0xFFFFFFFF; got = 0
                    with src.open(cas_names[s >> 74]) as f:
                        f.seek((s >> 34) & 0xFFFFFFFFFF)
                        while got < size:
                            b = f.read(min(PIECE, size - got))
                            if not b: break
                            w.write(b); got += len(b); note()
                    t.write(f"{KIND[s & 3]}\t{cas_names[s >> 74]}\t{(s >> 34) & 0xFFFFFFFFFF}\t{got}\t{pos}\t{ref.get(s, '')}\n"); pos += got
                else:
                    for s, b in zip(batch, datas):
                        w.write(b)
                        t.write(f"{KIND[s & 3]}\t{cas_names[s >> 74]}\t{(s >> 34) & 0xFFFFFFFFFF}\t{len(b)}\t{pos}\t{ref.get(s, '')}\n"); pos += len(b)
                datas = None
                done += len(batch); note()
            note(True)
        z.write(tsv, "spans.tsv.gz"); os.remove(tsv)
        z.write(os.path.join(out, "tables.zip"), "tables.zip"); z.write(idx, "index.tsv.gz")
        if missing: z.writestr("missing.txt", "".join(cas_names[i] + "\n" for i in sorted(missing, key=lambda i: cas_names[i])))
        z.writestr("legacy.tsv", "guid\tlevel\tparent\tcas\toffset\tstored\tnote\n" + "".join("\t".join(map(str, r)) + "\n" for r in leg_rows))
        for n, fn in leg_files.items(): z.write(fn, n, zipfile.ZIP_DEFLATED)
        shutil.rmtree(legdir, ignore_errors=True)
        print(f"{len(leg_files)} legacy files", flush=True)
        nf = 0
        for rel, size, _ in src.files():
            if (rel.startswith("Data/") or rel.startswith("Patch/")) and not rel.endswith((".cas", ".toc")) and size <= 64 << 20:
                zi = zipfile.ZipInfo(f"files/{rel}", time.localtime()[:6]); zi.compress_type = zipfile.ZIP_DEFLATED
                with src.open(rel) as f, z.open(zi, "w") as o: shutil.copyfileobj(f, o, PIECE)
                nf += 1
        z.writestr("README.txt", f"""Kit de modding Peanuts Nova ({src.desc})
fc27probe kit, {time.strftime('%Y-%m-%d %H:%M')}

spans.bin      the stored bytes (Frostbite blocks, Oodle) of every span, end to end; spans.tsv.gz says what each is:
               kind (ebx, res, manifest, legacy), cas file, offset and stored size in it, pos in spans.bin, ref (manifest: toc~bundle; legacy: chunk GUID)
index.tsv.gz   every bundle item (toc, bundle, kind, name, size, res type, cas, offset, stored): an ebx or res is found in spans.bin by its cas and offset
tables.zip     listing.tsv, layout.toc files and every superbundle .toc
legacy.tsv     the chunks the ChunkFileCollector ebx name (level 1: their manifests; level 2: the files' chunks); legacy/ the decoded collectors and manifests
files/         every RomFS file but the .cas and .toc, up to 64 MiB
Not in the kit: bundle chunks (texture and mesh data), res types {' '.join(sorted(HEAVY_RES))}
""")
    print(f"{nf} RomFS files", flush=True)
    print(f"progress {total} {total} kit", flush=True)
    print(f"done: {total} spans, {pos >> 20} MiB, {time.time() - t0:.0f} s -> {zp}", flush=True)


def main():
    if len(sys.argv) < 4 or sys.argv[1] not in ("tables", "index", "all", "extract", "kit") or (sys.argv[1] == "extract" and len(sys.argv) < 5):
        sys.exit(__doc__)
    src = Source(sys.argv[2]); print(src.desc, flush=True)
    {"tables": lambda: cmd_tables(src, sys.argv[3]), "index": lambda: cmd_index(src, sys.argv[3]), "all": lambda: cmd_all(src, sys.argv[3]),
     "extract": lambda: cmd_extract(src, sys.argv[3], sys.argv[4]), "kit": lambda: cmd_kit(src, sys.argv[3])}[sys.argv[1]]()


if __name__ == "__main__":
    main()
