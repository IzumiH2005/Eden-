#!/usr/bin/env python3
"""Turn the module's ELF (three PT_LOAD segments from module.ld) into an uncompressed NSO."""
import hashlib, struct, sys

def main(src, dst):
    e = open(src, 'rb').read()
    assert e[:4] == b'\x7fELF' and e[4] == 2 and struct.unpack_from('<H', e, 18)[0] == 183, 'not an AArch64 ELF64'
    phoff, = struct.unpack_from('<Q', e, 32)
    phentsize, phnum = struct.unpack_from('<HH', e, 54)
    loads = []
    for i in range(phnum):
        typ, flags, off, vaddr, _, filesz, memsz, _ = struct.unpack_from('<IIQQQQQQ', e, phoff + i * phentsize)
        if typ == 1:
            loads.append((flags, off, vaddr, filesz, memsz))
    assert [l[0] for l in loads] == [5, 4, 6], 'expected text (RX), ro (R), data (RW): %r' % loads
    segs = []
    for flags, off, vaddr, filesz, memsz in loads:
        assert vaddr % 0x1000 == 0, 'segment not page aligned'
        segs.append((vaddr, e[off:off + filesz], memsz))
    (tv, tb, tm), (rv, rb, rm), (dv, db, dm) = segs
    assert tv == 0 and rv >= tv + len(tb) and dv >= rv + len(rb)
    bss = dm - len(db)
    # build id from the ELF note (32 bytes, zero padded)
    bid = b''
    i = rb.find(b'GNU\0')
    if i >= 12:
        namesz, descsz, ntype = struct.unpack_from('<III', rb, i - 12)
        if ntype == 3:
            bid = rb[i + 4:i + 4 + descsz]
    bid = bid[:32].ljust(32, b'\0')
    hdr = bytearray(0x100)
    struct.pack_into('<4sIII', hdr, 0, b'NSO0', 0, 0, 0x38)   # flags: check the three hashes
    off = 0x100
    struct.pack_into('<IIII', hdr, 0x10, off, tv, len(tb), 0); off += len(tb)
    struct.pack_into('<IIII', hdr, 0x20, off, rv, len(rb), 0); off += len(rb)
    struct.pack_into('<IIII', hdr, 0x30, off, dv, len(db), bss)
    hdr[0x40:0x60] = bid
    struct.pack_into('<III', hdr, 0x60, len(tb), len(rb), len(db))
    hdr[0xA0:0xC0] = hashlib.sha256(tb).digest()
    hdr[0xC0:0xE0] = hashlib.sha256(rb).digest()
    hdr[0xE0:0x100] = hashlib.sha256(db).digest()
    open(dst, 'wb').write(bytes(hdr) + tb + rb + db)
    print('%s: text %#x ro %#x data %#x bss %#x build id %s' % (dst, len(tb), len(rb), len(db), bss, bid.hex()))

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
