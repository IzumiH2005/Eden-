# Runs the Vigie detector over clean sequences (false alarms) and faulty ones (detection per fault type).
#   python3 runvigie.py D2-r1-k1-d.05-s1-m1 [more configs...]
# Config fields: D<downsample> r<range radius> R<local search radius> B<block size> k<kappa> d<delta> s<spans> t<delta for span 2> m<min cluster px>
import sys, os, time, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flicklab as F, vigielab as V
from runflick import CLEAN, FAULTY, seq, N

T = 8          # lab pixels per scoring tile

def parse(cfg):
    a = dict(D=2, r=1, kappa=1.0, delta=0.05, spans=1, delta2=None, minpix=1, R=0, BS=8)
    for p in cfg.split('-'):
        if p[0] == 'D': a['D'] = int(p[1:])
        elif p[0] == 'r': a['r'] = int(p[1:])
        elif p[0] == 'k': a['kappa'] = float(p[1:])
        elif p[0] == 'd': a['delta'] = float(p[1:])
        elif p[0] == 's': a['spans'] = int(p[1:])
        elif p[0] == 't': a['delta2'] = float(p[1:])
        elif p[0] == 'm': a['minpix'] = int(p[1:])
        elif p[0] == 'R': a['R'] = int(p[1:])
        elif p[0] == 'B': a['BS'] = int(p[1:])
    return a

def flags_of(a, pres):
    d = V.Vigie(**a)
    for p, img in enumerate(pres): d.step(p, img)
    shape = V.lowres(pres[0], a['D']).shape[:2]
    return [d.out.get(p, np.zeros(shape, bool)) for p in range(len(pres))]

def run(cfg, names=None):
    a = parse(cfg)
    res = {'fp': {}, 'det': {k: [0, 0] for k in F.FAULTS}, 'fp_faulty': 0, 'n_faulty': 0, 'miss': []}
    for name in (names or CLEAN):
        pres, _, _, _ = seq(name, False, 1)
        fl = flags_of(a, pres)
        res['fp'][name] = 100.0 * sum(V.clusters(m) for m in fl) / len(pres)
    for si, name in enumerate(FAULTY):
        for seed in (11, 12):
            pres, clean, fids, flt = seq(name, True, seed + 10 * si)
            fl = flags_of(a, pres)
            tl = [V.to_tiles(m, a['D'], T) for m in fl]
            fp_mask = [np.zeros_like(tl[0]) for _ in pres]
            for i, ft in enumerate(flt):
                ps = [p for p, ids in enumerate(fids) if i in ids]
                if not ps: continue
                fpt = np.zeros_like(tl[0])
                for p in ps: fpt |= F.footprint(pres[p], clean[p], T)
                if not fpt.any(): continue
                lo, hi = ps[0], min(len(pres), ps[-1] + 3)
                hit = any((tl[p] & fpt).any() for p in range(lo, hi))
                res['det'][ft.kind][0] += hit; res['det'][ft.kind][1] += 1
                if not hit: res['miss'].append((name, seed + 10 * si, ft.kind, ps[0]))
                for p in range(max(0, lo - 1), hi): fp_mask[p] |= fpt
            for p in range(len(pres)):
                up = np.repeat(np.repeat(fp_mask[p], T // a['D'], 0), T // a['D'], 1)
                m = fl[p].copy(); m[:up.shape[0], :up.shape[1]] &= ~up
                res['fp_faulty'] += V.clusters(m)
            res['n_faulty'] += len(pres)
    return a, res

if __name__ == '__main__':
    for cfg in sys.argv[1:]:
        t0 = time.time()
        a, r = run(cfg)
        det = r['det']; tot = sum(v[0] for v in det.values()), sum(v[1] for v in det.values())
        print('%-30s detect %3d/%3d %5.1f%%  fp/100 clean %6.2f  in-faulty %6.2f  (%.0fs)' % (
            cfg, tot[0], tot[1], 100.0 * tot[0] / max(1, tot[1]),
            np.mean(list(r['fp'].values())), 100.0 * r['fp_faulty'] / max(1, r['n_faulty']), time.time() - t0))
        print('   det: ' + ' '.join('%s %d/%d' % (k, v[0], v[1]) for k, v in det.items()))
        print('   fp : ' + ' '.join('%s %.1f' % (k, v) for k, v in r['fp'].items()))
        if r['miss']: print('   miss: ' + ' '.join('%s/%d/%s@%d' % m for m in r['miss'][:12]))
        sys.stdout.flush()
