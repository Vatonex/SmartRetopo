"""Combination of individual analysis signals into one importance map.

All signals are per-vertex values in [0, 1]. They are combined with a
"probabilistic OR" so that one strong reason is enough to make a vertex
important and several weak reasons add up without exceeding 1::

    I = 1 - prod_k (1 - w_k * s_k)

The weights ``w_k`` come from the protection sliders in the UI.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .curvature import neighbour_mean


@dataclass
class ImportanceWeights:
    silhouette: float = 0.7
    sharp_edges: float = 0.8
    thin: float = 0.7
    detail: float = 0.4
    boundary: float = 0.8
    head: float = 0.5


GEOMETRIC = ("silhouette", "sharp_edges", "thin", "detail", "boundary")


def relative_contrast(values, lo_pct=60.0, hi_pct=97.0):
    """Map values so that the median-ish majority becomes 0 and the most
    distinctive few percent become 1 (smoothstep in between).

    AI meshes have some "feature" response almost everywhere; only what
    stands out *relative to the rest of the same model* is important.
    """
    v = np.asarray(values, dtype=np.float64)
    if len(v) == 0:
        return v
    lo = float(np.percentile(v, lo_pct))
    hi = float(np.percentile(v, hi_pct))
    if hi - lo < 1e-6:
        hi = lo + 1e-6
    t = np.clip((v - lo) / (hi - lo), 0.0, 1.0)
    # never boost a value above its absolute level by more than 2x
    return np.minimum(t * t * (3.0 - 2.0 * t), np.clip(2.0 * v, 0.0, 1.0))


def combine(mesh, signals: dict, weights: ImportanceWeights, smoothing: int = 1):
    """Combine named signals into importance in [0, 1].

    Geometric signals are combined with a probabilistic OR, spatially
    smoothed and contrast-normalised relative to the model. The head prior
    (if present) and open borders are added afterwards as absolute values.
    """
    keep = np.ones(mesh.n_verts)
    for name in GEOMETRIC:
        if name == "boundary":
            continue
        s = signals.get(name)
        if s is None:
            continue
        w = float(np.clip(getattr(weights, name), 0.0, 1.0))
        keep *= 1.0 - w * np.clip(s, 0.0, 1.0)
    imp = 1.0 - keep
    # light spatial smoothing so protection covers the immediate neighbourhood
    for _ in range(max(0, smoothing)):
        imp = np.maximum(imp, 0.6 * neighbour_mean(mesh, imp))
    imp = relative_contrast(imp)
    for name in ("boundary", "head"):
        s = signals.get(name)
        if s is not None:
            w = float(np.clip(getattr(weights, name), 0.0, 1.0))
            imp = 1.0 - (1.0 - imp) * (1.0 - w * np.clip(s, 0.0, 1.0))
    return np.clip(imp, 0.0, 1.0)


def head_region(mesh, fraction=0.14, up_axis=2):
    """Geometric head prior: 1 in the top ``fraction`` of the model's height
    (object space, ``up_axis``), fading out below. A heuristic for upright
    figures, not a semantic face detection."""
    if mesh.n_verts == 0 or fraction <= 0:
        return np.zeros(mesh.n_verts)
    z = mesh.verts[:, up_axis]
    zmin, zmax = float(z.min()), float(z.max())
    h = zmax - zmin
    if h <= 0:
        return np.zeros(mesh.n_verts)
    start = zmax - fraction * h
    fade = 0.35 * fraction * h
    t = np.clip((z - (start - fade)) / fade, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def heat_colors(values):
    """Blue (0) -> green -> yellow -> red (1) colour ramp, RGBA float."""
    v = np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0)
    stops = np.array([0.0, 0.33, 0.66, 1.0])
    cols = np.array([[0.05, 0.10, 0.60], [0.10, 0.70, 0.20], [0.95, 0.85, 0.10], [0.90, 0.05, 0.05]])
    rgb = np.stack([np.interp(v, stops, cols[:, k]) for k in range(3)], axis=1)
    return np.concatenate([rgb, np.ones((len(v), 1))], axis=1)
