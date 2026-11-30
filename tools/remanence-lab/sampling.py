import numpy as np
from scene import W, H
def bilinear(img, x, y):
    """img sampled at continuous pixel coords (pixel centres at i+0.5); clamps at borders."""
    fx = np.clip(x - 0.5, 0, W - 1.001); fy = np.clip(y - 0.5, 0, H - 1.001)
    x0 = np.floor(fx).astype(int); y0 = np.floor(fy).astype(int)
    ax = (fx - x0)[..., None] if img.ndim == 3 else fx - x0
    ay = (fy - y0)[..., None] if img.ndim == 3 else fy - y0
    a = img[y0, x0]; b = img[y0, x0 + 1]; c = img[y0 + 1, x0]; d = img[y0 + 1, x0 + 1]
    return (a * (1 - ax) + b * ax) * (1 - ay) + (c * (1 - ax) + d * ax) * ay
def nearest(img, x, y):
    xi = np.clip(np.floor(x).astype(int), 0, W - 1); yi = np.clip(np.floor(y).astype(int), 0, H - 1)
    return img[yi, xi]
def catmull(img, x, y):
    fx = x - 0.5; fy = y - 0.5
    x1 = np.floor(fx).astype(int); y1 = np.floor(fy).astype(int)
    tx = fx - x1; ty = fy - y1
    def w(t):
        t2 = t * t; t3 = t2 * t
        return [(-t3 + 2 * t2 - t) / 2, (3 * t3 - 5 * t2 + 2) / 2, (-3 * t3 + 4 * t2 + t) / 2, (t3 - t2) / 2]
    wx = w(tx); wy = w(ty); acc = 0
    for j in range(4):
        yy = np.clip(y1 - 1 + j, 0, H - 1)
        row = 0
        for i in range(4):
            xx = np.clip(x1 - 1 + i, 0, W - 1)
            row = row + img[yy, xx] * (wx[i][..., None] if img.ndim == 3 else wx[i])
        acc = acc + row * (wy[j][..., None] if img.ndim == 3 else wy[j])
    return acc
