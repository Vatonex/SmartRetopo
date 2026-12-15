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


SIGNALS = ("silhouette", "sharp_edges", "thin", "detail", "boundary")


def combine(mesh, signals: dict, weights: ImportanceWeights, smoothing: int = 1):
    """Combine named signals (see ``SIGNALS``) into importance in [0, 1]."""
    keep = np.ones(mesh.n_verts)
    for name in SIGNALS:
        s = signals.get(name)
        if s is None:
            continue
        w = float(np.clip(getattr(weights, name), 0.0, 1.0))
        keep *= 1.0 - w * np.clip(s, 0.0, 1.0)
    imp = 1.0 - keep
    # light spatial smoothing so protection covers the immediate neighbourhood
    for _ in range(max(0, smoothing)):
        imp = np.maximum(imp, 0.6 * neighbour_mean(mesh, imp))
    return np.clip(imp, 0.0, 1.0)


def heat_colors(values):
    """Blue (0) -> green -> yellow -> red (1) colour ramp, RGBA float."""
    v = np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0)
    stops = np.array([0.0, 0.33, 0.66, 1.0])
    cols = np.array([[0.05, 0.10, 0.60], [0.10, 0.70, 0.20], [0.95, 0.85, 0.10], [0.90, 0.05, 0.05]])
    rgb = np.stack([np.interp(v, stops, cols[:, k]) for k in range(3)], axis=1)
    return np.concatenate([rgb, np.ones((len(v), 1))], axis=1)
