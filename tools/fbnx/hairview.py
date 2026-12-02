#!/usr/bin/env python3
"""hairview: a hairstyle on a player's head as it would roughly look (the head a lit surface, the hair its textured cards), from the
front, three-quarter, side and back, and the front laid over photos already in hairscan's frame (same scale and place: the photos'
eyes and mouth on the head's) -- to judge a hairswap.py result against the photos.

  python hairview.py <items.zip> <mod.zip or items.zip> <target id> <out.png> [--donor id] [--scan scan.json] [--photos a.jpg,b.jpg]
  (the hair is read from the mod's bundle when it is a mod of hairswap.py, else from items.zip)
"""
import numpy as np


def head_surface(head, max_edge=.018):
    """triangles over the base head's points: a Delaunay triangulation of (yaw angle around the vertical, height), the long ones
    (across ears, the top) dropped -- a closed enough surface for a preview"""
    from scipy.spatial import Delaunay
    c = np.array([0, head[:, 1].mean(), np.median(head[:, 2])])
    q = head - c
    th = np.arctan2(q[:, 0], q[:, 2]); r = np.hypot(q[:, 0], q[:, 2])
    uv = np.stack([th * np.median(r), q[:, 1]], 1)
    t = Delaunay(uv).simplices
    e = np.max([np.linalg.norm(head[t[:, i]] - head[t[:, (i + 1) % 3]], axis=1) for i in range(3)], 0)
    return t[e < max_edge]


def render(hair_pos, hair_tris, hair_uv, tex, cap_pos, cap_tris, head, yaws=(0, 40, 90, 180), size=512, box=None):
    import hairmesh
    ht = head_surface(head)
    allp = np.concatenate([hair_pos, head])
    box = box or hairmesh.frame_box(allp, yaws)
    out = []
    for y in yaws:
        c = hairmesh.Canvas(size, y, box)
        c.mesh(head, ht, color=(.62, .44, .33))
        c.mesh(cap_pos, cap_tris, color=(.10, .08, .07))
        c.mesh(hair_pos, hair_tris, hair_uv, tex, cutoff=.3)
        out.append(c.image(bg=(.93, .93, .93)))
    return np.concatenate(out, 1)


def front_on_canvas(hair_pos, hair_tris, hair_uv, tex, cap_pos, cap_tris, head):
    """the front view in hairscan's canvas (x -0.15..0.15, y 1.98..1.48, 2000 px/m)"""
    import hairscan as hs
    size = int((hs.YTOP - hs.YBOT) * hs.S)
    img = render(hair_pos, hair_tris, hair_uv, tex, cap_pos, cap_tris, head, yaws=(0,), size=size,
                 box=(0.0, (hs.YTOP + hs.YBOT) / 2, hs.YTOP - hs.YBOT))
    x0 = int((size - (hs.X1 - hs.X0) * hs.S) / 2)
    return img[:, x0:x0 + int((hs.X1 - hs.X0) * hs.S)]
