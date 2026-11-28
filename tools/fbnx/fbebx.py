"""EBX in the RIFF form of FC 27 (PC and Switch alike): parse the fixup table (EFIX) to remap GUIDs and resource references.

  "RIFF" u32 size "EBX\\0" "EBXD" u32 size, padding to 0x20 (relative to the RIFF start: the payload starts at 0x20)
  payload: instances (each exported one has its instance GUID in the 16 bytes before it), arrays, boxed values, strings
  "EFIX" u32 size: partition GUID, n + type GUIDs, n + type signatures, u32 exported instance count, n + instance offsets,
        n + pointer offsets, n + resource-ref offsets, n + imports (file GUID, instance GUID), n + import offsets,
        n + typeinfo offsets, u32 array offset, u32 boxed-value-ref offset, u32 string offset
  "EBXX" u32 size: n + array descriptors, n + boxed values
All offsets are relative to the payload start.
"""
import struct


class Ebx:
    def __init__(self, raw):
        self.raw = bytearray(raw)
        if raw[:4] != b"RIFF" or raw[8:16] != b"EBX\0EBXD": raise ValueError("not a RIFF EBX")
        dsz, = struct.unpack_from("<I", raw, 16)
        self.base = 0x20
        self.dend = 20 + dsz
        p = self.dend
        while raw[p:p + 4] != b"EFIX": p += 1
        self.efix = p
        r = p + 8
        def u32():
            nonlocal r; v, = struct.unpack_from("<I", raw, r); r += 4; return v
        def lst(sz):
            nonlocal r; n = u32(); out = [raw[r + i * sz:r + (i + 1) * sz] for i in range(n)]; r += n * sz; return out
        self.partition = bytes(raw[r:r + 16]); self.partition_at = r; r += 16
        self.types = lst(16); self.sigs = lst(4)
        self.n_exported = u32()
        self.instances = [struct.unpack("<I", x)[0] for x in lst(4)]
        self.pointers = [struct.unpack("<I", x)[0] for x in lst(4)]
        self.resrefs = [struct.unpack("<I", x)[0] for x in lst(4)]
        self.imports_at = r + 4
        self.imports = [(bytes(x[:16]), bytes(x[16:])) for x in lst(32)]
        self.import_offs = [struct.unpack("<I", x)[0] for x in lst(4)]
        self.typeinfo_offs = [struct.unpack("<I", x)[0] for x in lst(4)]
        self.array_off, self.boxed_off, self.string_off = u32(), u32(), u32()
        self.efix_end = r

    def instance_guid(self, i):
        a = self.base + self.instances[i] - 16; return bytes(self.raw[a:a + 16])

    def guids(self):
        """the partition GUID and the exported instances' GUIDs"""
        return [self.partition] + [self.instance_guid(i) for i in range(self.n_exported)]

    def rids(self):
        return [(o, struct.unpack_from("<Q", self.raw, self.base + o)[0]) for o in self.resrefs]

    def set_rid(self, o, rid): struct.pack_into("<Q", self.raw, self.base + o, rid)

    def strings(self):
        a = self.base + self.string_off; out = {}
        while a < self.dend:
            e = self.raw.find(b"\0", a)
            if e < 0 or e >= self.dend: break
            if e > a: out[a - self.base - self.string_off] = self.raw[a:e].decode("latin-1")
            a = e + 1
        return out


if __name__ == "__main__":
    import sys
    x = Ebx(open(sys.argv[1], "rb").read())
    print("partition", x.partition.hex(), "types", len(x.types), "exported", x.n_exported, "instances", x.instances)
    print("pointers", x.pointers); print("resrefs", [(o, f"{r:016x}") for o, r in x.rids()])
    print("imports", [(a.hex(), b.hex()) for a, b in x.imports], x.import_offs)
    print("typeinfo", x.typeinfo_offs, "array/boxed/string", x.array_off, x.boxed_off, x.string_off, "payload end", x.dend - x.base)
    print("instance guids", [g.hex() for g in x.guids()[1:]]); print("strings", x.strings())
