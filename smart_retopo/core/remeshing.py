"""Rebuild Topology: adaptive, feature-aware remeshing.

Unlike the reduction modes, this builds a new polygon structure with
regular, well-shaped triangles whose size follows the importance map.

Algorithm: incremental remeshing after Botsch & Kobbelt ("A remeshing
approach to multiresolution modeling", SGP 2004), extended with a sizing
field and feature lines:

* A target edge length ``L(v)`` per vertex: ``L = c / sqrt(1 + k * importance)``,
  ``c`` chosen each iteration so that the mesh has about ``target_tris``
  triangles. Important regions (head, silhouette, thin parts, marked by the
  importance map) get smaller triangles.
* Per iteration:

  1. split edges longer than 4/3 L,
  2. collapse edges shorter than 4/5 L (link condition, no flips, no new
     long edges, mesh islands and features protected),
  3. flip edges towards valence 6 (4 on borders), never across features,
  4. tangential relaxation (feature vertices only slide along their line,
     corners stay),
  5. controlled projection onto the *original* surface
     (``projection.SurfaceProjector``).

* Feature lines are detected once on the start mesh (dihedral angle above
  the sharp-edge threshold, short noisy chains removed), plus open borders
  and non-manifold edges. Corner vertices (1 or >= 3 feature edges) never
  move.

The start mesh is a Smart Reduction result, so the remesher works on a few
thousand triangles instead of the full AI mesh.

``remesh`` is a generator yielding ``(fraction, message)``.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np

from .feature_detection import edge_dihedral, filter_short_chains
from .mesh_data import TriMesh, triangle_quality
from .projection import SurfaceProjector, fit_to_samples
from .simplification import plane_quadrics


@dataclass
class RemeshSettings:
    target_tris: int = 5000
    adaptivity: float = 0.6          # 0 = uniform triangles, 1 = strong density by importance and curvature
    iterations: int = 6
    feature_angle_deg: float = 35.0
    relax: float = 0.3               # tangential relaxation step (0..1)
    island_min_tris: int = 8
    max_normal_change_deg: float = 60.0
    flip_max_angle_deg: float = 15.0 # flips only where the surface is nearly flat (keeps the shape)
    fit_rounds: int = 3              # final QEM fit to the original surface (0 = off)
    collapse_error: float = 0.05     # max QEM / point distance error of a collapse, x target edge length


@dataclass
class RemeshResult:
    mesh: TriMesh
    stats: dict
    seconds: float


def sizing_density(importance, adaptivity, bend=None):
    """Relative triangle density per vertex (1 = base).

    ``bend`` (degrees) is the smoothed dihedral angle of the non-feature
    edges around each vertex at the current resolution: strongly curved
    regions need more, smaller triangles to keep their shape.
    """
    a = float(np.clip(adaptivity, 0.0, 1.0))
    d = 1.0 + 8.0 * a * np.clip(importance, 0.0, 1.0)
    if bend is not None:
        d = d * (1.0 + 4.0 * a * np.clip(np.asarray(bend) / 25.0, 0.0, 1.5))
    return d


def vertex_bend(mesh: TriMesh, feature_edges, rounds: int = 2):
    """Smoothed max dihedral angle (degrees) of the non-feature edges per vertex."""
    from .curvature import smooth_values

    edges, _ = mesh.edges()
    angle, _ = edge_dihedral(mesh, mesh.face_normals())
    ang = np.degrees(angle)
    fe = np.asarray(feature_edges, dtype=np.int64).reshape(-1, 2)
    if len(fe):
        key = edges[:, 0] * mesh.n_verts + edges[:, 1]
        fk = np.sort(fe, axis=1)
        ang[np.isin(key, fk[:, 0] * mesh.n_verts + fk[:, 1])] = 0.0
    out = np.zeros(mesh.n_verts)
    np.maximum.at(out, edges[:, 0], ang)
    np.maximum.at(out, edges[:, 1], ang)
    return smooth_values(mesh, out, rounds)


def mesh_quality_stats(mesh: TriMesh):
    """Measured triangle shape and valence statistics."""
    q = triangle_quality(mesh.verts, mesh.tris) if mesh.n_tris else np.zeros(0)
    edges, _ = mesh.edges()
    val = np.bincount(edges.reshape(-1), minlength=mesh.n_verts)
    used = mesh.used_vertex_mask()
    border = mesh.boundary_vertex_mask()
    interior = used & ~border
    return {
        "triangle_quality_mean": float(q.mean()) if len(q) else 0.0,
        "triangle_quality_p5": float(np.percentile(q, 5)) if len(q) else 0.0,
        "triangles_quality_below_0_3_pct": float(100.0 * (q < 0.3).mean()) if len(q) else 0.0,
        "valence6_pct": float(100.0 * (val[interior] == 6).mean()) if interior.any() else 0.0,
        "valence_3_or_9plus_pct": float(100.0 * ((val[interior] <= 3) | (val[interior] >= 9)).mean())
        if interior.any() else 0.0,
    }


class _DynMesh:
    """Small mutable triangle mesh for local split / collapse / flip."""

    def __init__(self, mesh: TriMesh, feature_edges, corner):
        self.V = mesh.verts.tolist()
        self.F = mesh.tris.tolist()
        self.mat = mesh.tri_material.tolist()
        self.falive = [True] * len(self.F)
        self.VF = [set() for _ in range(len(self.V))]
        for fi, (a, b, c) in enumerate(self.F):
            self.VF[a].add(fi); self.VF[b].add(fi); self.VF[c].add(fi)
        self.valive = [True] * len(self.V)
        self.FE = {(min(a, b), max(a, b)) for a, b in feature_edges}
        self.corner = list(corner)
        _, _, tri_island = mesh.islands()
        self.island = tri_island.tolist()
        n_isl = (max(self.island) + 1) if self.island else 0
        self.isl_count = [0] * n_isl
        for il in self.island:
            self.isl_count[il] += 1
        self.L = None
        # area-weighted plane quadrics of the current faces (QEM error guard)
        fn = mesh.face_normals()
        ar = mesh.face_areas()
        d = -(fn * mesh.verts[mesh.tris[:, 0]]).sum(1)
        fq = plane_quadrics(fn, d, ar)
        Q = np.zeros((mesh.n_verts, 10))
        A = np.zeros(mesh.n_verts)
        for k in range(3):
            np.add.at(Q, mesh.tris[:, k], fq)
            np.add.at(A, mesh.tris[:, k], ar)
        self.Q = Q.tolist()
        self.A = A.tolist()

    def qem_error(self, a, b, p):
        qa, qb = self.Q[a], self.Q[b]
        q = [qa[i] + qb[i] for i in range(10)]
        x, y, z = p
        e = (q[0] * x * x + 2 * q[1] * x * y + 2 * q[2] * x * z + 2 * q[3] * x + q[4] * y * y
             + 2 * q[5] * y * z + 2 * q[6] * y + q[7] * z * z + 2 * q[8] * z + q[9])
        ar = self.A[a] + self.A[b]
        return math.sqrt(e / ar) if (e > 0 and ar > 0) else 0.0

    # -- helpers
    def neighbours(self, v):
        out = set()
        for f in self.VF[v]:
            out.update(self.F[f])
        out.discard(v)
        return out

    def feature_degree(self, v):
        return sum(1 for n in self.neighbours(v) if (min(v, n), max(v, n)) in self.FE)

    def edges(self):
        es = set()
        for fi, alive in enumerate(self.falive):
            if not alive:
                continue
            a, b, c = self.F[fi]
            es.add((min(a, b), max(a, b))); es.add((min(b, c), max(b, c))); es.add((min(a, c), max(a, c)))
        return es

    @staticmethod
    def _normal(p0, p1, p2):
        ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        return ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx

    def _dist(self, a, b):
        p, q = self.V[a], self.V[b]
        return math.sqrt((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2)

    # -- split
    def split(self, a, b):
        shared = self.VF[a] & self.VF[b]
        if not shared:
            return False
        pa, pb = self.V[a], self.V[b]
        m = len(self.V)
        self.V.append([(pa[0] + pb[0]) * 0.5, (pa[1] + pb[1]) * 0.5, (pa[2] + pb[2]) * 0.5])
        self.VF.append(set())
        self.valive.append(True)
        self.L.append(0.5 * (self.L[a] + self.L[b]))
        qa, qb = self.Q[a], self.Q[b]
        self.Q.append([0.5 * (qa[i] + qb[i]) for i in range(10)])
        self.A.append(0.5 * (self.A[a] + self.A[b]))
        key = (min(a, b), max(a, b))
        self.corner.append(False)
        if key in self.FE:
            self.FE.discard(key)
            self.FE.add((min(a, m), max(a, m)))
            self.FE.add((min(b, m), max(b, m)))
        for f in list(shared):
            tri = self.F[f]
            g = len(self.F)
            new = [m if x == a else x for x in tri]       # face with a replaced
            self.F.append(new)
            self.falive.append(True)
            self.mat.append(self.mat[f])
            il = self.island[f]
            self.island.append(il)
            self.isl_count[il] += 1
            tri[tri.index(b)] = m                         # original face: b replaced
            self.VF[b].discard(f)
            self.VF[b].add(g)
            self.VF[m].add(f)
            self.VF[m].add(g)
            for x in new:
                if x != a and x != b and x != m:
                    self.VF[x].add(g)
        return True

    # -- collapse b into a (a keeps its position)
    def collapse(self, a, b, max_len, cos_limit, island_min, max_err=math.inf):
        fa, fb = self.VF[a], self.VF[b]
        shared = fa & fb
        ns = len(shared)
        if ns == 0 or ns > 2:
            return False
        na, nb = self.neighbours(a), self.neighbours(b)
        if len((na & nb) - {a, b}) != ns:
            return False                                   # link condition
        il = self.island[next(iter(shared))]
        if self.isl_count[il] - ns < island_min:
            return False
        pa = self.V[a]
        if self.qem_error(a, b, pa) > max_err:
            return False
        for n in nb:
            if n == a:
                continue
            q = self.V[n]
            if (pa[0] - q[0]) ** 2 + (pa[1] - q[1]) ** 2 + (pa[2] - q[2]) ** 2 > max_len * max_len:
                return False
        pb = self.V[b]
        for f in fb:
            if f in shared:
                continue
            tri = self.F[f]
            P = [self.V[x] for x in tri]
            o = self._normal(*P)
            P[tri.index(b)] = pa
            nn = self._normal(*P)
            ol = math.sqrt(o[0] ** 2 + o[1] ** 2 + o[2] ** 2)
            nl = math.sqrt(nn[0] ** 2 + nn[1] ** 2 + nn[2] ** 2)
            if nl <= 1e-20 or ol <= 1e-20:
                return False
            if (o[0] * nn[0] + o[1] * nn[1] + o[2] * nn[2]) < cos_limit * ol * nl:
                return False
            # geometric guard: the removed vertex must stay close to the new
            # faces, otherwise tips and small parts would be cut off
            dist = abs((pb[0] - pa[0]) * nn[0] + (pb[1] - pa[1]) * nn[1] + (pb[2] - pa[2]) * nn[2]) / nl
            if dist > max_err:
                return False
        # apply
        for f in shared:
            self.falive[f] = False
            for x in self.F[f]:
                self.VF[x].discard(f)
        self.isl_count[il] -= ns
        for f in list(self.VF[b]):
            tri = self.F[f]
            tri[tri.index(b)] = a
            self.VF[a].add(f)
        self.VF[b] = set()
        self.valive[b] = False
        qa, qb = self.Q[a], self.Q[b]
        self.Q[a] = [qa[i] + qb[i] for i in range(10)]
        self.A[a] += self.A[b]
        for n in nb:
            key = (min(b, n), max(b, n))
            if key in self.FE:
                self.FE.discard(key)
                if n != a:
                    self.FE.add((min(a, n), max(a, n)))
        return True

    # -- flip
    def flip(self, a, b, cos_limit):
        shared = self.VF[a] & self.VF[b]
        if len(shared) != 2:
            return False
        f1, f2 = shared
        t1, t2 = self.F[f1], self.F[f2]
        # orient so that t1 = (a, b, c) cyclic
        i = t1.index(a)
        if t1[(i + 1) % 3] != b:
            f1, f2 = f2, f1
            t1, t2 = t2, t1
            i = t1.index(a)
            if t1[(i + 1) % 3] != b:
                return False                               # inconsistent orientation
        c = t1[(i + 2) % 3]
        d = [x for x in t2 if x != a and x != b][0]
        if c == d or (self.VF[c] & self.VF[d]):
            return False                                   # edge c-d already exists
        P = self.V
        n1 = self._normal(P[a], P[d], P[c])
        n2 = self._normal(P[d], P[b], P[c])
        o1 = self._normal(P[a], P[b], P[c])
        o2 = self._normal(P[b], P[a], P[d])
        on = (o1[0] + o2[0], o1[1] + o2[1], o1[2] + o2[2])
        oln = math.sqrt(on[0] ** 2 + on[1] ** 2 + on[2] ** 2)
        for nn in (n1, n2):
            nl = math.sqrt(nn[0] ** 2 + nn[1] ** 2 + nn[2] ** 2)
            if nl <= 1e-20 or oln <= 1e-20:
                return False
            if (on[0] * nn[0] + on[1] * nn[1] + on[2] * nn[2]) < cos_limit * oln * nl:
                return False
        self.F[f1] = [a, d, c]
        self.F[f2] = [d, b, c]
        self.VF[a].discard(f2)
        self.VF[b].discard(f1)
        self.VF[c].add(f2)
        self.VF[d].add(f1)
        return True

    def valence(self, v, border):
        n = len(self.VF[v])
        return n + 1 if border[v] else n

    def to_trimesh(self):
        vid = [i for i in range(len(self.V)) if self.valive[i] and self.VF[i]]
        remap = {old: new for new, old in enumerate(vid)}
        fl = [f for f in range(len(self.F)) if self.falive[f]]
        tris = np.array([[remap[x] for x in self.F[f]] for f in fl], dtype=np.int64).reshape(-1, 3)
        verts = np.array([self.V[i] for i in vid], dtype=np.float64).reshape(-1, 3)
        mats = np.array([self.mat[f] for f in fl], dtype=np.int64)
        fe = [(remap[a], remap[b]) for a, b in self.FE if a in remap and b in remap]
        corner = np.array([self.corner[i] for i in vid], dtype=bool)
        L = np.array([self.L[i] for i in vid], dtype=np.float64)
        return TriMesh(verts, tris, mats), fe, corner, L


def detect_features(mesh: TriMesh, angle_deg: float, min_chain_length: float):
    """Feature edges (k, 2) and corner mask on the start mesh."""
    edges, _ = mesh.edges()
    count, _, _ = mesh.edge_faces()
    angle, _ = edge_dihedral(mesh, mesh.face_normals())
    strength = (angle > math.radians(angle_deg)).astype(np.float64)
    strength = filter_short_chains(mesh, strength, min_chain_length, threshold=0.5)
    feat = (strength >= 0.5) | (count == 1) | (count > 2)
    fe = edges[feat]
    deg = np.bincount(fe.reshape(-1), minlength=mesh.n_verts)
    nm = np.zeros(mesh.n_verts, dtype=bool)
    nm[edges[count > 2].reshape(-1)] = True
    corner = (deg == 1) | (deg >= 3) | nm
    return fe, corner


def remesh(start: TriMesh, original: TriMesh, importance, settings: RemeshSettings | None = None,
           projector: SurfaceProjector | None = None, guides=None):
    """Remesh ``start`` and project it onto ``original``.

    ``importance`` is per vertex of ``original``. ``guides`` (``core.guides.Guides``,
    optional): hard constraints and region boundaries become feature lines,
    soft constraints only pre-align the start mesh, density guides scale the
    sizing field. Without guides nothing changes.
    """
    s = settings or RemeshSettings()
    t0 = time.perf_counter()
    diag = original.bbox_diagonal()
    proj = projector or SurfaceProjector(original, importance)
    yield 0.02, "Detecting feature lines"
    area = float(original.face_areas().sum())
    L0 = math.sqrt(4.0 * area / (math.sqrt(3.0) * max(int(s.target_tris), 4)))
    gstats = None
    use_guides = guides is not None and guides.any()
    if use_guides:
        from . import guides as gd

        lines = [(p, True) for p in guides.hard + guides.boundary] + [(p, False) for p in guides.soft]
        nv, ge_all, ends, gstats = gd.embed_polylines(start, lines, 0.5 * L0) if lines else (
            start.verts, np.zeros((0, 2), dtype=np.int64), [], {})
        start = TriMesh(nv, start.tris, start.tri_material)
        hard_lines = [(p, True) for p in guides.hard + guides.boundary]
        _nv, ge_hard, _e, _st = gd.embed_polylines(start, hard_lines, 0.5 * L0) if hard_lines else (
            None, np.zeros((0, 2), dtype=np.int64), [], {})
    fe, corner = detect_features(start, s.feature_angle_deg, 6.0 * L0)
    if use_guides and len(ge_hard):
        # hard constraints / region boundaries are feature lines; their ends are corners
        fset = {(min(a, b), max(a, b)) for a, b in np.asarray(fe).reshape(-1, 2).tolist()}
        fset |= {(int(a), int(b)) for a, b in ge_hard.tolist()}
        fe = np.array(sorted(fset), dtype=np.int64).reshape(-1, 2)
        deg = np.bincount(fe.ravel(), minlength=start.n_verts)
        corner = np.asarray(corner, dtype=bool) | (deg == 1) | (deg >= 3)
        corner[[i for i in _e]] = True

    # importance of the start vertices: from their closest original faces
    vn = start.vertex_normals()
    _, face, _ = proj.project(start.verts, vn, 0.05 * diag)
    imp = proj.values(face)
    mesh = start
    proj_fail = 0
    cos_collapse = math.cos(math.radians(s.max_normal_change_deg))
    cos_flip = math.cos(math.radians(s.flip_max_angle_deg))
    counts = {"splits": 0, "collapses": 0, "flips": 0}
    n_it = max(int(s.iterations), 1)
    budget = max(int(s.target_tris), 4)
    corr = 1.0
    for it in range(n_it):
        # sizing field scaled to the triangle budget; ``corr`` compensates
        # triangles kept by features and collapse limits (feedback)
        if it > 0:
            corr *= float(np.clip(math.sqrt(mesh.n_tris / budget), 0.8, 1.25))
        dens = sizing_density(imp, s.adaptivity, vertex_bend(mesh, fe))
        if use_guides and guides.density:
            dens = dens * gd.density_multiplier(mesh.verts, guides.density, guides.density_radius * diag,
                                                guides.density_factor)
        fa = mesh.face_areas()
        fd = dens[mesh.tris].mean(axis=1)
        c = corr * math.sqrt(max(float((fa * fd).sum()), 1e-30) * 4.0 / (math.sqrt(3.0) * budget))
        L = c / np.sqrt(dens)

        dm = _DynMesh(mesh, fe, corner)
        dm.L = L.tolist()
        yield 0.05 + 0.9 * (it + 0.1) / n_it, f"Remeshing {it + 1}/{n_it}: split"
        # 1. split long edges (longest first)
        cand = []
        for a, b in dm.edges():
            le = 0.5 * (dm.L[a] + dm.L[b])
            d = dm._dist(a, b)
            if d > 4.0 / 3.0 * le:
                cand.append((-d / le, a, b))
        cand.sort()
        for _, a, b in cand:
            if dm.split(a, b):
                counts["splits"] += 1
        # 2. collapse short edges (shortest first)
        yield 0.05 + 0.9 * (it + 0.35) / n_it, f"Remeshing {it + 1}/{n_it}: collapse"
        cand = []
        for a, b in dm.edges():
            le = 0.5 * (dm.L[a] + dm.L[b])
            d = dm._dist(a, b)
            if d < 0.8 * le:
                cand.append((d / le, a, b))
        cand.sort()
        for _, a, b in cand:
            if not (dm.valive[a] and dm.valive[b]) or not (dm.VF[a] & dm.VF[b]):
                continue
            le = 0.5 * (dm.L[a] + dm.L[b])
            if dm._dist(a, b) >= 0.8 * le:
                continue
            is_fe = (min(a, b), max(a, b)) in dm.FE
            for keep, rem in ((a, b), (b, a)):
                if dm.corner[rem]:
                    continue
                if not is_fe and dm.feature_degree(rem) > 0:
                    continue                               # feature vertex only slides along its line
                if dm.collapse(keep, rem, 4.0 / 3.0 * le, cos_collapse, s.island_min_tris,
                               s.collapse_error * le):
                    counts["collapses"] += 1
                    break
        # 3. flips towards valence 6 / 4
        yield 0.05 + 0.9 * (it + 0.6) / n_it, f"Remeshing {it + 1}/{n_it}: flip"
        tm, fe_l, corner, L = dm.to_trimesh()
        border = tm.boundary_vertex_mask().tolist()
        dm = _DynMesh(tm, fe_l, corner)
        dm.L = L.tolist()
        for a, b in list(dm.edges()):
            if (a, b) in dm.FE:
                continue
            sh = dm.VF[a] & dm.VF[b]
            if len(sh) != 2:
                continue
            f1, f2 = sh
            c_ = [x for x in dm.F[f1] if x != a and x != b][0]
            d_ = [x for x in dm.F[f2] if x != a and x != b][0]
            va_, vb_, vc_, vd_ = (dm.valence(x, border) for x in (a, b, c_, d_))
            ta, tb, tc, td = (4 if border[x] else 6 for x in (a, b, c_, d_))
            before = abs(va_ - ta) + abs(vb_ - tb) + abs(vc_ - tc) + abs(vd_ - td)
            after = abs(va_ - 1 - ta) + abs(vb_ - 1 - tb) + abs(vc_ + 1 - tc) + abs(vd_ + 1 - td)
            if after < before and dm.flip(a, b, cos_flip):
                counts["flips"] += 1
        tm, fe, corner, L = dm.to_trimesh()
        yield 0.05 + 0.9 * (it + 0.8) / n_it, f"Remeshing {it + 1}/{n_it}: relax + project"
        max_proj = min(max(1.5 * float(np.median(L)), 0.002 * diag), 0.03 * diag)
        # put the new split vertices onto the surface first, so that every
        # fallback position below is a surface point
        pts, _, ok = proj.project(tm.verts, tm.vertex_normals(), max_proj)
        pts[corner] = tm.verts[corner]
        ok[corner] = True
        base = _unfold(TriMesh(np.where(ok[:, None], pts, tm.verts), tm.tris, tm.tri_material), tm)
        # 4. tangential relaxation
        verts = _relax(base, fe, corner, s.relax)
        # 5. projection onto the original
        vn = TriMesh(verts, tm.tris).vertex_normals()
        pts, face, ok = proj.project(verts, vn, max_proj)
        pts[corner] = base.verts[corner]
        ok[corner] = True
        # no safe surface point: back to the surface position before relaxing
        pts[~ok] = base.verts[~ok]
        proj_fail = int((~ok).sum())
        imp_new = proj.values(face)
        imp = np.where(ok, imp_new, imp[: len(ok)] if len(imp) == len(ok) else imp_new)
        # folded faces: their vertices go back to the surface positions
        mesh = _unfold(TriMesh(pts, tm.tris, tm.tri_material), base)
    # final fit: QEM placement against samples of the original surface
    if s.fit_rounds > 0:
        yield 0.96, "Fitting to the original surface"
        from .validation import sample_surface

        n_samples = int(min(max(20 * mesh.n_tris, 50000), 400000))
        sp_, sn_ = sample_surface(original, n_samples, np.random.default_rng(3))
        x = fit_to_samples(mesh, sp_, sn_, rounds=s.fit_rounds, max_move=0.5 * np.median(L),
                           fixed=np.asarray(corner, dtype=bool) & mesh.boundary_vertex_mask())
        mesh = TriMesh(x, mesh.tris, mesh.tri_material)
    stats = mesh_quality_stats(mesh)
    if use_guides:
        kept = guides.hard + guides.boundary
        stats["guides"] = dict(gstats or {})
        if kept:
            adh = gd.guide_adherence(mesh, kept, 0.25 * float(np.median(L)))
            stats["guides"].update({"hard_mean_distance_pct": 100.0 * adh["mean"] / diag,
                                    "hard_max_distance_pct": 100.0 * adh["max"] / diag,
                                    "hard_within_quarter_edge": adh["within"]})
    stats.update({
        "feature_edges": int(len(fe)),
        "corner_vertices": int(np.asarray(corner).sum()),
        "projection_failures": proj_fail,
        "start_triangles": int(start.n_tris),
        "iterations": n_it,
        **counts,
    })
    yield 1.0, "Remeshing done"
    return RemeshResult(mesh, stats, time.perf_counter() - t0)


def _relax(mesh: TriMesh, feature_edges, corner, step):
    """Tangential Laplacian relaxation; feature vertices slide along their line."""
    v = mesh.verts
    edges, _ = mesh.edges()
    nv = mesh.n_verts
    a = np.concatenate([edges[:, 0], edges[:, 1]])
    b = np.concatenate([edges[:, 1], edges[:, 0]])
    acc = np.zeros((nv, 3))
    np.add.at(acc, a, v[b])
    cnt = np.bincount(a, minlength=nv).astype(np.float64)
    cnt[cnt == 0] = 1.0
    cen = acc / cnt[:, None]
    n = mesh.vertex_normals()
    d = cen - v
    d -= (d * n).sum(1)[:, None] * n                      # tangential part
    out = v + step * d
    fe = np.asarray(feature_edges, dtype=np.int64).reshape(-1, 2)
    if len(fe):
        fa = np.concatenate([fe[:, 0], fe[:, 1]])
        fb = np.concatenate([fe[:, 1], fe[:, 0]])
        deg = np.bincount(fa, minlength=nv)
        facc = np.zeros((nv, 3))
        np.add.at(facc, fa, v[fb])
        line = deg == 2
        if line.any():
            # move toward the midpoint of the two feature neighbours, along the chord
            nb = np.full((nv, 2), -1, dtype=np.int64)
            order = np.argsort(fa, kind="stable")
            fa_s, fb_s = fa[order], fb[order]
            first = np.searchsorted(fa_s, np.arange(nv))
            idx = np.nonzero(line)[0]
            nb[idx, 0] = fb_s[first[idx]]
            nb[idx, 1] = fb_s[first[idx] + 1]
            t = v[nb[idx, 1]] - v[nb[idx, 0]]
            tl = np.linalg.norm(t, axis=1)
            t[tl > 0] /= tl[tl > 0, None]
            mid = 0.5 * (v[nb[idx, 0]] + v[nb[idx, 1]])
            out[idx] = v[idx] + step * ((mid - v[idx]) * t).sum(1)[:, None] * t
        out[deg > 2] = v[deg > 2]
    out[np.asarray(corner, dtype=bool)] = v[np.asarray(corner, dtype=bool)]
    return out


def _unfold(mesh: TriMesh, before: TriMesh, rounds: int = 4):
    """Reset vertices of faces whose normal flipped against ``before``."""
    x = mesh.verts.copy()
    t = mesh.tris
    n_old = before.face_normals()
    for _ in range(rounds):
        cr = np.cross(x[t[:, 1]] - x[t[:, 0]], x[t[:, 2]] - x[t[:, 0]])
        ln = np.linalg.norm(cr, axis=1)
        p0, p1, p2 = x[t[:, 0]], x[t[:, 1]], x[t[:, 2]]
        esq = ((p1 - p0) ** 2).sum(1) + ((p2 - p1) ** 2).sum(1) + ((p0 - p2) ** 2).sum(1)
        bad = (ln <= 1e-3 * esq) | ((cr * n_old).sum(1) < 0.0)
        if not bad.any():
            break
        vb = np.unique(t[bad].reshape(-1))
        x[vb] = before.verts[vb]
    return TriMesh(x, t, mesh.tri_material)
