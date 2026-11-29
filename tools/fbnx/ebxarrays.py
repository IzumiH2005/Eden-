"""Shorten the arrays of an EBX (RIFF form, see fbebx.py) and rebuild it smaller.

The arrays sit one after the other in the array region, each one's u32 count just before its data (data aligned to its element's
alignment); boxed values and strings follow, aligned to 16. EBXX lists each array (offset, count). Shortening an array moves every
later array and the strings, so this rewrites: the relative pointers (int32, from the field to its target) and the EFIX pointer
offsets that lie in moved arrays, EFIX's array/boxed/string offsets, EBXX's offsets and counts, and the RIFF and EBXD sizes.
Only for EBX without boxed values or resource references in arrays (checked); `rebuild(raw, {})` returns raw unchanged (tested).

  python ebxarrays.py <file.ebx>...      self-test: rebuild each with its own counts and compare
"""
import struct
import fbebx


def _arrays(raw, e):
    x = raw.find(b"EBXX", e.efix_end)
    if x < 0: raise ValueError("no EBXX")
    n, nbox = struct.unpack_from("<II", raw, x + 8)
    arr = []
    for i in range(n):
        off, cnt, h, f1, f2 = struct.unpack_from("<IIIHH", raw, x + 16 + 16 * i)
        arr.append(dict(off=off, cnt=cnt, at=x + 16 + 16 * i))
    return x, nbox, arr


def info(raw):
    """the arrays: offset, count, element size, alignment, whether they hold pointers"""
    e = fbebx.Ebx(raw)
    x, nbox, arr = _arrays(raw, e)
    if nbox or e.boxed_off != e.string_off: raise ValueError("boxed values")
    order = sorted(arr, key=lambda a: a["off"])
    for i, a in enumerate(order):
        end = order[i + 1]["off"] - 4 if i + 1 < len(order) else e.string_off
        if a["cnt"]:
            a["esz"] = (end - a["off"]) // a["cnt"]
            for al in (16, 8, 4, 2, 1):
                if a["esz"] % al == 0 and a["off"] % al == 0: break
            a["al"] = min(al, 16)
        else:
            a["esz"], a["al"] = 0, 4
        a["ptr"] = any(a["off"] <= p < a["off"] + a["cnt"] * a["esz"] for p in e.pointers)
        if any(a["off"] <= r < a["off"] + a["cnt"] * a["esz"] for r in e.resrefs + e.import_offs):
            raise ValueError("resource reference or import in an array")
    return e, x, order


def _align(v, a): return (v + a - 1) // a * a


def rebuild(raw, counts):
    """raw with the arrays at these offsets (old data offsets) cut to these counts (only shorter)"""
    raw = bytes(raw)
    e, x, order = info(raw)
    B = e.base
    if not order: return raw
    # new places: the first array keeps its place, the others follow
    moved = {}
    pos = order[0]["off"]
    for i, a in enumerate(order):
        c = counts.get(a["off"], a["cnt"])
        if c > a["cnt"]: raise ValueError(f"array at {a['off']:#x}: {c} > {a['cnt']}")
        if i: pos = _align(pos + 4, a["al"])
        a["new"], a["ncnt"] = pos, c
        pos += c * a["esz"]
    new_str = _align(pos, 16)
    d_str = new_str - e.string_off
    old_end = e.dend - B                                   # payload end (strings end)

    def where(o):
        """an old payload offset -> the new one (None: in a dropped part of an array)"""
        if o < order[0]["off"] - 4: return o
        if o >= e.string_off: return o + d_str
        for a in order:
            if a["off"] - 4 <= o < a["off"]: return a["new"] - (a["off"] - o)
            if o == a["off"]: return a["new"]              # array start (pointer to the array), kept even if emptied
            if a["off"] <= o < a["off"] + a["cnt"] * a["esz"]:
                k = o - a["off"]
                return a["new"] + k if k < a["ncnt"] * a["esz"] else None
        return None                                        # padding between arrays

    p = bytearray(raw[B:B + order[0]["off"] - 4])          # instances (and what precedes the first count)
    p += bytes(new_str - len(p))
    for a in order:
        struct.pack_into("<I", p, a["new"] - 4, a["ncnt"])
        n = a["ncnt"] * a["esz"]
        p[a["new"]:a["new"] + n] = raw[B + a["off"]:B + a["off"] + n]
    p += raw[B + e.string_off:B + old_end]
    # pointers: the field and its target may both move
    newptrs = []
    for f in e.pointers:
        nf = where(f)
        if nf is None: continue                            # in a dropped element
        rel, = struct.unpack_from("<i", raw, B + f)
        t = where(f + rel)
        if t is None: raise ValueError(f"pointer at {f:#x} to {f + rel:#x}: target dropped")
        struct.pack_into("<i", p, nf, t - nf)
        newptrs.append(nf)
    # sections after the payload: EFIX (pointer list and the three region offsets), EBXX
    out = bytearray(raw[:B]) + p
    out += raw[e.dend:e.efix]
    efix = bytearray(raw[e.efix:x])
    r = 8 + 16
    def skip(sz):
        nonlocal r; n, = struct.unpack_from("<I", efix, r); r += 4 + n * sz
    skip(16); skip(4); r += 4; skip(4)
    n, = struct.unpack_from("<I", efix, r)
    if n != len(e.pointers): raise ValueError("EFIX pointer list")
    newlist = struct.pack("<I", len(newptrs)) + b"".join(struct.pack("<I", q) for q in newptrs)
    efix[r:r + 4 + 4 * n] = newlist
    tail = e.efix_end - e.efix - 12 + (len(newlist) - 4 - 4 * n)
    struct.pack_into("<III", efix, tail, e.array_off, new_str + (e.boxed_off - e.string_off), new_str)
    struct.pack_into("<I", efix, 4, struct.unpack_from("<I", raw, e.efix + 4)[0] + len(efix) - (x - e.efix))
    out += efix
    ebxx = bytearray(raw[x:])
    for a in order:
        struct.pack_into("<II", ebxx, a["at"] - x, a["new"], a["ncnt"])
    out += ebxx
    struct.pack_into("<I", out, 4, len(out) - 8)
    struct.pack_into("<I", out, 16, B + len(p) - 20)
    fbebx.Ebx(bytes(out))                                  # parses
    return bytes(out)


def empty_data_arrays(raw):
    """every array that holds no pointer cut to 0 elements (lists of instances are kept)"""
    e, x, order = info(raw)
    return rebuild(raw, {a["off"]: 0 for a in order if not a["ptr"]})


if __name__ == "__main__":
    import sys
    for f in sys.argv[1:]:
        d = open(f, "rb").read()
        assert rebuild(d, {}) == d, f
        print(f, "ok", len(d), "->", len(empty_data_arrays(d)))
