# Runs flicker detectors over clean sequences (false alarms) and faulty ones (detection per fault type).
#   python3 runflick.py T16-full-mean-e.004-k1-d.03-l4 [more configs...]
# Config fields: T<tile> <full|rows4|grid> <mean|quad> e<eps> k<kappa> d<delta> l<lmax>
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flicklab as F

N = int(os.environ.get('NF', 72))
CLEAN = {
    'pan': dict(kind='pan'), 'walk': dict(kind='walk'), 'strafe': dict(kind='strafe'), 'fast': dict(kind='fast'),
    'cut': dict(kind='cut'), 'walk_jit': dict(kind='walk', jitter=True), 'fast_jit': dict(kind='fast', jitter=True),
    'walk_shake': dict(kind='walk', shake=0.4), 'walk_dup': dict(kind='walk', dup=True),
    'walk_fx': dict(kind='walk', sparks=True, flash=True, blink=True),
}
FAULTY = ['walk', 'fast', 'pan', 'strafe', 'walk_jit', 'walk_dup']

def parse(cfg):
    a = dict(T=16, samp='full', sig='mean', eps=0.004, kappa=1.0, delta=0.03, lmax=4)
    for p in cfg.split('-'):
        if p[0] == 'T': a['T'] = int(p[1:])
        elif p in ('full', 'rows4', 'grid'): a['samp'] = p
        elif p in ('mean', 'quad'): a['sig'] = p
        elif p[0] == 'e': a['eps'] = float(p[1:])
        elif p[0] == 'k': a['kappa'] = float(p[1:])
        elif p[0] == 'd': a['delta'] = float(p[1:])
        elif p[0] == 'l': a['lmax'] = int(p[1:])
    return a

_seq_cache = {}
def seq(name, faulty, seed):
    key = (name, faulty, seed)
    if key not in _seq_cache:
        spec = CLEAN[name]
        flt = F.make_faults(F.FAULTS, N, seed) if faulty else None
        pres, clean, fids = F.sequence(spec, N, flt, seed=seed)
        _seq_cache[key] = (pres, clean, fids, flt)
    return _seq_cache[key]

def run(cfg):
    a = parse(cfg)
    res = {'fp': {}, 'det': {k: [0, 0] for k in F.FAULTS}, 'fp_faulty': 0, 'n_faulty': 0}
    for name in CLEAN:
        pres, _, _, _ = seq(name, False, 1)
        d = F.Detector(**a); cl = 0
        for img in pres:
            cl += F.components(d.step(img))
        res['fp'][name] = 100.0 * cl / len(pres)
    for si, name in enumerate(FAULTY):
        for seed in (11, 12):
            pres, clean, fids, flt = seq(name, True, seed + 10 * si)
            d = F.Detector(**a)
            flags = [d.step(img) for img in pres]
            fp_mask = [np.zeros_like(flags[0]) for _ in pres]
            for i, ft in enumerate(flt):
                ps = [p for p, ids in enumerate(fids) if i in ids]
                if not ps: continue
                fpt = np.zeros_like(flags[0])
                for p in ps: fpt |= F.footprint(pres[p], clean[p], a['T'])
                if not fpt.any(): continue                 # not visible: not counted
                lo, hi = ps[0], min(len(pres), ps[-1] + a['lmax'] + 3)
                hit = any((flags[p] & fpt).any() for p in range(lo, hi))
                res['det'][ft.kind][0] += hit; res['det'][ft.kind][1] += 1
                for p in range(lo, hi): fp_mask[p] |= fpt
            for p in range(len(pres)):
                res['fp_faulty'] += F.components(flags[p] & ~fp_mask[p])
            res['n_faulty'] += len(pres)
    return a, res

if __name__ == '__main__':
    for cfg in sys.argv[1:]:
        a, r = run(cfg)
        det = r['det']; tot = sum(v[0] for v in det.values()), sum(v[1] for v in det.values())
        print('%-36s cost %.2f  detect %3d/%3d %5.1f%%  fp/100 clean %5.2f  in-faulty %5.2f' % (
            cfg, F.Detector(**a).cost(), tot[0], tot[1], 100.0 * tot[0] / max(1, tot[1]),
            np.mean(list(r['fp'].values())), 100.0 * r['fp_faulty'] / max(1, r['n_faulty'])))
        print('   det: ' + ' '.join('%s %d/%d' % (k, v[0], v[1]) for k, v in det.items()))
        print('   fp : ' + ' '.join('%s %.1f' % (k, v) for k, v in r['fp'].items()))
        sys.stdout.flush()
