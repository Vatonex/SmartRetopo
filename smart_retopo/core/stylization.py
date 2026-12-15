"""Stylized Low Poly: feature-preserving detail removal, planar facet
segmentation and facet flattening.

The stylized mode turns an organic, noisy AI mesh into a deliberately
faceted low-poly object: large flat faces meeting at crisp edges. It is not
``Shade Flat`` on a decimated mesh (that only shows the irregular
triangulation); the geometry itself is made piecewise planar.

Pipeline (see ``optimization_loop.optimize_stylized``)
-----------------------------------------------------
1. ``remove_small_details`` -- bilateral normal filtering followed by the
   normal-guided vertex update of Sun et al. ("Fast and effective
   feature-preserving mesh denoising", IEEE TVCG 2007). Folds, bumps and
   noise below the filter scale disappear while creases stay sharp. Vertex
   displacement is reduced in important regions (head, silhouette, thin
   parts).
2. A first QEM pass reduces the filtered mesh to an intermediate resolution.
3. ``segment_facets`` -- Variational Shape Approximation (Cohen-Steiner,
   Alliez & Desbrun, SIGGRAPH 2004) with the L2,1 normal metric partitions
   the surface into ``k`` near-planar regions (proxies). Important regions
   get smaller facets because their distortion is weighted higher.
4. A second QEM pass to the target uses the proxy planes instead of the
   per-face planes (blended by ``Surface Flattening``), similar to
   "Structure-aware mesh decimation" (Salinas, Lafarge & Alliez, SGP 2015):
   vertices inside a facet collapse at no cost, vertices between facets are
   placed on the plane intersections.
5. ``flatten_facets`` -- every output face gets a facet label and each vertex
   is moved to the least-squares point of the planes of its facets (plane,
   crease line or corner). Displacement is limited and flipped faces are
   reverted.

``facet_statistics`` measures how faceted a mesh actually is (adjacent
coplanar triangles merged into flat regions); these numbers are reported,
never estimated.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass

import numpy as np

from .feature_detection import bilateral_filter_normals
from .mesh_data import TriMesh, _connected_components


@dataclass
class StylizeSettings:
    surface_flattening: float = 0.5     # 0..1 how far vertices may move to make facets planar
    facet_strength: float = 0.5         # 0..1 larger facets (fewer planes)
    small_detail_removal: float = 0.5   # 0..1 strength of the detail filter
    detail_scale: float = 0.01          # filter scale, fraction of bbox diagonal
    importance_protection: float = 0.6  # 0..1 less filtering / smaller facets in important regions
    max_flatten_offset: float = 0.01    # vertex move limit at Surface Flattening 1, fraction of diagonal
    vsa_iterations: int = 8


# ------------------------------------------------------------ detail removal
def _vertex_faces_csr(mesh: TriMesh):
    t = mesh.tris
    m = mesh.n_tris
    v = t.reshape(-1)
    f = np.repeat(np.arange(m), 3)
    order = np.argsort(v, kind="stable")
    v = v[order]
    f = f[order]
    indptr = np.zeros(mesh.n_verts + 1, dtype=np.int64)
    np.add.at(indptr, v + 1, 1)
    return np.cumsum(indptr), f, v


def remove_small_details(mesh: TriMesh, scale: float, strength: float, protect=None,
                         sigma_r: float = 0.35):
    """Feature-preserving smoothing. Returns new vertex positions (n, 3).

    ``scale`` is an absolute length: structures smaller than it are removed.
    ``strength`` (0..1) scales the number of filter iterations.
    ``protect`` (n,) in [0, 1] reduces the displacement per vertex.
    """
    verts = mesh.verts.copy()
    if strength <= 0 or mesh.n_tris == 0:
        return verts
    el = mesh.edge_lengths()
    mean_edge = float(el.mean()) if len(el) else 0.0
    if mean_edge <= 0:
        return verts
    # filter radius grows with the strength: 0.5x .. 2.5x the feature size
    ratio = max(scale * (0.5 + 2.0 * strength) / mean_edge, 1.0)
    # diffusion radius ~ sqrt(iterations) * edge length
    normal_iters = int(np.clip(np.ceil(ratio * ratio), 1, 80))
    vertex_iters = int(np.clip(np.ceil(3.0 * ratio), 3, 60))
    nf = bilateral_filter_normals(mesh, normal_iters, sigma_r)
    _, fidx, vidx = _vertex_faces_csr(mesh)
    deg = np.bincount(vidx, minlength=mesh.n_verts).astype(np.float64)
    deg[deg == 0] = 1.0
    t = mesh.tris
    boundary = mesh.boundary_vertex_mask() | _nonmanifold_vertex_mask(mesh)
    for _ in range(vertex_iters):
        c = verts[t].mean(axis=1)
        # x_i += 1/|F_i| sum_f n_f (n_f . (c_f - x_i))
        proj = (nf[fidx] * (c[fidx] - verts[vidx])).sum(1)
        acc = np.zeros_like(verts)
        np.add.at(acc, vidx, nf[fidx] * proj[:, None])
        step = acc / deg[:, None]
        step[boundary] = 0.0
        verts += step
    disp = verts - mesh.verts
    if protect is not None:
        disp *= (1.0 - np.clip(protect, 0.0, 1.0))[:, None]
    return mesh.verts + disp


def _nonmanifold_vertex_mask(mesh: TriMesh):
    edges, _ = mesh.edges()
    nm = mesh.nonmanifold_edge_mask()
    mask = np.zeros(mesh.n_verts, dtype=bool)
    mask[edges[nm].reshape(-1)] = True
    return mask


# -------------------------------------------------------- facet segmentation
@dataclass
class Facets:
    labels: np.ndarray      # (m,) proxy index of every face
    normals: np.ndarray     # (k, 3) proxy plane normals
    points: np.ndarray      # (k, 3) a point on every proxy plane

    @property
    def offsets(self):
        return -(self.normals * self.points).sum(1)

    @property
    def count(self):
        return len(self.normals)


def _face_neighbours(mesh: TriMesh):
    pairs, _ = mesh.face_adjacency_pairs()
    m = mesh.n_tris
    nb = [[] for _ in range(m)]
    for a, b in pairs.tolist():
        nb[a].append(b)
        nb[b].append(a)
    return nb


def _fit_proxies(labels, k, n, w, area, c):
    acc = np.zeros((k, 3))
    np.add.at(acc, labels, n * w[:, None])
    ln = np.linalg.norm(acc, axis=1)
    ok = ln > 1e-20
    N = np.zeros((k, 3))
    N[ok] = acc[ok] / ln[ok, None]
    N[~ok] = (0.0, 0.0, 1.0)
    pa = np.bincount(labels, weights=area, minlength=k)
    P = np.zeros((k, 3))
    for i in range(3):
        P[:, i] = np.bincount(labels, weights=c[:, i] * area, minlength=k)
    P /= np.maximum(pa, 1e-30)[:, None]
    return N, P


def _flood(seeds, N, nb, n, w):
    """VSA distortion-minimising flooding. Returns labels (-1 = unreached)."""
    m = len(nb)
    labels = [-1] * m
    nl = n.tolist()
    wl = w.tolist()
    Nl = N.tolist()
    heap = []
    push = heapq.heappush
    for i, s in enumerate(seeds):
        labels[s] = i
    for i, s in enumerate(seeds):
        Ni = Nl[i]
        for f in nb[s]:
            if labels[f] < 0:
                a = nl[f]
                dx = a[0] - Ni[0]; dy = a[1] - Ni[1]; dz = a[2] - Ni[2]
                push(heap, (wl[f] * (dx * dx + dy * dy + dz * dz), f, i))
    pop = heapq.heappop
    while heap:
        _, f, i = pop(heap)
        if labels[f] >= 0:
            continue
        labels[f] = i
        Ni = Nl[i]
        for g in nb[f]:
            if labels[g] < 0:
                a = nl[g]
                dx = a[0] - Ni[0]; dy = a[1] - Ni[1]; dz = a[2] - Ni[2]
                push(heap, (wl[g] * (dx * dx + dy * dy + dz * dz), g, i))
    return np.array(labels, dtype=np.int64)


def segment_facets(mesh: TriMesh, k: int, face_weight=None, iterations: int = 8, seed: int = 7) -> Facets:
    """Variational Shape Approximation (L2,1) into about ``k`` planar regions.

    Every mesh island receives at least four proxies so that closed parts
    are never flattened onto a single plane.
    """
    m = mesh.n_tris
    if m == 0:
        return Facets(np.zeros(0, dtype=np.int64), np.zeros((0, 3)), np.zeros((0, 3)))
    n = mesh.face_normals()
    area = mesh.face_areas()
    c = mesh.face_centers()
    w = area * (1.0 if face_weight is None else np.asarray(face_weight))
    nb = _face_neighbours(mesh)
    rng = np.random.default_rng(seed)

    # connected components over manifold face adjacency (VSA regions never
    # cross them)
    pairs, _ = mesh.face_adjacency_pairs()
    comp = _connected_components(m, pairs)
    _, comp = np.unique(comp, return_inverse=True)
    n_comp = int(comp.max()) + 1
    comp_area = np.bincount(comp, weights=area, minlength=n_comp)
    comp_faces = np.bincount(comp, minlength=n_comp)
    total = max(float(comp_area.sum()), 1e-30)
    k = max(int(k), 1)
    seeds = []
    for ci in range(n_comp):
        kc = int(round(k * comp_area[ci] / total))
        kc = int(min(max(kc, 4), comp_faces[ci]))
        faces = np.nonzero(comp == ci)[0]
        p = w[faces] + 1e-30
        seeds.extend(rng.choice(faces, size=kc, replace=False, p=p / p.sum()).tolist())
    seeds = list(dict.fromkeys(seeds))
    N = n[seeds].copy()
    labels = None
    teleports = max(1, len(seeds) // 25)
    for it in range(max(int(iterations), 1)):
        labels = _flood(seeds, N, nb, n, w)
        kk = len(seeds)
        N, P = _fit_proxies(labels, kk, n, w, area, c)
        err = w * ((n - N[labels]) ** 2).sum(1)
        # new seed of each region: its face with the smallest distortion
        order = np.lexsort((err, labels))
        first = np.ones(m, dtype=bool)
        first[1:] = labels[order][1:] != labels[order][:-1]
        new_seeds = np.empty(kk, dtype=np.int64)
        new_seeds[labels[order][first]] = order[first]
        seeds = new_seeds.tolist()
        if it < iterations - 2 and kk > 4:
            # teleportation: move the seeds of the regions with the smallest
            # total distortion to the worst faces of the worst regions
            tot = np.bincount(labels, weights=err, minlength=kk)
            rsize = np.bincount(labels, minlength=kk)
            region_comp = comp[np.array(seeds)]
            comp_regions = np.bincount(region_comp, minlength=n_comp)
            low = np.argsort(tot)
            high = np.argsort(-tot)
            moved = 0
            hi = 0
            for r in low.tolist():
                if moved >= teleports or hi >= kk:
                    break
                if comp_regions[region_comp[r]] <= 4:
                    continue
                target_r = int(high[hi])
                hi += 1
                if target_r == r or tot[target_r] <= 4.0 * tot[r] or rsize[target_r] < 2:
                    continue
                faces = np.nonzero(labels == target_r)[0]
                worst = int(faces[np.argmax(err[faces])])
                if worst == seeds[target_r]:
                    continue
                comp_regions[region_comp[r]] -= 1
                comp_regions[comp[worst]] += 1
                seeds[r] = worst
                N[r] = n[worst]
                moved += 1
    # final assignment with the final seeds
    labels = _flood(seeds, N, nb, n, w)
    # faces not reachable through manifold adjacency (isolated faces next to
    # non-manifold edges): own proxies
    miss = np.nonzero(labels < 0)[0]
    if len(miss):
        labels[miss] = len(seeds) + np.arange(len(miss))
    kk = int(labels.max()) + 1
    N, P = _fit_proxies(labels, kk, n, w, area, c)
    # drop empty proxies
    used, labels = np.unique(labels, return_inverse=True)
    return Facets(labels.astype(np.int64), N[used], P[used])


# --------------------------------------------------------------- flattening
def label_faces(low: TriMesh, ref: TriMesh, ref_facets: Facets, smoothing_rounds: int = 2):
    """Assign facet labels of ``ref`` to the faces of ``low``.

    Nearest reference face per face centre, then refined: each face takes
    the label (its own or a neighbour's) whose proxy normal fits best.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    bvh = BVHTree.FromPolygons(ref.verts.tolist(), ref.tris.tolist(), all_triangles=True)
    centers = low.face_centers()
    lab = np.zeros(low.n_tris, dtype=np.int64)
    find = bvh.find_nearest
    for i, p in enumerate(centers.tolist()):
        hit = find(Vector(p))
        if hit[2] is not None:
            lab[i] = ref_facets.labels[hit[2]]
    n = low.face_normals()
    N = ref_facets.normals
    pairs, _ = low.face_adjacency_pairs()
    for _ in range(smoothing_rounds):
        best = lab.copy()
        best_err = ((n - N[lab]) ** 2).sum(1)
        for a, b in ((pairs[:, 0], pairs[:, 1]), (pairs[:, 1], pairs[:, 0])):
            cand = lab[b]
            e = ((n[a] - N[cand]) ** 2).sum(1)
            # process in order; np.minimum.at semantics via sorting
            better = e < best_err[a] - 1e-9
            if better.any():
                ia = a[better]
                ec = e[better]
                cc = cand[better]
                order = np.argsort(-ec)  # last write wins -> smallest error
                best[ia[order]] = cc[order]
                np.minimum.at(best_err, ia, ec)
        lab = best
    return lab


def fit_facet_planes(verts, tris, labels, k):
    """Least-squares plane (normal, point) of every facet from its triangles
    (area-weighted corner PCA), oriented like the facet's mean face normal."""
    p = verts[tris]                                       # (m, 3, 3)
    cr = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    w = np.linalg.norm(cr, axis=1) * 0.5 + 1e-30
    W = np.bincount(labels, weights=3.0 * w, minlength=k) + 1e-30
    mu = np.zeros((k, 3))
    S = np.zeros((k, 3, 3))
    for c in range(3):
        q = p[:, c]
        for i in range(3):
            mu[:, i] += np.bincount(labels, weights=w * q[:, i], minlength=k)
        np.add.at(S, labels, w[:, None, None] * q[:, :, None] * q[:, None, :])
    mu /= W[:, None]
    C = S / W[:, None, None] - mu[:, :, None] * mu[:, None, :]
    _, vecs = np.linalg.eigh(C)
    N = vecs[:, :, 0]
    ref = np.zeros((k, 3))
    np.add.at(ref, labels, cr)
    flip = (N * ref).sum(1) < 0
    N[flip] *= -1
    return N, mu


def merge_parallel_facets(mesh: TriMesh, labels, angle_deg: float):
    """Merge adjacent facets whose fitted planes differ by less than
    ``angle_deg``. Returns compact labels."""
    _, labels = np.unique(labels, return_inverse=True)
    k = int(labels.max()) + 1 if len(labels) else 0
    if k == 0 or angle_deg <= 0:
        return labels
    N, _ = fit_facet_planes(mesh.verts, mesh.tris, labels, k)
    pairs, _ = mesh.face_adjacency_pairs()
    la, lb = labels[pairs[:, 0]], labels[pairs[:, 1]]
    diff = la != lb
    lp = np.unique(np.sort(np.stack([la[diff], lb[diff]], 1), axis=1), axis=0)
    if len(lp) == 0:
        return labels
    close = (N[lp[:, 0]] * N[lp[:, 1]]).sum(1) >= np.cos(np.radians(angle_deg))
    comp = _connected_components(k, lp[close])
    _, comp = np.unique(comp, return_inverse=True)
    return comp[labels]


def flatten_facets(mesh: TriMesh, labels, max_offset: float, fixed=None, iterations: int = 12,
                   merge_angle_deg: float = 4.0, pull: float = 0.02):
    """Make facets planar by alternating plane fitting and vertex placement.

    Every iteration fits a least-squares plane to each facet, then moves each
    vertex to the point minimising the squared distances to the planes of
    the distinct facets around it (one plane: projection, two: crease line,
    three or more: corner) plus a weak pull (``pull``) to its starting
    position. Moves are limited to ``max_offset`` (absolute). Faces whose
    normal flips are reverted. Returns (new vertex positions, labels).
    """
    x0 = mesh.verts
    nv = mesh.n_verts
    max_offset = np.broadcast_to(np.asarray(max_offset, dtype=np.float64), (nv,))
    if mesh.n_tris == 0 or not (max_offset > 0).any():
        return x0.copy(), labels
    labels = merge_parallel_facets(mesh, labels, merge_angle_deg)
    k = int(labels.max()) + 1
    t = mesh.tris
    vv = t.reshape(-1)
    key = np.unique(vv * k + np.repeat(labels, 3))
    pv = key // k
    pl = key % k
    movable = np.bincount(pv, minlength=nv) > 0
    if fixed is not None:
        movable &= ~fixed
    idx = np.nonzero(movable)[0]
    eye = np.eye(3)
    x = x0.copy()
    for _ in range(max(int(iterations), 1)):
        N, P = fit_facet_planes(x, t, labels, k)
        d = -(N * P).sum(1)
        A = np.zeros((nv, 3, 3))
        b = np.zeros((nv, 3))
        np.add.at(A, pv, N[pl][:, :, None] * N[pl][:, None, :])
        np.add.at(b, pv, -N[pl] * d[pl][:, None])
        M = A[idx] + pull * eye
        rhs = b[idx] + pull * x0[idx]
        sol = np.linalg.solve(M, rhs[:, :, None])[:, :, 0]
        bad = ~np.isfinite(sol).all(1)
        sol[bad] = x[idx[bad]]
        disp = sol - x0[idx]
        ln = np.linalg.norm(disp, axis=1)
        lim = max_offset[idx]
        far = ln > lim
        disp[far] *= (lim[far] / ln[far])[:, None]
        x[idx] = x0[idx] + disp
    # revert flipped / degenerate faces
    n_old = mesh.face_normals()
    for _ in range(6):
        cr = np.cross(x[t[:, 1]] - x[t[:, 0]], x[t[:, 2]] - x[t[:, 0]])
        ln = np.linalg.norm(cr, axis=1)
        bad = (ln <= 1e-14) | ((cr * n_old).sum(1) < 0.25 * ln)
        if not bad.any():
            break
        vb = np.unique(t[bad].reshape(-1))
        x[vb] = x0[vb]
    return x, labels


# ----------------------------------------------------------------- metrics
def facet_statistics(mesh: TriMesh, angle_deg: float = 2.0):
    """Measure flat regions: adjacent triangles whose normals differ by less
    than ``angle_deg`` are merged into one flat facet."""
    m = mesh.n_tris
    if m == 0:
        return {"flat_facets": 0, "triangles_per_facet": 0.0, "area_in_multi_triangle_facets": 0.0}
    n = mesh.face_normals()
    pairs, _ = mesh.face_adjacency_pairs()
    cosl = np.cos(np.radians(angle_deg))
    same = (n[pairs[:, 0]] * n[pairs[:, 1]]).sum(1) >= cosl
    lab = _connected_components(m, pairs[same])
    _, lab, cnt = np.unique(lab, return_inverse=True, return_counts=True)
    area = mesh.face_areas()
    multi = cnt[lab] > 1
    return {
        "flat_facets": int(len(cnt)),
        "triangles_per_facet": float(m / max(len(cnt), 1)),
        "area_in_multi_triangle_facets": float(area[multi].sum() / max(area.sum(), 1e-30)),
    }


def protection(s: StylizeSettings, importance):
    """Per-vertex protection factor in [0, 1] from the importance map:
    important regions (head, silhouette, thin parts) are filtered, enlarged
    into facets and moved less."""
    return np.clip(2.0 * s.importance_protection * np.asarray(importance, dtype=np.float64), 0.0, 1.0)


def flatten_offset(s: StylizeSettings) -> float:
    """Vertex move limit (fraction of the diagonal) for flattening."""
    return s.max_flatten_offset * (0.1 + 0.9 * float(np.clip(s.surface_flattening, 0.0, 1.0)))


def plane_blend(s: StylizeSettings) -> float:
    """Weight of the facet planes in the reduction cost."""
    return 0.5 + 0.5 * float(np.clip(s.surface_flattening, 0.0, 1.0))


def facet_count_for_target(target_tris: int, facet_strength: float) -> int:
    """Number of planar proxies for a triangle budget: from about two
    triangles per facet (strength 0) to about ten (strength 1)."""
    per_facet = 2.0 + 8.0 * float(np.clip(facet_strength, 0.0, 1.0))
    return max(8, int(round(target_tris / per_facet)))
