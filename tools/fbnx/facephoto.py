#!/usr/bin/env python3
"""facephoto: photos of a player -> a new FC 27 face colour texture and specmask, in the game's UV space (2D facemaking).

The game's face colour texture is an unwrapped face: MediaPipe finds the same 478 landmarks on it as on the photos (facelm.py), so a
piecewise-affine warp (Delaunay on the texture's landmarks) brings each photo into UV space. The photos are blended by how squarely each
triangle faces the camera and by resolution, de-lit (their slow lighting replaced by the game texture's, in Lab), specular sheen damped;
the result replaces the game texture inside the face (but not under hair over the forehead: the hair mesh draws it), keeping EA's eyelids (the eyeballs are separate meshes), nostril detail and pores.
Facial hair (darker than the local skin around the mouth and chin) also darkens the specmask, as EA does for the eyebrows.

Around the mouth each photo counts by how closed its mouth is (teeth and the dark gap would land on the closed lips); with no sharp
closed-mouth photo (face < ~300 px wide) EA's lips are kept, recoloured to the photo's low frequencies.

  python facephoto.py <workdir> photo1 [photo2 ...] [--taper=PX] [--beard=PX [--beardref=PHOTO]]
  --taper=PX  a taper/fade haircut: the short hair EA paints on the scalp carried PX texels (at 512) further down the sides
              (temples, sideburns, around the ears; not the forehead nor the ears), as stubble thinning out downwards; matte in the
              specmask.  Without it the sides stop where the game's texture stops, which can show skin under the hair mesh's edge.
  --beard=PX  a full beard (cheeks, jaw, chin): the whole lower face below the nose may be facial hair (not only the moustache and
              chin), kept out of the lighting fit; the beard is carried PX texels (at 512) past the photos' edge, under the chin and
              down the jaw's sides, at the beard's own density and colour, matte in the specmask, with relief in the normal map.
              The beard is drawn hair by hair (short curved strokes along its growth, anti-aliased) over the de-bearded skin,
              shaped as a full goatee and moustache over a three-day stubble: dense round the mouth, chin and jaw's front, thinning
              down the jaw to the ears, light stubble on the cheeks up to the sideburns.
  --beardcov=C  the hairs' coverage where the beard is densest (default .9; lower for a beard the skin shows through, matched by
              measuring the result's tone against the close-up's)
  --beardref=PHOTO[,PHOTO]  one or more of the photos, a sharp close-up: the beard's density scanned from it (darkness and grain under the skin)
              and its tone: where they show the beard, the drawn beard's local mean (~1.5 texels) is brought to theirs (L against
              their own skin level, per side), so the photos' own pattern (bare patches, lighter soul patch and chin) is kept
  --mouthpull=M  the texels beside the mouth's corners pulled M times closer to them (the head mesh stretches them; 1 = off)
  --beardtone=T  how much of that tone correction (default 1, 0 off)
  workdir holds the photos and their .lm.npy, color_bc1.png (the game's texture decoded) and its .lm.npy, specmask_bc4.png
  -> new_color.png, new_specmask.png (512x512, for facetex.py) and dbg_*.png"""
import sys, os, numpy as np, cv2
from scipy.spatial import Delaunay

W = sys.argv[1]; photos = [a for a in sys.argv[2:] if not a.startswith('--')]
TAPER = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--taper=')), 0)
BEARD = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--beard=')), 0)
BEARDCOV = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--beardcov=')), .9)
BEARDTONE = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--beardtone=')), 1.)
MOUTHPULL = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--mouthpull=')), 1.)
BEARDREF = next((a.split('=', 1)[1].split(',') for a in sys.argv[2:] if a.startswith('--beardref=')), [])
R = 1024; K = R / 512
game = cv2.cvtColor(cv2.imread(os.path.join(W, 'color_bc1.png')), cv2.COLOR_BGR2RGB)
gameR = cv2.resize(game, (R, R), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
U = np.load(os.path.join(W, 'color_bc1.png.lm.npy'))[:, :2] * K

# mediapipe index groups
LIPS_IN = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308, 415, 310, 311, 312, 13, 82, 81, 80, 191]
LIPS_OUT = [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185]
EYE_L = [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246]
EYE_R = [263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466]
OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
        172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
NOSE_BASE = [98, 97, 2, 326, 327]
BROW = [70, 63, 105, 66, 107, 55, 65, 52, 53, 46, 336, 296, 334, 293, 300, 285, 295, 282, 283, 276]

tri = Delaunay(U)
yy, xx = np.mgrid[0:R, 0:R]; pts = np.stack([xx.ravel() + .5, yy.ravel() + .5], 1)
simp = tri.find_simplex(pts)
inside = simp >= 0
T = tri.transform[simp[inside]]
b = np.einsum('nij,nj->ni', T[:, :2], pts[inside] - T[:, 2]); bary = np.c_[b, 1 - b.sum(1)]
verts = tri.simplices[simp[inside]]


def cr2(a, b): return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def poly(idx, dil=0):
    m = np.zeros((R, R), np.uint8); cv2.fillPoly(m, [np.round(U[idx]).astype(np.int32)], 1)
    if dil: m = cv2.dilate(m, np.ones((dil, dil), np.uint8)) if dil > 0 else cv2.erode(m, np.ones((-dil, -dil), np.uint8))
    return m.astype(np.float32)


mouthz = cv2.GaussianBlur(poly(LIPS_OUT, int(5 * K)), (0, 0), 3 * K)
lipq = 0.0   # the best closed-mouth photo's face width (px): below ~300 px its lips are coarse, EA's lips are kept (recoloured)
per = []
for p in photos:
    im = cv2.cvtColor(cv2.imread(os.path.join(W, p)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255
    P = np.load(os.path.join(W, p + '.lm.npy'))
    src = np.einsum('ni,nij->nj', bary, P[verts][:, :, :2])
    mx = np.full(R * R, -1, np.float32); my = np.full(R * R, -1, np.float32)
    mx[inside], my[inside] = src[:, 0] - .5, src[:, 1] - .5
    warped = cv2.remap(im, mx.reshape(R, R), my.reshape(R, R), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    # per triangle: facing the camera (|n_z| / |n| in the photo's 3D landmarks) and photo pixels per UV pixel
    A = P[tri.simplices]; n = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
    facing = np.abs(n[:, 2]) / (np.linalg.norm(n, axis=1) + 1e-9)
    a_ph = np.abs(cr2(A[:, 1, :2] - A[:, 0, :2], A[:, 2, :2] - A[:, 0, :2]))
    Au = U[tri.simplices]; a_uv = np.abs(cr2(Au[:, 1] - Au[:, 0], Au[:, 2] - Au[:, 0])) + 1e-6
    dens = np.clip(a_ph / a_uv, 0, 1)
    wt = np.clip((facing - 0.25) / 0.6, 0, 1) ** 2 * (0.3 + 0.7 * dens)
    w = np.zeros(R * R, np.float32); w[inside] = wt[simp[inside]]
    w = cv2.GaussianBlur(w.reshape(R, R), (0, 0), 6 * K)
    dm = np.zeros(R * R, np.float32); dm[inside] = (a_ph / a_uv)[simp[inside]]
    dm = cv2.GaussianBlur(dm.reshape(R, R), (0, 0), 6 * K)
    # an open mouth (teeth, the dark gap) lands on the texture's closed lips: around the mouth, photos count by how closed it is
    op = np.linalg.norm(P[13, :2] - P[14, :2]) / (np.linalg.norm(P[234, :2] - P[454, :2]) + 1e-6)
    closed = float(np.exp(-(op / 0.03) ** 2))
    w = w * (1 - mouthz * (1 - closed))
    lipq = max(lipq, closed * float(np.linalg.norm(P[234, :2] - P[454, :2])))
    print(p, 'mouth opening', round(float(op), 3), '-> lips weight', round(closed, 2))
    per.append((p, warped, w, dm))
    print(p, 'mean weight in face', float(w[poly(OVAL) > 0].mean()))

# ---- de-lighting and colour matching, per photo, in Lab ----
def lab(x): return cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_RGB2LAB)
gL = lab(gameR)
skin = poly(OVAL, -int(14 * K)) * (1 - poly(EYE_L, int(20 * K))) * (1 - poly(EYE_R, int(20 * K))) * (1 - poly(LIPS_OUT, int(24 * K)))
browm = np.zeros((R, R), np.float32)
for i in BROW: cv2.circle(browm, tuple(np.round(U[i]).astype(int)), int(9 * K), 1, -1)
skin *= 1 - browm
# lower face (mustache, chin, jaw): where facial hair is looked for
low = poly(OVAL, -int(4 * K)).copy(); low[:int(U[NOSE_BASE][:, 1].mean() - 2 * K)] = 0
mw = U[291, 0] - U[61, 0]; low[:, :int(U[61, 0] - .35 * mw)] = 0; low[:, int(U[291, 0] + .35 * mw):] = 0
# --beard: the whole lower face (cheeks, jaw, chin below the nose) may be beard: kept out of the lighting fit and of the skin level
beardz = np.zeros((R, R), np.float32)
if BEARD > 0:
    beardz = poly(OVAL, -int(2 * K)); beardz[:int(U[NOSE_BASE][:, 1].mean() - 4 * K)] = 0
    beardz = cv2.GaussianBlur(beardz * (1 - poly(LIPS_OUT, int(2 * K))), (0, 0), 2 * K)
fit = skin * (1 - np.clip(beardz * 2, 0, 1))
cv2.imwrite(os.path.join(W, 'dbg_skin.png'), (fit * 255).astype(np.uint8))

def polyfit_field(img, mask, deg=2):
    """least-squares 2D polynomial of img over mask: the slow lighting"""
    ys, xs = np.nonzero(mask > .5); sub = slice(None, None, max(1, len(xs) // 20000))
    xs, ys = xs[sub] / R - .5, ys[sub] / R - .5
    terms = lambda x, y: np.stack([x ** i * y ** j for i in range(deg + 1) for j in range(deg + 1 - i)], -1)
    c, *_ = np.linalg.lstsq(terms(xs, ys), img[np.nonzero(mask > .5)][sub], rcond=None)
    X, Y = np.meshgrid(np.arange(R) / R - .5, np.arange(R) / R - .5)
    return terms(X, Y) @ c

out_lab = np.zeros((R, R, 3), np.float32); wsum = np.zeros((R, R), np.float32); cov = sum(w for _, _, w, _ in per)
hf_sum = np.zeros((R, R, 3), np.float32); hf_w = np.zeros((R, R), np.float32)
for p, warped, w, dm in per:
    L = lab(warped); valid = (w > 0.05) & (warped.sum(-1) > 0)
    m = fit * valid
    # specular sheen: much brighter than the local skin and less saturated -> excluded and down-weighted
    Lb = cv2.GaussianBlur(L[..., 0], (0, 0), 10 * K)
    chroma = np.hypot(L[..., 1], L[..., 2])
    spec = np.clip((L[..., 0] - Lb - 6) / 10, 0, 1) * np.clip((22 - chroma) / 10, 0, 1)
    m = m * (1 - spec)
    for c in range(3):
        f_ph = polyfit_field(L[..., c], m, 2 if c == 0 else 1)
        f_gm = polyfit_field(gL[..., c], fit, 2 if c == 0 else 1)
        L[..., c] = L[..., c] - f_ph + f_gm
    # remaining highlights pulled to the local level
    Lb = cv2.GaussianBlur(L[..., 0], (0, 0), 6 * K)
    L[..., 0] = np.where(L[..., 0] > Lb + 4, Lb + 4 + (L[..., 0] - Lb - 4) * 0.25, L[..., 0])
    ww = w * (1 - 0.8 * spec)
    out_lab += L * ww[..., None]; wsum += ww
    # fine detail (pores, hairs, creases): taken from the sharpest photo only, not averaged (the photos never align to the pixel,
    # an average of several is a blur): weight = blend weight x (photo pixels per UV pixel)^4
    hw = ww * np.clip(dm, 0, 2) ** 4 * valid
    hf_sum += (L - cv2.GaussianBlur(L, (0, 0), 1.6 * K)) * hw[..., None]; hf_w += hw
photo_lab = out_lab / np.maximum(wsum, 1e-6)[..., None]
eps = 1e-3 * hf_w.max()
avg_hf = photo_lab - cv2.GaussianBlur(photo_lab, (0, 0), 1.6 * K)
photo_lab = photo_lab - avg_hf + (hf_sum + avg_hf * eps) / (hf_w + eps)[..., None]
print('fine detail from the sharpest photos: mean density weight', round(float((hf_w / np.maximum(wsum, 1e-6))[skin > .5].mean()), 3))

# ---- facial hair: darker than the surrounding skin, in the lower face, outside the lips ----
base = photo_lab[..., 0]
sl_s = (24 if BEARD > 0 else 10) * K
skin_level = cv2.GaussianBlur(base * fit, (0, 0), sl_s) / np.maximum(cv2.GaussianBlur(fit, (0, 0), sl_s), 1e-3)
dark = np.clip((skin_level - base - 4) / 12, 0, 1)
# the moustache stays over the mouth: between the nose and the upper lip, the mouth corners' width (a small margin); the chin's beard
# under the lower lip, as wide.  Elsewhere in the lower face (the cheeks beside the mouth: shadows, folds, a moustache's ends the
# photos' blur spread) darker-than-skin pixels are brought back to the skin's level
upper = U[[0, 37, 267, 39, 269]][:, 1].min()
must = np.zeros((R, R), np.float32)
mx0, mx1 = int(U[61, 0] - .06 * mw), int(U[291, 0] + .06 * mw)
must[int(U[NOSE_BASE][:, 1].mean() + 1 * K):int(max(U[61, 1], U[291, 1], upper) + 2 * K), mx0:mx1] = 1
must[int(U[17, 1]):, mx0:mx1] = 1
must = cv2.GaussianBlur(must * low, (0, 0), 2.5 * K)
if BEARD > 0: must = np.maximum(must, beardz)
hair = dark * must * (1 - poly(LIPS_OUT, int(6 * K))) * (wsum > 0.1)
hair = cv2.GaussianBlur(hair, (0, 0), 1.2 * K)
lift = cv2.GaussianBlur(low, (0, 0), 4 * K) * (1 - must) * (1 - cv2.GaussianBlur(poly(LIPS_OUT, int(1 * K)), (0, 0), 1.5 * K))
skin_ab = cv2.GaussianBlur(photo_lab[..., 1:] * fit[..., None], (0, 0), sl_s) / np.maximum(cv2.GaussianBlur(fit, (0, 0), sl_s), 1e-3)[..., None]
skin_lab = np.concatenate([(skin_level - 2)[..., None], skin_ab], -1)
amt = cv2.GaussianBlur(lift * np.clip((skin_level - 2 - base) / 5, 0, 1), (0, 0), 1 * K)[..., None]
photo_lab = photo_lab * (1 - amt) + skin_lab * amt
base = photo_lab[..., 0]
cv2.imwrite(os.path.join(W, 'dbg_must.png'), (cv2.resize(must, (512, 512)) * 255).astype(np.uint8))

# ---- hair over the forehead (a fringe, curls): darker than the skin, above the brows -> EA's forehead kept there; the hair is a mesh ----
fore = np.zeros((R, R), np.float32); fore[:int(U[BROW][:, 1].mean())] = 1
fore *= 1 - cv2.dilate(browm, np.ones((int(6 * K),) * 2, np.uint8))
fhair = np.clip((skin_level - base - 3) / 8, 0, 1) * fore * (wsum > 0.1)
fhair = cv2.dilate(cv2.morphologyEx(fhair, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), np.ones((int(5 * K),) * 2, np.uint8))
fhair = np.clip(cv2.GaussianBlur(fhair, (0, 0), 4 * K) * 1.5, 0, 1)
print('forehead hair kept out of the photo blend:', round(float(fhair[fore > .5].mean()), 3), 'of the forehead')

# ---- composite onto the game texture ----
alpha = cv2.GaussianBlur(poly(OVAL, -int(10 * K)), (0, 0), 10 * K) * np.clip(cov / 0.3, 0, 1) * (1 - fhair)
eyes = np.maximum(poly(EYE_L, int(9 * K)), poly(EYE_R, int(9 * K)))
eyehole = cv2.GaussianBlur(eyes, (0, 0), 3 * K)
alpha *= 1 - cv2.GaussianBlur(poly(LIPS_IN, int(2 * K)), (0, 0), 1.5 * K)
res_lab = photo_lab * alpha[..., None] + gL * (1 - alpha[..., None])
# eye area: EA's eyelid detail on the photo's low-frequency colour (normalised blur that ignores the eye openings)
keep = (1 - eyes)[..., None]
lowres = cv2.GaussianBlur(res_lab * keep, (0, 0), 6 * K) / np.maximum(cv2.GaussianBlur(keep[..., 0], (0, 0), 6 * K), 1e-3)[..., None]
lowgm = cv2.GaussianBlur(gL * keep, (0, 0), 6 * K) / np.maximum(cv2.GaussianBlur(keep[..., 0], (0, 0), 6 * K), 1e-3)[..., None]
eyefill = gL - lowgm + lowres
res_lab = res_lab * (1 - eyehole[..., None]) + eyefill * eyehole[..., None]
# lips: with no sharp closed-mouth photo, EA's lips on the photo's low-frequency colour (as the eyes)
lipfill = float(np.clip((300 - lipq) / 150, 0, 1))
if lipfill > 0:
    mz = cv2.GaussianBlur(poly(LIPS_OUT, int(2 * K)), (0, 0), 2 * K)
    keep = ((1 - poly(LIPS_OUT, int(7 * K))) * (1 - np.clip(hair * 2, 0, 1)))[..., None]
    lowres = cv2.GaussianBlur(res_lab * keep, (0, 0), 6 * K) / np.maximum(cv2.GaussianBlur(keep[..., 0], (0, 0), 6 * K), 1e-3)[..., None]
    lowgm = cv2.GaussianBlur(gL * keep, (0, 0), 6 * K) / np.maximum(cv2.GaussianBlur(keep[..., 0], (0, 0), 6 * K), 1e-3)[..., None]
    lf = (mz * lipfill)[..., None]
    res_lab = res_lab * (1 - lf) + (gL - lowgm + lowres) * lf
    print('lips: best closed-mouth photo', int(lipq), 'px wide -> EA lips kept at', round(lipfill, 2))
# EA's fine pore detail kept over the (smoother) photo skin
fine = gL[..., 0] - cv2.GaussianBlur(gL[..., 0], (0, 0), 1.5 * K)
res_lab[..., 0] += 0.6 * fine * alpha * cv2.GaussianBlur(skin, (0, 0), 4 * K)
nos = np.zeros((R, R), np.float32)
for i in [98, 327, 79, 309, 2, 97, 326]: cv2.circle(nos, tuple(np.round(U[i]).astype(int)), int(9 * K), 1, -1)
nos = cv2.GaussianBlur(nos, (0, 0), 3 * K)
gd = np.minimum(0, gL[..., 0] - cv2.GaussianBlur(gL[..., 0], (0, 0), 5 * K))
res_lab[..., 0] += gd * nos * alpha

# ---- taper / fade: the scalp's short hair carried down the sides ----
taper = np.zeros((R, R), np.float32)
if TAPER > 0:
    fw = U[454, 0] - U[234, 0]; cx = (U[454, 0] + U[234, 0]) / 2
    sk_L = np.median(gL[..., 0][skin > .5])
    ea_hair = np.clip((sk_L - gL[..., 0] - 8) / 15, 0, 1); ea_hair[int(U[234, 1]):] = 0
    ea_hair = cv2.morphologyEx(ea_hair, cv2.MORPH_OPEN, np.ones((int(3 * K),) * 2, np.uint8))
    dist = cv2.distanceTransform((ea_hair < .5).astype(np.uint8), cv2.DIST_L2, 5)
    taper = np.clip(1 - dist / (TAPER * K), 0, 1) ** 1.5 * (ea_hair < .5)
    side = np.clip((np.abs(xx - cx) / fw - .36) / .08, 0, 1).astype(np.float32)
    ears = np.zeros((R, R), np.float32)
    for sgn in (-1, 1):
        c = (int(cx + sgn * (cx - U[234, 0] + .093 * fw)), int(U[234, 1] + .031 * fw))
        cv2.ellipse(ears, c, (int(.075 * fw), int(.155 * fw)), 0, 0, 360, 1, -1)
    taper *= side * (1 - cv2.GaussianBlur(ears, (0, 0), 3 * K)) * (1 - cv2.GaussianBlur(poly(OVAL, int(3 * K)), (0, 0), 3 * K))
    rng = np.random.default_rng(7)
    grain = cv2.GaussianBlur(rng.random((R, R)).astype(np.float32), (0, 0), .6 * K); grain = (grain - grain.mean()) / grain.std()
    amt = np.clip(taper * (1 + .35 * grain), 0, 1)
    hair_L = np.median(gL[..., 0][ea_hair > .5]) if (ea_hair > .5).any() else 20
    stub = res_lab.copy(); stub[..., 0] = hair_L + 8; stub[..., 1:] = res_lab[..., 1:] * .6 + gL[..., 1:][ea_hair > .5].mean(0) * .4 if (ea_hair > .5).any() else res_lab[..., 1:]
    res_lab = res_lab * (1 - .85 * amt[..., None]) + stub * (.85 * amt[..., None])
    print('taper: sides darkened over', int((taper > .1).sum() / K / K), 'texels (512)')

# ---- beard carried past the photos' edge: under the jaw and chin, down the jaw's sides (the photos stop at the face oval) ----
bext = np.zeros((R, R), np.float32)
if BEARD > 0 and (hair > .5).any():
    fw = U[454, 0] - U[234, 0]; cx = (U[454, 0] + U[234, 0]) / 2
    core = poly(OVAL, -int(12 * K))
    dist = cv2.distanceTransform((core < .5).astype(np.uint8), cv2.DIST_L2, 5)
    reach = np.clip(1.25 * (1 - dist / ((BEARD + 12) * K)), 0, 1) ** 1.5 * (core < .5)
    # density: the beard's own along the jaw (hair inside the oval near its edge), spread outwards
    ring = core * (1 - poly(OVAL, -int(28 * K))) * (yy > U[NOSE_BASE][:, 1].mean())
    dens = cv2.GaussianBlur(hair * ring, (0, 0), 10 * K) / np.maximum(cv2.GaussianBlur(ring, (0, 0), 10 * K), 1e-3)
    dens = np.clip(cv2.GaussianBlur(dens, (0, 0), 14 * K) * 2, 0, 1)
    # a full beard is about as thick under the chin as along the jaw (the photos' chin is often lit and reads light): a floor below the mouth
    dfl = .8 * np.percentile(dens[ring > .5], 75)
    dens = np.maximum(dens, dfl * np.clip((yy - U[61, 1]) / (15 * K), 0, 1))
    dens *= np.clip((yy - U[NOSE_BASE][:, 1].mean()) / (25 * K), 0, 1) ** 1.5
    ears = np.zeros((R, R), np.float32)
    for sgn in (-1, 1):
        c = (int(cx + sgn * (cx - U[234, 0] + .093 * fw)), int(U[234, 1] + .031 * fw))
        cv2.ellipse(ears, c, (int(.075 * fw), int(.155 * fw)), 0, 0, 360, 1, -1)
    bext = reach * dens * (1 - cv2.GaussianBlur(ears, (0, 0), 3 * K)) * (1 - alpha)
    cv2.imwrite(os.path.join(W, "dbg_bext.png"), (cv2.resize(bext, (512, 512)) * 255).astype(np.uint8))
    print('beard carried past the oval over', int((bext > .1).sum() / K / K), 'texels (512)')

# ---- the beard drawn hair by hair (--beard): the photos' beard is a few blurred pixels per hair, upsampled it reads as a smooth
# brown smear.  Under the beard: the de-bearded skin (a shadow at the roots, fine stubble); over it: single hairs, short curved
# strokes along the beard's growth (moustache down and outwards, cheeks and chin down and slightly forward, the neck more random),
# their number per texel from the beard density the photos show, drawn 4x per 512 texel and box-filtered (anti-aliased coverage).
# Hair colours: dark grey-brown, a few grey hairs (salt and pepper), much less saturated than skin; L scaled to the skin level.
bcov = np.zeros((R, R), np.float32); Dm = np.zeros((R, R), np.float32)
if BEARD > 0 and (hair > .5).any():
    fw = U[454, 0] - U[234, 0]; cx = U[[13, 14, 0, 17]][:, 0].mean()
    nose_y = U[NOSE_BASE][:, 1].mean(); lipt = U[0, 1]; chin_y = U[152, 1]
    lipsz = poly(LIPS_OUT, int(2 * K))
    hz = np.clip(cv2.GaussianBlur(hair, (0, 0), 2 * K) * 1.4, 0, 1)
    hc = cv2.morphologyEx(hz, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(15 * K) | 1,) * 2))
    D = np.maximum(hz, .85 * cv2.GaussianBlur(hc, (0, 0), 3 * K))
    # under the lower lip to the chin: a full beard fills it (lighter in the photos: lit, sparser), never bare
    chinz = np.zeros((R, R), np.float32); chinz[int(U[17, 1] + 2 * K):int(chin_y), int(U[61, 0]):int(U[291, 0])] = 1
    D = np.maximum(D, .6 * cv2.GaussianBlur(chinz, (0, 0), 4 * K) * np.clip(alpha * 2, 0, 1))
    # a full beard joins the sideburns: its cheek line, a diagonal from the sideburn's foot (in front of the ear) down to the
    # moustache's end beside the nose; the cheek under it is beard
    sideb = np.zeros((R, R), np.float32)
    for e, m in ((234, 61), (454, 291)):
        A = np.array([U[e, 0] + np.sign(cx - U[e, 0]) * .02 * fw, U[e, 1] - 4 * K])
        B = np.array([U[m, 0] - np.sign(cx - U[e, 0]) * .05 * fw, nose_y + 2 * K])
        nrm = np.array([B[1] - A[1], -(B[0] - A[0])]); nrm /= np.linalg.norm(nrm)
        if nrm[1] < 0: nrm = -nrm                               # pointing down: positive below the line
        sd = (xx - A[0]) * nrm[0] + (yy - A[1]) * nrm[1]
        half = (np.sign(cx - U[e, 0]) * (cx - xx) > 0) & (yy > A[1])
        sideb = np.maximum(sideb, np.clip(sd / (4 * K), 0, 1) * half)
    sideb = cv2.GaussianBlur(sideb * poly(OVAL, int(4 * K)) * (yy < chin_y), (0, 0), 2 * K)
    STUB_LO, STUB_HI = .1, .3        # cheek stubble density: at the sideburns, near the jaw
    D = np.maximum(D * np.clip(alpha * 2, 0, 1), bext * 1.2) * (1 - cv2.GaussianBlur(lipsz, (0, 0), 1 * K))
    D = np.clip(cv2.GaussianBlur(D, (0, 0), 1 * K), 0, 1)
    # --beardref=PHOTO: a sharp close-up, the beard's density scanned from it (each texel's darkness under its own skin level,
    # its own lighting): dense moustache and chin, light stubble on the cheeks, as they are.  Where it has no pixels: the above
    # several close-ups (--beardref=A,B): their scans averaged where each has pixels.  Where they cover the face the beard is
    # theirs alone: the shape rules below only fill what no close-up shows (a rule's minimum there would bury the photos' own
    # pattern: the bare skin under the lower lip's sides, the lighter chin centre)
    ref = [(wp, w) for pp, wp, w, _ in per if pp in BEARDREF]
    Dsum = np.zeros((R, R), np.float32); Vsum = np.zeros((R, R), np.float32); vb = None
    Tsum = np.zeros((R, R, 3), np.float32)   # the close-ups' own beard tone (L relative to their skin level, colour)
    for wp, wr in ref:
        Lr = lab(wp)[..., 0]; vr = ((wr > .05) & (wp.sum(-1) > 0)).astype(np.float32)
        fm = fit * vr * (yy < U[NOSE_BASE][:, 1].mean())   # its skin: the upper face (cheekbones, forehead), no beard there
        lvl = np.full((R, R), np.median(Lr[fm > .5]), np.float32)   # a polynomial fit extrapolates wildly down to the chin
        # the beard: darker than the skin (moustache, mouth, chin), or grainier (the jaw's hair on lit skin); a ~160 px face shows
        # no cheek stubble (its grain is the skin's): that is added below as light stubble
        hp = (Lr - cv2.GaussianBlur(Lr, (0, 0), 2 * K)) * vr
        gr = np.sqrt(cv2.GaussianBlur(hp ** 2, (0, 0), 4 * K) / np.maximum(cv2.GaussianBlur(vr, (0, 0), 4 * K), 1e-3))
        g0 = np.median(gr[fm > .5])
        dk = cv2.GaussianBlur((lvl - Lr) * vr, (0, 0), 1.5 * K) / np.maximum(cv2.GaussianBlur(vr, (0, 0), 1.5 * K), 1e-3)
        Dref = np.maximum(np.clip((dk - 4) / 26, 0, 1), np.clip((gr - g0 - .4) / (2.2 * g0), 0, 1)) * vr
        Dref[yy < U[NOSE_BASE][:, 1].mean() - 2 * K] *= 0      # no beard above the nose's base but the cheeks' stubble
        Dref = cv2.GaussianBlur(Dref, (0, 0), 1 * K) / np.maximum(cv2.GaussianBlur(vr, (0, 0), 1 * K), 1e-3)
        Dref *= 1 - cv2.GaussianBlur(lipsz, (0, 0), 1 * K)
        vbi = cv2.GaussianBlur(cv2.erode(vr, np.ones((int(6 * K),) * 2, np.uint8)), (0, 0), 3 * K)
        Dsum += Dref * vbi; Vsum += vbi
        tl = lab(wp).astype(np.float32); tl[..., 0] /= lvl
        Tsum += np.nan_to_num(tl) * vbi[..., None]
    if ref:
        Dref = Dsum / np.maximum(Vsum, 1e-3); vb = np.clip(Vsum, 0, 1)
        Tref = Tsum / np.maximum(Vsum, 1e-3)[..., None]
        cv2.imwrite(os.path.join(W, 'dbg_beardref.png'), (cv2.resize(np.clip(Dref * vb, 0, 1), (512, 512)) * 255).astype(np.uint8))
        print('beard density scanned from', ', '.join(BEARDREF))
    # the beard's shape (a full goatee and moustache over a three-day stubble): dense round the mouth, the chin and the jaw's
    # front (to about the pupils' lines); past it, down the jaw to the ears, thinning (lighter higher up); the cheeks and up to
    # the sideburns only a light stubble, a little thicker towards the jaw, none on the cheekbones
    mw = U[291, 0] - U[61, 0]; dxa = np.abs(xx - cx)
    vf = np.clip((yy - nose_y) / (chin_y - nose_y), 0, 1)
    lat = np.clip((dxa - .28 * fw) / (.14 * fw), 0, 1)
    D = D * (1 - lat * (1 - (.3 + .3 * vf)))
    top = U[[234, 454], 1].mean() - 4 * K
    vs = np.clip((yy - top) / (chin_y - top), 0, 1)
    cheek = sideb * np.clip((dxa - .55 * mw) / (.25 * mw), 0, 1)
    D = np.maximum(D, (STUB_LO + (STUB_HI - STUB_LO) * vs) * cheek)
    # under the lower lip: a dark tuft in the middle (soul patch), its sides sparser but never bare
    ul = np.clip((.62 * mw - np.abs(xx - cx)) / (.15 * mw), 0, 1) * (yy > U[17, 1] + 1 * K) * (yy < (U[17, 1] + chin_y) / 2 + 4 * K)
    ul = cv2.GaussianBlur(ul.astype(np.float32), (0, 0), 2 * K)
    D = np.maximum(D, (.5 + .45 * np.clip(1.4 - np.abs(xx - cx) / (.16 * mw), 0, 1)) * ul)
    # the moustache's sides come down from the mouth's corners to the chin hugging the lips (the photos' hair right at the lips is
    # cut off with the lips, and EA's mouth is wider: bare skin would show beside the lower lip): a dense band round the lower
    # lip's outer half and a strip down from each corner
    ring = poly(LIPS_OUT, int(10 * K)) * (1 - poly(LIPS_OUT)) * (yy > U[[61, 291], 1].mean() - 2 * K)
    desc = ring * np.clip((dxa - .2 * mw) / (.12 * mw), 0, 1)
    for c in (61, 291):
        x0 = U[c, 0] + np.sign(U[c, 0] - cx) * .02 * mw
        desc = np.maximum(desc, np.clip((.11 * mw - np.abs(xx - x0)) / (.05 * mw), 0, 1)
                          * (yy > U[c, 1] - 1 * K) * (yy < (U[17, 1] + chin_y) / 2 + 6 * K))
    desc = cv2.GaussianBlur(desc.astype(np.float32), (0, 0), 1.2 * K) * (1 - poly(LIPS_OUT))
    D = np.maximum(D, .85 * desc)
    if vb is not None: D = Dref * vb + D * (1 - vb)   # the close-ups' own beard where they show it
    Dm = np.clip(D * 1.6, 0, 1)
    rng = np.random.default_rng(23)
    # skin under the beard
    # the photos' skin level carried under the whole beard (EA's own texture there may hold its old beard); floored at the face's
    # median skin level (the photos' neck under the chin is in shadow, the game lights the mesh itself)
    sL = float(np.median(skin_level[fit > .5]))
    under = skin_lab.copy(); under[..., 0] = np.maximum(under[..., 0], sL - 4)
    wsh = np.clip((skin_level - (sL - 10)) / 6, 0, 1)[..., None]    # in that shadow its colour too: the face's median skin colour
    under[..., 1:] = skin_ab * wsh + np.median(photo_lab[fit > .5][:, 1:], 0) * (1 - wsh)
    under[..., 0] += gL[..., 0] - cv2.GaussianBlur(gL[..., 0], (0, 0), 1.5 * K)
    # the stubble greys the skin between the hairs (the close-up: its chroma about .6 of the bare skin's, even where light)
    under[..., 0] -= 10 * D; under[..., 1:] *= (1 - .55 * np.clip(D * 3, 0, 1))[..., None]
    speck = cv2.GaussianBlur((rng.random((R, R)) < .22 * D).astype(np.float32), (0, 0), .45 * K)
    under[..., 0] -= 14 * speck * D
    # the whole beard zone gets that skin, not only its dense part: where the beard is sparse the photos' blurred beard would show
    # as brown smears between the few hairs
    bz = np.maximum(Dm, np.clip(cv2.GaussianBlur((D > .05).astype(np.float32), (0, 0), 2 * K) * 1.5, 0, 1))
    res_lab = res_lab * (1 - bz[..., None]) + under * bz[..., None]
    # strokes: number per 512 texel from the coverage wanted, clumped (low-frequency density noise)
    clump = cv2.GaussianBlur(rng.random((R, R)).astype(np.float32), (0, 0), 1.5 * K); clump = (clump - clump.mean()) / clump.std()
    lam = -np.log(1 - BEARDCOV * np.clip(D, 0, .999)) / 1.0 * np.clip(1 + .35 * clump, .2, 2)
    n = int(lam.sum() / K / K); p = (lam / lam.sum()).ravel()
    idx = rng.choice(R * R, n, p=p)
    py = idx // R + rng.random(n); px = idx % R + rng.random(n)
    ks = sL / 62   # hair L measured against the skin (the close-up: dense beard ~.6 of the skin's L, dark brown, not black)
    S4 = 2 * R; sc = S4 / R
    covc = np.zeros((S4, S4), np.float32); colc = np.zeros((S4, S4, 3), np.float32)
    mw = U[291, 0] - U[61, 0]
    for i in range(n):
        x, y = px[i], py[i]; dx = x - cx
        must_m = nose_y < y < lipt + 2 * K and abs(dx) < .75 * mw
        if must_m:
            v = (np.sign(dx) * min(1, abs(dx) / (.3 * mw)) * .8, 1.); jit = .25; ln = rng.uniform(2.5, 5)
        elif y > chin_y:
            v = (-.15 * dx / fw, 1.); jit = .5; ln = rng.uniform(1.8, 3.5)
        else:
            v = (-.3 * dx / fw * 2, 1.); jit = .28; ln = rng.uniform(2, 4.2)
        dp = D[min(int(y), R - 1), min(int(x), R - 1)]
        ln *= .4 + .6 * min(1., dp / .6)       # stubble: short
        th = np.arctan2(v[1], v[0]) + rng.normal(0, jit)
        L4 = ln * 4                            # 512-texel length -> canvas px (4 per texel)
        ux, uy = np.cos(th), np.sin(th)
        bend = rng.normal(0, .08) * L4
        x0, y0 = x * sc, y * sc
        pts = np.array([[x0, y0], [x0 + ux * L4 / 2 - uy * bend, y0 + uy * L4 / 2 + ux * bend], [x0 + ux * L4, y0 + uy * L4]])
        r = rng.random()
        if r < .58: col = (rng.uniform(13, 22) * ks, rng.uniform(4, 8), rng.uniform(5, 9))
        elif r < .93: col = (rng.uniform(24, 36) * ks, rng.uniform(5, 9), rng.uniform(6, 10))
        else: col = (rng.uniform(50, 62) * ks, rng.uniform(0, 3), rng.uniform(1, 4))
        t = 2 if rng.random() < .25 * min(1., dp / .5) else 1
        pi = np.round(pts * 16).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(covc, [pi], False, 1., t, cv2.LINE_8, 4)
        cv2.polylines(colc, [pi], False, col, t, cv2.LINE_8, 4)
    bcov = cv2.resize(covc, (R, R), interpolation=cv2.INTER_AREA) * .93
    hcol = cv2.resize(colc, (R, R), interpolation=cv2.INTER_AREA) / np.maximum(bcov / .93, 1e-3)[..., None]
    bcov *= 1 - cv2.GaussianBlur(poly(LIPS_OUT, -int(1 * K)), (0, 0), 1 * K)
    res_lab = res_lab * (1 - bcov[..., None]) + hcol * bcov[..., None]
    # the photos' own beard pattern, as it is: where the close-ups show the beard, the drawn beard's tone at the hairs' scale
    # (its local mean over ~1.5 texels) is brought to theirs (L against their own skin level, carried to this skin's; their
    # colour); the strokes keep the grain, the photos give the pattern (bare crescents, light soul patch, warm chin centre)
    if vb is not None and BEARDTONE > 0:
        # carried to this texture's own skin level: both measured on the same texels (the upper face the close-ups show)
        mU = (fit > .5) & (yy < U[NOSE_BASE][:, 1].mean()) & (vb > .5)
        # per side (the texture's skin level and the photos' lighting differ left and right): the ratio's median on each
        # cheekbone, the nose left out (EA's nostrils and the photos' differ), blended across the face's middle
        mU &= np.abs(xx - cx) > .12 * fw
        rq = res_lab[..., 0] / np.maximum(Tref[..., 0], 1e-3)
        rl = float(np.median(rq[mU & (xx < cx)])); rr = float(np.median(rq[mU & (xx > cx)]))
        t = np.clip((xx - cx) / (.25 * fw) * .5 + .5, 0, 1); rU = rl * (1 - t) + rr * t
        tgt = Tref.copy(); tgt[..., 0] *= rU
        wt = (vb * np.clip(cv2.GaussianBlur((D > .03).astype(np.float32), (0, 0), 2 * K) * 1.5, 0, 1)
              * (1 - cv2.GaussianBlur(poly(LIPS_OUT, int(4 * K)), (0, 0), 1.5 * K)) * BEARDTONE)[..., None]   # EA's lips are wider: the photos' lips and their lit rim would land on skin
        sg = 1.5 * K; gw = cv2.GaussianBlur(vb, (0, 0), sg)[..., None] + 1e-3
        lt = cv2.GaussianBlur(tgt * vb[..., None], (0, 0), sg) / gw
        lr = cv2.GaussianBlur(res_lab.astype(np.float32) * vb[..., None], (0, 0), sg) / gw
        res_lab = res_lab + (lt - lr) * wt
    cv2.imwrite(os.path.join(W, 'dbg_beard.png'), (cv2.resize(np.dstack([D, bcov, Dm]), (512, 512)) * 255).astype(np.uint8))
    print('beard: drawn', n, 'hairs, mean coverage', round(float(bcov[D > .5].mean()), 2), 'skin L', round(sL, 1))
# --mouthpull=M: the head mesh stretches the texture beside the mouth's corners (measured in game, Courtois: a moustache 12-16
# texels past the painted corners lands ~1.7x as far out on the face as the mouth's width predicts).  The texels just outside the
# corners are pulled in, M times closer up to 15 texels out (at 512), back to 1:1 at 60, between the nose's base and the chin; the
# lips themselves are not moved.  Applied to the colour, the specmask and the normal map alike.
def mouthpull(img):
    if MOUTHPULL == 1: return img
    k = img.shape[0] / R; Ap, Dp = 15 * img.shape[0] / 512, 60 * img.shape[0] / 512
    cl, cr = U[61, 0] * k, U[291, 0] * k
    y0, y1, y2 = U[NOSE_BASE][:, 1].mean() * k, U[17, 1] * k + 6 * img.shape[0] / 512, U[152, 1] * k
    yv, xv = np.mgrid[0:img.shape[0], 0:img.shape[1]].astype(np.float32)
    wv = np.clip((yv - y0) / (6 * img.shape[0] / 512), 0, 1) * np.clip((y2 - yv) / np.maximum(y2 - y1, 1), 0, 1)
    src = xv.copy()
    for c, sg in ((cr, 1), (cl, -1)):
        d = (xv - c) * sg; m = (d > 0) & (d < Dp)
        t = np.clip((d[m] - Ap) / (Dp - Ap), 0, 1); t = t * t * (3 - 2 * t)
        src[m] = c + sg * d[m] * (1 + (MOUTHPULL - 1) * (1 - t))
    src = xv + wv * (src - xv)
    return cv2.remap(img, src.astype(np.float32), yv, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


res = cv2.cvtColor(res_lab.astype(np.float32), cv2.COLOR_LAB2RGB)
res512 = cv2.resize(np.clip(res, 0, 1), (512, 512), interpolation=cv2.INTER_AREA)
res512 = mouthpull(res512.astype(np.float32))
cv2.imwrite(os.path.join(W, 'new_color.png'), cv2.cvtColor((res512 * 255 + .5).astype(np.uint8), cv2.COLOR_RGB2BGR))

# specmask (one channel): facial hair as dark as the eyebrows are in EA's mask
sp = cv2.imread(os.path.join(W, 'specmask_bc4.png'))[..., 2].astype(np.float32) / 255
spR = cv2.resize(sp, (R, R), interpolation=cv2.INTER_CUBIC)
sk_v = np.median(spR[skin > .5]); br_v = np.median(spR[browm > .5])
print('specmask skin', sk_v, 'brows', br_v)
bm = np.maximum(np.maximum(hair, bext) * (1 - Dm), np.maximum(.55 * Dm, bcov))   # drawn beard: matte on the hairs, a little less between
spN = spR * (1 - bm * (1 - br_v / sk_v)) * (1 - .3 * taper)
cv2.imwrite(os.path.join(W, 'new_specmask.png'), (mouthpull(cv2.resize(spN, (512, 512), interpolation=cv2.INTER_AREA).astype(np.float32)) * 255 + .5).astype(np.uint8))
cv2.imwrite(os.path.join(W, 'dbg_hair.png'), (cv2.resize(hair, (512, 512)) * 255).astype(np.uint8))
cv2.imwrite(os.path.join(W, 'dbg_fhair.png'), (cv2.resize(fhair, (512, 512)) * 255).astype(np.uint8))
cv2.imwrite(os.path.join(W, 'dbg_alpha.png'), (cv2.resize(alpha, (512, 512)) * 255).astype(np.uint8))
for p, warped, w, _ in per:
    cv2.imwrite(os.path.join(W, f'dbg_warp_{p}.png'), cv2.cvtColor((cv2.resize(warped * w[..., None] ** .3, (512, 512)) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR))
    cv2.imwrite(os.path.join(W, f'dbg_raw_{p}.png'), cv2.cvtColor((cv2.resize(np.clip(warped, 0, 1), (512, 512), interpolation=cv2.INTER_AREA) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR))

# normal map (BC5: R = x, G = y; EA's convention measured on its own map: R ~ -dh/dx, G ~ +dh/dy, h the height, dark = deeper):
# the photo's fine relief (lip creases, moustache and brow hairs, nostril rims) added over EA's map where the photo replaced the colour
npath = os.path.join(W, 'normal_bc5.png')
if os.path.exists(npath):
    nm = cv2.imread(npath, cv2.IMREAD_UNCHANGED)
    nx = cv2.resize(nm[..., 2], (R, R), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 127.5 - 1
    ny = cv2.resize(nm[..., 1], (R, R), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 127.5 - 1
    Lp = photo_lab[..., 0]
    h = (Lp - cv2.GaussianBlur(Lp, (0, 0), 3 * K)) + 0.5 * (cv2.GaussianBlur(Lp, (0, 0), 1 * K) - cv2.GaussianBlur(Lp, (0, 0), 8 * K))
    h = np.clip(h, -12, 12)
    hairy = np.maximum(hair, browm * np.clip((skin_level - base) / 10, 0, 1))
    gain = (0.010 + 0.015 * cv2.GaussianBlur(hairy, (0, 0), 1 * K)) * alpha * (1 - eyehole)
    if BEARD > 0:   # the painted beard past the oval: its grain as relief too
        hh = bcov - cv2.GaussianBlur(bcov, (0, 0), 1.5 * K)          # each hair a ridge over the skin
        h = h * (1 - Dm) + np.clip(hh * 30, -12, 12) * Dm
        gain = gain * (1 - Dm) + 0.03 * Dm
        h = h.astype(np.float32)
    gx = cv2.Sobel(h, cv2.CV_32F, 1, 0, ksize=3) / 8; gy = cv2.Sobel(h, cv2.CV_32F, 0, 1, ksize=3) / 8
    nx2 = nx - gain * gx * K; ny2 = ny + gain * gy * K
    ln = np.sqrt(np.maximum(1, nx2 ** 2 + ny2 ** 2)); nx2 /= ln; ny2 /= ln
    out = np.zeros((512, 512, 3), np.uint8)
    out[..., 2] = np.clip((cv2.resize(nx2, (512, 512), interpolation=cv2.INTER_AREA) + 1) * 127.5 + .5, 0, 255)
    out[..., 1] = np.clip((cv2.resize(ny2, (512, 512), interpolation=cv2.INTER_AREA) + 1) * 127.5 + .5, 0, 255)
    out = mouthpull(out)
    cv2.imwrite(os.path.join(W, 'new_normal.png'), out)
    print('normal: photo relief added, mean |change|', round(float(np.abs(out[..., 1:].astype(int) - nm[..., 1:3]).mean()), 2))
print('done')
