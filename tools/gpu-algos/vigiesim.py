# Vigie controller, simulated on the flicker energies the GPU detector measured (vigieport.py -> cache/vigie_energy.pkl).
#
# Background: per-frame energies of a clean sequence, drawn in contiguous blocks of 8 frames (keeps bursts of sparks).
# Faults: Poisson, rate lam per frame, each adding an energy drawn from the measured per-glitch energies.
# A remedy that works sets lam to 0 while it is on. Periods alternate in blocks of 8 frames, order A B B A
# (A = remedy off, B = on); the 2 frames after each switch are dropped (the detector looks one frame back).
# One A B B A quad gives one paired difference d = sum(A) - sum(B).
#
# python3 vigiesim.py            power / false alarms / decision time of the two tests, the trigger, the remedy search
import os, sys, pickle, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
D = pickle.load(open(os.path.join(HERE, 'cache', 'vigie_energy.pkl'), 'rb'))
CLEAN = {k: np.asarray(v, float) for k, v in D['clean'].items()}
GLITCH = np.concatenate([np.asarray(v, float) for v in D['contrib'].values()])
BLK, DROP, MAXQ = 8, 2, 400            # block length, frames dropped after a switch, quads before giving up

def background(rng, name, n):
    src = CLEAN[name]; out = np.empty(n)
    for i in range(0, n, BLK):
        s = rng.integers(0, len(src) - BLK); out[i:i + BLK] = src[s:s + BLK][:n - i]
    return out

def frames(rng, name, n, lam, on_mask, works):
    e = background(rng, name, n)
    k = rng.random(n) < lam
    if works: k &= ~on_mask
    e[k] += rng.choice(GLITCH, k.sum())
    return e

def quad_diffs(rng, name, lam, works, nq):
    pat = np.array([0, 1, 1, 0])                           # A B B A
    on = np.repeat(np.tile(pat, nq), BLK).astype(bool)
    e = frames(rng, name, len(on), lam, on, works)
    keep = np.tile(np.r_[np.zeros(DROP, bool), np.ones(BLK - DROP, bool)], 4 * nq)
    s = (e * keep).reshape(nq, 4, BLK).sum(2)
    return (s[:, 0] + s[:, 3]) - (s[:, 1] + s[:, 2])

LA, LB = np.log(0.8 / 0.5), np.log(0.2 / 0.5)
UP, DN = np.log(0.95 / 0.05), np.log(0.05 / 0.95)          # alpha = beta = 0.05

def sprt(d):
    """Sequential test on the signs of the paired differences: +1 effective, -1 no effect, 0 undecided; quads used."""
    llr = 0.0
    for i, x in enumerate(d):
        if x > 1e-9: llr += LA
        elif x < -1e-9: llr += LB
        else: continue
        if llr >= UP: return 1, i + 1
        if llr <= DN: return -1, i + 1
    return 0, len(d)

def wilcoxon(d, every=10, looks=8, alpha=0.05):
    """Signed-rank test at regular looks, Bonferroni, one-sided (normal approximation)."""
    from math import erf, sqrt
    z_crit = {0.05 / looks: None}
    a = alpha / looks
    # inverse normal for the one-sided level a, by bisection
    lo, hi = 0.0, 6.0
    for _ in range(60):
        m = (lo + hi) / 2
        if 0.5 * (1 - erf(m / sqrt(2))) > a: lo = m
        else: hi = m
    zc = hi
    for k in range(1, looks + 1):
        n = k * every
        if n > len(d): break
        x = d[:n]; x = x[np.abs(x) > 1e-9]
        if len(x) < 6: continue
        r = np.argsort(np.argsort(np.abs(x))) + 1.0
        w = r[x > 0].sum(); m = len(x) * (len(x) + 1) / 4; s = np.sqrt(len(x) * (len(x) + 1) * (2 * len(x) + 1) / 24)
        z = (w - m) / s
        if z > zc: return 1, n
    return -1, min(len(d), looks * every)

def run_tests(name, lam, works, trials=600, seed=1):
    rng = np.random.default_rng(seed)
    out = {'sprt': [], 'wilc': []}
    for _ in range(trials):
        d = quad_diffs(rng, name, lam, works, MAXQ)
        out['sprt'].append(sprt(d)); out['wilc'].append(wilcoxon(d))
    res = {}
    for k, v in out.items():
        v = np.array(v); eff = np.mean(v[:, 0] == 1); und = np.mean(v[:, 0] == 0)
        res[k] = (eff, und, np.median(v[:, 1]) * 4 * BLK / 60.0)    # seconds at 60 frames/s
    return res

def trigger_stats(threshold, seconds=600, trials=40, seed=2):
    """Share of time the 120-frame moving mean of E is above the threshold, clean and with faults."""
    rng = np.random.default_rng(seed); n = seconds * 60; rows = {}
    for name in ('walk', 'fast', 'walk_shake', 'walk_fx'):
        for lam in (0.0, 1 / 120, 1 / 30):
            above = []
            for _ in range(trials // 4):
                e = frames(rng, name, n, lam, np.zeros(n, bool), False)
                mm = np.convolve(e, np.ones(120) / 120, 'valid'); above.append(np.mean(mm > threshold))
            rows[(name, lam)] = np.mean(above)
    return rows

def search(name, lam, n_rem=6, trials=300, seed=3):
    """All remedies together, then each alone by rising cost; the first one that works wins.
    One random remedy (or none) is the real fix. Returns share found right, share 'outside the driver', time."""
    rng = np.random.default_rng(seed); right = wrong = outside = 0; t = []
    for _ in range(trials):
        fix = rng.integers(-1, n_rem)                  # -1: no remedy works (cause outside the driver)
        secs = 0.0
        r, q = sprt(quad_diffs(rng, name, lam, fix >= 0, MAXQ)); secs += q * 4 * BLK / 60
        if r != 1:
            outside += fix < 0; wrong += fix >= 0; t.append(secs); continue
        found = None
        for k in range(n_rem):
            r, q = sprt(quad_diffs(rng, name, lam, k == fix, MAXQ)); secs += q * 4 * BLK / 60
            if r == 1: found = k; break
        if found is None: found = 'all'
        right += (found == fix) or (found == 'all' and fix >= 0); wrong += not ((found == fix) or (found == 'all' and fix >= 0))
        t.append(secs)
    return right / trials, outside / trials, wrong / trials, np.median(t)

if __name__ == '__main__':
    print('Power and decision time (seconds at 60 fps): share decided "effective", undecided, median time')
    for name in ('walk', 'fast', 'walk_shake', 'walk_fx'):
        for lam in (1 / 8, 1 / 30, 1 / 120):
            r = run_tests(name, lam, True)
            print('%-10s lam 1/%-3d  works    SPRT %4.0f%% eff %3.0f%% undec %5.1fs   Wilcoxon %4.0f%% eff %5.1fs' %
                  (name, round(1 / lam), 100 * r['sprt'][0], 100 * r['sprt'][1], r['sprt'][2], 100 * r['wilc'][0], r['wilc'][2]))
        for lam in (0.0, 1 / 30):
            r = run_tests(name, lam, False)
            print('%-10s lam %-6s useless  SPRT false "effective" %4.1f%% (%5.1fs)   Wilcoxon %4.1f%%' %
                  (name, '0' if lam == 0 else '1/30', 100 * r['sprt'][0], r['sprt'][2], 100 * r['wilc'][0]))
        sys.stdout.flush()
    print('\nTrigger: share of time the 2 s moving mean of E is above the threshold')
    for th in (0.05, 0.1, 0.2, 0.35):
        rows = trigger_stats(th)
        print('threshold %.2f  ' % th + '  '.join('%s %s %.0f%%' % (n, '0' if l == 0 else '1/%d' % round(1 / l), 100 * v) for (n, l), v in rows.items()))
        sys.stdout.flush()
    print('\nRemedy search (6 remedies, a random one or none is the real fix)')
    for name in ('walk', 'walk_fx'):
        for lam in (1 / 30, 1 / 120):
            ok, out, bad, t = search(name, lam)
            print('%-8s lam 1/%-3d  right %3.0f%%  "outside the driver" right %3.0f%%  wrong %3.0f%%  median %5.1fs' %
                  (name, round(1 / lam), 100 * ok, 100 * out, 100 * bad, t))

# ---- second design, after the first run (resultats/sim.txt): signed-rank test for every step, longer budget, and a
# remedy is kept only when a second, independent test confirms it.
def wtest(rng, name, lam, works, every=10, looks=12):
    d = quad_diffs(rng, name, lam, works, every * looks)
    r, q = wilcoxon(d, every, looks)
    return r == 1, q * 4 * BLK / 60

def search2(name, lam, n_rem=6, trials=300, seed=4, confirm=True):
    rng = np.random.default_rng(seed); right = 0; t = []
    for _ in range(trials):
        fix = rng.integers(-1, n_rem); secs = 0.0
        ok, s = wtest(rng, name, lam, fix >= 0); secs += s
        if not ok:
            right += fix < 0; t.append(secs); continue
        found = 'all'
        for k in range(n_rem):
            ok, s = wtest(rng, name, lam, k == fix); secs += s
            if ok and confirm:
                ok, s = wtest(rng, name, lam, k == fix); secs += s
            if ok: found = k; break
        right += (found == fix) or (found == 'all' and fix >= 0); t.append(secs)
    return right / trials, np.median(t), np.percentile(t, 90)
