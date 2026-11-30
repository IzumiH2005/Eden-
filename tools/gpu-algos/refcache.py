import os, numpy as np, scene as S
os.makedirs('cache', exist_ok=True)   # reference frames are slow (16 samples a pixel): kept between runs
def ref(sc_key, sc, kind, f):
    p = 'cache/%s_%s_%03d.npy' % (sc_key, kind, f)
    if os.path.exists(p): return np.load(p)
    r = S.render_ref(sc, S.path(kind, f), f); np.save(p, r.astype(np.float32)); return r
def native(sc_key, sc, kind, f):
    p = 'cache/nat_%s_%s_%03d.npy' % (sc_key, kind, f)
    if os.path.exists(p): return np.load(p)
    r, _ = S.render_full(sc, S.path(kind, f), f); np.save(p, r.astype(np.float32)); return r
