"""Curvature and edge-wear maps (pure NumPy, no bpy).

Two sources are supported:

* **Low-poly edges** (default): the sharp edges of the optimized mesh itself
  are what a flat-shaded figure shows in Unreal, so the maps are rasterised
  directly in UV space from the distance of every texel to the nearest
  convex / concave feature edge. The result is crisp and aligned exactly with
  the visible geometry.
* **High-poly surface**: a signed multi-scale curvature of the original mesh,
  stored per vertex. The Blender backend bakes it onto the low-poly with
  Cycles (selected-to-active emission bake). This also captures details that
  only exist on the original.

Value conventions (both sources):

* curvature map: 0.5 = flat, > 0.5 convex, < 0.5 concave (Non-Color data);
* edge wear mask: 0 = no wear, 1 = full wear on convex edges.
"""

from __future__ import annotations

import numpy as np

from . import curvature as cv
from .mesh_data import TriMesh


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / max(e1 - e0, 1e-12), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ------------------------------------------------------------ high-poly source
def high_curvature_values(mesh: TriMesh, feature_size: float, contrast: float = 4.0):
    """Signed curvature per vertex of the original, mapped to [0, 1] (0.5 = flat).

    ``feature_size`` is a world-space length: curvature is measured at about
    this radius and at a quarter of it, so single noisy triangles of an AI
    mesh do not dominate. Positive (convex) values are > 0.5.
    """
    el = mesh.edge_lengths()
    mean_edge = float(el.mean()) if len(el) else 1.0
    s_big = int(np.clip((feature_size / max(mean_edge, 1e-12)) ** 2, 2, 200))
    s_small = max(1, s_big // 4)
    by_scale = cv.multiscale_curvature(mesh, scales=(s_small, s_big))
    # the stronger of the two scales, keeping the sign
    c = np.zeros(mesh.n_verts)
    for v in by_scale.values():
        take = np.abs(v) > np.abs(c)
        c[take] = v[take]
    c = cv.smooth_values(mesh, c, 1)
    return np.clip(0.5 + 0.5 * np.tanh(contrast * c), 0.0, 1.0)


def edge_wear_from_curvature(curv01, threshold: float = 0.3, width: float = 0.25):
    """Edge wear from curvature values in [0, 1] (only the convex half counts)."""
    convex = np.clip((np.asarray(curv01) - 0.5) * 2.0, 0.0, 1.0)
    return _smoothstep(threshold, threshold + width, convex)


# ------------------------------------------------------------- low-poly source
def feature_edges(verts, tris, min_angle_deg: float = 30.0, full_angle_deg: float = 60.0,
                  min_chain_length: float = 0.0):
    """Sharp edges of a triangle mesh with a signed strength.

    Returns (edges (k, 2) vertex pairs, strength (k,)) where strength is
    +1 for a fully convex edge, -1 for a fully concave one, ramping smoothly
    between ``min_angle_deg`` and ``full_angle_deg`` of dihedral angle.
    Boundary edges count as convex (they are silhouette edges of open parts).

    ``min_chain_length`` (world units) drops edges whose connected chain of
    same-sign sharp edges is shorter: on AI meshes, isolated short creases are
    mostly noise and would draw scattered dashes instead of clean lines.
    """
    mesh = TriMesh(verts, tris)
    edges, _ = mesh.edges()
    count, f0, f1 = mesh.edge_faces()
    fn = mesh.face_normals()
    fc = mesh.face_centers()
    lo = np.radians(min_angle_deg)
    hi = np.radians(max(full_angle_deg, min_angle_deg + 1.0))
    two = count == 2
    strength = np.zeros(len(edges))
    a, b = f0[two], f1[two]
    ang = np.arccos(np.clip((fn[a] * fn[b]).sum(1), -1.0, 1.0))
    # convex if the other face's centre lies below this face's plane
    convex = ((fc[b] - fc[a]) * fn[a]).sum(1) < 0.0
    st = _smoothstep(lo, hi, ang)
    st[ang < lo] = 0.0
    strength[two] = np.where(convex, st, -st)
    strength[count == 1] = 1.0
    keep = strength != 0.0
    e_out = edges[keep].astype(np.int64)
    s_out = strength[keep]
    if min_chain_length > 0.0 and len(e_out):
        ok = _long_chains(np.asarray(verts, dtype=np.float64), e_out, s_out, min_chain_length)
        e_out, s_out = e_out[ok], s_out[ok]
    return e_out, s_out


def _long_chains(verts, edges, strength, min_length):
    """Mask of edges in connected same-sign chains of total length >= min_length."""
    n = len(verts)
    keep = np.zeros(len(edges), dtype=bool)
    length = np.linalg.norm(verts[edges[:, 0]] - verts[edges[:, 1]], axis=1)
    for sign in (1.0, -1.0):
        sel = np.flatnonzero(np.sign(strength) == sign)
        if not len(sel):
            continue
        parent = np.arange(n)

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in edges[sel].tolist():
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
        roots = np.array([find(a) for a in edges[sel, 0].tolist()])
        uniq, inv = np.unique(roots, return_inverse=True)
        total = np.bincount(inv, weights=length[sel], minlength=len(uniq))
        keep[sel] = total[inv] >= min_length
    return keep


def _segment_distance(p, a, b):
    """Distance of points p (n, 3) to segment a-b."""
    ab = b - a
    t = np.clip(((p - a) @ ab) / max(float(ab @ ab), 1e-30), 0.0, 1.0)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def rasterize_edge_maps(verts, tris, uv_tris, resolution: int, edges, strength, width: float,
                        wear_threshold: float = 0.0):
    """Progress generator: curvature and edge-wear images from feature edges.

    ``uv_tris`` is (m, 3, 2) UVs per triangle (corner order = ``tris``),
    ``width`` the world-space half width of the edge band. Yields progress
    fractions and returns (curvature (res, res), wear (res, res), covered
    (res, res) bool); row 0 is
    V = 0 (Blender's image pixel order).
    """
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    res = int(resolution)
    conv = np.zeros((res, res))
    conc = np.zeros((res, res))
    covered = np.zeros((res, res), dtype=bool)
    width = max(float(width), 1e-12)

    # feature edges incident to every vertex
    inc = [[] for _ in range(len(verts))]
    for k, (a, b) in enumerate(np.asarray(edges).tolist()):
        inc[a].append(k)
        inc[b].append(k)
    E = np.asarray(edges)
    S = np.asarray(strength)

    m = len(tris)
    px = uv_tris * res - 0.5  # pixel-centre coordinates
    step = max(1, m // 50)
    for f in range(m):
        if f % step == 0:
            yield f / max(m, 1)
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
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        xs, ys = xs[inside], ys[inside]
        bary = np.stack([w0[inside], w1[inside], w2[inside]], 1)
        p3 = bary @ verts[tris[f]]
        covered[ys, xs] = True
        cand = set()
        for v in tris[f].tolist():
            cand.update(inc[v])
        if not cand:
            continue
        cv_ = np.zeros(len(xs))
        cc_ = np.zeros(len(xs))
        for k in cand:
            d = _segment_distance(p3, verts[E[k, 0]], verts[E[k, 1]])
            fall = 1.0 - _smoothstep(0.0, 1.0, d / width)
            s = S[k]
            if s > 0:
                np.maximum(cv_, s * fall, out=cv_)
            else:
                np.maximum(cc_, -s * fall, out=cc_)
        np.maximum(conv[ys, xs], cv_, out=cv_)
        np.maximum(conc[ys, xs], cc_, out=cc_)
        conv[ys, xs] = cv_
        conc[ys, xs] = cc_
    curvature = np.clip(0.5 + 0.5 * (conv - conc), 0.0, 1.0)
    wear = _smoothstep(wear_threshold, 1.0, conv) if wear_threshold > 0 else conv
    return curvature, wear, covered


def dilate(image, covered, pixels: int):
    """Extend covered texels into empty ones by ``pixels`` (bake margin).

    Returns (image, covered-after-dilation)."""
    img = np.array(image, dtype=np.float64, copy=True)
    cov = np.array(covered, dtype=bool, copy=True)
    for _ in range(int(pixels)):
        if cov.all():
            break
        acc = np.zeros_like(img)
        cnt = np.zeros(img.shape)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh_img = np.roll(img, (dy, dx), axis=(0, 1))
            sh_cov = np.roll(cov, (dy, dx), axis=(0, 1))
            # no wrap-around at the image border
            if dy == 1:
                sh_cov[0, :] = False
            elif dy == -1:
                sh_cov[-1, :] = False
            if dx == 1:
                sh_cov[:, 0] = False
            elif dx == -1:
                sh_cov[:, -1] = False
            acc += np.where(sh_cov, sh_img, 0.0)
            cnt += sh_cov
        grow = (~cov) & (cnt > 0)
        img[grow] = acc[grow] / cnt[grow]
        cov |= grow
    return img, cov


def fill_value(image, covered, value):
    """Set texels outside every UV island (after dilation) to a neutral value."""
    out = np.array(image, copy=True)
    out[~covered] = value
    return out
