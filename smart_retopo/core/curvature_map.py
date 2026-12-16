"""Signed curvature map of the low-poly result (pure NumPy, no Blender).

Geometry: on a polyhedral (faceted) surface all mean curvature sits on the
edges. Its measure is the signed dihedral angle times the edge length
(theta_e * |e|); flat facets and coplanar triangle edges carry none. That is
what this map shows, and nothing else (no AO, no wear, no randomness).

Map value at a surface point p, with signed angles theta_e (+ convex):

    v(p) = sum_e theta_e * P(d_perp / sigma) * L(s0, s1)

* P(x) = exp(-|x|^q / 2): profile across the edge (q = 2 is a Gaussian,
  larger q gives a crisper transition),
* L = 0.5 * (erf(s1 / (sigma sqrt 2)) - erf(s0 / (sigma sqrt 2))): the part of
  the edge that lies around p (s0, s1 are the edge's end points measured along
  the edge from p's foot point). For an infinite edge L = 1, so on a long
  straight edge v equals its angle; at a corner the edges add up.

This is the edge curvature measure convolved with a kernel of width sigma (a
model-relative world size), so the width does not depend on the texture
resolution and both sides of a UV seam get the same value. Convex and concave
parts of the narrow kernel are summed separately (a convex edge next to a
concave one shows both), the wide kernel sums the signed angles (net mean
curvature: a wavy but overall flat region stays grey, a dome turns bright).
The result is mapped without per-model normalisation:

    x = w_n * (k_convex * V+_narrow - k_concave * V-_narrow) + w_w * k(V_wide)
    gray = 0.5 + 0.5 * clamp(x / theta_ref, -1, 1)

with theta_ref = 90 deg / contrast: 0.5 = flat, white = strongly convex,
black = strongly concave, the same angle gives the same grey on every model.

Edges only contribute to points reachable over the surface (faces connected
to the edge within the kernel's reach), so close but separate surfaces do
not pick up each other's edges. Boundary edges (open borders), non-manifold
edges and edges between faces with inconsistent orientation are not
evaluated: there is no reliable curvature there.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .mesh_data import TriMesh

MODES = ("SIGNED", "SHARP", "BROAD")


@dataclass
class CurvatureSettings:
    mode: str = "SIGNED"
    convex_strength: float = 1.0
    concave_strength: float = 1.0
    radius: float = 0.02             # Curvature Radius: wide kernel (Broad, and the wide part of Signed), x diagonal
    edge_width: float = 0.004        # Edge Width: narrow kernel (Sharp, narrow part of Signed), x diagonal
    min_edge_angle_deg: float = 10.0  # edges flatter than this are coplanar / noise
    micro_filter: float = 0.015      # drop same-sign edge chains shorter than this, x diagonal
    contrast: float = 1.5            # theta_ref = 90 deg / contrast
    falloff: float = 0.5             # Transition Falloff: 1 = Gaussian, 0 = crisp
    smoothing_iterations: int = 2    # smooth edge angles along their chains (noise of AI facets)
    supersample: int = 2             # samples per texel side


def _erf(x):
    """Vectorised erf (Abramowitz & Stegun 7.1.26, |error| < 1.5e-7)."""
    x = np.asarray(x, dtype=np.float64)
    s = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
               + 0.254829592) * t * np.exp(-a * a)
    return s * y


def weld(verts, tris, tol_rel=1e-7):
    """Merge vertices at the same position (duplicates would cut the surface open)."""
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    if len(verts) == 0:
        return verts, tris, np.zeros(0, dtype=np.int64)
    diag = float(np.linalg.norm(verts.max(0) - verts.min(0))) or 1.0
    key = np.round(verts / (tol_rel * diag)).astype(np.int64)
    _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    return verts[first], inv[tris], inv


def signed_edges(verts, tris, min_angle_deg=8.0):
    """Signed dihedral angle of every reliable edge.

    Returns (edges (k, 2), angle (k,) radians, + convex, 0 below ``min_angle_deg``,
    reliable (k,) bool, edge_faces (k, 2)).
    """
    mesh = TriMesh(verts, tris)
    edges, tri_edges = mesh.edges()
    count, f0, f1 = mesh.edge_faces()
    fn = mesh.face_normals()
    fc = mesh.face_centers()
    ne = len(edges)
    ang = np.zeros(ne)
    reliable = count == 2
    a = np.where(reliable, f0, 0)
    b = np.where(reliable, f1, 0)
    # consistent orientation: the two faces traverse the shared edge in opposite directions
    t = mesh.tris

    def direction(face, e):
        tt = t[face]
        u, v = edges[e, 0], edges[e, 1]
        pos_u = np.argmax(tt == u[:, None], axis=1)
        nxt = tt[np.arange(len(face)), (pos_u + 1) % 3]
        return nxt == v

    idx = np.flatnonzero(reliable)
    if len(idx):
        consistent = direction(a[idx], idx) != direction(b[idx], idx)
        reliable[idx[~consistent]] = False
    good = np.flatnonzero(reliable)
    cosang = np.clip((fn[a[good]] * fn[b[good]]).sum(1), -1.0, 1.0)
    th = np.arccos(cosang)
    convex = ((fc[b[good]] - fc[a[good]]) * fn[a[good]]).sum(1) < 0.0
    th = np.where(convex, th, -th)
    th[np.abs(th) < np.radians(min_angle_deg)] = 0.0
    ang[good] = th
    return edges, ang, reliable, np.stack([f0, f1], 1)


def filter_and_smooth(verts, edges, ang, micro_filter_len, iterations):
    """Drop short same-sign chains (micro facets) and smooth the angles along chains."""
    from .bake_maps import _long_chains

    keep = ang != 0.0
    sel = np.flatnonzero(keep)
    if micro_filter_len > 0 and len(sel):
        ok = _long_chains(verts, edges[sel], np.sign(ang[sel]), micro_filter_len)
        ang = ang.copy()
        ang[sel[~ok]] = 0.0
    if iterations > 0:
        sel = np.flatnonzero(ang != 0.0)
        if len(sel):
            # neighbours: same-sign edges sharing a vertex
            inc = {}
            for k, (u, v) in zip(sel.tolist(), edges[sel].tolist()):
                inc.setdefault(u, []).append(k)
                inc.setdefault(v, []).append(k)
            nb = []
            for k, (u, v) in zip(sel.tolist(), edges[sel].tolist()):
                s = np.sign(ang[k])
                nb.append([j for j in inc[u] + inc[v] if j != k and np.sign(ang[j]) == s])
            a = ang.copy()
            for _ in range(int(iterations)):
                new = a.copy()
                for k, n in zip(sel.tolist(), nb):
                    if n:
                        new[k] = 0.5 * a[k] + 0.5 * float(np.mean(a[n]))
                a = new
            ang = a
    return ang


def edges_near_faces(mesh: TriMesh, edges, edge_faces, active, reach):
    """For every face, the active edges whose kernel can reach it over the surface.

    Breadth-first growth over neighbouring faces, starting at each edge's own faces,
    while a face is within ``reach`` (smallest distance of its corners to the edge
    segment). All edges grow at once, ring by ring (vectorised)."""
    n_f = mesh.n_tris
    near = [[] for _ in range(n_f)]
    act = np.flatnonzero(active)
    if not len(act) or reach <= 0:
        return near
    nb = _face_neighbors(mesh)
    deg = np.array([len(x) for x in nb], dtype=np.int64)
    ptr = np.concatenate([[0], np.cumsum(deg)])
    idx = np.array([g for x in nb for g in x], dtype=np.int64)
    verts = mesh.verts
    tris = mesh.tris
    pa_all = verts[edges[:, 0]]
    pb_all = verts[edges[:, 1]]

    def dist(e, f):
        a, b = pa_all[e], pb_all[e]
        ab = b - a
        den = np.maximum((ab * ab).sum(1), 1e-30)
        best = np.full(len(e), np.inf)
        for c in range(3):
            p = verts[tris[f, c]]
            t = np.clip(((p - a) * ab).sum(1) / den, 0.0, 1.0)
            best = np.minimum(best, np.linalg.norm(p - (a + t[:, None] * ab), axis=1))
        return best

    ef = edge_faces[act]
    e0 = np.concatenate([act, act])
    f0 = np.concatenate([ef[:, 0], ef[:, 1]])
    ok = f0 >= 0
    fe, ff = e0[ok], f0[ok]
    key = np.unique(fe * n_f + ff)
    acc = [key]
    front = key
    # breadth-first: neighbours of ring j lie in rings j-1, j or j+1, so it is enough to
    # skip the last two accepted rings and the last rejected candidates (a rejected face
    # may be tested again from another side; its distance, and so the answer, is the same)
    prev = np.zeros(0, dtype=np.int64)
    rejected = np.zeros(0, dtype=np.int64)
    while len(front):
        e = front // n_f
        f = front % n_f
        cnt = deg[f]
        if not cnt.sum():
            break
        ce = np.repeat(e, cnt)
        start = np.repeat(ptr[f], cnt)
        offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        cf = idx[start + offs]
        cand = np.unique(ce * n_f + cf)
        skip = np.concatenate([prev, front, rejected])
        cand = cand[~np.isin(cand, skip)]
        if not len(cand):
            break
        d = dist(cand // n_f, cand % n_f)
        ok = d <= reach
        prev, front, rejected = front, cand[ok], cand[~ok]
        acc.append(front)
    allk = np.unique(np.concatenate(acc))
    fs = allk % n_f
    es = allk // n_f
    order = np.argsort(fs, kind="stable")
    fs, es = fs[order], es[order]
    starts = np.flatnonzero(np.concatenate([[True], fs[1:] != fs[:-1]]))
    ends = np.concatenate([starts[1:], [len(fs)]])
    for s0, s1 in zip(starts.tolist(), ends.tolist()):
        near[int(fs[s0])] = es[s0:s1].tolist()
    return near


def _face_neighbors(mesh: TriMesh):
    _edges, tri_edges = mesh.edges()
    count, f0, f1 = mesh.edge_faces()
    nb = [[] for _ in range(mesh.n_tris)]
    for e in np.flatnonzero(count == 2).tolist():
        nb[f0[e]].append(int(f1[e]))
        nb[f1[e]].append(int(f0[e]))
    return nb


def _kernel_sum(p, pa, pb, theta, sigma, q):
    """sum over edges of theta * P(d/sigma) * L for points p (n, 3); edges (k)."""
    d = pb - pa                                   # (k, 3)
    ln = np.linalg.norm(d, axis=1)
    u = d / np.maximum(ln, 1e-30)[:, None]
    rel = p[:, None, :] - pa[None, :, :]          # (n, k, 3)
    s = (rel * u[None]).sum(2)                    # foot point along the edge
    perp = np.linalg.norm(rel - s[..., None] * u[None], axis=2)
    prof = np.exp(-0.5 * (perp / sigma) ** q)
    r2 = 1.0 / (sigma * np.sqrt(2.0))
    along = 0.5 * (_erf((ln[None, :] - s) * r2) - _erf((0.0 - s) * r2))
    return (prof * along) @ theta


# narrow / wide kernel weights per mode
MODE_WEIGHTS = {"SHARP": (1.0, 0.0), "SIGNED": (0.7, 0.5), "BROAD": (0.0, 1.0)}


def _per_face(points, face_of_point, near, fn):
    """Call fn(idx, edge_ids) for the points of every face with candidate edges."""
    order = np.argsort(face_of_point, kind="stable")
    fo = face_of_point[order]
    if not len(fo):
        return
    starts = np.flatnonzero(np.concatenate([[True], fo[1:] != fo[:-1]]))
    ends = np.concatenate([starts[1:], [len(fo)]])
    for lo, hi in zip(starts.tolist(), ends.tolist()):
        es = near[fo[lo]]
        if es:
            fn(order[lo:hi], np.asarray(es, dtype=np.int64))


def narrow_values(points, face_of_point, mesh, edges, ang, near, s, diag):
    """Signed narrow-kernel value per point (radians, convex and concave weighted separately)."""
    q = 2.0 + 6.0 * (1.0 - float(np.clip(s.falloff, 0.0, 1.0)))
    sig = max(s.edge_width * diag, 1e-12)
    out = np.zeros(len(points))
    verts = mesh.verts

    def fn(idx, es):
        th = ang[es]
        pa, pb = verts[edges[es, 0]], verts[edges[es, 1]]
        vp = _kernel_sum(points[idx], pa, pb, np.maximum(th, 0.0), sig, q)
        vn = _kernel_sum(points[idx], pa, pb, np.maximum(-th, 0.0), sig, q)
        out[idx] = s.convex_strength * vp - s.concave_strength * vn

    _per_face(points, face_of_point, near, fn)
    return out


def wide_values(points, face_of_point, mesh, edges, ang, near, s, diag):
    """Net (signed) wide-kernel value per point: locally averaged mean curvature times
    the radius (radians of bend over one radius), Gaussian profile."""
    sig = max(s.radius * diag, 1e-12)
    out = np.zeros(len(points))
    verts = mesh.verts

    def fn(idx, es):
        pa, pb = verts[edges[es, 0]], verts[edges[es, 1]]
        out[idx] = _kernel_sum(points[idx], pa, pb, ang[es], sig, 2.0)

    _per_face(points, face_of_point, near, fn)
    # line integrals are normalised to 1 across one edge; dividing by sqrt(2 pi) turns the
    # sum into the locally averaged mean curvature times the radius (the bend over one
    # radius, in radians): a cylinder of radius R gives radius / R
    out /= np.sqrt(2.0 * np.pi)
    return np.where(out > 0, s.convex_strength * out, s.concave_strength * out)


def to_gray(x, s: CurvatureSettings):
    theta_ref = np.radians(90.0) / max(float(s.contrast), 1e-6)
    return np.clip(0.5 + 0.5 * np.clip(x / theta_ref, -1.0, 1.0), 0.0, 1.0)


def prepare(verts, tris, s: CurvatureSettings):
    """Welded mesh, signed filtered edge angles and the per-face edge lists."""
    wv, wt, vmap = weld(verts, tris)
    mesh = TriMesh(wv, wt)
    diag = mesh.bbox_diagonal()
    edges, ang, reliable, ef = signed_edges(wv, wt, s.min_edge_angle_deg)
    ang = filter_and_smooth(wv, edges, ang, s.micro_filter * diag, s.smoothing_iterations)
    wn, ww = MODE_WEIGHTS[s.mode]
    q = 2.0 + 6.0 * (1.0 - float(np.clip(s.falloff, 0.0, 1.0)))
    # reach where a profile drops below 1e-3: exp(-x^q / 2) = 1e-3
    reach_n = s.edge_width * diag * (2.0 * np.log(1000.0)) ** (1.0 / q) if wn else 0.0
    # wide Gaussian: up to 3 sigma (an edge contributes about 1 % beyond that)
    reach_w = s.radius * diag * 3.0 if ww else 0.0
    active = ang != 0.0
    near_n = edges_near_faces(mesh, edges, ef, active, reach_n) if wn else None
    near_w = edges_near_faces(mesh, edges, ef, active, reach_w) if ww else None
    near = (near_n, near_w)
    reach = max(reach_n, reach_w)
    stats = {"edges_convex": int((ang > 0).sum()), "edges_concave": int((ang < 0).sum()),
             "edges_unreliable": int((~reliable).sum()), "welded_vertices": int(len(verts) - len(wv)),
             "reach_rel": float(reach / max(diag, 1e-30))}
    return mesh, edges, ang, near, diag, stats


def _samples(mesh, uv_tris, res, offs):
    """3D sample points of all texel sub-positions inside their triangle."""
    pts_all, face_all, pix_all = [], [], []
    tris_w = mesh.tris
    for f in range(len(tris_w)):
        q = uv_tris[f] * res - 0.5
        x0 = max(int(np.floor(q[:, 0].min())) - 1, 0)
        x1 = min(int(np.ceil(q[:, 0].max())) + 1, res - 1)
        y0 = max(int(np.floor(q[:, 1].min())) - 1, 0)
        y1 = min(int(np.ceil(q[:, 1].max())) + 1, res - 1)
        if x1 < x0 or y1 < y0:
            continue
        a, b, c = q
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-14:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        gx = gx.ravel()
        gy = gy.ravel()
        for oy in offs:
            for ox in offs:
                xs = gx + ox
                ys = gy + oy
                w0 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / den
                w1 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / den
                w2 = 1.0 - w0 - w1
                ins = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
                if not ins.any():
                    continue
                bary = np.stack([w0[ins], w1[ins], w2[ins]], 1)
                pts_all.append(bary @ mesh.verts[tris_w[f]])
                face_all.append(np.full(int(ins.sum()), f))
                pix_all.append(gy[ins] * res + gx[ins])
    if not pts_all:
        return np.zeros((0, 3)), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    return np.concatenate(pts_all), np.concatenate(face_all), np.concatenate(pix_all)


def _average(pix, vals, res):
    acc = np.zeros(res * res)
    hits = np.zeros(res * res)
    np.add.at(acc, pix, vals)
    np.add.at(hits, pix, 1.0)
    cov = hits > 0
    out = np.zeros(res * res)
    out[cov] = acc[cov] / hits[cov]
    return out.reshape(res, res), cov.reshape(res, res)


def rasterize_curvature(verts, tris, uv_tris, resolution, s: CurvatureSettings):
    """Progress generator: returns (gray (res, res), covered (res, res) bool, stats).

    The narrow part is evaluated at ``supersample``^2 positions per texel on the 3D
    surface (anti-aliasing); the wide part varies slowly and is evaluated once per
    texel. Values are consistent across UV seams and independent of island size."""
    mesh, edges, ang, near, diag, stats = prepare(verts, tris, s)
    near_n, near_w = near
    wn, ww = MODE_WEIGHTS[s.mode]
    res = int(resolution)
    ss = max(1, int(s.supersample))
    x = np.zeros((res, res))
    yield 0.05
    pts, faces, pix = _samples(mesh, uv_tris, res, [0.0])
    covered = np.zeros((res, res), dtype=bool)
    if wn:
        offs = (np.arange(ss) + 0.5) / ss - 0.5
        p2, f2, x2 = (pts, faces, pix) if ss == 1 else _samples(mesh, uv_tris, res, offs)
        yield 0.3
        vn = narrow_values(p2, f2, mesh, edges, ang, near_n, s, diag)
        img, cov = _average(x2, vn, res)
        x += wn * img
        covered |= cov
    yield 0.6
    if ww:
        vw = wide_values(pts, faces, mesh, edges, ang, near_w, s, diag)
        img, cov = _average(pix, vw, res)
        if wn and (covered & ~cov).any():
            # texels touched only by sub-samples: take the nearest centre value
            from .bake_maps import dilate

            img, _ = dilate(img, cov, 2)
        x += ww * img
        covered |= cov
    yield 0.95
    gray = np.full((res, res), 0.5)
    gray[covered] = to_gray(x[covered], s)
    return gray, covered, stats
