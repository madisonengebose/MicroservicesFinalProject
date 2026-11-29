"""Color science for palette extraction and paint matching.

Pipeline:
  photo pixels (sRGB) -> CIELAB -> k-means clustering -> dominant colors
  dominant color vs each paint swatch -> CIEDE2000 distance -> closest paints

Everything is vectorized with NumPy so a whole image (or a whole paint
collection) is processed in a handful of array operations.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

_M_RGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
])
_M_XYZ_TO_RGB = np.linalg.inv(_M_RGB_TO_XYZ)
_WHITE_D65 = np.array([0.95047, 1.0, 1.08883])
_EPS = (6 / 29) ** 3
_KAPPA = 3 * (6 / 29) ** 2


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(rgb) -> str:
    r, g, b = (int(round(float(c))) for c in np.clip(rgb, 0, 255))
    return f"#{r:02x}{g:02x}{b:02x}"


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """(..., 3) array of 0-255 sRGB values -> (..., 3) array of CIELAB values."""
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = linear @ _M_RGB_TO_XYZ.T / _WHITE_D65
    f = np.where(xyz > _EPS, np.cbrt(xyz), xyz / _KAPPA + 4 / 29)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    """(..., 3) CIELAB -> (..., 3) sRGB in 0-255 (clipped to the displayable gamut)."""
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], axis=-1)
    xyz = np.where(f > 6 / 29, f ** 3, _KAPPA * (f - 4 / 29)) * _WHITE_D65
    linear = np.clip(xyz @ _M_XYZ_TO_RGB.T, 0, 1)
    c = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
    return np.clip(c * 255, 0, 255)


def ciede2000(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """CIEDE2000 color difference (Sharma, Wu & Dalal 2005). Inputs broadcast,
    so ciede2000(a[:, None, :], b[None, :, :]) gives a full distance matrix."""
    lab1, lab2 = np.asarray(lab1, float), np.asarray(lab2, float)
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]

    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    C_bar7 = ((C1 + C2) / 2) ** 7
    G = 0.5 * (1 - np.sqrt(C_bar7 / (C_bar7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360

    dLp = L2 - L1
    dCp = C2p - C1p
    dhp = h2p - h1p
    dhp = np.where(dhp > 180, dhp - 360, np.where(dhp < -180, dhp + 360, dhp))
    chroma_zero = (C1p * C2p) == 0
    dhp = np.where(chroma_zero, 0, dhp)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp / 2))

    Lbp = (L1 + L2) / 2
    Cbp = (C1p + C2p) / 2
    h_sum = h1p + h2p
    hbp = np.where(
        chroma_zero, h_sum,
        np.where(np.abs(h1p - h2p) <= 180, h_sum / 2,
                 np.where(h_sum < 360, (h_sum + 360) / 2, (h_sum - 360) / 2)),
    )
    T = (1 - 0.17 * np.cos(np.radians(hbp - 30)) + 0.24 * np.cos(np.radians(2 * hbp))
         + 0.32 * np.cos(np.radians(3 * hbp + 6)) - 0.20 * np.cos(np.radians(4 * hbp - 63)))
    d_theta = 30 * np.exp(-(((hbp - 275) / 25) ** 2))
    Cbp7 = Cbp ** 7
    R_C = 2 * np.sqrt(Cbp7 / (Cbp7 + 25 ** 7))
    S_L = 1 + (0.015 * (Lbp - 50) ** 2) / np.sqrt(20 + (Lbp - 50) ** 2)
    S_C = 1 + 0.045 * Cbp
    S_H = 1 + 0.015 * Cbp * T
    R_T = -np.sin(np.radians(2 * d_theta)) * R_C

    return np.sqrt((dLp / S_L) ** 2 + (dCp / S_C) ** 2 + (dHp / S_H) ** 2
                   + R_T * (dCp / S_C) * (dHp / S_H))


def _sq_dist(points: np.ndarray, centers: np.ndarray) -> np.ndarray:
    """Squared distance from every point to every center, as one matrix product:
    |p - c|^2 = |p|^2 - 2 p.c + |c|^2 (much faster than building an n x k x 3 array)."""
    return ((points ** 2).sum(1)[:, None] - 2 * points @ centers.T + (centers ** 2).sum(1)[None, :])


def kmeans(points: np.ndarray, k: int, iterations: int = 25, seed: int = 42, sample: int = 4000):
    """k-means with k-means++ seeding. Returns (centers, labels for *all* points).
    A fixed seed makes the same photo always give the same palette.

    The centers are fitted on a random sample of at most `sample` points: a few
    thousand pixels describe a photo's palette just as well as all of them, at a
    fraction of the cost. Every point is then labelled, so color shares stay exact."""
    rng = np.random.default_rng(seed)
    n = len(points)
    k = min(k, n)
    fit = points if n <= sample else points[rng.choice(n, sample, replace=False)]
    m = len(fit)

    centers = [fit[rng.integers(m)]]
    d2 = np.sum((fit - centers[0]) ** 2, axis=1)
    for _ in range(1, k):
        total = d2.sum()
        idx = rng.integers(m) if total == 0 else rng.choice(m, p=d2 / total)
        centers.append(fit[idx])
        d2 = np.minimum(d2, np.sum((fit - fit[idx]) ** 2, axis=1))
    centers = np.array(centers)

    for _ in range(iterations):
        dist = _sq_dist(fit, centers)
        labels = dist.argmin(axis=1)
        counts = np.bincount(labels, minlength=k)
        # Sum of each cluster's points, all clusters at once
        sums = np.stack([np.bincount(labels, weights=fit[:, c], minlength=k) for c in range(3)], axis=1)
        new_centers = np.where(counts[:, None] > 0, sums / np.maximum(counts, 1)[:, None],
                               fit[dist.min(axis=1).argmax()])  # empty cluster: re-seed at worst fit
        shift = np.abs(new_centers - centers).max()
        centers = new_centers
        if shift < 0.05:
            break
    return centers, _sq_dist(points, centers).argmin(axis=1)


def extract_palette(img: Image.Image, k: int = 5, sample_side: int = 160) -> list[dict]:
    """Return the k dominant colors of an image, largest share first."""
    img = img.convert("RGBA")
    img.thumbnail((sample_side, sample_side))
    px = np.asarray(img, dtype=np.float64).reshape(-1, 4)
    px = px[px[:, 3] >= 128][:, :3]
    if len(px) == 0:
        return []

    lab = srgb_to_lab(px)
    centers, labels = kmeans(lab, k)
    counts = np.bincount(labels, minlength=len(centers))
    order = np.argsort(-counts)

    palette = []
    for j in order:
        if counts[j] == 0:
            continue
        rgb = px[labels == j].mean(axis=0)
        palette.append({
            "hex": rgb_to_hex(rgb),
            "rgb": [int(round(c)) for c in rgb],
            "lab": [round(float(v), 2) for v in centers[j]],
            "share": round(float(counts[j] / len(labels)), 4),
        })
    return palette


def swatch_color(img: Image.Image, crop: float = 0.7) -> dict:
    """The single color of a paint swatch photo (e.g. a manufacturer's swatch image).

    - Crop to the middle 70%, so borders, labels and white backgrounds at the edges are ignored.
    - Cluster the pixels into 3 groups and keep the biggest one: that is the paint itself,
      not glare from brush texture or shadow.
    - Take the *median* of that group, which is less affected by stray bright or dark
      pixels than the average.
    """
    img = img.convert("RGBA")
    w, h = img.size
    cw, ch = max(1, int(w * crop)), max(1, int(h * crop))
    img = img.crop(((w - cw) // 2, (h - ch) // 2, (w + cw) // 2, (h + ch) // 2))
    img.thumbnail((120, 120))
    px = np.asarray(img, dtype=np.float64).reshape(-1, 4)
    px = px[px[:, 3] >= 128][:, :3]
    if len(px) == 0:
        raise ValueError("The image has no visible pixels")

    centers, labels = kmeans(srgb_to_lab(px), 3)
    counts = np.bincount(labels, minlength=len(centers))
    main = counts.argmax()
    rgb = np.median(px[labels == main], axis=0)
    return {
        "hex": rgb_to_hex(rgb),
        "rgb": [int(round(c)) for c in rgb],
        "coverage": round(float(counts[main] / len(labels)), 3),
    }


def quality_label(delta_e: float, threshold: float) -> str:
    if delta_e <= threshold / 3:
        return "great"
    if delta_e <= threshold * 2 / 3:
        return "good"
    if delta_e <= threshold:
        return "fair"
    return "none"


def mixing_hint(target_lab: np.ndarray, paint_lab: np.ndarray, delta_e: float) -> str | None:
    """A plain-language nudge for how to adjust the closest paint."""
    if delta_e <= 3:
        return None
    dL = target_lab[0] - paint_lab[0]
    target_chroma = float(np.hypot(target_lab[1], target_lab[2]))
    paint_chroma = float(np.hypot(paint_lab[1], paint_lab[2]))
    dC = target_chroma - paint_chroma
    hints = []
    if dL > 6:
        hints.append("lighten with white")
    elif dL < -6:
        hints.append("darken slightly (a touch of a dark neutral)")
    if dC < -8:
        hints.append("mute it (a little gray or its complement)")
    elif dC > 8:
        hints.append("the photo color is more vivid than this paint")
    if not hints:
        return "hue differs a little - test a small mix"
    return "; ".join(hints).capitalize()


def match_colors(colors: list[str], paints: list[dict], top_k: int = 3,
                 threshold: float = 15.0) -> list[dict]:
    """For each target color (hex), rank the user's paints by CIEDE2000."""
    results = []
    if not colors:
        return results
    target_lab = srgb_to_lab(np.array([hex_to_rgb(c) for c in colors]))
    if not paints:
        return [{"hex": c, "options": [], "best": None, "no_close_match": True} for c in colors]

    paint_lab = srgb_to_lab(np.array([hex_to_rgb(p["hex"]) for p in paints]))
    distances = ciede2000(target_lab[:, None, :], paint_lab[None, :, :])

    for i, color in enumerate(colors):
        order = np.argsort(distances[i])[:top_k]
        options = []
        for j in order:
            d = float(distances[i, j])
            options.append({
                "paint_id": paints[j].get("id"),
                "name": paints[j]["name"],
                "brand": paints[j].get("brand", ""),
                "hex": paints[j]["hex"],
                "delta_e": round(d, 2),
                "quality": quality_label(d, threshold),
                "hint": mixing_hint(target_lab[i], paint_lab[j], d),
            })
        best = options[0]
        results.append({
            "hex": color,
            "options": options,
            "best": best,
            "no_close_match": best["delta_e"] > threshold,
        })
    return results
