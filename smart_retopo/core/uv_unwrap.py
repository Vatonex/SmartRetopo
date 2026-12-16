"""Component-aware UV charts (pure NumPy, no Blender): seam costs, chart merging
plans, chart topology and cut paths.

Why xatlas alone gives many small islands on SmartRetopo results (measured,
see docs/UV_MAPPING.md): the meshes are clean (one component, manifold, no
duplicate vertices), but xatlas' chart growing stops at the strong facet
creases of low-poly meshes and leaves many charts of 1-5 triangles. Raising
``max_cost`` or lowering ``normal_deviation_weight`` hardly changes that.

The approach here starts from valid charts (xatlas) and merges neighbouring
charts. Merging is planned on the polygon graph:

* every mesh edge gets a *seam goodness* g in [0, 1]: high on concave
  creases, on part (segment) borders and on hardly visible edges, low on
  visible convex or flat edges. A shared border made of low-goodness edges is
  a bad seam, so the two charts should be merged; a border of good edges is a
  good seam and is kept. Segment borders are only a preference, never a forced
  cut.
* a merged chart must be a topological disc to unwrap without overlaps. If a
  merge closes a ring (e.g. around an arm), a cut path is added along the
  cheapest edges (Dijkstra, preferring good seam places) to open it.
* the unwrap itself and the validity checks (no flips, no self-overlap,
  bounded distortion) happen in the backend; merges that fail are rejected.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass

import numpy as np

ISLAND_SIZE_MAX_SHARE = {"SMALL": 0.04, "MEDIUM": 0.15, "LARGE": 1.0}
TINY_SHARE = 0.002          # charts below 0.2 % of the surface are "small islands"


@dataclass
class UVUnwrapSettings:
    method: str = "COMPONENT"            # OPTIMIZED (xatlas + small-island merge) or COMPONENT
    island_size: str = "LARGE"           # SMALL / MEDIUM / LARGE: largest share of the surface per island
    seam_minimization: float = 0.8       # 0 = merge only small islands, 1 = remove every removable seam
    max_distortion: float = 1.5          # per island: 95th percentile of area and angle distortion
    segment_influence: float = 0.6       # how strongly segment borders are preferred as seams
    hidden_preference: float = 0.5       # how strongly hardly visible edges are preferred as seams
    merge_small: bool = True             # always try to merge islands below 0.2 % of the surface
    uniform_texel: bool = True           # same texel density on all islands
    padding_px: int = 4
    resolution: int = 1024
    max_rounds: int = 40
    unwrap_method: str = "MINIMUM_STRETCH"   # Blender's unwrap method (SLIM): fewest islands, see docs


# defaults of the three UV presets (the method is chosen separately)
UV_PRESETS = {
    "PRECISE": dict(island_size="SMALL", seam_minimization=0.3, max_distortion=1.2,
                    segment_influence=0.8, hidden_preference=0.5, merge_small=True),
    "BALANCED": dict(island_size="MEDIUM", seam_minimization=0.6, max_distortion=1.35,
                     segment_influence=0.6, hidden_preference=0.5, merge_small=True),
    "LARGE_COMPONENTS": dict(island_size="LARGE", seam_minimization=0.9, max_distortion=1.6,
                             segment_influence=0.4, hidden_preference=0.6, merge_small=True),
}


def _smoothstep(e0, e1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - e0) / max(e1 - e0, 1e-12), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


class PolyGraph:
    """Polygon adjacency of a mesh.

    ``edges`` (ne, 2) vertex pairs, ``edge_faces`` (ne, 2) the polygons on both
    sides (-1 = none; non-manifold edges keep the first two), ``poly_edges``
    list of edge-id arrays, ``poly_normal``/``poly_center``/``poly_area``.
    """

    def __init__(self, verts, edges, poly_edges, poly_normal, poly_center, poly_area):
        self.verts = np.asarray(verts, dtype=np.float64)
        self.edges = np.asarray(edges, dtype=np.int64)
        self.poly_edges = [np.asarray(pe, dtype=np.int64) for pe in poly_edges]
        self.poly_normal = np.asarray(poly_normal, dtype=np.float64)
        self.poly_center = np.asarray(poly_center, dtype=np.float64)
        self.poly_area = np.asarray(poly_area, dtype=np.float64)
        ne = len(self.edges)
        self.edge_faces = np.full((ne, 2), -1, dtype=np.int64)
        self.edge_count = np.zeros(ne, dtype=np.int64)
        for p, pe in enumerate(self.poly_edges):
            for e in pe.tolist():
                k = self.edge_count[e]
                if k < 2:
                    self.edge_faces[e, k] = p
                self.edge_count[e] += 1
        self.edge_len = np.linalg.norm(self.verts[self.edges[:, 0]] - self.verts[self.edges[:, 1]], axis=1)
        # signed dihedral angle (radians): + convex, - concave, 0 for boundary / coplanar
        self.edge_angle = np.zeros(ne)
        two = (self.edge_count == 2)
        a, b = self.edge_faces[two, 0], self.edge_faces[two, 1]
        cosang = np.clip((self.poly_normal[a] * self.poly_normal[b]).sum(1), -1.0, 1.0)
        ang = np.arccos(cosang)
        convex = ((self.poly_center[b] - self.poly_center[a]) * self.poly_normal[a]).sum(1) < 0.0
        self.edge_angle[two] = np.where(convex, ang, -ang)

    @property
    def n_polys(self):
        return len(self.poly_edges)

    @property
    def total_area(self):
        return float(self.poly_area.sum())


def seam_goodness(graph: PolyGraph, s: UVUnwrapSettings, poly_segments=None, poly_visibility=None):
    """Per edge in [0, 1]: how good a place for a UV seam the edge is."""
    ang = graph.edge_angle
    concave = _smoothstep(np.radians(8.0), np.radians(60.0), -ang)
    bad = 1.0 - concave
    if poly_segments is not None and s.segment_influence > 0:
        seg = np.asarray(poly_segments)
        ef = graph.edge_faces
        two = (ef[:, 0] >= 0) & (ef[:, 1] >= 0)
        border = np.zeros(len(ang), dtype=bool)
        border[two] = seg[ef[two, 0]] != seg[ef[two, 1]]
        bad = bad * (1.0 - float(s.segment_influence) * border)
    if poly_visibility is not None and s.hidden_preference > 0:
        vis = np.asarray(poly_visibility, dtype=np.float64)
        ef = graph.edge_faces
        v0 = vis[np.maximum(ef[:, 0], 0)]
        v1 = np.where(ef[:, 1] >= 0, vis[np.maximum(ef[:, 1], 0)], v0)
        hidden = 1.0 - 0.5 * (v0 + v1)
        bad = bad * (1.0 - float(s.hidden_preference) * _smoothstep(0.2, 0.8, hidden))
    return 1.0 - bad


def chart_border_edges(graph: PolyGraph, chart):
    """Edge mask: edges whose two polygons lie in different charts, or boundary edges."""
    ef = graph.edge_faces
    c0 = np.where(ef[:, 0] >= 0, chart[np.maximum(ef[:, 0], 0)], -1)
    c1 = np.where(ef[:, 1] >= 0, chart[np.maximum(ef[:, 1], 0)], -2)
    return (c0 != c1) | (graph.edge_count != 2)


def chart_topology(graph: PolyGraph, polys, cut_edges=None):
    """(euler characteristic, number of boundary loops) of a set of polygons,
    treating ``cut_edges`` (bool mask) inside the set as boundary."""
    polys = np.asarray(polys, dtype=np.int64)
    inset = np.zeros(graph.n_polys, dtype=bool)
    inset[polys] = True
    eids = np.unique(np.concatenate([graph.poly_edges[p] for p in polys.tolist()])) if len(polys) else np.zeros(0, int)
    ef = graph.edge_faces[eids]
    n_in = (np.where(ef[:, 0] >= 0, inset[np.maximum(ef[:, 0], 0)], False).astype(int)
            + np.where(ef[:, 1] >= 0, inset[np.maximum(ef[:, 1], 0)], False).astype(int))
    border = n_in == 1
    if cut_edges is not None:
        border = border | (cut_edges[eids] & (n_in == 2))
    verts = np.unique(graph.edges[eids].ravel())
    V = len(verts)
    E = len(eids)
    F = len(polys)
    chi = V - E + F
    # boundary loops: connected components of the border edges (vertex graph)
    be = graph.edges[eids[border]]
    loops = _n_components(be)
    return chi, loops


def _n_components(edges):
    if len(edges) == 0:
        return 0
    vids, inv = np.unique(edges.ravel(), return_inverse=True)
    parent = np.arange(len(vids))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    inv = inv.reshape(-1, 2)
    for a, b in inv.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return len({find(i) for i in range(len(vids))})


def is_disc(graph: PolyGraph, polys, cut_edges=None):
    chi, loops = chart_topology(graph, polys, cut_edges)
    return chi == 1 and loops == 1


def cut_to_disc(graph: PolyGraph, polys, goodness, max_cuts=4):
    """Edge ids that, marked as seams, open an annulus-like chart (genus 0, several
    boundary loops) into a disc. Paths follow cheap edges (good seam places).
    Returns None if the chart cannot be opened this way (closed surface or handles)."""
    polys = np.asarray(polys, dtype=np.int64)
    chi, loops = chart_topology(graph, polys)
    genus2 = 2 - chi - loops                         # = 2 g
    if loops == 0 or genus2 != 0:
        return None
    if loops == 1:
        return np.zeros(0, dtype=np.int64)
    inset = np.zeros(graph.n_polys, dtype=bool)
    inset[polys] = True
    eids = np.unique(np.concatenate([graph.poly_edges[p] for p in polys.tolist()]))
    ef = graph.edge_faces[eids]
    n_in = (np.where(ef[:, 0] >= 0, inset[np.maximum(ef[:, 0], 0)], False).astype(int)
            + np.where(ef[:, 1] >= 0, inset[np.maximum(ef[:, 1], 0)], False).astype(int))
    border_e = eids[n_in == 1]
    inner_e = eids[n_in == 2]
    # boundary loop id per border vertex
    be = graph.edges[border_e]
    vids, inv = np.unique(be.ravel(), return_inverse=True)
    parent = np.arange(len(vids))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in inv.reshape(-1, 2).tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    loop_of = {int(v): find(i) for i, v in enumerate(vids.tolist())}
    # weighted vertex graph over inner edges
    cost = graph.edge_len[inner_e] * (0.05 + (1.0 - np.asarray(goodness)[inner_e]))
    adj = {}
    for e, (a, b), c in zip(inner_e.tolist(), graph.edges[inner_e].tolist(), cost.tolist()):
        adj.setdefault(a, []).append((b, c, e))
        adj.setdefault(b, []).append((a, c, e))
    cuts = []
    joined = {next(iter(loop_of.values()))}
    loop_ids = set(loop_of.values())
    for _ in range(min(max_cuts, len(loop_ids) - 1)):
        # Dijkstra from all vertices of the joined loops (and earlier cuts) to any other loop
        src = [v for v, l in loop_of.items() if l in joined]
        dist = {v: 0.0 for v in src}
        prev = {}
        heap = [(0.0, v) for v in src]
        heapq.heapify(heap)
        target = None
        while heap:
            d, v = heapq.heappop(heap)
            if d > dist.get(v, np.inf):
                continue
            lv = loop_of.get(v)
            if lv is not None and lv not in joined:
                target = v
                break
            for w, c, e in adj.get(v, ()):
                nd = d + c
                if nd < dist.get(w, np.inf):
                    dist[w] = nd
                    prev[w] = (v, e)
                    heapq.heappush(heap, (nd, w))
        if target is None:
            return None
        v = target
        path_verts = []
        while v in prev:
            pv, e = prev[v]
            cuts.append(e)
            path_verts.append(pv)
            v = pv
        joined.add(loop_of[target])
        for pv in path_verts:                     # later cuts may start from this path
            loop_of.setdefault(pv, loop_of[src[0]])
        if len(joined) == len(loop_ids):
            break
    if len(joined) != len(loop_ids):
        return None
    return np.asarray(sorted(set(cuts)), dtype=np.int64)


def merge_candidates(graph: PolyGraph, chart, goodness, s: UVUnwrapSettings, rejected, chart_area):
    """Pairs of neighbouring charts worth merging, best first: list of (priority, a, b).

    priority = mean badness of the shared border (1 - goodness, length weighted),
    boosted for small charts. Pairs in ``rejected`` and merges that would exceed the
    island size limit are skipped. With ``seam_minimization`` m, a shared border is
    only removed if its badness is at least 1 - m (small charts: always tried if
    ``merge_small``)."""
    ef = graph.edge_faces
    two = (ef[:, 0] >= 0) & (ef[:, 1] >= 0)
    ca = np.where(two, chart[np.maximum(ef[:, 0], 0)], -1)
    cb = np.where(two, chart[np.maximum(ef[:, 1], 0)], -1)
    shared = two & (ca != cb)
    if not shared.any():
        return []
    lo = np.minimum(ca[shared], cb[shared])
    hi = np.maximum(ca[shared], cb[shared])
    ln = graph.edge_len[shared]
    bad = (1.0 - np.asarray(goodness)[shared]) * ln
    key = lo * (int(chart.max()) + 1) + hi
    uk, inv = np.unique(key, return_inverse=True)
    blen = np.bincount(inv, weights=ln)
    bbad = np.bincount(inv, weights=bad)
    total = max(graph.total_area, 1e-30)
    max_share = ISLAND_SIZE_MAX_SHARE.get(s.island_size, 1.0)
    n = int(chart.max()) + 1
    out = []
    for k, L, B in zip(uk.tolist(), blen.tolist(), bbad.tolist()):
        a, b = divmod(k, n)
        if (a, b) in rejected:
            continue
        sa, sb = chart_area[a] / total, chart_area[b] / total
        if sa + sb > max_share and min(sa, sb) >= TINY_SHARE:
            continue
        badness = B / max(L, 1e-30)
        small = min(sa, sb) < TINY_SHARE
        if small and s.merge_small:
            prio = 2.0 + badness - min(sa, sb)
        elif badness >= 1.0 - float(s.seam_minimization) and float(s.seam_minimization) > 0:
            # long shared borders first: they remove the most seam length
            prio = badness * (0.5 + 0.5 * min(1.0, L / max(np.sqrt(min(chart_area[a], chart_area[b])), 1e-30)))
        else:
            continue
        out.append((prio, a, b))
    out.sort(reverse=True)
    return out


def pick_disjoint(cands, limit=None):
    """Greedy matching: each chart takes part in at most one merge per round."""
    used = set()
    picked = []
    for prio, a, b in cands:
        if a in used or b in used:
            continue
        used.add(a)
        used.add(b)
        picked.append((a, b))
        if limit and len(picked) >= limit:
            break
    return picked


def relabel(chart):
    return np.unique(chart, return_inverse=True)[1].astype(np.int64)


def island_distortion(verts3, tris, uv_tris):
    """(area p95, angle p95, flipped triangles) of ONE island, area-weighted.
    Area distortion is relative to the island's own mean texel density."""
    from .uv_metrics import _jacobian_singular_values

    p = verts3[tris]
    a3 = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    u1 = uv_tris[:, 1] - uv_tris[:, 0]
    u2 = uv_tris[:, 2] - uv_tris[:, 0]
    sa = 0.5 * (u1[:, 0] * u2[:, 1] - u1[:, 1] * u2[:, 0])
    auv = np.abs(sa)
    ok = a3 > 1e-20
    if not ok.any():
        return 1.0, 1.0, 0
    pos = (a3 * (sa > 0)).sum()
    neg = (a3 * (sa < 0)).sum()
    flipped = int((((sa > 0) if pos < neg else (sa < 0)) & (auv > 1e-16)).sum())
    if (auv[ok] <= 1e-16).any():
        flipped += int((auv[ok] <= 1e-16).sum())
    scale = auv[ok].sum() / a3[ok].sum()
    r = (auv[ok] / a3[ok]) / max(scale, 1e-30)
    ad = np.maximum(r, 1.0 / np.maximum(r, 1e-12))
    s1, s2, _ = _jacobian_singular_values(verts3, tris[ok], uv_tris[ok])
    gd = np.abs(s1) / np.maximum(np.abs(s2), 1e-30)
    w = a3[ok] / a3[ok].sum()

    def wp(x, q):
        o = np.argsort(x)
        cw = np.cumsum(w[o])
        return float(x[o][min(np.searchsorted(cw, q), len(x) - 1)])

    return wp(ad, 0.95), wp(gd, 0.95), flipped


def _sat_overlap(A, B, eps):
    """True if the interiors of 2D triangles A and B (3, 2) overlap by more than eps
    (separating axis test on the six edge normals)."""
    for T in (A, B):
        for i in range(3):
            e = T[(i + 1) % 3] - T[i]
            n = np.array([-e[1], e[0]])
            ln = float(np.hypot(*n))
            if ln < 1e-30:
                continue
            n /= ln
            pa = A @ n
            pb = B @ n
            if pa.max() <= pb.min() + eps or pb.max() <= pa.min() + eps:
                return False
    return True


def island_self_overlap(uv_tris, tris=None, res=None):
    """Number of triangle pairs of ONE island whose UV interiors overlap (exact
    separating-axis test with a grid broad phase). Triangles sharing a vertex are
    tested too (a fold around a vertex overlaps them)."""
    uv = np.asarray(uv_tris, dtype=np.float64)
    m = len(uv)
    if m < 2:
        return 0
    lo = uv.reshape(-1, 2).min(0)
    hi = uv.reshape(-1, 2).max(0)
    span = float(max(hi[0] - lo[0], hi[1] - lo[1], 1e-30))
    q = (uv - lo) / span
    eps = 1e-7
    g = max(4, int(np.sqrt(m)))
    bmin = np.floor(q.min(1) * g).astype(int).clip(0, g - 1)
    bmax = np.floor(q.max(1) * g).astype(int).clip(0, g - 1)
    cells = {}
    for f in range(m):
        for x in range(bmin[f, 0], bmax[f, 0] + 1):
            for y in range(bmin[f, 1], bmax[f, 1] + 1):
                cells.setdefault((x, y), []).append(f)
    tmin = q.min(1)
    tmax = q.max(1)
    seen = set()
    hits = 0
    for fs in cells.values():
        for i in range(len(fs)):
            a = fs[i]
            for j in range(i + 1, len(fs)):
                b = fs[j]
                key = (a, b) if a < b else (b, a)
                if key in seen:
                    continue
                seen.add(key)
                if (tmax[a] <= tmin[b] + eps).any() or (tmax[b] <= tmin[a] + eps).any():
                    continue
                if _sat_overlap(q[a], q[b], eps):
                    hits += 1
    return hits


def bisect_polys(graph: PolyGraph, polys):
    """Split a connected set of polygons into two connected halves by area
    (breadth-first from the polygon farthest from the centroid)."""
    polys = np.asarray(polys, dtype=np.int64)
    if len(polys) < 2:
        return [polys]
    inset = set(polys.tolist())
    c = graph.poly_center[polys]
    start = int(polys[np.argmax(np.linalg.norm(c - c.mean(0), axis=1))])
    order = [start]
    seen = {start}
    i = 0
    while i < len(order):
        p = order[i]
        i += 1
        for e in graph.poly_edges[p].tolist():
            for q in graph.edge_faces[e].tolist():
                if q >= 0 and q in inset and q not in seen:
                    seen.add(q)
                    order.append(q)
    rest = [p for p in polys.tolist() if p not in seen]       # disconnected leftovers
    if rest:                                                  # split by connectivity first
        return [np.asarray(order, dtype=np.int64), np.asarray(rest, dtype=np.int64)]
    area = graph.poly_area[np.asarray(order)]
    k = int(np.searchsorted(np.cumsum(area), 0.5 * area.sum())) + 1
    k = min(max(k, 1), len(order) - 1)
    return [np.asarray(order[:k], dtype=np.int64), np.asarray(order[k:], dtype=np.int64)]
