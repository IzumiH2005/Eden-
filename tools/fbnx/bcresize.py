"""Fit a PC texture into a Switch texture of another shape (e.g. hair: PC 1024x256, Switch 512x512 or 256x256).

The Switch header, chunk and its size stay as they are: each Switch level is made from the PC level of the same width,
stretched (or squeezed) vertically by nearest row. UVs are normalised, so the hair mesh maps the same.
- BC1 / BC3: done on the blocks, lossless: a target block takes the endpoints of the source block holding its rows and
  copies their index rows (the 4 rows of a target block always fall in one source block when stretching).
- BC7: decoded (Pillow), rows remapped, re-encoded in mode 6 (one subset, 7-bit endpoints + p-bit, 4-bit indices),
  endpoints from the principal axis, then refined by least squares.
"""
import numpy as np

import nxtex

FMT_BC1, FMT_BC3, FMT_BC7 = 55, 61, 66


class Skip(Exception): pass


def _rows(sh, th):
    """target pixel row -> source pixel row (nearest)"""
    return [min(sh - 1, y * sh // th) for y in range(th)]


def _blocks(lv, w, h, bpb):
    bw, bh = nxtex._ceil(w, 4), nxtex._ceil(h, 4)
    return np.frombuffer(lv, np.uint8)[:bw * bh * bpb].reshape(bh, bw, bpb)


def stretch_bc13(lv, sw, sh, th, bpb):
    """BC1 (8 bytes) or BC3 (16 bytes) level sw x sh -> sw x th"""
    src = _blocks(lv, sw, sh, bpb); bw = src.shape[1]; rows = _rows(sh, th)
    out = np.zeros((nxtex._ceil(th, 4), bw, bpb), np.uint8)
    for ty in range(out.shape[0]):
        rr = [rows[min(th - 1, 4 * ty + r)] for r in range(4)]
        sb = {r // 4 for r in rr}
        if len(sb) != 1: raise Skip(f"rows {rr} span source blocks")
        blk = src[next(iter(sb))].copy()
        c = 8 if bpb == 16 else 0   # colour part
        # colour indices: one byte per row
        ci = blk[:, c + 4:c + 8].copy()
        for r in range(4): blk[:, c + 4 + r] = ci[:, rr[r] % 4]
        if bpb == 16:   # BC3 alpha: 16 x 3 bits after the two endpoints, 12 bits per row
            a = np.zeros(bw, np.uint64)
            for i in range(6): a |= blk[:, 2 + i].astype(np.uint64) << np.uint64(8 * i)
            na = np.zeros(bw, np.uint64)
            for r in range(4):
                row = (a >> np.uint64(12 * (rr[r] % 4))) & np.uint64(0xFFF)
                na |= row << np.uint64(12 * r)
            for i in range(6): blk[:, 2 + i] = ((na >> np.uint64(8 * i)) & np.uint64(0xFF)).astype(np.uint8)
        out[ty] = blk
    return out.tobytes()


def decode_bc7(lv, w, h):
    from PIL import Image
    pw, ph = nxtex._ceil(w, 4) * 4, nxtex._ceil(h, 4) * 4
    im = Image.frombytes("RGBA", (pw, ph), bytes(lv[:pw * ph]), "bcn", 7)
    return np.asarray(im)[:h, :w].copy()


W4 = np.array([0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64], np.int32)


def _quant(e):
    """float endpoints (n, 4) -> (7-bit values (n, 4), p bit (n,)) closest after expansion"""
    best = None
    for p in (0, 1):
        q = np.clip(np.rint((e - p) / 2), 0, 127).astype(np.int32)
        err = ((q * 2 + p - e) ** 2).sum(1)
        if best is None: best = (q, np.full(len(e), p), err)
        else:
            m = err < best[2]; best[0][m] = q[m]; best[1][m] = p; best[2][m] = err[m]
    return best[0], best[1]


def _palette(q0, p0, q1, p1):
    e0 = (q0 * 2 + p0[:, None]); e1 = (q1 * 2 + p1[:, None])          # (n, 4) 8-bit
    return ((64 - W4)[None, :, None] * e0[:, None] + W4[None, :, None] * e1[:, None] + 32) >> 6   # (n, 16, 4)


def encode_bc7(px):
    """RGBA uint8 (h, w, 4), h and w multiples of 4 -> BC7 mode 6 blocks"""
    h, w, _ = px.shape
    b = px.reshape(h // 4, 4, w // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4).astype(np.float64)
    n = len(b); mean = b.mean(1); d = b - mean[:, None]
    cov = np.einsum("nki,nkj->nij", d, d)
    v = np.ones((n, 4)) / 2
    for _ in range(8):
        v = np.einsum("nij,nj->ni", cov, v); v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    t = np.einsum("nki,ni->nk", d, v)
    e0 = mean + t.min(1)[:, None] * v; e1 = mean + t.max(1)[:, None] * v
    flat = (np.abs(d).max(axis=(1, 2)) < 1e-9)
    e0[flat] = mean[flat]; e1[flat] = mean[flat]
    bi = None
    for it in range(3):
        q0, p0 = _quant(np.clip(e0, 0, 255)); q1, p1 = _quant(np.clip(e1, 0, 255))
        pal = _palette(q0, p0, q1, p1)
        err = ((b[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(3)       # (n, 16 px, 16 idx)
        idx = err.argmin(2); tot = np.take_along_axis(err, idx[:, :, None], 2).sum((1, 2))
        if bi is None or True:
            if bi is None: bi = (q0, p0, q1, p1, idx, tot)
            else:
                m = tot < bi[5]
                for k, val in enumerate((q0, p0, q1, p1, idx, tot)): bi[k][m] = val[m]
        if it == 2: break
        # least squares on the endpoints for these indices
        wt = W4[idx] / 64.0; a = 1 - wt
        aa, ab, bb = (a * a).sum(1), (a * wt).sum(1), (wt * wt).sum(1)
        ax, bx = np.einsum("nk,nkc->nc", a, b), np.einsum("nk,nkc->nc", wt, b)
        det = aa * bb - ab * ab; ok = np.abs(det) > 1e-9
        ne0 = np.where(ok[:, None], (ax * bb[:, None] - bx * ab[:, None]) / np.where(ok, det, 1)[:, None], e0)
        ne1 = np.where(ok[:, None], (bx * aa[:, None] - ax * ab[:, None]) / np.where(ok, det, 1)[:, None], e1)
        e0, e1 = ne0, ne1
    q0, p0, q1, p1, idx, _ = bi
    q0, q1, p0, p1, idx = q0.copy(), q1.copy(), p0.copy(), p1.copy(), idx.copy()
    sw = idx[:, 0] >= 8        # the anchor (pixel 0) index has an implicit 0 top bit
    q0[sw], q1[sw] = q1[sw].copy(), q0[sw].copy(); p0[sw], p1[sw] = p1[sw].copy(), p0[sw].copy(); idx[sw] = 15 - idx[sw]
    lo = np.zeros(n, np.uint64); hi = np.zeros(n, np.uint64); pos = 0

    def put(val, bits):
        nonlocal lo, hi, pos
        val = val.astype(np.uint64) & np.uint64((1 << bits) - 1)
        if pos < 64:
            lo |= val << np.uint64(pos)
            if pos + bits > 64: hi |= val >> np.uint64(64 - pos)
        else: hi |= val << np.uint64(pos - 64)
        pos += bits
    put(np.full(n, 1 << 6), 7)
    for c in range(4): put(q0[:, c], 7); put(q1[:, c], 7)
    put(p0, 1); put(p1, 1)
    put(idx[:, 0], 3)
    for k in range(1, 16): put(idx[:, k], 4)
    assert pos == 128
    return np.stack([lo, hi], 1).astype("<u8").tobytes()


def stretch_bc7(lv, sw, sh, th):
    px = decode_bc7(lv, sw, sh)[_rows(sh, th)]
    pw, ph = nxtex._ceil(sw, 4) * 4, nxtex._ceil(th, 4) * 4
    pad = np.zeros((ph, pw, 4), np.uint8); pad[:th, :sw] = px
    pad[th:, :sw] = px[-1:]; pad[:, sw:] = pad[:, sw - 1:sw]    # edge copies in the unused part of the block
    return encode_bc7(pad)


def convert(pch, pcd, nx, bpb):
    """PC chunk -> Switch chunk when the two shapes differ (same format, PC at least as wide)"""
    f = pch["format"]
    if f not in (FMT_BC1, FMT_BC3, FMT_BC7): raise Skip(f"format {f}: no reshaping")
    if pch["w"] < nx["w"] or pch["w"] % nx["w"]: raise Skip(f"PC {pch['w']}x{pch['h']}, Switch {nx['w']}x{nx['h']}")
    k = (pch["w"] // nx["w"]).bit_length() - 1
    if k + nx["mips"] > pch["mips"]: raise Skip(f"PC {pch['mips']} mips, {k + nx['mips']} needed")
    src = nxtex.linear_levels(pcd, pch["w"], pch["h"], bpb, pch["mips"])
    levels = []
    for m in range(nx["mips"]):
        sw, sh = nxtex.level_dims(pch["w"], pch["h"], k + m); tw, th = nxtex.level_dims(nx["w"], nx["h"], m)
        if sw != tw: raise Skip(f"level {m}: PC width {sw}, Switch {tw}")
        if f == FMT_BC7: levels.append(stretch_bc7(src[k + m], sw, sh, th))
        else: levels.append(stretch_bc13(src[k + m], sw, sh, th, bpb))
    return nxtex.nx_chain(levels, nx["w"], nx["h"], bpb)


if __name__ == "__main__":   # self-test of the mode 6 encoder against Pillow's decoder
    rng = np.random.default_rng(1)
    yy, xx = np.mgrid[0:64, 0:64]
    img = np.stack([xx * 4, yy * 4, (xx + yy) * 2, 255 - xx * 2], 2).astype(np.float64)
    img = np.clip(img + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
    dec = decode_bc7(encode_bc7(img), 64, 64)
    mse = ((dec.astype(float) - img) ** 2).mean(); print(f"BC7 mode 6 PSNR {10 * np.log10(255 ** 2 / mse):.1f} dB")
