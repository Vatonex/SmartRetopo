"""Controlled projection of new vertices onto the original surface.

Plain closest-point projection fails on figures: a vertex of a thin cape or
between two fingers can be closer to the *other* side or to a neighbouring
part than to the surface it belongs to. The projector therefore accepts a
surface point only if

* it lies within ``max_distance`` of the vertex, and
* the normal of the hit triangle agrees with the vertex normal
  (``min_normal_dot``), i.e. it is the same side of the surface.

The closest point is tried first. If it is rejected, rays are cast along the
vertex normal in both directions and the nearest consistent hit is used. If
nothing consistent is found, the vertex keeps its position and is counted as
a projection failure (reported, never hidden).
"""

from __future__ import annotations

import numpy as np

from .mesh_data import TriMesh


class SurfaceProjector:
    def __init__(self, mesh: TriMesh, vertex_values=None):
        from mathutils.bvhtree import BVHTree

        self.mesh = mesh
        self.bvh = BVHTree.FromPolygons(mesh.verts.tolist(), mesh.tris.tolist(), all_triangles=True, epsilon=0.0)
        self.face_normals = mesh.face_normals()
        # optional per-vertex value (e.g. importance) interpolated per face
        self.face_values = None
        if vertex_values is not None:
            self.face_values = np.asarray(vertex_values, dtype=np.float64)[mesh.tris].mean(axis=1)

    def project(self, points, normals, max_distance, min_normal_dot=0.2):
        """Project ``points`` (k, 3) with unit ``normals`` (k, 3).

        Returns (new points, face index or -1, ok mask).
        """
        from mathutils import Vector

        pts = np.asarray(points, dtype=np.float64)
        nrm = np.asarray(normals, dtype=np.float64)
        k = len(pts)
        out = pts.copy()
        face = np.full(k, -1, dtype=np.int64)
        ok = np.zeros(k, dtype=bool)
        fn = self.face_normals
        find = self.bvh.find_nearest
        ray = self.bvh.ray_cast
        md = float(max_distance)
        for i, (p, n) in enumerate(zip(pts.tolist(), nrm.tolist())):
            pv = Vector(p)
            loc, _, idx, dist = find(pv, md)
            if idx is not None:
                f = fn[idx]
                if f[0] * n[0] + f[1] * n[1] + f[2] * n[2] >= min_normal_dot:
                    out[i] = loc
                    face[i] = idx
                    ok[i] = True
                    continue
            # ray casts along +-normal, nearest consistent hit
            best = None
            best_d = md
            nv = Vector(n)
            if nv.length_squared == 0.0:
                continue
            for direction in (nv, -nv):
                loc, _, idx, dist = ray(pv, direction, md)
                if idx is None or dist >= best_d:
                    continue
                f = fn[idx]
                if f[0] * n[0] + f[1] * n[1] + f[2] * n[2] >= min_normal_dot:
                    best, best_d = (loc, idx), dist
            if best is not None:
                out[i] = best[0]
                face[i] = best[1]
                ok[i] = True
        return out, face, ok

    def values(self, face):
        """Per-face value for projected points (0 where the projection failed)."""
        if self.face_values is None:
            return np.zeros(len(face))
        v = np.zeros(len(face))
        good = face >= 0
        v[good] = self.face_values[face[good]]
        return v


def fit_to_samples(mesh: TriMesh, points, normals, rounds: int = 3, regularization: float = 0.05,
                   max_move=None, fixed=None, min_normal_dot: float = 0.3):
    """Move vertices so that the mesh fits the original surface better.

    Each original surface sample (point + normal) is assigned to its closest
    face of ``mesh`` (only if the normals agree) and adds its tangent plane
    to the quadric of that face's vertices. Every vertex then moves to the
    minimum of its quadric plus ``regularization`` times the squared
    distance to its current position (QEM placement, Garland & Heckbert).
    Planes from both sides of a crease intersect on the crease, so creases
    become sharp again after relaxation and projection rounded them.
    Faces that would flip are reverted. Returns new vertex positions.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    from .simplification import plane_quadrics

    pts = np.asarray(points, dtype=np.float64)
    nrm = np.asarray(normals, dtype=np.float64)
    x = mesh.verts.copy()
    t = mesh.tris
    nv = mesh.n_verts
    movable = np.ones(nv, dtype=bool) if fixed is None else ~np.asarray(fixed, dtype=bool)
    eye = np.eye(3)
    for _ in range(max(int(rounds), 1)):
        cur = TriMesh(x, t)
        bvh = BVHTree.FromPolygons(x.tolist(), t.tolist(), all_triangles=True, epsilon=0.0)
        fn = cur.face_normals()
        face = np.full(len(pts), -1, dtype=np.int64)
        find = bvh.find_nearest
        for i, p in enumerate(pts.tolist()):
            hit = find(Vector(p))
            if hit[2] is not None:
                face[i] = hit[2]
        good = face >= 0
        good[good] &= (fn[face[good]] * nrm[good]).sum(1) >= min_normal_dot
        if not good.any():
            break
        f = face[good]
        q = plane_quadrics(nrm[good], -(nrm[good] * pts[good]).sum(1), np.ones(int(good.sum())))
        Q = np.zeros((nv, 10))
        for k in range(3):
            np.add.at(Q, t[f, k], q)
        w = np.zeros(nv)
        for k in range(3):
            np.add.at(w, t[f, k], 1.0)
        has = (w > 0) & movable
        idx = np.nonzero(has)[0]
        if len(idx) == 0:
            break
        qq = Q[idx]
        A = np.empty((len(idx), 3, 3))
        A[:, 0, 0] = qq[:, 0]; A[:, 0, 1] = qq[:, 1]; A[:, 0, 2] = qq[:, 2]
        A[:, 1, 0] = qq[:, 1]; A[:, 1, 1] = qq[:, 4]; A[:, 1, 2] = qq[:, 5]
        A[:, 2, 0] = qq[:, 2]; A[:, 2, 1] = qq[:, 5]; A[:, 2, 2] = qq[:, 7]
        b = -np.stack([qq[:, 3], qq[:, 6], qq[:, 8]], axis=1)
        lam = regularization * w[idx]
        sol = np.linalg.solve(A + lam[:, None, None] * eye, (b + lam[:, None] * x[idx])[:, :, None])[:, :, 0]
        d = sol - x[idx]
        if max_move is not None:
            mm = np.broadcast_to(np.asarray(max_move, dtype=np.float64), (nv,))[idx]
            ln = np.linalg.norm(d, axis=1)
            far = ln > mm
            d[far] *= (mm[far] / ln[far])[:, None]
        ok = np.isfinite(d).all(1)
        new = x.copy()
        new[idx[ok]] += d[ok]
        # revert vertices of flipped faces
        n_old = fn
        for _ in range(4):
            cr = np.cross(new[t[:, 1]] - new[t[:, 0]], new[t[:, 2]] - new[t[:, 0]])
            ln = np.linalg.norm(cr, axis=1)
            p0, p1, p2 = new[t[:, 0]], new[t[:, 1]], new[t[:, 2]]
            esq = ((p1 - p0) ** 2).sum(1) + ((p2 - p1) ** 2).sum(1) + ((p0 - p2) ** 2).sum(1)
            bad = (ln <= 1e-3 * esq) | ((cr * n_old).sum(1) < 0.2 * ln)   # flipped or needle/sliver
            if not bad.any():
                break
            vb = np.unique(t[bad].reshape(-1))
            new[vb] = x[vb]
        x = new
    return x
