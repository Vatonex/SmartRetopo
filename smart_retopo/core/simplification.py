"""Feature-aware mesh simplification with weighted Quadric Error Metrics.

Algorithm (Garland & Heckbert 1997, extended):

* Every vertex accumulates the area-weighted plane quadrics of its triangles.
* Feature edges and boundary edges add *constraint planes* (planes through
  the edge, perpendicular to the adjacent faces) so collapses that would move
  a crease or an open border become expensive.
* The total quadric of a vertex is scaled by ``1 + strength * importance``.
  Important regions are therefore simplified last and keep their position.
* Edge collapses are processed from a priority queue (lowest cost first).
  Each collapse is validated before it is applied:

  - link condition (the result stays 2-manifold, no duplicate faces),
  - no face normal flips beyond ``max_normal_change_deg``,
  - no degenerate triangles; collapses creating worse sliver triangles are
    postponed behind all clean collapses (soft penalty),
  - mesh borders are not pinched,
  - non-manifold edges and locked vertices are kept,
  - every mesh island keeps at least ``island_min_tris`` triangles,
  - the estimated geometric error stays below ``max_error``.

* The target triangle count is a goal, not a requirement: if no valid
  collapse below the error limit is left, simplification stops early and
  reports this.

The geometric error estimate is the area-weighted RMS distance of the new
vertex to the original planes merged into it. It is only an estimate; real
deviations are measured afterwards in ``validation.py``.

``simplify`` is a generator yielding ``(fraction, message)``; see
``mesh_analysis.run``.
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field

import numpy as np

from .mesh_data import TriMesh


@dataclass
class SimplifySettings:
    target_tris: int = 5000
    max_error: float = 0.0              # fraction of bbox diagonal, 0 = no limit
    importance_strength: float = 5.0    # quadric scale = 1 + strength * importance
    feature_weight: float = 0.0         # constraint planes along feature edges (hard-surface)
    boundary_weight: float = 8.0        # constraint plane weight for open borders
    lock_threshold: float = 2.0         # importance >= this locks a vertex (>1 = off)
    island_min_tris: int = 8            # 0 disables island protection
    max_normal_change_deg: float = 80.0
    min_tri_quality: float = 0.03       # reject collapses producing slivers
    area_exponent: float = 0.5          # face weight ~ area^gamma (1 = classic area weighting,
                                        # 0 = every face counts equally -> distance-balanced)
    plane_blend: float = 0.0            # with face_planes: 0 = own planes, 1 = proxy planes only
    guide_weight: float = 4.0             # with guide_edges: constraint planes along guide lines
    segment_boundary_weight: float = 0.0  # with segments: constraint planes along segment borders
                                          # (measured: > 0 costs accuracy; the pinch rule keeps borders)
    checkpoints: list = field(default_factory=list)  # extra tri counts to snapshot


@dataclass
class SimplifyResult:
    mesh: TriMesh
    source_vertex: np.ndarray           # original vertex id of every output vertex
    reached_target: bool
    limited_by: str                     # "", "error_limit", "topology"
    max_estimated_error: float          # absolute units
    collapses: int
    rejected: dict
    seconds: float
    snapshots: dict                     # tri count -> (TriMesh, source_vertex); TriMesh.source_face is set
    source_face: np.ndarray | None = None   # original face id of every output triangle
    segment_tris: np.ndarray | None = None  # with segments: triangles per segment in the result


# ---------------------------------------------------------------- quadrics
def plane_quadrics(n, d, w):
    """Quadrics of planes n.x + d = 0 with weights w -> (k, 10)."""
    a, b, c = n[:, 0], n[:, 1], n[:, 2]
    q = np.stack([a * a, a * b, a * c, a * d, b * b, b * c, b * d, c * c, c * d, d * d], axis=1)
    return q * w[:, None]


def _eval_q_np(q, p):
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    return (q[:, 0] * x * x + 2 * q[:, 1] * x * y + 2 * q[:, 2] * x * z + 2 * q[:, 3] * x
            + q[:, 4] * y * y + 2 * q[:, 5] * y * z + 2 * q[:, 6] * y
            + q[:, 7] * z * z + 2 * q[:, 8] * z + q[:, 9])


def _best_positions_np(q, va, vb):
    """Vectorised optimal placement with endpoint fallback (initial pass)."""
    k = len(q)
    A = np.empty((k, 3, 3))
    A[:, 0, 0] = q[:, 0]; A[:, 0, 1] = q[:, 1]; A[:, 0, 2] = q[:, 2]
    A[:, 1, 0] = q[:, 1]; A[:, 1, 1] = q[:, 4]; A[:, 1, 2] = q[:, 5]
    A[:, 2, 0] = q[:, 2]; A[:, 2, 1] = q[:, 5]; A[:, 2, 2] = q[:, 7]
    mid = 0.5 * (va + vb)
    tr = q[:, 0] + q[:, 4] + q[:, 7]
    reg = 1e-6 * tr + 1e-30
    rhs = -np.stack([q[:, 3], q[:, 6], q[:, 8]], axis=1) + reg[:, None] * mid
    A2 = A + reg[:, None, None] * np.eye(3)[None]
    opt = np.linalg.solve(A2, rhs[:, :, None])[:, :, 0]
    elen = np.linalg.norm(va - vb, axis=1)
    far = np.linalg.norm(opt - mid, axis=1) > 2.0 * elen + 1e-30
    bad = ~np.isfinite(opt).all(axis=1) | far
    opt[bad] = mid[bad]
    cands = np.stack([opt, va, vb], axis=1)  # (k, 3, 3)
    costs = np.stack([_eval_q_np(q, cands[:, i]) for i in range(3)], axis=1)
    best = np.argmin(costs, axis=1)
    pos = cands[np.arange(k), best]
    return pos, costs[np.arange(k), best]


# -------------------------------------------------------------- main entry
def simplify(mesh: TriMesh, importance=None, edge_feature=None, settings: SimplifySettings | None = None,
             face_planes=None, segments=None, guide_edges=None):
    """``face_planes`` = (normals (m, 3), offsets (m,)[, blend (m,)]) optionally replaces the
    plane of every face in the collapse cost (blended by ``plane_blend``);
    used by the stylized mode to snap vertices to planar facet proxies. The
    error estimate always uses the true face planes.

    ``segments`` = (face_labels (m,), floors (k,)): every segment keeps at least
    its floor of triangles, segment borders get constraint planes, and a
    collapse may not pinch a segment by joining two border vertices across
    its interior.

    ``guide_edges`` (k, 2) vertex pairs of embedded guide lines
    (``core.guides``): a collapse that touches a guide vertex is only allowed
    along a guide edge, the ends of a guide line stay, and the line gets
    constraint planes. Without guide edges nothing changes."""
    s = settings or SimplifySettings()
    t_start = time.perf_counter()
    nv, nf = mesh.n_verts, mesh.n_tris
    diag = mesh.bbox_diagonal()
    if importance is None:
        importance = np.zeros(nv)
    importance = np.clip(np.asarray(importance, dtype=np.float64), 0.0, 1.0)
    yield 0.0, "Building quadrics"

    # ---- face quadrics (area weighted)
    fn = mesh.face_normals()
    area = mesh.face_areas()
    v = mesh.verts
    t = mesh.tris
    d = -(fn * v[t[:, 0]]).sum(1)
    gamma = float(s.area_exponent)
    mean_area = float(area.mean()) if nf else 1.0
    if mean_area <= 0:
        mean_area = 1.0
    fq = plane_quadrics(fn, d, area)  # true area weighting: used for error estimates
    if gamma != 1.0:
        wq = mean_area * (area / mean_area) ** gamma
        fqw = plane_quadrics(fn, d, wq)
    else:
        wq = area
        fqw = fq
    if face_planes is not None and s.plane_blend > 0:
        pn, pd = face_planes[0], face_planes[1]
        al = np.clip(s.plane_blend, 0.0, 1.0)
        if len(face_planes) > 2 and face_planes[2] is not None:   # per-face blend factor
            al = al * np.clip(np.asarray(face_planes[2], dtype=np.float64), 0.0, 1.0)
        al = np.broadcast_to(np.asarray(al, dtype=np.float64), (nf,))[:, None]
        fqw = (1.0 - al) * fqw + al * plane_quadrics(np.asarray(pn, dtype=np.float64),
                                                     np.asarray(pd, dtype=np.float64), wq)
    G = np.zeros((nv, 10))
    GW = np.zeros((nv, 10))
    A = np.zeros(nv)
    for k in range(3):
        np.add.at(G, t[:, k], fq)
        np.add.at(GW, t[:, k], fqw)
        np.add.at(A, t[:, k], area)

    # ---- constraint planes for feature and boundary edges
    edges, _ = mesh.edges()
    count, f0, f1 = mesh.edge_faces()
    ew = np.zeros(len(edges))
    if edge_feature is not None and s.feature_weight > 0:
        ew += s.feature_weight * np.clip(edge_feature, 0, 1)
    if s.boundary_weight > 0:
        ew += s.boundary_weight * (count == 1)
    guide_set = None
    if guide_edges is not None and len(guide_edges):
        gpairs = {(min(int(a), int(b)), max(int(a), int(b))) for a, b in np.asarray(guide_edges).reshape(-1, 2)}
        if s.guide_weight > 0:
            key = edges[:, 0].astype(np.int64) * nv + edges[:, 1]
            gkey = np.array([a * nv + b for a, b in gpairs], dtype=np.int64)
            ew += s.guide_weight * np.isin(key, gkey)
        guide_nb = {}
        for a, b in gpairs:
            guide_nb.setdefault(a, set()).add(b)
            guide_nb.setdefault(b, set()).add(a)
        guide_set = gpairs
    seg_lab = None
    if segments is not None:
        seg_lab = np.asarray(segments[0], dtype=np.int64)
        if len(seg_lab) != nf:
            raise ValueError("segment labels must have one entry per triangle")
        seg_floor = [int(x) for x in np.asarray(segments[1]).tolist()]
        two = (count == 2)
        seg_border = np.zeros(len(edges), dtype=bool)
        seg_border[two] = seg_lab[f0[two]] != seg_lab[f1[two]]
        if s.segment_boundary_weight > 0:
            ew += s.segment_boundary_weight * seg_border
    C = np.zeros((nv, 10))
    sel = np.nonzero(ew > 0)[0]
    if len(sel):
        ea, eb = edges[sel, 0], edges[sel, 1]
        evec = v[eb] - v[ea]
        elen2 = (evec * evec).sum(1)
        mean_l2 = max(float(mean_area), 1e-30)
        for fcol in (f0, f1):
            ff = fcol[sel]
            ok = ff >= 0
            if not ok.any():
                continue
            m = np.cross(evec[ok], fn[ff[ok]])
            ml = np.linalg.norm(m, axis=1)
            good = ml > 0
            m = m[good] / ml[good, None]
            pa = v[ea[ok][good]]
            dd = -(m * pa).sum(1)
            el2 = elen2[ok][good]
            w = ew[sel][ok][good] * (mean_l2 * (el2 / mean_l2) ** gamma if gamma != 1.0 else el2)
            cq = plane_quadrics(m, dd, w)
            np.add.at(C, ea[ok][good], cq)
            np.add.at(C, eb[ok][good], cq)

    Q = (GW + C) * (1.0 + s.importance_strength * importance)[:, None]

    # ---- python-side data structures
    yield 0.05, "Initialising edge queue"
    V = v.tolist()
    F = t.tolist()
    falive = bytearray(b"\x01") * nf
    VF = [set() for _ in range(nv)]
    for fi, (a, b, c) in enumerate(F):
        VF[a].add(fi); VF[b].add(fi); VF[c].add(fi)
    QL = Q.tolist()
    GL = G.tolist()
    AL = A.tolist()
    imp = importance.tolist()
    locked = bytearray(nv)
    if s.lock_threshold <= 1.0:
        for i in np.nonzero(importance >= s.lock_threshold)[0].tolist():
            locked[i] = 1
    on_border = bytearray(nv)
    for i in mesh.boundary_vertex_mask().nonzero()[0].tolist():
        on_border[i] = 1
    nm_vertex = bytearray(nv)
    if (count > 2).any():
        for i in np.unique(edges[count > 2].reshape(-1)).tolist():
            nm_vertex[i] = 1
    _, _, tri_island = mesh.islands()
    tri_island = tri_island.tolist()
    n_isl = (max(tri_island) + 1) if tri_island else 0
    isl_count = [0] * n_isl
    for il in tri_island:
        isl_count[il] += 1
    isl_min = [min(c, s.island_min_tris) if s.island_min_tris > 0 else 1 for c in isl_count]
    if seg_lab is not None:
        SL = seg_lab.tolist()
        seg_count = np.bincount(seg_lab, minlength=len(seg_floor)).tolist()
        seg_floor = [min(fl, c) for fl, c in zip(seg_floor, seg_count)]
    version = [0] * nv
    valive = bytearray(b"\x01") * nv
    src_vertex = list(range(nv))  # identity, kept for clarity / snapshots

    max_err_abs = s.max_error * diag if s.max_error > 0 else math.inf
    cos_limit = math.cos(math.radians(s.max_normal_change_deg))
    qmin = s.min_tri_quality
    k_q = 2.0 * math.sqrt(3.0)

    # ---- initial costs (vectorised)
    cand = edges[(count <= 2)]
    heap = []
    if len(cand):
        qa = Q[cand[:, 0]] + Q[cand[:, 1]]
        pos, cost = _best_positions_np(qa, v[cand[:, 0]], v[cand[:, 1]])
        ga = G[cand[:, 0]] + G[cand[:, 1]]
        gerr = np.sqrt(np.clip(_eval_q_np(ga, pos), 0, None) / np.maximum(A[cand[:, 0]] + A[cand[:, 1]], 1e-30))
        lk = np.frombuffer(bytes(locked), dtype=np.uint8).astype(bool)
        lock_both = lk[cand[:, 0]] & lk[cand[:, 1]]
        if guide_set is not None:
            og = np.zeros(nv, dtype=bool)
            og[list(guide_nb)] = True
            g0, g1 = og[cand[:, 0]], og[cand[:, 1]]
            ckey = np.minimum(cand[:, 0], cand[:, 1]).astype(np.int64) * nv + np.maximum(cand[:, 0], cand[:, 1])
            gkey_all = np.array([x * nv + y for x, y in guide_set], dtype=np.int64)
            across = g0 & g1 & ~np.isin(ckey, gkey_all)
            lock_both = lock_both | across
            lk = lk | og                          # the guide side keeps its position
            lock_both = lock_both | (lk[cand[:, 0]] & lk[cand[:, 1]] & ~(g0 & g1) & ~across)
        # endpoint locked: snap to it
        la = lk[cand[:, 0]] & ~lock_both
        lb = lk[cand[:, 1]] & ~lock_both
        if guide_set is not None:   # along a guide line: free optimal position (constraint planes hold it)
            along = g0 & g1 & ~across
            la &= ~along
            lb &= ~along
        if la.any() or lb.any():
            pos[la] = v[cand[la, 0]]
            pos[lb] = v[cand[lb, 1]]
            cost[la | lb] = _eval_q_np(qa[la | lb], pos[la | lb])
            gerr[la | lb] = np.sqrt(np.clip(_eval_q_np(ga[la | lb], pos[la | lb]), 0, None)
                                    / np.maximum(A[cand[la | lb, 0]] + A[cand[la | lb, 1]], 1e-30))
        keep = ~lock_both & (gerr <= max_err_abs)
        cl = cost[keep].tolist()
        al = cand[keep, 0].tolist()
        bl = cand[keep, 1].tolist()
        pl = pos[keep].tolist()
        el = gerr[keep].tolist()
        heap = [(cl[i], al[i], bl[i], 0, 0, pl[i], el[i], 0) for i in range(len(cl))]
        heapq.heapify(heap)

    # ---- helpers (closures over local state for speed)
    def edge_cost(a, b):
        qa_ = QL[a]; qb_ = QL[b]
        q = [qa_[i] + qb_[i] for i in range(10)]
        pa = V[a]; pb = V[b]
        if locked[a] and locked[b]:
            return None
        if guide_set is not None:
            ga_, gb_ = a in guide_nb, b in guide_nb
            if ga_ and gb_ and b not in guide_nb[a]:
                return None                       # would cut across between two guide lines
        else:
            ga_ = gb_ = False
        if locked[a] or (ga_ and not gb_):
            p = pa
        elif locked[b] or (gb_ and not ga_):
            p = pb
        else:
            q0, q1, q2, q3, q4, q5, q6, q7, q8 = q[0], q[1], q[2], q[3], q[4], q[5], q[6], q[7], q[8]
            mx = 0.5 * (pa[0] + pb[0]); my = 0.5 * (pa[1] + pb[1]); mz = 0.5 * (pa[2] + pb[2])
            reg = 1e-6 * (q0 + q4 + q7) + 1e-30
            a00 = q0 + reg; a11 = q4 + reg; a22 = q7 + reg
            r0 = -q3 + reg * mx; r1 = -q6 + reg * my; r2 = -q8 + reg * mz
            c00 = a11 * a22 - q5 * q5
            c01 = q2 * q5 - q1 * a22
            c02 = q1 * q5 - q2 * a11
            det = a00 * c00 + q1 * c01 + q2 * c02
            p = None
            if det != 0.0:
                c11 = a00 * a22 - q2 * q2
                c12 = q1 * q2 - a00 * q5
                c22 = a00 * a11 - q1 * q1
                inv = 1.0 / det
                x = (c00 * r0 + c01 * r1 + c02 * r2) * inv
                y = (c01 * r0 + c11 * r1 + c12 * r2) * inv
                z = (c02 * r0 + c12 * r1 + c22 * r2) * inv
                dx = pa[0] - pb[0]; dy = pa[1] - pb[1]; dz = pa[2] - pb[2]
                el2 = dx * dx + dy * dy + dz * dz
                ox = x - mx; oy = y - my; oz = z - mz
                if ox * ox + oy * oy + oz * oz <= 4.0 * el2 and math.isfinite(x + y + z):
                    p = [x, y, z]
            best = None
            bc = math.inf
            for cnd in ((p,) if p is not None else ()) + (pa, pb):
                cx, cy, cz = cnd
                cc = (q0 * cx * cx + 2 * q1 * cx * cy + 2 * q2 * cx * cz + 2 * q3 * cx + q4 * cy * cy
                      + 2 * q5 * cy * cz + 2 * q6 * cy + q7 * cz * cz + 2 * q8 * cz + q[9])
                if cc < bc:
                    bc = cc
                    best = cnd
            p = best
        x, y, z = p
        cost = (q[0] * x * x + 2 * q[1] * x * y + 2 * q[2] * x * z + 2 * q[3] * x + q[4] * y * y
                + 2 * q[5] * y * z + 2 * q[6] * y + q[7] * z * z + 2 * q[8] * z + q[9])
        ga_ = GL[a]; gb_ = GL[b]
        g = [ga_[i] + gb_[i] for i in range(10)]
        ge = (g[0] * x * x + 2 * g[1] * x * y + 2 * g[2] * x * z + 2 * g[3] * x + g[4] * y * y
              + 2 * g[5] * y * z + 2 * g[6] * y + g[7] * z * z + 2 * g[8] * z + g[9])
        ar = AL[a] + AL[b]
        gerr = math.sqrt(ge / ar) if (ge > 0 and ar > 0) else 0.0
        return cost, [x, y, z], gerr

    SLIVER = object()
    sliver_penalty = 1e-3
    rejected = {"stale": 0, "topology": 0, "flip": 0, "quality": 0, "degenerate": 0, "island": 0, "border": 0,
                "error_limit": 0, "segment_budget": 0, "segment_border": 0}

    def on_seg_border(x):
        it = iter(VF[x])
        first = SL[next(it)]
        for f in it:
            if SL[f] != first:
                return True
        return False

    def try_collapse(a, b, p, allow_slivers):
        """Validate collapse of b into a at position p.

        Returns the set of removed faces, None if invalid, or SLIVER if the
        collapse is valid but creates a worse sliver triangle (soft penalty).
        """
        fa = VF[a]; fb = VF[b]
        shared = fa & fb
        ns = len(shared)
        if ns == 0 or ns > 2:
            rejected["topology"] += 1
            return None
        if nm_vertex[a] and nm_vertex[b]:
            rejected["topology"] += 1
            return None
        # link condition
        na = set()
        for f in fa:
            na.update(F[f])
        nb = set()
        for f in fb:
            nb.update(F[f])
        na.discard(a); nb.discard(b)
        common = (na & nb) - {a, b}
        if len(common) != ns:
            rejected["topology"] += 1
            return None
        if ns == 2 and on_border[a] and on_border[b]:
            rejected["border"] += 1
            return None
        # island protection
        il = tri_island[next(iter(shared))]
        if isl_count[il] - ns < isl_min[il]:
            rejected["island"] += 1
            return None
        if guide_set is not None and b in guide_nb:
            # a guide vertex is only removed along its line, and never a line end
            if b not in guide_nb.get(a, ()) or len(guide_nb[b]) < 2:
                rejected["guide"] = rejected.get("guide", 0) + 1
                return None
        if seg_lab is not None:
            labs = [SL[f] for f in shared]
            for sg in set(labs):
                if seg_count[sg] - labs.count(sg) < seg_floor[sg]:
                    rejected["segment_budget"] += 1
                    return None
            # an edge inside one segment whose both ends lie on its border would
            # pinch the segment (or cut a corner of a neighbour): not allowed
            if len(set(labs)) == 1 and on_seg_border(a) and on_seg_border(b):
                rejected["segment_border"] += 1
                return None
        px, py, pz = p
        sliver = False
        for vtx, fset in ((a, fa), (b, fb)):
            for f in fset:
                if f in shared:
                    continue
                tri = F[f]
                P = [V[tri[0]], V[tri[1]], V[tri[2]]]
                # old normal and old quality
                e1x = P[1][0] - P[0][0]; e1y = P[1][1] - P[0][1]; e1z = P[1][2] - P[0][2]
                e2x = P[2][0] - P[0][0]; e2y = P[2][1] - P[0][1]; e2z = P[2][2] - P[0][2]
                e3x = P[2][0] - P[1][0]; e3y = P[2][1] - P[1][1]; e3z = P[2][2] - P[1][2]
                ox = e1y * e2z - e1z * e2y; oy = e1z * e2x - e1x * e2z; oz = e1x * e2y - e1y * e2x
                oss = (e1x * e1x + e1y * e1y + e1z * e1z + e2x * e2x + e2y * e2y + e2z * e2z
                       + e3x * e3x + e3y * e3y + e3z * e3z)
                k = tri.index(vtx)
                P[k] = (px, py, pz)
                e1x = P[1][0] - P[0][0]; e1y = P[1][1] - P[0][1]; e1z = P[1][2] - P[0][2]
                e2x = P[2][0] - P[0][0]; e2y = P[2][1] - P[0][1]; e2z = P[2][2] - P[0][2]
                e3x = P[2][0] - P[1][0]; e3y = P[2][1] - P[1][1]; e3z = P[2][2] - P[1][2]
                nx = e1y * e2z - e1z * e2y; ny = e1z * e2x - e1x * e2z; nz = e1x * e2y - e1y * e2x
                nl = math.sqrt(nx * nx + ny * ny + nz * nz)
                ol = math.sqrt(ox * ox + oy * oy + oz * oz)
                ss = (e1x * e1x + e1y * e1y + e1z * e1z + e2x * e2x + e2y * e2y + e2z * e2z
                      + e3x * e3x + e3y * e3y + e3z * e3z)
                if nl <= 1e-12 * ss or nl == 0.0:  # degenerate (zero-area) triangle
                    rejected["degenerate"] += 1
                    return None
                if ol > 0 and (ox * nx + oy * ny + oz * nz) < cos_limit * ol * nl:
                    rejected["flip"] += 1
                    return None
                if k_q * nl / ss < qmin:
                    # sliver: only penalised if the collapse makes this face
                    # worse than it already was (AI meshes contain slivers)
                    oq = k_q * ol / oss if oss > 0 else 0.0
                    if k_q * nl / ss < oq and not allow_slivers:
                        sliver = True
        return SLIVER if sliver else shared

    deferred = {}  # vertex -> set of partner vertices of rejected edges
    faces_alive = nf
    target = max(int(s.target_tris), 1)
    checkpoints = sorted({int(c) for c in s.checkpoints if target < int(c) < nf}, reverse=True)
    snapshots = {}
    collapses = 0
    max_err_seen = 0.0
    total_to_remove = max(nf - target, 1)
    next_report = 2000

    def snapshot():
        vid = [i for i in range(nv) if valive[i] and VF[i]]
        remap = {old: new for new, old in enumerate(vid)}
        faces = [[remap[x] for x in F[f]] for f in range(nf) if falive[f]]
        mats = [f for f in range(nf) if falive[f]]
        verts = np.array([V[i] for i in vid], dtype=np.float64).reshape(-1, 3)
        tm = TriMesh(verts, np.array(faces, dtype=np.int64).reshape(-1, 3), mesh.tri_material[mats])
        tm.source_face = np.array(mats, dtype=np.int64)
        return tm, np.array([src_vertex[i] for i in vid], dtype=np.int64)

    while heap and faces_alive > target:
        cost, a, b, va, vb, p, gerr, penalized = heapq.heappop(heap)
        if not (valive[a] and valive[b]) or version[a] != va or version[b] != vb:
            rejected["stale"] += 1
            continue
        # keep the locked / non-manifold vertex
        if locked[b] or (nm_vertex[b] and not nm_vertex[a]):
            a, b = b, a
        if guide_set is not None and b in guide_nb and (a not in guide_nb or len(guide_nb[b]) < 2):
            a, b = b, a
        if guide_set is not None and a in guide_nb and len(guide_nb[a]) < 2:
            p = list(V[a])                        # a guide line end does not move
        shared = try_collapse(a, b, p, penalized)
        if shared is SLIVER:
            # valid but produces a sliver: postpone it behind cleaner collapses
            rejected["quality"] += 1
            pa_, pb_ = V[a], V[b]
            el2 = (pa_[0] - pb_[0]) ** 2 + (pa_[1] - pb_[1]) ** 2 + (pa_[2] - pb_[2]) ** 2
            pen = 10.0 * cost + sliver_penalty * el2 * el2 * (1.0 + s.importance_strength * max(imp[a], imp[b]))
            heapq.heappush(heap, (pen, a, b, va, vb, p, gerr, 1))
            continue
        if shared is None:
            # remember the edge: it may become valid once its neighbourhood changes
            deferred.setdefault(a, set()).add(b)
            deferred.setdefault(b, set()).add(a)
            continue
        # ---- apply
        for f in shared:
            falive[f] = 0
            for x in F[f]:
                VF[x].discard(f)
        il = tri_island[next(iter(shared))]
        isl_count[il] -= len(shared)
        if seg_lab is not None:
            for f in shared:
                seg_count[SL[f]] -= 1
        if guide_set is not None and b in guide_nb:
            # b merges into a: a takes over b's guide neighbours
            nbs = guide_nb.pop(b)
            for x in nbs:
                guide_nb[x].discard(b)
                if x != a:
                    guide_nb[x].add(a)
                    guide_nb.setdefault(a, set()).add(x)
            if a in guide_nb:
                guide_nb[a].discard(a)
        faces_alive -= len(shared)
        for f in VF[b]:
            tri = F[f]
            tri[tri.index(b)] = a
            VF[a].add(f)
        VF[b] = set()
        valive[b] = 0
        V[a] = list(p)
        qa_ = QL[a]; qb_ = QL[b]
        QL[a] = [qa_[i] + qb_[i] for i in range(10)]
        ga_ = GL[a]; gb_ = GL[b]
        GL[a] = [ga_[i] + gb_[i] for i in range(10)]
        AL[a] += AL[b]
        imp[a] = max(imp[a], imp[b])
        on_border[a] = on_border[a] | on_border[b]
        nm_vertex[a] = nm_vertex[a] | nm_vertex[b]
        version[a] += 1
        collapses += 1
        if gerr > max_err_seen:
            max_err_seen = gerr
        # ---- re-queue edges around a
        nbrs = set()
        for f in VF[a]:
            nbrs.update(F[f])
        nbrs.discard(a)
        requeue = {(a, n_) for n_ in nbrs}
        # previously rejected edges around the changed region get a new chance
        for x in list(nbrs) + [a, b]:
            ds = deferred.pop(x, None)
            if not ds:
                continue
            for y in ds:
                if valive[x] and valive[y] and x != y:
                    requeue.add((x, y) if x < y else (y, x))
                other = deferred.get(y)
                if other is not None:
                    other.discard(x)
        for e0, e1 in requeue:
            r = edge_cost(e0, e1)
            if r is None:
                continue
            c_, p_, ge_ = r
            if ge_ > max_err_abs:
                rejected["error_limit"] += 1
                continue
            heapq.heappush(heap, (c_, e0, e1, version[e0], version[e1], p_, ge_, 0))
        if checkpoints and faces_alive <= checkpoints[0]:
            snapshots[checkpoints[0]] = snapshot()
            checkpoints.pop(0)
        if collapses >= next_report:
            next_report += 2000
            yield 0.05 + 0.9 * min(1.0, (nf - faces_alive) / total_to_remove), \
                f"Simplifying: {faces_alive} triangles"

    yield 0.97, "Building result mesh"
    out_mesh, src = snapshot()
    reached = faces_alive <= target
    limited = ""
    if not reached:
        limited = "error_limit" if (rejected["error_limit"] > 0 and math.isfinite(max_err_abs)) else "topology"
    return SimplifyResult(
        mesh=out_mesh,
        source_vertex=src,
        reached_target=reached,
        limited_by=limited,
        max_estimated_error=max_err_seen,
        collapses=collapses,
        rejected=rejected,
        seconds=time.perf_counter() - t_start,
        snapshots=snapshots,
        source_face=out_mesh.source_face,
        segment_tris=(np.bincount(seg_lab[out_mesh.source_face], minlength=len(seg_floor))
                      if seg_lab is not None else None),
    )
