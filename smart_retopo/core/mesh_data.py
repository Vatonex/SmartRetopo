"""Triangle mesh container and topology helpers (pure NumPy, no bpy).

All SmartRetopo algorithms work on a :class:`TriMesh`: an array of vertex
positions and an array of triangle indices. Converting from and to Blender
meshes happens exclusively in ``backends/blender_backend.py``.
"""

from __future__ import annotations

import numpy as np


class TriMesh:
    """Indexed triangle mesh with lazily computed topology.

    Attributes
    ----------
    verts : (n, 3) float64
    tris  : (m, 3) int64
    tri_material : (m,) int32 material index per triangle (optional)
    """

    def __init__(self, verts, tris, tri_material=None):
        self.verts = np.ascontiguousarray(verts, dtype=np.float64)
        self.tris = np.ascontiguousarray(tris, dtype=np.int64)
        if tri_material is None:
            tri_material = np.zeros(len(self.tris), dtype=np.int32)
        self.tri_material = np.asarray(tri_material, dtype=np.int32)
        self._cache = {}

    # ------------------------------------------------------------------ basics
    @property
    def n_verts(self):
        return len(self.verts)

    @property
    def n_tris(self):
        return len(self.tris)

    def bbox(self):
        if self.n_verts == 0:
            return np.zeros(3), np.zeros(3)
        return self.verts.min(axis=0), self.verts.max(axis=0)

    def bbox_diagonal(self):
        lo, hi = self.bbox()
        d = float(np.linalg.norm(hi - lo))
        return d if d > 0.0 else 1.0

    # ------------------------------------------------------- per-face geometry
    def face_cross(self):
        if "cross" not in self._cache:
            v = self.verts
            t = self.tris
            self._cache["cross"] = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
        return self._cache["cross"]

    def face_areas(self):
        if "areas" not in self._cache:
            self._cache["areas"] = 0.5 * np.linalg.norm(self.face_cross(), axis=1)
        return self._cache["areas"]

    def face_normals(self):
        if "fnormals" not in self._cache:
            c = self.face_cross()
            ln = np.linalg.norm(c, axis=1)
            n = np.zeros_like(c)
            ok = ln > 0.0
            n[ok] = c[ok] / ln[ok, None]
            self._cache["fnormals"] = n
        return self._cache["fnormals"]

    def face_centers(self):
        if "fcenters" not in self._cache:
            self._cache["fcenters"] = self.verts[self.tris].mean(axis=1)
        return self._cache["fcenters"]

    def vertex_normals(self):
        """Area-weighted vertex normals."""
        if "vnormals" not in self._cache:
            acc = np.zeros((self.n_verts, 3))
            c = self.face_cross()  # |cross| = 2 * area -> area weighting
            for k in range(3):
                np.add.at(acc, self.tris[:, k], c)
            ln = np.linalg.norm(acc, axis=1)
            ok = ln > 0
            acc[ok] /= ln[ok, None]
            self._cache["vnormals"] = acc
        return self._cache["vnormals"]

    def vertex_areas(self):
        """One third of the area of the incident triangles (barycentric area)."""
        if "vareas" not in self._cache:
            a = np.zeros(self.n_verts)
            fa = self.face_areas() / 3.0
            for k in range(3):
                np.add.at(a, self.tris[:, k], fa)
            self._cache["vareas"] = a
        return self._cache["vareas"]

    # ---------------------------------------------------------------- topology
    def edges(self):
        """Unique undirected edges and the edge index of every triangle side.

        Returns
        -------
        edges : (k, 2) int64, sorted so that edges[:, 0] < edges[:, 1]
        tri_edge : (m, 3) int64, tri_edge[f, i] is the edge between corners
            i and (i+1) % 3 of triangle f.
        """
        if "edges" not in self._cache:
            t = self.tris
            half = np.stack([t, np.roll(t, -1, axis=1)], axis=2).reshape(-1, 2)
            key = np.sort(half, axis=1)
            edges, inv = np.unique(key, axis=0, return_inverse=True)
            self._cache["edges"] = (edges, inv.reshape(-1, 3))
        return self._cache["edges"]

    def edge_faces(self):
        """Faces incident to each edge.

        Returns
        -------
        count : (k,) number of incident faces
        f0, f1 : (k,) first / second incident face (-1 if missing). Edges with
            more than two faces (non-manifold) keep only the first two here.
        """
        if "edge_faces" not in self._cache:
            edges, tri_edge = self.edges()
            k = len(edges)
            flat_e = tri_edge.reshape(-1)
            flat_f = np.repeat(np.arange(self.n_tris), 3)
            count = np.bincount(flat_e, minlength=k)
            order = np.argsort(flat_e, kind="stable")
            sf = flat_f[order]
            start = np.zeros(k + 1, dtype=np.int64)
            start[1:] = np.cumsum(count)
            f0 = np.full(k, -1, dtype=np.int64)
            f1 = np.full(k, -1, dtype=np.int64)
            has1 = count >= 1
            f0[has1] = sf[start[:-1][has1]]
            has2 = count >= 2
            f1[has2] = sf[start[:-1][has2] + 1]
            self._cache["edge_faces"] = (count, f0, f1)
        return self._cache["edge_faces"]

    def edge_lengths(self):
        edges, _ = self.edges()
        return np.linalg.norm(self.verts[edges[:, 0]] - self.verts[edges[:, 1]], axis=1)

    def boundary_edge_mask(self):
        count, _, _ = self.edge_faces()
        return count == 1

    def nonmanifold_edge_mask(self):
        count, _, _ = self.edge_faces()
        return count > 2

    def boundary_vertex_mask(self):
        edges, _ = self.edges()
        mask = np.zeros(self.n_verts, dtype=bool)
        b = self.boundary_edge_mask()
        mask[edges[b, 0]] = True
        mask[edges[b, 1]] = True
        return mask

    def vertex_adjacency(self):
        """CSR adjacency (indptr, indices) of the vertex graph."""
        if "vadj" not in self._cache:
            edges, _ = self.edges()
            a = np.concatenate([edges[:, 0], edges[:, 1]])
            b = np.concatenate([edges[:, 1], edges[:, 0]])
            order = np.argsort(a, kind="stable")
            a = a[order]
            b = b[order]
            indptr = np.zeros(self.n_verts + 1, dtype=np.int64)
            np.add.at(indptr, a + 1, 1)
            indptr = np.cumsum(indptr)
            self._cache["vadj"] = (indptr, b)
        return self._cache["vadj"]

    def face_adjacency_pairs(self):
        """(p, 2) array of face pairs sharing a manifold edge, plus edge ids."""
        count, f0, f1 = self.edge_faces()
        ok = count == 2
        return np.stack([f0[ok], f1[ok]], axis=1), np.nonzero(ok)[0]

    def islands(self):
        """Connected components over shared vertices.

        Returns (n_islands, vertex_label, tri_label). Unreferenced vertices
        get their own label.
        """
        if "islands" not in self._cache:
            edges, _ = self.edges()
            labels = _connected_components(self.n_verts, edges)
            # relabel to 0..k-1
            uniq, labels = np.unique(labels, return_inverse=True)
            tri_label = labels[self.tris[:, 0]] if self.n_tris else np.zeros(0, dtype=np.int64)
            self._cache["islands"] = (len(uniq), labels, tri_label)
        return self._cache["islands"]

    def used_vertex_mask(self):
        m = np.zeros(self.n_verts, dtype=bool)
        m[self.tris.reshape(-1)] = True
        return m


def _connected_components(n, edges):
    """Union-find with path halving, vectorised by repeated pointer jumping."""
    parent = np.arange(n, dtype=np.int64)
    if len(edges) == 0:
        return parent
    a = edges[:, 0].copy()
    b = edges[:, 1].copy()
    while True:
        ra = parent[a]
        rb = parent[b]
        # pointer jumping until roots
        while True:
            nra = parent[ra]
            nrb = parent[rb]
            if np.array_equal(nra, ra) and np.array_equal(nrb, rb):
                break
            ra, rb = nra, nrb
        diff = ra != rb
        if not diff.any():
            break
        lo = np.minimum(ra[diff], rb[diff])
        hi = np.maximum(ra[diff], rb[diff])
        # hook larger root to smaller root (minimum wins for duplicates)
        np.minimum.at(parent, hi, lo)
    # full compression
    while True:
        p2 = parent[parent]
        if np.array_equal(p2, parent):
            break
        parent = p2
    return parent


def triangle_quality(verts, tris):
    """Normalised triangle quality in [0, 1] (1 = equilateral, 0 = degenerate)."""
    p = verts[tris]
    e0 = p[:, 1] - p[:, 0]
    e1 = p[:, 2] - p[:, 1]
    e2 = p[:, 0] - p[:, 2]
    area2 = np.linalg.norm(np.cross(e0, -e2), axis=1)
    s = (e0 * e0).sum(1) + (e1 * e1).sum(1) + (e2 * e2).sum(1)
    q = np.zeros(len(tris))
    ok = s > 0
    q[ok] = 2.0 * np.sqrt(3.0) * area2[ok] / s[ok]
    return np.clip(q, 0.0, 1.0)
