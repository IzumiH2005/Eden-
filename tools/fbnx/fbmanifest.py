"""Frostbite bundle manifest (FC 27, Switch and PC alike): read it whole, change it, write it back.

As stored (item 0 of a bundle in the cas): u32 BE length, then the body (little-endian):
  header   {magic 9D798ED6, total, n ebx, n res, n chunks, strings offset, 2 x u32 (the chunk meta block: offset, size)}
  sha1     20 bytes x total (ebx, res, chunks)
  ebx      {u32 name offset, u32 size} x n ebx
  res      {u32 name offset, u32 size} x n res
  types    u32 x n res
  metas    16 bytes x n res
  rids     u64 x n res
  chunks   {GUID (16), u32 logical offset, u32 logical size} x n chunks
  strings  (names, offsets from the strings offset), up to the chunk meta block
  chunk meta block (DbObject: one entry per chunk, e.g. h32 / firstMip) at offset x0, size x1.
Writing keeps the order and the chunk meta block as read; the strings are rewritten when a name changes.
"""
import struct

MAGIC = 0x9D798ED6


class Manifest:
    def __init__(self, raw):
        hl, = struct.unpack_from(">I", raw, 0)
        b = raw[4:4 + hl]
        self.magic, total, ne, nr, nc, so, self.x0, self.x1 = struct.unpack_from("<8I", b, 0)
        if self.magic != MAGIC: raise ValueError("not a bundle manifest")
        if ne + nr + nc != total: raise ValueError(f"{ne}+{nr}+{nc} != {total}")
        p = 32
        self.sha1 = [bytes(b[p + 20 * i:p + 20 * i + 20]) for i in range(total)]; p += 20 * total
        def name(o):
            a = so + o; return bytes(b[a:b.index(b"\0", a)]).decode()
        self.ebx = []
        for i in range(ne):
            o, s = struct.unpack_from("<II", b, p); p += 8; self.ebx.append({"name": name(o), "size": s})
        self.res = []
        for i in range(nr):
            o, s = struct.unpack_from("<II", b, p); p += 8; self.res.append({"name": name(o), "size": s})
        for r in self.res: r["type"], = struct.unpack_from("<I", b, p); p += 4
        for r in self.res: r["meta"] = bytes(b[p:p + 16]); p += 16
        for r in self.res: r["rid"], = struct.unpack_from("<Q", b, p); p += 8
        self.chunks = []
        for i in range(nc):
            g, lo, ls = struct.unpack_from("<16sII", b, p); p += 24
            self.chunks.append({"id": g.hex(), "lo": lo, "size": ls})
        if p != so: raise ValueError(f"strings at {so}, tables end at {p}")
        self.strings_raw = bytes(b[so:self.x0])
        self.chunkmeta = bytes(b[self.x0:self.x0 + self.x1])   # DbObject list of the chunks' metas
        self.tail = bytes(b[self.x0 + self.x1:])
        for i, e in enumerate(self.ebx): e["sha1"] = self.sha1[i]
        for i, e in enumerate(self.res): e["sha1"] = self.sha1[ne + i]
        for i, e in enumerate(self.chunks): e["sha1"] = self.sha1[ne + nr + i]

    def build(self):
        ne, nr, nc = len(self.ebx), len(self.res), len(self.chunks); total = ne + nr + nc
        strings, offs = bytearray(), []   # one string per entry, no sharing (as the game writes it)
        for e in self.ebx + self.res: offs.append(len(strings)); strings += e["name"].encode() + b"\0"
        body = bytearray()
        for e in self.ebx + self.res + self.chunks: body += e["sha1"]
        for e, o in zip(self.ebx + self.res, offs): body += struct.pack("<II", o, e["size"])
        for r in self.res: body += struct.pack("<I", r["type"])
        for r in self.res: body += r["meta"]
        for r in self.res: body += struct.pack("<Q", r["rid"])
        for c in self.chunks: body += bytes.fromhex(c["id"]) + struct.pack("<II", c["lo"], c["size"])
        so = 32 + len(body)
        # keep the original string block when the names did not change (same order, same padding)
        if self.strings_raw.rstrip(b"\0") == bytes(strings).rstrip(b"\0"): strings = bytearray(self.strings_raw)
        x0 = so + len(strings)
        out = struct.pack("<8I", MAGIC, total, ne, nr, nc, so, x0, len(self.chunkmeta)) + body + strings + self.chunkmeta + self.tail
        return struct.pack(">I", len(out)) + bytes(out)


if __name__ == "__main__":
    import sys
    raw = open(sys.argv[1], "rb").read(); m = Manifest(raw)
    print(f"{len(m.ebx)} ebx, {len(m.res)} res, {len(m.chunks)} chunks; x0 x1 {m.x0:#x} {m.x1:#x}")
    for e in m.ebx: print("ebx", e["size"], e["name"])
    for r in m.res: print("res", r["size"], f"{r['type']:08x}", r["meta"].hex(), f"{r['rid']:016x}", r["name"][-70:])
    for c in m.chunks: print("chunk", c["id"], c["lo"], c["size"])
    print("rebuild identical:", m.build() == raw, len(m.build()), len(raw)); print("chunk meta", m.chunkmeta.hex())
