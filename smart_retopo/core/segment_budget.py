"""Distribution of the global triangle budget over segments, and per-segment checks."""

from __future__ import annotations

import numpy as np

from .mesh_data import TriMesh


def floors(segmentation, min_floor: int = 12):
    """Minimum triangles per segment: the user's ``min_tris`` or ``min_floor``
    (never more than the segment has). Keeps small parts from vanishing."""
    return np.array([min(int(s.faces), max(int(s.min_tris), min_floor)) for s in segmentation.segments],
                    dtype=np.int64)


def balance(segmentation, counts, deviation, target: int, alpha: float = 1.0, protect_gain: float = 1.5):
    """Error-balancing budget for a second reduction pass.

    ``counts`` and ``deviation`` are the triangles and the measured 95th
    percentile deviation of every segment after a first, unconstrained pass.
    Segments that deviate more than average get more triangles, accurate ones
    give some up:  budget_i ~ counts_i * (deviation_i / mean)^alpha
    * detail_factor_i (* protect_gain if protected), scaled to ``target`` and
    clipped to [floor, faces]. Returns (budgets (k,) int, warnings)."""
    segs = segmentation.segments
    k = len(segs)
    n = np.asarray(counts, dtype=np.float64)
    d = np.asarray(deviation, dtype=np.float64)
    if k == 0 or n.sum() <= 0:
        return np.zeros(k, dtype=np.int64), []
    mean_d = float(np.average(d, weights=np.maximum(n, 1e-9))) if d.sum() > 0 else 1.0
    w = n * (np.maximum(d, 1e-12) / max(mean_d, 1e-12)) ** float(alpha)
    w *= np.array([max(0.0, s.detail_factor) * (protect_gain if s.protected else 1.0) for s in segs])
    lo = floors(segmentation)
    hi = np.array([s.faces for s in segs], dtype=np.int64)
    warnings = []
    target = int(target)
    if lo.sum() > target:
        warnings.append(f"The minimum triangle counts of the segments ({int(lo.sum())}) exceed the target "
                        f"({target}); the segment minimums are used.")
        return lo, warnings
    # water-filling: proportional share, clipped to [lo, hi]
    budget = np.zeros(k)
    fixed = np.zeros(k, dtype=bool)
    for _ in range(2 * k + 2):
        free = ~fixed
        if not free.any():
            break
        rest = target - budget[fixed].sum()
        cand = budget.copy()
        cand[free] = rest * w[free] / max(w[free].sum(), 1e-30)
        low = free & (cand < lo)
        high = free & (cand > hi)
        if not low.any() and not high.any():
            budget = cand
            break
        budget[low] = lo[low]
        budget[high] = hi[high]
        fixed |= low | high
    return np.clip(np.floor(budget).astype(np.int64), lo, hi), warnings


def vertex_factors(mesh: TriMesh, segmentation, labels=None):
    """Per-vertex detail factor and protection flag from the segment of each vertex."""
    from .segmentation import vertex_labels

    lab = segmentation.labels if labels is None else labels
    vl = vertex_labels(mesh, lab)
    det = np.array([s.detail_factor for s in segmentation.segments])
    prot = np.array([1.0 if s.protected else 0.0 for s in segmentation.segments])
    return det[vl], prot[vl], vl


def vertex_stylize(mesh: TriMesh, segmentation):
    """Per-vertex stylization factor from the segment of each vertex."""
    from .segmentation import vertex_labels

    vl = vertex_labels(mesh, segmentation.labels)
    return np.array([max(0.0, s.stylize_factor) for s in segmentation.segments])[vl]


def segment_deviation(original: TriMesh, labels, result: TriMesh, max_samples: int = 30000, seed: int = 0):
    """95th-percentile distance (% of the original's diagonal) from original
    surface samples of every segment to the result surface."""
    from mathutils import Vector

    from .thin_geometry import build_bvh

    diag = original.bbox_diagonal()
    k = int(np.max(labels)) + 1 if len(labels) else 0
    area = original.face_areas()
    rng = np.random.default_rng(seed)
    p = area / max(area.sum(), 1e-30)
    n = min(max_samples, 20 * original.n_tris)
    faces = rng.choice(original.n_tris, size=n, p=p)
    r1 = np.sqrt(rng.random(n))
    r2 = rng.random(n)
    t = original.tris[faces]
    v = original.verts
    pts = (1 - r1)[:, None] * v[t[:, 0]] + (r1 * (1 - r2))[:, None] * v[t[:, 1]] + (r1 * r2)[:, None] * v[t[:, 2]]
    bvh = build_bvh(result)
    d = np.empty(n)
    for i, q in enumerate(pts.tolist()):
        hit = bvh.find_nearest(Vector(q))
        d[i] = hit[3] if hit[0] is not None else np.inf
    seg = np.asarray(labels)[faces]
    out = np.zeros(k)
    for i in range(k):
        di = d[seg == i]
        out[i] = 100.0 * float(np.percentile(di, 95)) / diag if len(di) else 0.0
    return out
