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


def vertex_angle_deficit(verts, tris):
    """360 degrees minus the sum of the triangle corner angles at every vertex (degrees).

    Large positive values are pointed, convex tips (a cube corner has 90, a thin spike
    150 and more); flat and saddle vertices are near zero or negative. Vertices on open
    borders get 0 (no reliable value)."""
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    p = verts[tris]
    total = np.zeros(len(verts))
    for c in range(3):
        a = p[:, (c + 1) % 3] - p[:, c]
        b = p[:, (c + 2) % 3] - p[:, c]
        den = np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-30)
        np.add.at(total, tris[:, c], np.degrees(np.arccos(np.clip((a * b).sum(1) / den, -1.0, 1.0))))
    deficit = 360.0 - total
    mesh = TriMesh(verts, tris)
    edges, _ = mesh.edges()
    count, _f0, _f1 = mesh.edge_faces()
    border = np.zeros(len(verts), dtype=bool)
    border[edges[count != 2].ravel()] = True
    deficit[border] = 0.0
    used = np.zeros(len(verts), dtype=bool)
    used[tris.ravel()] = True
    deficit[~used] = 0.0
    return deficit


def glint_chain_distance(verts, edges, tips, bend_deg=35.0):
    """Distance along the highlight edges from every vertex to the nearest anchor.

    Anchors are chain ends and junctions (not exactly two highlight edges), pointed
    tips and sharp bends of a chain (direction change above ``bend_deg``). Vertices
    not connected to an anchor get infinity."""
    import heapq

    verts = np.asarray(verts, dtype=np.float64)
    n = len(verts)
    real = edges[edges[:, 0] != edges[:, 1]]
    nb = [[] for _ in range(n)]
    for a, b in real.tolist():
        ln = float(np.linalg.norm(verts[a] - verts[b]))
        nb[a].append((b, ln))
        nb[b].append((a, ln))
    anchor = np.zeros(n, dtype=bool)
    anchor[np.asarray(tips, dtype=np.int64)] = True
    for v in range(n):
        k = len(nb[v])
        if k == 0:
            continue
        if k != 2:
            anchor[v] = True
            continue
        d1 = verts[nb[v][0][0]] - verts[v]
        d2 = verts[nb[v][1][0]] - verts[v]
        c = float(d1 @ d2) / max(float(np.linalg.norm(d1) * np.linalg.norm(d2)), 1e-30)
        if np.degrees(np.arccos(np.clip(-c, -1.0, 1.0))) > bend_deg:      # deviation from straight
            anchor[v] = True
    dist = np.full(n, np.inf)
    heap = [(0.0, int(v)) for v in np.flatnonzero(anchor)]
    for _d, v in heap:
        dist[v] = 0.0
    heapq.heapify(heap)
    while heap:
        d, v = heapq.heappop(heap)
        if d > dist[v]:
            continue
        for w, ln in nb[v]:
            if d + ln < dist[w]:
                dist[w] = d + ln
                heapq.heappush(heap, (d + ln, w))
    return dist, anchor


def highlight_edges(verts, tris, min_angle_deg=70.0, tip_deficit_deg=100.0, min_chain_length=0.0):
    """Edges and tips for the edge highlight mask (sharp accents only).

    Convex edges from ``min_angle_deg`` (full strength 20 degrees above), short chains
    dropped. Pointed tips (angle deficit >= ``tip_deficit_deg``) are returned separately:
    they are no dots in the mask, but anchors where glints start. Returns
    (edges (k, 2), strength (k,), tip vertex ids)."""
    e, st = feature_edges(verts, tris, min_angle_deg, min_angle_deg + 20.0, min_chain_length=min_chain_length)
    keep = st > 0
    e, st = e[keep], st[keep]
    deficit = vertex_angle_deficit(verts, tris)
    tips = np.flatnonzero(deficit >= tip_deficit_deg)
    return e.astype(np.int64), st, tips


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


def _hash3(i, j, k, ch):
    """Deterministic pseudo-random values in [0, 1) for integer lattice points."""
    x = np.sin(i * 127.1 + j * 311.7 + k * 74.7 + ch * 19.19) * 43758.5453
    return x - np.floor(x)


def value_noise3(p, spacing, ch=0):
    """Smooth 3D value noise in [0, 1] (continuous across edges and vertices)."""
    q = np.asarray(p, dtype=np.float64) / max(spacing, 1e-12)
    i = np.floor(q)
    f = q - i
    f = f * f * (3.0 - 2.0 * f)
    out = np.zeros(len(q))
    for dx in (0, 1):
        wx = f[:, 0] if dx else 1.0 - f[:, 0]
        for dy in (0, 1):
            wy = f[:, 1] if dy else 1.0 - f[:, 1]
            for dz in (0, 1):
                wz = f[:, 2] if dz else 1.0 - f[:, 2]
                out += wx * wy * wz * _hash3(i[:, 0] + dx, i[:, 1] + dy, i[:, 2] + dz, ch)
    return out


def worn_noise(p, width, min_feature=0.0):
    """The four noise channels of ``worn_edge_profile`` (they depend on the position only).

    ``min_feature`` (world size, 0 = off) band-limits the noise: no channel varies on a
    scale finer than this, so the chips cannot alias into striped "zipper" lines when a
    texel is not much smaller than the line."""
    m = float(min_feature)
    return (value_noise3(p, max(4.0 * width, 2.0 * m), 0), value_noise3(p, max(0.9 * width, m), 1),
            value_noise3(p, max(6.0 * width, 2.0 * m), 2), value_noise3(p, max(3.0 * width, 1.5 * m), 3))


def worn_edge_profile(p, d, strength, width, variation, texel, keep=None, noise=None):
    """Crisp, worn edge line at surface points ``p`` with distance ``d`` to the edge.

    Thickness, opacity and chipped gaps vary with a 3D noise of the position,
    so neighbouring edges and corners blend without seams. ``width`` is the
    largest half width; a one-texel anti-aliased border (``texel`` = world size
    of a texel) keeps the line sharp instead of blurred. Like Blender's cavity
    shading, weak edges give thin, faint lines and sharp edges thick, bright
    ones. ``keep`` (0..1 per point) suppresses worn-off gaps, e.g. near corners.
    ``noise``: the result of ``worn_noise(p, width)`` if already computed for ``p``."""
    v = float(np.clip(variation, 0.0, 1.0))
    # slow thickness change, small chips along the border, opacity change, worn-off gaps
    n_w, n_r, n_a, n_g = noise if noise is not None else worn_noise(p, width)
    st = np.clip(strength, 0.0, 1.0)
    half = width * (0.35 + 0.65 * st) * (1.0 - v * (0.75 * n_w + 0.3 * n_r))
    half = np.maximum(half, 0.0)
    line = np.clip((half - d) / max(texel, 1e-12) + 0.5, 0.0, 1.0)
    alpha = (0.25 + 0.75 * st) * (1.0 - 0.6 * v * n_a)
    gap = _smoothstep(0.28 * v, 0.28 * v + 0.08, n_g) if v > 0 else 1.0
    if keep is not None:
        gap = np.maximum(gap, keep)
    return line * alpha * gap


def corner_vertices(edges, strength, n_verts, min_edges=3, min_strength=0.15):
    """Vertices where at least ``min_edges`` convex feature edges meet, with a
    corner strength (mean of the three strongest edges)."""
    E = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    S = np.asarray(strength, dtype=np.float64)
    inc = [[] for _ in range(n_verts)]
    for (a, b), s in zip(E.tolist(), S.tolist()):
        if s >= min_strength:
            inc[a].append(s)
            inc[b].append(s)
    out = np.zeros(n_verts)
    for i, lst in enumerate(inc):
        if len(lst) >= min_edges:
            out[i] = float(np.mean(sorted(lst)[-3:]))
    return out


def rasterize_edge_maps(verts, tris, uv_tris, resolution: int, edges, strength, width: float,
                        wear_threshold: float = 0.0, style: str = "SOFT", variation: float = 0.7,
                        chain_dist=None, glint_length: float = 0.0, corner_dots: bool = True,
                        noise_min_feature: float = 0.0):
    """Progress generator: curvature and edge-wear images from feature edges.

    ``uv_tris`` is (m, 3, 2) UVs per triangle (corner order = ``tris``),
    ``width`` the world-space half width of the edge band. ``style``: SOFT =
    smooth fall-off (until 0.10), WORN = crisp worn lines whose thickness,
    opacity and gaps vary along the edge (``variation`` 0..1); only the
    edge-wear image depends on the style. Yields progress
    fractions and returns (curvature (res, res), wear (res, res), covered
    (res, res) bool); row 0 is
    V = 0 (Blender's image pixel order).
    """
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    res = int(resolution)
    conv = np.zeros((res, res))
    conc = np.zeros((res, res))
    worn = np.zeros((res, res)) if style == "WORN" else None
    covered = np.zeros((res, res), dtype=bool)
    width = max(float(width), 1e-12)

    # feature edges incident to every vertex
    inc = [[] for _ in range(len(verts))]
    for k, (a, b) in enumerate(np.asarray(edges).tolist()):
        inc[a].append(k)
        inc[b].append(k)
    E = np.asarray(edges)
    S = np.asarray(strength)

    corners = corner_vertices(E, S, len(verts)) if worn is not None else None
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
        tri_corners = [] if corners is None else [vi for vi in tris[f].tolist() if corners[vi] > 0]
        if not cand and not tri_corners:
            continue
        cv_ = np.zeros(len(xs))
        cc_ = np.zeros(len(xs))
        noise = None                      # worn noise of these points, computed once per triangle
        if worn is not None:
            wv_ = np.zeros(len(xs))
            tv = verts[tris[f]]
            a3 = 0.5 * np.linalg.norm(np.cross(tv[1] - tv[0], tv[2] - tv[0]))
            auv = 0.5 * abs(den)          # triangle area in pixels
            texel = float(np.sqrt(a3 / auv)) if auv > 1e-12 else width
            keep = np.zeros(len(xs))
            for vi in tri_corners:
                dc = np.linalg.norm(p3 - verts[vi], axis=1)
                r = width * (0.45 + 0.4 * corners[vi])
                # the lines meet in a crisp, slightly brighter junction (about one line width),
                # and do not wear off right next to the corner
                spot = np.clip((r - dc) / max(texel, 1e-12) + 0.5, 0.0, 1.0) * (0.6 + 0.4 * corners[vi])
                if corner_dots:                      # bright junction dots (0.11 - 0.16)
                    np.maximum(wv_, spot, out=wv_)
                np.maximum(keep, 1.0 - _smoothstep(2.0 * r, 6.0 * r, dc), out=keep)
        for k in cand:
            pa, pb = verts[E[k, 0]], verts[E[k, 1]]
            d = _segment_distance(p3, pa, pb)
            fall = 1.0 - _smoothstep(0.0, 1.0, d / width)
            s = S[k]
            if s > 0:
                np.maximum(cv_, s * fall, out=cv_)
                if worn is not None:
                    if noise is None:
                        noise = worn_noise(p3, width, noise_min_feature)
                    prof = worn_edge_profile(p3, d, s, width, variation, texel, keep, noise)
                    if chain_dist is not None and glint_length > 0:
                        # highlight: the line only lives near ends, corners and tips of its chain
                        # and fades out along the edge (distance along the chain)
                        ab = pb - pa
                        ln = float(np.sqrt(ab @ ab))
                        tt = np.clip(((p3 - pa) @ ab) / max(ln * ln, 1e-30), 0.0, 1.0)
                        along = np.minimum(chain_dist[E[k, 0]] + tt * ln, chain_dist[E[k, 1]] + (1.0 - tt) * ln)
                        prof = prof * (1.0 - _smoothstep(0.35 * glint_length, glint_length, along))
                    np.maximum(wv_, prof, out=wv_)
            else:
                np.maximum(cc_, -s * fall, out=cc_)
        if worn is not None:
            np.maximum(worn[ys, xs], wv_, out=wv_)
            worn[ys, xs] = wv_
        np.maximum(conv[ys, xs], cv_, out=cv_)
        np.maximum(conc[ys, xs], cc_, out=cc_)
        conv[ys, xs] = cv_
        conc[ys, xs] = cc_
    curvature = np.clip(0.5 + 0.5 * (conv - conc), 0.0, 1.0)
    if worn is not None:
        wear = worn
    else:
        wear = _smoothstep(wear_threshold, 1.0, conv) if wear_threshold > 0 else conv
    return curvature, wear, covered


def median_texel(verts, tris, uv_tris, resolution):
    """World size of one texel (area-weighted median over the triangles)."""
    v = np.asarray(verts, dtype=np.float64)
    p = v[np.asarray(tris)]
    a3 = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    u1 = uv_tris[:, 1] - uv_tris[:, 0]
    u2 = uv_tris[:, 2] - uv_tris[:, 0]
    au = 0.5 * np.abs(u1[:, 0] * u2[:, 1] - u1[:, 1] * u2[:, 0]) * float(resolution) ** 2
    ok = (au > 1e-12) & (a3 > 0)
    if not ok.any():
        return 0.0
    t = np.sqrt(a3[ok] / au[ok])
    o = np.argsort(t)
    cw = np.cumsum(a3[ok][o])
    return float(t[o][np.searchsorted(cw, 0.5 * cw[-1])])


def rasterize_edge_maps_ss(verts, tris, uv_tris, resolution: int, edges, strength, width: float,
                           supersample: int = 1, **kw):
    """``rasterize_edge_maps`` with anti-aliasing: rendered at ``supersample`` times the
    resolution and averaged down (only covered sub-texels count, so island borders do
    not darken). ``supersample`` 1 is exactly the plain rasteriser."""
    ss = max(1, int(supersample))
    if kw.get("noise_texels", 0) and "noise_min_feature" not in kw:
        kw["noise_min_feature"] = kw.pop("noise_texels") * median_texel(verts, tris, uv_tris, resolution)
    kw.pop("noise_texels", None)
    gen = rasterize_edge_maps(verts, tris, uv_tris, int(resolution) * ss, edges, strength, width, **kw)
    try:
        while True:
            yield next(gen)
    except StopIteration as stop:
        curv, wear, cov = stop.value
    if ss == 1:
        return curv, wear, cov
    res = int(resolution)

    def down(img):
        w = cov.reshape(res, ss, res, ss).sum((1, 3)).astype(np.float64)
        v = (img * cov).reshape(res, ss, res, ss).sum((1, 3))
        out = np.zeros((res, res))
        ok = w > 0
        out[ok] = v[ok] / w[ok]
        return out, ok

    c2, ok = down(curv)
    w2, _ = down(wear)
    return c2, w2, ok


def upscale(image, res):
    """Bilinear resize of a square image to ``res`` x ``res`` (texel centres aligned)."""
    img = np.asarray(image, dtype=np.float64)
    n = img.shape[0]
    if n == res:
        return img.copy()
    x = (np.arange(res) + 0.5) * n / res - 0.5
    x = np.clip(x, 0.0, n - 1.0)
    i0 = np.floor(x).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    f = x - i0
    rows = img[i0] * (1 - f)[:, None] + img[i1] * f[:, None]
    return rows[:, i0] * (1 - f)[None, :] + rows[:, i1] * f[None, :]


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


def masked_blur(image, covered, sigma):
    """Gaussian blur that only mixes covered texels (no bleeding across UV island
    borders into empty space). Texels outside ``covered`` are returned unchanged."""
    img = np.asarray(image, dtype=np.float64)
    if sigma <= 0:
        return img.copy()
    r = max(1, int(np.ceil(2.5 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / float(sigma)) ** 2)
    w = np.asarray(covered, dtype=np.float64)

    def conv(a):
        for ax in (0, 1):
            pad = [(0, 0), (0, 0)]
            pad[ax] = (r, r)
            ap = np.pad(a, pad)
            n = a.shape[ax]
            a = sum(k[i] * np.take(ap, np.arange(i, i + n), axis=ax) for i in range(2 * r + 1))
        return a

    num = conv(img * w)
    den = conv(w)
    out = img.copy()
    c = np.asarray(covered, dtype=bool)
    out[c] = num[c] / np.maximum(den[c], 1e-12)
    return out


def fill_value(image, covered, value):
    """Set texels outside every UV island (after dilation) to a neutral value."""
    out = np.array(image, copy=True)
    out[~covered] = value
    return out
