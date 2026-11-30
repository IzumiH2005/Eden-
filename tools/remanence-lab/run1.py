import numpy as np, scene as S, sys
from remanence import Remanence, halfres
sc = S.Scene()
kinds = sys.argv[1:] or ['pan', 'walk', 'strafe', 'fast']
F0, N, SKIP = 10, 24, 8
for kind in kinds:
    methods = {'rem_exact': Remanence(sc, kind), 'rem_sans_mouv': Remanence(sc, kind, motion=False)}
    for m in methods.values(): m.start(F0)
    res = {k: [] for k in ['native', 'demi_res', *methods]}; val = []
    for f in range(F0 + 1, F0 + 1 + N):
        ref = S.render_ref(sc, S.path(kind, f), f)
        nat, _ = S.render_full(sc, S.path(kind, f), f)
        outs = {'native': nat, 'demi_res': halfres(sc, kind, f)}
        for k, m in methods.items():
            o, info = m.frame(f); outs[k] = o
            if k == 'rem_exact': val.append(info['valid'])
        if f >= F0 + 1 + SKIP:
            for k, o in outs.items(): res[k].append(S.psnr(o, ref))
    print("%-6s " % kind + "  ".join("%s %.2f dB" % (k, np.mean(v)) for k, v in res.items()) +
          "   historique valide %.0f%%" % (100 * np.mean(val)))
