# Search of the two constants of the budgeted refresh: amax (forced refresh period of a tile) and the ratio between
# the error thresholds of the rates 0 / 1/4 / 1/2 / 1 (lam_mult), at a fixed budget.
import sys, numpy as np, scene as S, refcache as R
from remanence import Adaptive
sc = S.Scene(); kind = sys.argv[1]; budget = float(sys.argv[2]); amax = int(sys.argv[3]); lm = float(sys.argv[4])
m = Adaptive(sc, kind); m.budget = budget; m.amax = amax; m.lam_mult = lm
F0, N, SKIP = 10, 24, 8
m.start(F0); ps = []
for f in range(F0 + 1, F0 + 1 + N):
    o, info = m.frame(f)
    if f >= F0 + 1 + SKIP: ps.append(S.psnr(o, R.ref('base', sc, kind, f)))
print("%s budget %.3f amax %d lam_mult %.0f : %.2f dB" % (kind, budget, amax, lm, np.mean(ps)))
