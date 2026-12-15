"""Thin-geometry detection (wings, blades, ears, capes, plates).

Local thickness at a vertex is measured by casting a ray from just below the
surface along the inverted vertex normal and taking the distance to the first
hit that faces the other way (the back side of the same thin part). Uses
``mathutils.bvhtree.BVHTree`` from Blender.

Open single-layer sheets (no back side) are reported separately through the
mesh boundary analysis; they get no thickness score here.
"""

from __future__ import annotations

import numpy as np

from .mesh_data import TriMesh


def build_bvh(mesh: TriMesh):
    from mathutils.bvhtree import BVHTree

    return BVHTree.FromPolygons(mesh.verts.tolist(), mesh.tris.tolist(), all_triangles=True, epsilon=0.0)


def local_thickness(mesh: TriMesh, bvh=None, max_distance=None, stride=1):
    """Thickness per vertex (np.inf where no opposite surface is found).

    ``stride`` > 1 evaluates every n-th vertex only and copies the value to
    unevaluated neighbours (used for very dense meshes).
    """
    from mathutils import Vector

    if bvh is None:
        bvh = build_bvh(mesh)
    diag = mesh.bbox_diagonal()
    if max_distance is None:
        max_distance = 0.25 * diag
    eps = 1e-5 * diag
    vn = mesh.vertex_normals()
    thick = np.full(mesh.n_verts, np.inf)
    used = mesh.used_vertex_mask()
    idx = np.nonzero(used)[0][::max(1, int(stride))]
    verts = mesh.verts
    ray_cast = bvh.ray_cast
    for i in idx.tolist():
        n = vn[i]
        if n[0] == 0.0 and n[1] == 0.0 and n[2] == 0.0:
            continue
        d = Vector((-n[0], -n[1], -n[2]))
        o = Vector(verts[i]) + d * eps
        hit, hn, _fi, dist = ray_cast(o, d, max_distance)
        if hit is not None and hn.dot(d) > 0.0:  # hit the inside of the back side
            thick[i] = dist + eps
    if stride > 1:
        # fill unevaluated vertices from evaluated neighbours (min)
        indptr, adj = mesh.vertex_adjacency()
        evaluated = np.zeros(mesh.n_verts, dtype=bool)
        evaluated[idx] = True
        for _ in range(int(stride)):
            missing = used & ~evaluated
            if not missing.any():
                break
            row = np.repeat(np.arange(mesh.n_verts), np.diff(indptr))
            cand = np.full(mesh.n_verts, np.inf)
            src_ok = evaluated[adj]
            np.minimum.at(cand, row[src_ok], thick[adj[src_ok]])
            has = np.zeros(mesh.n_verts, dtype=bool)
            np.logical_or.at(has, row[src_ok], True)
            fill = missing & has
            thick[fill] = cand[fill]
            evaluated |= fill
    return thick


def thin_score(thickness, threshold):
    """1 for thickness << threshold, 0 for thickness >= threshold."""
    t = np.asarray(thickness)
    s = np.zeros(len(t))
    ok = np.isfinite(t)
    s[ok] = np.clip(1.0 - t[ok] / max(threshold, 1e-12), 0.0, 1.0)
    return s
