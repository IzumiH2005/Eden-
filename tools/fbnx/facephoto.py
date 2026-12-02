#!/usr/bin/env python3
"""facephoto: photos of a player -> a new FC 27 face colour texture and specmask, in the game's UV space (2D facemaking).

The game's face colour texture is an unwrapped face: MediaPipe finds the same 478 landmarks on it as on the photos (facelm.py), so a
piecewise-affine warp (Delaunay on the texture's landmarks) brings each photo into UV space. The photos are blended by how squarely each
triangle faces the camera and by resolution, de-lit (their slow lighting replaced by the game texture's, in Lab), specular sheen damped;
the result replaces the game texture inside the face (but not under hair over the forehead: the hair mesh draws it), keeping EA's eyelids (the eyeballs are separate meshes), nostril detail and pores.
Facial hair (darker than the local skin around the mouth and chin) also darkens the specmask, as EA does for the eyebrows.

Around the mouth each photo counts by how closed its mouth is (teeth and the dark gap would land on the closed lips); with no sharp
closed-mouth photo (face < ~300 px wide) EA's lips are kept, recoloured to the photo's low frequencies.

  python facephoto.py <workdir> photo1 [photo2 ...] [--taper=PX] [--beard=PX]
  --taper=PX  a taper/fade haircut: the short hair EA paints on the scalp carried PX texels (at 512) further down the sides
              (temples, sideburns, around the ears; not the forehead nor the ears), as stubble thinning out downwards; matte in the
              specmask.  Without it the sides stop where the game's texture stops, which can show skin under the hair mesh's edge.
  --beard=PX  a full beard (cheeks, jaw, chin): the whole lower face below the nose may be facial hair (not only the moustache and
              chin), kept out of the lighting fit; the beard is carried PX texels (at 512) past the photos' edge, under the chin and
              down the jaw's sides, at the beard's own density and colour, matte in the specmask, with relief in the normal map.
  workdir holds the photos and their .lm.npy, color_bc1.png (the game's texture decoded) and its .lm.npy, specmask_bc4.png
  -> new_color.png, new_specmask.png (512x512, for facetex.py) and dbg_*.png"""
import sys, os, numpy as np, cv2
from scipy.spatial import Delaunay

W = sys.argv[1]; photos = [a for a in sys.argv[2:] if not a.startswith('--')]
TAPER = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--taper=')), 0)
BEARD = next((float(a.split('=')[1]) for a in sys.argv[2:] if a.startswith('--beard=')), 0)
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
    rng = np.random.default_rng(11)
    grain = cv2.GaussianBlur(rng.random((R, R)).astype(np.float32), (0, 0), .8 * K); grain = (grain - grain.mean()) / grain.std()
    amt = np.clip(1.5 * bext * (1 + .3 * grain), 0, 1)[..., None]
    bcol = np.median(photo_lab[hair > .5], 0)
    stub = res_lab.copy(); stub[..., 1:] = res_lab[..., 1:] * .5 + bcol[1:] * .5
    stub[..., 0] = bcol[0] + 8 + res_lab[..., 0] - cv2.GaussianBlur(res_lab[..., 0], (0, 0), 2 * K) + 3 * grain
    res_lab = res_lab * (1 - .85 * amt) + stub * (.85 * amt)
    print('beard carried past the oval over', int((bext > .1).sum() / K / K), 'texels (512), beard L', round(float(bcol[0]), 1))
res = cv2.cvtColor(res_lab.astype(np.float32), cv2.COLOR_LAB2RGB)
res512 = cv2.resize(np.clip(res, 0, 1), (512, 512), interpolation=cv2.INTER_AREA)
cv2.imwrite(os.path.join(W, 'new_color.png'), cv2.cvtColor((res512 * 255 + .5).astype(np.uint8), cv2.COLOR_RGB2BGR))

# specmask (one channel): facial hair as dark as the eyebrows are in EA's mask
sp = cv2.imread(os.path.join(W, 'specmask_bc4.png'))[..., 2].astype(np.float32) / 255
spR = cv2.resize(sp, (R, R), interpolation=cv2.INTER_CUBIC)
sk_v = np.median(spR[skin > .5]); br_v = np.median(spR[browm > .5])
print('specmask skin', sk_v, 'brows', br_v)
spN = spR * (1 - np.maximum(hair, bext) * (1 - br_v / sk_v)) * (1 - .3 * taper)
cv2.imwrite(os.path.join(W, 'new_specmask.png'), (cv2.resize(spN, (512, 512), interpolation=cv2.INTER_AREA) * 255 + .5).astype(np.uint8))
cv2.imwrite(os.path.join(W, 'dbg_hair.png'), (cv2.resize(hair, (512, 512)) * 255).astype(np.uint8))
cv2.imwrite(os.path.join(W, 'dbg_fhair.png'), (cv2.resize(fhair, (512, 512)) * 255).astype(np.uint8))
cv2.imwrite(os.path.join(W, 'dbg_alpha.png'), (cv2.resize(alpha, (512, 512)) * 255).astype(np.uint8))
for p, warped, w, _ in per:
    cv2.imwrite(os.path.join(W, f'dbg_warp_{p}.png'), cv2.cvtColor((cv2.resize(warped * w[..., None] ** .3, (512, 512)) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR))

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
        h = h * (1 - bext) + np.clip(cv2.cvtColor(res.astype(np.float32), cv2.COLOR_RGB2LAB)[..., 0] - cv2.GaussianBlur(cv2.cvtColor(res.astype(np.float32), cv2.COLOR_RGB2LAB)[..., 0], (0, 0), 2 * K), -12, 12) * bext
        gain = gain + 0.02 * bext
        h = h.astype(np.float32)
    gx = cv2.Sobel(h, cv2.CV_32F, 1, 0, ksize=3) / 8; gy = cv2.Sobel(h, cv2.CV_32F, 0, 1, ksize=3) / 8
    nx2 = nx - gain * gx * K; ny2 = ny + gain * gy * K
    ln = np.sqrt(np.maximum(1, nx2 ** 2 + ny2 ** 2)); nx2 /= ln; ny2 /= ln
    out = np.zeros((512, 512, 3), np.uint8)
    out[..., 2] = np.clip((cv2.resize(nx2, (512, 512), interpolation=cv2.INTER_AREA) + 1) * 127.5 + .5, 0, 255)
    out[..., 1] = np.clip((cv2.resize(ny2, (512, 512), interpolation=cv2.INTER_AREA) + 1) * 127.5 + .5, 0, 255)
    cv2.imwrite(os.path.join(W, 'new_normal.png'), out)
    print('normal: photo relief added, mean |change|', round(float(np.abs(out[..., 1:].astype(int) - nm[..., 1:3]).mean()), 2))
print('done')
