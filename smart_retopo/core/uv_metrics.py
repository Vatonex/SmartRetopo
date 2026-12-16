"""Measured quality of a UV layout (pure NumPy, no Blender).

Every number here is computed from the actual UV and 3D coordinates; nothing
is estimated. Inputs are per-triangle arrays:

* ``verts`` (n, 3) 3D positions, ``tris`` (m, 3) vertex indices,
* ``uv_tris`` (m, 3, 2) UV coordinates per triangle corner (corner order = ``tris``).

Two triangles belong to the same UV island when they share a 3D edge and both
end points of that edge have the same UVs in both triangles.
"""

from __future__ import annotations

import time

import numpy as np

EPS_UV = 1e-6
TINY_ISLAND_SHARE = 0.001       # an island with less than 0.1 % of the surface is "very small"


def _edges(tris):
    """Unique undirected edges, and for every triangle corner c the edge (c, c+1)."""
    m = len(tris)
    a = np.concatenate([tris[:, 0], tris[:, 1], tris[:, 2]])
    b = np.concatenate([tris[:, 1], tris[:, 2], tris[:, 0]])
    key = np.stack([np.minimum(a, b), np.maximum(a, b)], 1)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    return uniq, inv.reshape(3, m).T          # (m, 3) edge id of corner edge c -> c+1


def _find(parent, x):
    root = x
    while parent[root] != root:
        root = parent[root]
    while parent[x] != root:
        parent[x], x = root, parent[x]
    return root


def uv_islands(tris, uv_tris):
    """UV island label per triangle, and a bool per unique edge: True = UV seam
    (an interior edge whose two triangles are not UV-connected). Also returns the
    unique edge array and the per-edge face count."""
    tris = np.asarray(tris, dtype=np.int64)
    m = len(tris)
    edges, te = _edges(tris)
    ne = len(edges)
    # the (up to) two triangles of every edge
    owner = np.full((ne, 2), -1, dtype=np.int64)
    corner = np.full((ne, 2), -1, dtype=np.int64)
    count = np.zeros(ne, dtype=np.int64)
    for c in range(3):
        for f in range(m):
            e = te[f, c]
            k = count[e]
            if k < 2:
                owner[e, k] = f
                corner[e, k] = c
            count[e] += 1
    parent = np.arange(m)
    seam = np.zeros(ne, dtype=bool)
    two = np.flatnonzero(count == 2)
    for e in two.tolist():
        f0, f1 = owner[e]
        c0, c1 = corner[e]
        # corner edge c goes from corner c to corner c+1; in the other triangle the
        # same edge runs either way
        p0, q0 = uv_tris[f0, c0], uv_tris[f0, (c0 + 1) % 3]
        v0 = tris[f0, c0]
        if tris[f1, c1] == v0:
            p1, q1 = uv_tris[f1, c1], uv_tris[f1, (c1 + 1) % 3]
        else:
            q1, p1 = uv_tris[f1, c1], uv_tris[f1, (c1 + 1) % 3]
        if np.abs(p0 - p1).max() < EPS_UV and np.abs(q0 - q1).max() < EPS_UV:
            ra, rb = _find(parent, f0), _find(parent, f1)
            if ra != rb:
                parent[ra] = rb
        else:
            seam[e] = True
    roots = np.array([_find(parent, i) for i in range(m)], dtype=np.int64)
    labels = np.unique(roots, return_inverse=True)[1] if m else roots
    return labels, seam, edges, count


def _jacobian_singular_values(verts, tris, uv_tris):
    """Singular values (s1 >= s2) of the 3D -> UV map of every triangle (signed s2)."""
    p = verts[tris]
    e1 = p[:, 1] - p[:, 0]
    e2 = p[:, 2] - p[:, 0]
    l1 = np.linalg.norm(e1, axis=1)
    x = e1 / np.maximum(l1, 1e-30)[:, None]
    n = np.cross(e1, e2)
    y = np.cross(n, x)
    y /= np.maximum(np.linalg.norm(y, axis=1), 1e-30)[:, None]
    # local 2D coordinates of the 3D triangle
    a = np.stack([l1, np.zeros(len(l1))], 1)
    b = np.stack([(e2 * x).sum(1), (e2 * y).sum(1)], 1)
    u1 = uv_tris[:, 1] - uv_tris[:, 0]
    u2 = uv_tris[:, 2] - uv_tris[:, 0]
    # J @ [a b] = [u1 u2]
    P = np.stack([a, b], 2)                      # (m, 2, 2) columns a, b
    U = np.stack([u1, u2], 2)
    det = P[:, 0, 0] * P[:, 1, 1] - P[:, 0, 1] * P[:, 1, 0]
    ok = np.abs(det) > 1e-30
    Pinv = np.zeros_like(P)
    Pinv[ok, 0, 0] = P[ok, 1, 1] / det[ok]
    Pinv[ok, 1, 1] = P[ok, 0, 0] / det[ok]
    Pinv[ok, 0, 1] = -P[ok, 0, 1] / det[ok]
    Pinv[ok, 1, 0] = -P[ok, 1, 0] / det[ok]
    J = U @ Pinv
    s = np.linalg.svd(J, compute_uv=False)
    sign = np.sign(np.linalg.det(J))
    return s[:, 0], s[:, 1] * sign, ok


def _raster_labels(uv_tris, labels, res):
    """Rasterise triangles at texel centres. Returns island label per texel
    (-1 empty) and the number of triangles covering each texel."""
    lab = np.full((res, res), -1, dtype=np.int64)
    cnt = np.zeros((res, res), dtype=np.int32)
    px = uv_tris * res - 0.5
    for f in range(len(uv_tris)):
        q = px[f]
        x0 = max(int(np.floor(q[:, 0].min())), 0)
        x1 = min(int(np.ceil(q[:, 0].max())), res - 1)
        y0 = max(int(np.floor(q[:, 1].min())), 0)
        y1 = min(int(np.ceil(q[:, 1].max())), res - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        xs = xs.ravel()
        ys = ys.ravel()
        a, b, c = q
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-14:
            continue
        w0 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / den
        w1 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / den
        w2 = 1.0 - w0 - w1
        # half-open rule against double counting on shared edges: strictly inside
        # or on an edge with a small positive tolerance only once
        inside = (w0 > 1e-9) & (w1 > 1e-9) & (w2 > 1e-9)
        xs, ys = xs[inside], ys[inside]
        cnt[ys, xs] += 1
        lab[ys, xs] = labels[f]
    return lab, cnt


def uv_quality(verts, tris, uv_tris, resolution=1024, padding_px=2, diag=None):
    """All UV quality metrics of one layout. See module docstring for inputs."""
    t0 = time.perf_counter()
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    uv_tris = np.asarray(uv_tris, dtype=np.float64)
    m = len(tris)
    if diag is None:
        diag = float(np.linalg.norm(verts.max(0) - verts.min(0))) if len(verts) else 1.0
    p = verts[tris]
    a3 = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    u1 = uv_tris[:, 1] - uv_tris[:, 0]
    u2 = uv_tris[:, 2] - uv_tris[:, 0]
    sa = 0.5 * (u1[:, 0] * u2[:, 1] - u1[:, 1] * u2[:, 0])
    auv = np.abs(sa)
    total3, totaluv = float(a3.sum()), float(auv.sum())

    labels, seam, edges, count = uv_islands(tris, uv_tris)
    k = int(labels.max()) + 1 if m else 0
    isl_area = np.bincount(labels, weights=a3, minlength=k)
    share = isl_area / max(total3, 1e-30)

    elen = np.linalg.norm(verts[edges[:, 0]] - verts[edges[:, 1]], axis=1)
    seam_len = float(elen[seam].sum())
    boundary_len = float(elen[count == 1].sum())

    # orientation: an island may be mirrored as a whole (fine for baking only if
    # consistent); a triangle whose sign disagrees with its island's majority is flipped
    pos = np.bincount(labels, weights=(sa > 0) * a3, minlength=k)
    neg = np.bincount(labels, weights=(sa < 0) * a3, minlength=k)
    maj_pos = pos >= neg
    flipped = ((sa > 0) != maj_pos[labels]) & (auv > 1e-16)
    zero_uv = auv <= 1e-16

    # distortion (area-weighted over the surface)
    valid = (a3 > 1e-20) & ~zero_uv
    w = a3[valid] / max(a3[valid].sum(), 1e-30)
    scale = totaluv / max(total3, 1e-30)
    r = (auv[valid] / a3[valid]) / max(scale, 1e-30)       # 1 = mean texel density
    area_dist = np.maximum(r, 1.0 / np.maximum(r, 1e-12))
    s1, s2, ok = _jacobian_singular_values(verts, tris, uv_tris)
    ang = np.abs(s1) / np.maximum(np.abs(s2), 1e-30)       # >= 1, 1 = conformal
    angv = ang[valid]
    logr = np.log(np.maximum(r, 1e-12))

    def wpct(x, q):
        o = np.argsort(x)
        cw = np.cumsum(w[o])
        return float(x[o][min(np.searchsorted(cw, q / 100.0), len(x) - 1)]) if len(x) else 0.0

    res = int(resolution)
    lab, cnt = _raster_labels(uv_tris, labels, res)
    covered = cnt > 0
    overlap_texels = int((cnt > 1).sum())        # any texel covered by two triangles
    # padding: texel pairs of different islands closer than padding_px
    pad_viol = 0
    rr = int(padding_px)
    if rr > 0:
        for dy in range(-rr, rr + 1):
            for dx in range(-rr, rr + 1):
                if (dx == 0 and dy == 0) or dx * dx + dy * dy > rr * rr:
                    continue
                sh = np.full_like(lab, -1)
                ys = slice(max(dy, 0), res + min(dy, 0))
                yd = slice(max(-dy, 0), res + min(-dy, 0))
                xs = slice(max(dx, 0), res + min(dx, 0))
                xd = slice(max(-dx, 0), res + min(-dx, 0))
                sh[yd, xd] = lab[ys, xs]
                pad_viol += int(((lab >= 0) & (sh >= 0) & (sh != lab)).sum())
        pad_viol //= 2

    return {
        "triangles": int(m),
        "islands": int(k),
        "tiny_islands": int((share < TINY_ISLAND_SHARE).sum()),
        "mean_island_share": float(share.mean()) if k else 0.0,
        "area_weighted_island_share": float((share * share).sum()) if k else 0.0,
        "largest_island_share": float(share.max()) if k else 0.0,
        "seam_length_rel": seam_len / max(diag, 1e-30),
        "boundary_length_rel": boundary_len / max(diag, 1e-30),
        "seam_edge_share": float(elen[seam].sum() / max(elen[count == 2].sum(), 1e-30)),
        "area_distortion_mean": float((area_dist * w).sum()) if len(w) else 0.0,
        "area_distortion_p95": wpct(area_dist, 95),
        "angular_distortion_mean": float((angv * w).sum()) if len(w) else 0.0,
        "angular_distortion_p95": wpct(angv, 95),
        "texel_density_std_log": float(np.sqrt((w * (logr - (w * logr).sum()) ** 2).sum())) if len(w) else 0.0,
        "flipped_triangles": int(flipped.sum()),
        "zero_area_uv_triangles": int(zero_uv.sum()),
        "overlap_texels": overlap_texels,
        "overlap_share": overlap_texels / max(int(covered.sum()), 1),
        "utilization": float(covered.mean()),
        "padding_px": int(padding_px),
        "padding_violations": int(pad_viol),
        "seconds_measure": time.perf_counter() - t0,
    }


def uv_valid(q, max_area_p95=None):
    """True when a layout is usable for baking: no overlaps, no flipped triangles,
    no degenerate UV triangles (and optionally bounded area distortion)."""
    if q["flipped_triangles"] or q["zero_area_uv_triangles"]:
        return False
    if q["overlap_share"] > 1e-4:
        return False
    if max_area_p95 is not None and q["area_distortion_p95"] > max_area_p95:
        return False
    return True
