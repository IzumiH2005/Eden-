import numpy as np, scene as S, refcache as R
from remanence import Adaptive, halfres
from PIL import Image, ImageDraw
sc = S.Scene(); kind = 'walk'; F0, F = 10, 30
m = Adaptive(sc, kind); m.budget = 0.125; m.start(F0)
for f in range(F0 + 1, F + 1):
    out, info = m.frame(f)
ref = R.ref('base', sc, kind, F); nat = R.native('base', sc, kind, F); hr = halfres(sc, kind, F)
def err(a): return np.clip(np.abs(a - ref).max(-1, keepdims=True) * 8, 0, 1) * np.array([1.0, 0.35, 0.1])
crop = (slice(60, 230), slice(120, 420))
tiles = [("Rendu normal (cout 1)", nat), ("Demi-resolution (cout 1/4)", hr), ("Remanence (cout 1/8)", out),
         ("Erreur x8, normal", err(nat)), ("Erreur x8, demi-res", err(hr)), ("Erreur x8, Remanence", err(out))]
w, h = 300, 170; pad = 22
img = Image.new('RGB', (3 * w, 2 * (h + pad)), (24, 24, 28)); d = ImageDraw.Draw(img)
for i, (t, a) in enumerate(tiles):
    x, y = (i % 3) * w, (i // 3) * (h + pad)
    img.paste(Image.fromarray((np.clip(a[crop], 0, 1) * 255).astype(np.uint8)), (x, y + pad))
    d.text((x + 6, y + 5), t + ("  %.1f dB" % S.psnr(a, ref) if i < 3 else ""), fill=(235, 235, 235))
img = img.resize((img.width * 2, img.height * 2), Image.NEAREST)
img.save('remanence-comparaison.png'); print('saved', info)
