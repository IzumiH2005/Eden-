import sys, numpy as np, scene as S, refcache as R
from remanence import Remanence, AgeDirected, AgeJitter, Adaptive
sc = S.Scene(); kind = sys.argv[1]; variants = sys.argv[2].split(',')
F0, N, SKIP = 10, 24, 8
def make(v):
    seq, sampler = 'bayer', 'catmull'
    if v.startswith('age'): cls = AgeDirected
    else: cls = Remanence
    if v.startswith('ad'):   # ad-<budget>-<c|n>
        _, b, c = v.split('-'); m = Adaptive(sc, kind); m.budget = float(b); m.correct = c == 'c'; return m
    if v.startswith('agej'):   # agej-<jitter>-<alpha>
        _, jit, al = v.split('-'); m = AgeJitter(sc, kind); m.jit = jit; m.alpha = float(al); return m
    if v.startswith('age2'):
        m = AgeDirected(sc, kind); m.per_block = 2; return m
    for part in v.split('-')[1:]:
        if part in ('bayer', 'raster', 'zig'): seq = part
        if part in ('bilinear', 'nearest', 'catmull'): sampler = part
    return cls(sc, kind, seq=seq, sampler=sampler)
ms = {v: make(v) for v in variants}
for m in ms.values(): m.start(F0)
res = {v: [] for v in ms}; resn = {v: [] for v in ms}; val = {v: [] for v in ms}; cost = {v: [] for v in ms}
for f in range(F0 + 1, F0 + 1 + N):
    ref = R.ref('base', sc, kind, f); nat = R.native('base', sc, kind, f)
    for v, m in ms.items():
        o, info = m.frame(f)
        if f >= F0 + 1 + SKIP:
            res[v].append(S.psnr(o, ref)); resn[v].append(S.psnr(o, nat)); val[v].append(info['valid']); cost[v].append(info.get('cost', 0.25 if not v.startswith('age2') else 0.5))
for v in ms:
    print("%-6s %-14s cout %.3f  vs ref %.2f dB   vs natif %.2f dB   historique valide %.0f%%" % (kind, v, np.mean(cost[v]), np.mean(res[v]), np.mean(resn[v]), 100 * np.mean(val[v])))
