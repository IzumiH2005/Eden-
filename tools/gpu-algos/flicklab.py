# Flicker lab ("Vigie"): what a driver can see of a drawing bug is the image it is asked to present.
# Faults a GPU or driver bug produces (a draw that reads zeros for one frame, compressed blocks decoded
# with the wrong metadata, a region read from stale memory, a present that shows a half-finished image,
# vertex explosions...) are injected into rendered sequences that also hold legitimate fast changes
# (camera motion and cuts, subpixel jitter, camera shake, sparks, flashes, blinking UI, duplicated
# presents). A detector that only sees the presented images must flag the first and not the second.
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scene as S
W, H = S.W, S.H
SC = S.Scene()
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, 'cache')
os.makedirs(CACHE, exist_ok=True)

def halton(i, b):
    f, r = 1.0, 0.0
    while i > 0:
        f /= b; r += f * (i % b); i //= b
    return r

def cam_at(kind, f, shake):
    if kind == 'cut':                       # hard camera cut half way
        C, R = S.path('walk', f) if f < 48 else S.path('pan', f + 100)
    else:
        C, R = S.path(kind, f)
    if shake:                               # camera shake: yaw alternates every frame
        R = S.rot_y(np.radians(shake * (1 if f % 2 else -1))) @ R
    return C, R

def render(kind, f, jitter=False, shake=0.0):
    p = os.path.join(CACHE, 'fl_%s_%d_%g_%03d.npz' % (kind, int(jitter), shake, f))
    if os.path.exists(p):
        z = np.load(p); return z['img'].astype(np.float64), z['oid'].astype(np.int64)
    ox, oy = (halton(f + 1, 2), halton(f + 1, 3)) if jitter else (0.5, 0.5)
    img, g = S.render_full(SC, cam_at(kind, f, shake), f, ox, oy)
    np.savez(p, img=img.astype(np.float32), oid=g['oid'].astype(np.int8))
    return img, g['oid']

YY, XX = np.mgrid[0:H, 0:W]

# ---------------------------------------------------------------- legitimate fast changes
def add_sparks(img, rng, state):
    """Short-lived bright particles (1-2 frames), like sparks or muzzle flashes."""
    alive = [s for s in state if s[3] > 0]
    for _ in range(6):
        alive.append([rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.5, 3.0), rng.integers(1, 3)])
    out = img.copy()
    for s in alive:
        x, y, r, _ = s
        g = np.exp(-((XX - x) ** 2 + (YY - y) ** 2) / (2 * r * r))[..., None]
        out = out + g * np.array([1.0, 0.9, 0.6])
        s[3] -= 1
    state[:] = alive
    return np.clip(out, 0, 1)

def add_blink(img, f):
    """UI element blinking every 15 frames."""
    if (f // 15) % 2 == 0: return img
    out = img.copy()
    m = (YY >= 12) & (YY < 26) & (XX >= 16) & (XX < 96)
    out[m] = np.where(((XX[m] // 3) % 2 == 0)[:, None], 1.0, 0.15)
    return out

def add_flash(img):
    return np.clip(img * 1.35 + 0.12, 0, 1)

# ---------------------------------------------------------------- faults
FAULTS = ['obj_black', 'obj_wrong', 'blocks', 'stale', 'tear', 'alt', 'spike', 'nan', 'shimmer']
DUR = {'alt': 8, 'shimmer': 12}             # in rendered frames, others last one frame

def pick_object(oid, rng, min_area=400):
    ids, cnt = np.unique(oid, return_counts=True)
    ok = [(i, c) for i, c in zip(ids, cnt) if i >= 1 and c >= min_area]
    if not ok: ok = [(i, c) for i, c in zip(ids, cnt) if i >= 0 and c >= min_area]
    if not ok: return None
    return ok[rng.integers(len(ok))][0]

def rect(rng, wmin, wmax, hmin, hmax):
    w = rng.integers(wmin, wmax); h = rng.integers(hmin, hmax)
    x = rng.integers(0, W - w); y = rng.integers(0, H - h)
    return (YY >= y) & (YY < y + h) & (XX >= x) & (XX < x + w)

class Fault:
    def __init__(self, kind, f0, rng):
        self.kind, self.f0, self.rng = kind, f0, rng
        self.f1 = f0 + DUR.get(kind, 1)          # exclusive
        self.p = {}
    def active(self, f):
        if not (self.f0 <= f < self.f1): return False
        return self.kind != 'alt' or (f - self.f0) % 2 == 0
    def apply(self, f, img, oid, hist):
        """hist(k) gives the clean rendered frame k (for stale memory)."""
        rng, p, k = self.rng, self.p, self.kind
        if k in ('obj_black', 'obj_wrong', 'alt', 'nan', 'shimmer', 'spike') and 'obj' not in p:
            p['obj'] = pick_object(oid, rng)
            p['col'] = rng.uniform(0, 1, 3)
        out = img.copy()
        if k in ('obj_black', 'alt'):
            if p['obj'] is None: return out
            out[oid == p['obj']] = 0.0
        elif k == 'obj_wrong':                    # texture read from the wrong place: shifted content
            if p['obj'] is None: return out
            m = oid == p['obj']
            sh = np.roll(np.roll(img, 37, 0), 53, 1)
            out[m] = sh[m] * 0.6 + p['col'] * 0.4
        elif k == 'blocks':                       # compressed blocks decoded with wrong metadata
            if 'm' not in p:
                p['m'] = rect(rng, 64, 200, 40, 140)
            bx, by = XX // 8, YY // 8
            key = (by * 97 + bx * 31 + f * 13) % 101
            sel = p['m'] & (key < 55)
            val = np.where((key % 3 == 0)[..., None], 0.0,
                           np.stack([(key * 7 % 11) / 10, (key * 5 % 13) / 12, (key * 3 % 7) / 6], -1))
            out[sel] = val[sel]
        elif k == 'stale':                        # region read from memory last written long ago
            if 'm' not in p: p['m'] = rect(rng, 60, 220, 40, 150)
            out[p['m']] = hist(max(0, f - 20))[p['m']]
        elif k == 'tear':                         # present shows an image the GPU had not finished
            if 'y' not in p: p['y'] = rng.integers(int(0.3 * H), int(0.8 * H))
            out[YY >= p['y']] = hist(max(0, f - 3))[YY >= p['y']]
        elif k == 'spike':                        # vertex explosion: long thin triangles
            if 'tri' not in p:
                ys, xs = np.nonzero(oid == p['obj']) if p['obj'] is not None else (np.array([H // 2]), np.array([W // 2]))
                cx, cy = xs.mean(), ys.mean()
                p['tri'] = [(cx, cy, rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.5, 4)) for _ in range(4)]
            for cx, cy, ex, ey, wdt in p['tri']:
                dx, dy = ex - cx, ey - cy; L = np.hypot(dx, dy) + 1e-6
                t = np.clip(((XX - cx) * dx + (YY - cy) * dy) / (L * L), 0, 1)
                dist = np.abs((XX - cx) * dy - (YY - cy) * dx) / L
                m = dist < wdt * (1 - t) + 0.5
                out[m] = p['col']
        elif k == 'nan':                          # sparse NaN/Inf pixels exported as black
            if p['obj'] is None: return out
            m = (oid == p['obj']) & (rng.random((H, W)) < 0.007)
            out[m] = 0.0
        elif k == 'shimmer':                      # z-fighting with a darker coplanar surface
            if p['obj'] is None: return out
            m = (oid == p['obj']) & (rng.random((H, W)) < 0.4)
            out[m] = out[m] * 0.55
        return out

# ---------------------------------------------------------------- sequences
def sequence(spec, n=72, faults=None, seed=1):
    """Returns presented frames, clean presented frames, and per-present fault ids.
    spec: dict(kind, jitter, shake, dup, sparks, flash, blink)."""
    rng = np.random.default_rng(seed)
    kind = spec.get('kind', 'walk')
    clean_r = {}
    def hist(k):
        if k not in clean_r: clean_r[k] = render(kind, k, spec.get('jitter', False), spec.get('shake', 0.0))
        return clean_r[k][0]
    sp_state = []
    flashes = set(np.nonzero(rng.random(n) < 0.04)[0]) if spec.get('flash') else set()
    pres, clean, fids, oids = [], [], [], []
    for f in range(n):
        img, oid = render(kind, f, spec.get('jitter', False), spec.get('shake', 0.0))
        clean_r[f] = (img, oid)
        if spec.get('sparks'): img = add_sparks(img, rng, sp_state)
        if spec.get('blink'): img = add_blink(img, f)
        if f in flashes: img = add_flash(img)
        c = img; act = []
        for i, ft in enumerate(faults or []):
            if ft.active(f):
                img = ft.apply(f, img, oid, hist); act.append(i)
        for _ in range(2 if spec.get('dup') else 1):
            pres.append(img); clean.append(c); fids.append(act); oids.append(oid)
    return pres, clean, fids

def make_faults(kinds, n, seed, spacing=7, start=8):
    rng = np.random.default_rng(seed)
    out, f = [], start + int(rng.integers(0, 3))
    i = seed % len(kinds)                        # each seed starts the cycle on another fault kind
    while f + DUR.get(kinds[i % len(kinds)], 1) < n - 3:
        k = kinds[i % len(kinds)]
        out.append(Fault(k, f, np.random.default_rng(seed * 1000 + i)))
        f += DUR.get(k, 1) + spacing + int(rng.integers(0, 4)); i += 1
    return out

# ---------------------------------------------------------------- detector
def tile_view(img, T):
    th, tw = H // T, W // T
    return img[:th * T, :tw * T].reshape(th, T, tw, T, -1)

def signature(img, T, samp='full', sig='mean'):
    """Per-tile signature from the pixels the shader would read."""
    v = tile_view(img, T)                                   # th, T, tw, T, 3
    if samp == 'rows4':
        v = v[:, 1::4]
    elif samp == 'grid':                                    # bilinear fetch at the centre of each 4x4 cell
        v = v.reshape(v.shape[0], T // 4, 4, v.shape[2], T // 4, 4, 3)[:, :, 1:3, :, :, 1:3].mean((2, 5))
    if sig == 'mean':
        return v.mean((1, 3))
    if sig == 'quad':
        th, a, tw, b, c = v.shape
        q = v.reshape(th, 2, a // 2, tw, 2, b // 2, c).mean((2, 5))   # th, 2, tw, 2, 3
        return q.transpose(0, 2, 1, 3, 4).reshape(th, tw, 12)
    raise ValueError(sig)

def dist(a, b, sig):
    d = np.abs(a - b)
    if sig == 'quad':
        return d.reshape(d.shape[:-1] + (4, 3)).mean(-1).max(-1)
    return d.mean(-1)

class Detector:
    """Per tile, keeps the last two distinct signatures P2, P1 and how many presents P1 has lasted.
    A tile whose content left P2 for P1 and came back near P2 within lmax presents, with an excursion
    larger than kappa times the net change plus delta, is flagged."""
    def __init__(self, T=16, samp='full', sig='mean', eps=0.004, kappa=1.0, delta=0.03, lmax=4):
        self.T, self.samp, self.sig = T, samp, sig
        self.eps, self.kappa, self.delta, self.lmax = eps, kappa, delta, lmax
        self.P1 = self.P2 = None
    def step(self, img):
        s = signature(img, self.T, self.samp, self.sig)
        if self.P1 is None:
            self.P1 = s.copy(); self.P2 = s.copy(); self.n1 = np.full(s.shape[:2], 99); self.v2 = np.zeros(s.shape[:2], bool)
            return np.zeros(s.shape[:2], bool)
        d1c = dist(self.P1, s, self.sig)
        ch = d1c > self.eps
        d21 = dist(self.P2, self.P1, self.sig); d2c = dist(self.P2, s, self.sig)
        flag = ch & self.v2 & (self.n1 <= self.lmax) & (np.minimum(d21, d1c) > self.kappa * d2c + self.delta)
        self.P2[ch] = self.P1[ch]; self.P1[ch] = s[ch]
        self.v2 |= ch
        self.n1 = np.where(ch, 1, np.minimum(self.n1 + 1, 99))
        return flag
    def cost(self):
        return {'full': 1.0, 'rows4': 0.25, 'grid': 0.25}[self.samp]

def components(m):
    """Number of 4-connected clusters of flagged tiles."""
    m = m.copy(); n = 0
    th, tw = m.shape
    for y0, x0 in zip(*np.nonzero(m)):
        if not m[y0, x0]: continue
        n += 1; st = [(y0, x0)]; m[y0, x0] = False
        while st:
            y, x = st.pop()
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < th and 0 <= xx < tw and m[yy, xx]:
                    m[yy, xx] = False; st.append((yy, xx))
    return n

def footprint(img, clean, T, thr=0.08):
    """Tiles a fault visibly touched: any pixel changed by more than thr (mean over rgb)."""
    d = np.abs(img - clean).mean(-1) > thr
    return tile_view(d[..., None].astype(np.float64), T).max((1, 3, 4)) > 0
