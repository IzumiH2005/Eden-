import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vrslab import *
sc = S.Scene(); kind = sys.argv[1]; methods = sys.argv[2].split(',')
GAM = float(os.environ.get('GAM', 2.0))
F0, N, SKIP = 10, int(os.environ.get('NF', 24)), 8
class M:
    def __init__(s, name):
        s.name = name; p = name.split('-'); s.kind = p[0]; s.args = p[1:]
        s.prev = None; s.prev2 = None; s.prate = np.zeros((TH, TW), int); s.Ehist = None
    def choose(s, native):
        k, a = s.kind, s.args
        if k == 'u': return np.full((TH, TW), {'11': 0, '21': 1, '12': 2, '22': 3}[a[0]])
        if k == 'orc':  E = estimate(native, np.zeros((TH, TW), int), *((0.5, 1.1) if 'x' in a else (0.0, 1.0)))
        else:           E = estimate(s.prev, s.prate, *((0.5, 1.1) if 'x' in a else (0.0, 1.0)))
        if 'g' in a and s.prev2 is not None:          # constant-velocity prediction of the global image motion
            sx, sy = global_shift(tile_luma(s.prev), tile_luma(s.prev2)); E = shift_map(E, sx, sy)
        if 'd' in a: E = dilate(E)
        if 'h' in a:                                   # temporal hold: error decays slowly instead of vanishing
            s.Ehist = E if s.Ehist is None else np.maximum(E, 0.5 * s.Ehist); E = s.Ehist
        if a[0] == 't': return pick_thresh(E, float(a[1]), s.prev if k != 'orc' else native)
        if 'l' in a:                                   # closed loop: one multiplicative step of lambda per frame
            B = float(a[0]); s.lam = getattr(s, 'lam', 1e-3)
            ch = np.argmin(E + s.lam * NOM, -1); c = NOM[ch].mean()
            s.lam *= np.exp(GAM * (c - B) / B); s.lamhist = getattr(s, 'lamhist', []) + [c]
            return ch
        return pick_budget(E, float(a[0]))
ms = [M(n) for n in methods]
st = {m.name: dict(ref=[], nat=[], cost=[], p99=[]) for m in ms}
nat0, _ = S.render_full(sc, S.path(kind, F0), F0)
for m in ms: m.prev = nat0
for f in range(F0 + 1, F0 + 1 + N):
    cam = S.path(kind, f)
    g = S.geometry(sc, cam, f, XX + 0.5, YY + 0.5)
    nat = R.native('base', sc, kind, f).astype(np.float64); ref = R.ref('base', sc, kind, f)
    imgs, tcost = [], []
    for (rx, ry) in RATES:
        im, inv = coarse(sc, cam, f, g, rx, ry, nat); imgs.append(im); tcost.append(tile_sum(inv))
    for m in ms:
        r = m.choose(nat); ru = up(r)
        out = np.choose(ru[..., None], imgs) if False else np.select([ (ru == i)[..., None] for i in range(4)], imgs)
        cost = sum((tcost[i] * (r == i)).sum() for i in range(4)) / (H * W)
        flips = np.mean(r != m.prate); m.prev2, m.prev, m.prate = m.prev, out, r
        if f >= F0 + 1 + SKIP:
            d = st[m.name]; d['ref'].append(S.psnr(out, ref)); d['nat'].append(S.psnr(out, nat)); d['cost'].append(cost); d.setdefault('flip', []).append(flips)
            tm = tile_sum(((out - ref) ** 2).mean(-1)) / NPT
            d['p99'].append(-10 * np.log10(np.percentile(tm, 99)))
for m in ms:
    if hasattr(m, 'lamhist'): print(m.name, 'cout nominal par image', ' '.join('%.2f' % c for c in m.lamhist))
    d = st[m.name]
    print("%-6s %-14s cout %.3f  vs ref %.2f dB  vs natif %.2f dB  pire tuile(p99) %.2f dB  changements de taux %.1f%%" % (kind, m.name, np.mean(d['cost']), np.mean(d['ref']), np.mean(d['nat']), np.mean(d['p99']), 100 * np.mean(d['flip'])))
