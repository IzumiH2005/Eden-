# Vigie as the driver computes it: the same detector, cut into the GPU stages of patch 0011, with the GPU's number
# formats (half floats in the images, fixed point in the per-tile sums) and the host side that reads the tiles back.
# It is compared with vigielab.Vigie on the lab sequences (python3 vigieport.py).
#
# Stages, per present:
#   S1  downsample the presented image (D x D boxes) into the staging layer, luma in alpha, plus luma at 1/2 and 1/4;
#       largest |luma change| against the newest kept layer (duplicate test)
#   S2  commit: a duplicate leaves the history as it is; otherwise the staging layer becomes the newest one
#   S3  global shift newest vs previous, coarse to fine (1/4: +-4, 1/2 and 1/1: +-1)
#   S4  3x3 min / max of the newest layer
#   S5  per block of B (the layer before the newest), the vector to A (before B) and to C (newest), +-R around the
#       global shift
#   S6  per pixel of B: range violation against A and C through the block vectors, margin, per-tile sums
#   host: clusters of tiles -> events -> flicker energy of the present
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vigielab as V

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)
DUP = 0.002          # S1/S2: largest luma change below this = same image presented again
R0, R = 4, 3         # S3 coarse search radius, S5 block search radius
BS = 4               # S5 block size (low-res pixels)
TILE = 8             # S6 tile size (low-res pixels)
DELTA = 0.02         # S6: margin above this enters the tile sums
FIX = 4096.0         # S6: fixed point scale of the sums (atomics on 32-bit integers)
PEAK = 0.05          # host: an event counts when its strongest pixel exceeds this
M0 = 10.0            # host: an event weighs min(1, (dark mass + C_POS * bright mass) / M0)
C_POS = 0.25

def f16(x): return np.asarray(x, np.float32).astype(np.float16).astype(np.float32)

def down2(a):
    h, w = a.shape[0] // 2, a.shape[1] // 2
    return a[:2 * h, :2 * w].reshape(h, 2, w, 2).mean((1, 3), dtype=np.float32)

def clamp_idx(n, i): return np.clip(i, 0, n - 1)

def mad(a, b, gy, gx):
    """mean |b(x) - a(x - g)| over the overlap, + 1e-4 |g| (S3)."""
    h, w = a.shape
    if abs(gy) >= h // 2 or abs(gx) >= w // 2: return np.float32(1e9)
    bb = b[max(gy, 0):h + min(gy, 0), max(gx, 0):w + min(gx, 0)]
    aa = a[max(-gy, 0):h + min(-gy, 0), max(-gx, 0):w + min(-gx, 0)]
    return np.float32(np.abs(bb - aa).sum(dtype=np.float32) / np.float32(bb.size)) + np.float32(1e-4 * (abs(gy) + abs(gx)))

def search(a, b, cy, cx, r):
    best = (np.float32(1e9), cy, cx)
    for gy in range(cy - r, cy + r + 1):
        for gx in range(cx - r, cx + r + 1):
            d = mad(a, b, gy, gx)
            if d < best[0]: best = (d, gy, gx)
    return best[1], best[2]

def lookup(img, yy, xx, v):
    h, w = img.shape[:2]
    return img[clamp_idx(h, yy - v[..., 0]), clamp_idx(w, xx - v[..., 1])]

def block_vectors(lb, la, g):
    """S5: vector (around g) minimising the block sum |lb(x) - la(x - v)| + 1e-3 |v - g|."""
    h, w = lb.shape; bh, bw = -(-h // BS), -(-w // BS)
    yy, xx = np.mgrid[0:h, 0:w]
    best = np.full((bh, bw), np.inf, np.float32); Vv = np.zeros((bh, bw, 2), np.int32)
    for dy in range(-R, R + 1):
        for dx in range(-R, R + 1):
            v = np.array([g[0] + dy, g[1] + dx])
            e = np.abs(lb - la[clamp_idx(h, yy - v[0]), clamp_idx(w, xx - v[1])])
            p = np.zeros((bh * BS, bw * BS), np.float32); p[:h, :w] = e
            c = p.reshape(bh, BS, bw, BS).sum((1, 3), dtype=np.float32) + np.float32(1e-3 * (abs(dy) + abs(dx)))
            m = c < best; best[m] = c[m]; Vv[m] = v
    return Vv

def side(B, lo, hi, Vv):
    """S6, one side: over the 9 vectors of the pixel's block and its neighbours, the one whose displaced range
    B violates least. Returns signed violation, lo, hi."""
    h, w = B.shape[:2]; bh, bw = Vv.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]; by, bx = yy // BS, xx // BS
    bestd = np.full((h, w), np.inf, np.float32)
    out = np.zeros_like(B); olo = np.zeros_like(B); ohi = np.zeros_like(B)
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            vb = Vv[clamp_idx(bh, by + oy), clamp_idx(bw, bx + ox)]
            l = lookup(lo, yy, xx, vb); u = lookup(hi, yy, xx, vb)
            vi = np.where(B > u, B - u, np.where(B < l, B - l, np.float32(0)))
            d = np.abs(vi).sum(-1, dtype=np.float32)
            m = d < bestd
            bestd[m] = d[m]; out[m] = vi[m]; olo[m] = l[m]; ohi[m] = u[m]
    return out, olo, ohi

def minmax3(L):
    P = np.pad(L, ((1, 1), (1, 1), (0, 0)), mode='edge'); h, w = L.shape[:2]
    lo = L.copy(); hi = L.copy()
    for dy in range(3):
        for dx in range(3):
            v = P[dy:dy + h, dx:dx + w]; lo = np.minimum(lo, v); hi = np.maximum(hi, v)
    return lo, hi

class GpuVigie:
    """Device side (S1..S6) and host side (events, energy) of the driver's Vigie."""
    def __init__(self, D=2):
        self.D = D
        self.hist = []      # kept layers: dict(L rgb, l luma, l2, l4, lo, hi, g = shift from the previous kept layer)
        self.tiles = {}     # present index of B -> (peak, mass+, mass-) per tile, as the host reads them back
        self.newest_p = None
        self.ids = []       # present index of each kept layer
    def step(self, p, img):
        # S1
        L = V.lowres(img.astype(np.float32), self.D).astype(np.float32)
        l = (L @ LUMA).astype(np.float32)
        L16, l16 = f16(L), f16(l)
        l2 = f16(down2(l)); l4 = f16(down2(down2(l)))
        if self.hist:
            if np.abs(l16 - self.hist[-1]['l']).max() < DUP: return     # S2: duplicate
        # S2 + S3
        g = (0, 0)
        if self.hist:
            P = self.hist[-1]
            gy, gx = search(P['l4'], l4, 0, 0, R0)
            gy, gx = search(P['l2'], l2, 2 * gy, 2 * gx, 1)
            g = search(P['l'], l16, 2 * gy, 2 * gx, 1)
        lo, hi = minmax3(L16)                                             # S4
        self.hist.append(dict(L=L16, l=l16, lo=lo, hi=hi, g=g, l2=l2, l4=l4)); self.hist = self.hist[-3:]
        self.ids.append(p); self.ids = self.ids[-3:]
        if len(self.hist) < 3: return
        A, B, C = self.hist
        gB, gC = B['g'], C['g']
        # S5: B(x) ~ A(x - gB) ~ C(x + gC)
        VA = block_vectors(B['l'], A['l'], gB)
        VC = block_vectors(B['l'], C['l'], (-gC[0], -gC[1]))
        # S6
        vA, loA, hiA = side(B['L'], A['lo'], A['hi'], VA)
        vC, loC, hiC = side(B['L'], C['lo'], C['hi'], VC)
        same = (np.sign(vA) == np.sign(vC)) & (vA != 0)
        mn = np.minimum(np.abs(vA), np.abs(vC))
        score = np.where(same, mn, 0).sum(-1, dtype=np.float32) / 3
        sg = np.where(same, np.sign(vA) * mn, 0).sum(-1, dtype=np.float32)
        dAC = np.maximum(0, np.maximum(loA - hiC, loC - hiA)).sum(-1, dtype=np.float32) / 3
        marg = score - dAC
        self.marg = marg; self.sg = sg
        h, w = marg.shape; th, tw = -(-h // TILE), -(-w // TILE)
        on = marg > DELTA
        q = np.where(on, np.floor(marg * FIX + 0.5), 0).astype(np.int64)
        pk = np.zeros((th * TILE, tw * TILE), np.float32); pk[:h, :w] = np.where(on, marg, 0)
        mp = np.zeros((th * TILE, tw * TILE), np.int64); mp[:h, :w] = np.where(sg > 0, q, 0)
        mneg = np.zeros((th * TILE, tw * TILE), np.int64); mneg[:h, :w] = np.where(sg > 0, 0, q)
        r = lambda a, f: f(a.reshape(th, TILE, tw, TILE), axis=(1, 3))
        self.tiles[self.ids[1]] = (r(pk, np.max), r(mp, np.sum) / FIX, r(mneg, np.sum) / FIX)

def events(tiles):
    """Host: 8-connected clusters of tiles holding any margin above DELTA -> (peak, mass+, mass-, tile mask)."""
    pk, mp, mn = tiles
    lab, n = V.label(pk > 0)
    out = []
    for i in range(1, n + 1):
        m = lab == i
        out.append((float(pk[m].max()), float(mp[m].sum()), float(mn[m].sum()), m))
    return out

def weight(e):
    return min(1.0, (e[2] + C_POS * e[1]) / M0) if e[0] > PEAK else 0.0

def energy(tiles):
    return sum(weight(e) for e in events(tiles))

if __name__ == '__main__':
    # Lab check: the GPU version against vigielab on the clean and faulty sequences
    import flicklab as F
    from runflick import CLEAN, FAULTY, seq
    import pickle, time
    out = {'clean': {}, 'faulty': []}
    t0 = time.time()
    for name in CLEAN:
        pres, _, _, _ = seq(name, False, 1)
        d = GpuVigie()
        for p, img in enumerate(pres): d.step(p, img)
        E = np.zeros(len(pres)); nev = 0
        for p, tl in d.tiles.items():
            ev = events(tl); E[p] = sum(weight(e) for e in ev); nev += sum(e[0] > PEAK for e in ev)
        out['clean'][name] = E
        print('clean %-10s events/100 %6.1f  E mean %.3f std %.3f' % (name, 100.0 * nev / len(pres), E.mean(), E.std()))
        sys.stdout.flush()
    det = {kd: [0, 0] for kd in F.FAULTS}; contrib = {kd: [] for kd in F.FAULTS}; fpE = []
    for si, name in enumerate(FAULTY):
        for seed in (11, 12):
            pres, clean, fids, flt = seq(name, True, seed + 10 * si)
            d = GpuVigie()
            for p, img in enumerate(pres): d.step(p, img)
            ev = {p: events(tl) for p, tl in d.tiles.items()}
            used = set()
            for i, ft in enumerate(flt):
                ps = [p for p, ids in enumerate(fids) if i in ids]
                if not ps: continue
                fpt = np.zeros((F.H // 16, F.W // 16), bool)
                for p in ps: fpt |= F.footprint(pres[p], clean[p], 16)
                if not fpt.any(): continue
                hit = False; e_sum = 0.0
                for p in range(ps[0] - 1, min(len(pres), ps[-1] + 3)):
                    for j, e in enumerate(ev.get(p, [])):
                        m = e[3][:fpt.shape[0], :fpt.shape[1]]
                        if (m & fpt[:m.shape[0], :m.shape[1]]).any():
                            used.add((p, j)); e_sum += weight(e); hit |= e[0] > PEAK
                det[ft.kind][0] += hit; det[ft.kind][1] += 1; contrib[ft.kind].append(e_sum)
            Ef = np.zeros(len(pres))
            for p, es in ev.items():
                Ef[p] = sum(weight(e) for j, e in enumerate(es) if (p, j) not in used)
            fpE.append(Ef)
            out['faulty'].append((name, seed + 10 * si, ev and {p: [(e[0], e[1], e[2]) for e in es] for p, es in ev.items()}))
    tot = sum(v[0] for v in det.values()), sum(v[1] for v in det.values())
    print('detect %d/%d   ' % tot + ' '.join('%s %d/%d' % (kd, v[0], v[1]) for kd, v in det.items()))
    print('E per glitch  ' + ' '.join('%s %.2f' % (kd, np.mean(v)) for kd, v in contrib.items() if v))
    print('E outside glitches in faulty runs: mean %.3f' % np.mean(np.concatenate(fpE)))
    out['contrib'] = contrib
    pickle.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache', 'vigie_energy.pkl'), 'wb'))
    print('%.0fs' % (time.time() - t0))
