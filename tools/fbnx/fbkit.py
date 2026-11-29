"""Reads a Peanuts Nova modding kit (kit.zip from fc27probe kit, Download/PeanutsNova-modding/<title>-kit-<date>.zip) on the PC, so a PC mod
can be converted against the Switch game without a new extraction.

    python fbkit.py info KIT.zip
    python fbkit.py ls KIT.zip REGEX [ebx|res]        the index rows whose name matches (and whether the kit holds them)
    python fbkit.py get KIT.zip REGEX OUT [ebx|res]   decoded ebx / res into OUT/<kind>/<name>
    python fbkit.py legacy KIT.zip                     the legacy chunks the kit holds

From Python: Kit(path).find(name, "ebx") -> bytes, .rows(regex, kind), .manifest(toc, bundle), .romfs(rel)."""
import csv, gzip, io, os, re, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks   # noqa: E402


class Kit:
    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        self.spans, self.refs = {}, {}   # (cas, offset) -> (pos, stored); ref (toc~bundle, chunk GUID) -> (cas, offset)
        with gzip.open(self.z.open("spans.tsv.gz"), "rt") as t:
            for r in csv.DictReader(t, delimiter="\t"):
                k = (r["cas"], int(r["offset"])); self.spans[k] = (int(r["pos"]), int(r["stored"]))
                if r["ref"]: self.refs[(r["kind"], r["ref"])] = k
        self._bin = self.z.open("spans.bin")   # stored in the zip: seekable
        self._index = None

    def index(self):
        """every index row: toc, bundle, kind, name, size, type, cas, offset, stored"""
        if self._index is None:
            with gzip.open(self.z.open("index.tsv.gz"), "rt") as t:
                self._index = list(csv.DictReader(t, delimiter="\t"))
        return self._index

    def rows(self, rx=None, kind=None):
        p = re.compile(rx) if rx else None
        return [r for r in self.index() if (kind is None or r["kind"] == kind) and (p is None or p.search(r["name"]))]

    def raw(self, cas, offset):
        """the stored bytes of a span, or None when the kit lacks it (heavy res, bundle chunks)"""
        s = self.spans.get((cas, int(offset)))
        if s is None: return None
        self._bin.seek(s[0]); return self._bin.read(s[1])

    def data(self, row):
        d = self.raw(row["cas"], row["offset"])
        return None if d is None else fbblocks.decode(d)[0]

    def find(self, name, kind="ebx"):
        for r in self.index():
            if r["kind"] == kind and r["name"] == name:
                d = self.data(r)
                if d is not None: return d
        return None

    def manifest(self, toc, bundle):
        """the bundle's manifest as the cas stores it (uncompressed: u32 BE length, then the body), or None"""
        k = self.refs.get(("manifest", f"{toc}~{bundle}"))
        return None if k is None else self.raw(*k)

    def legacy(self):
        with self.z.open("legacy.tsv") as f:
            return list(csv.DictReader(io.TextIOWrapper(f, "utf-8"), delimiter="\t"))

    def romfs(self, rel):
        try: return self.z.read("files/" + rel)
        except KeyError: return None


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ("info", "ls", "get", "legacy"): sys.exit(__doc__)
    k = Kit(a[1])
    if a[0] == "info":
        print(k.z.read("README.txt").decode("utf-8", "replace"))
        kinds = {}
        for r in k.index():
            have = (r["cas"], int(r["offset"] or -1)) in k.spans
            t = kinds.setdefault(r["kind"], [0, 0]); t[0] += 1; t[1] += have
        for kind, (n, h) in sorted(kinds.items()): print(f"{kind}: {h} / {n} in the kit")
        print(f"{sum(1 for n in k.z.namelist() if n.startswith('files/'))} RomFS files, {len(k.legacy())} legacy chunks")
    elif a[0] == "ls":
        if len(a) < 3: sys.exit(__doc__)
        for r in k.rows(a[2], a[3] if len(a) > 3 else None):
            have = "kit" if (r["cas"], int(r["offset"] or -1)) in k.spans else "-"
            print(f"{have}\t{r['kind']}\t{r['name']}\t{r['type']}\t{r['size']}\t{r['toc']}~{r['bundle']}")
    elif a[0] == "get":
        if len(a) < 4: sys.exit(__doc__)
        n = 0
        for r in k.rows(a[2], a[4] if len(a) > 4 else None):
            try: d = k.data(r)
            except ValueError as e: print(f"{r['kind']} {r['name']}: {e}"); continue
            if not d: continue   # not in the kit (heavy res), or nothing there
            p = base = os.path.join(a[3], r["kind"], r["name"] + (f".{r['type']}" if r["type"] else ""))
            i = 1
            while os.path.exists(p): i += 1; p = f"{base}~{i}"   # one name in several bundles (patch and base game)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f: f.write(d)
            n += 1
        print(f"{n} written to {a[3]}")
    else:
        for r in k.legacy(): print("\t".join(r.values()))


if __name__ == "__main__":
    main()
