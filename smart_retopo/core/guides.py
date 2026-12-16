"""Guide lines for the automatic workflow (Hard / Soft / Region Boundary / Density).

Guide polylines come from Guided Retopology (edges with a guide type on the
retopology target) and are given in the object space of the model.

* ``embed_polylines`` turns polylines into chains of mesh edges: sample the
  polyline, move the nearest mesh vertex onto every sample, connect
  consecutive samples by the shortest edge path and move the path vertices
  onto the polyline. The mesh topology is not changed (only vertex positions),
  so every automatic algorithm can take the chain as a constraint.
* ``density_multiplier`` is the factor of a Density Guide near its line.
* ``guide_adherence`` measures how well a result follows the guide lines.

Nothing here runs unless guides are given; without guides the automatic
workflow is unchanged.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

import numpy as np

from .mesh_data import TriMesh


@dataclass
class Guides:
    hard: list = field(default_factory=list)       # polylines (k, 3): edge flow that must be kept
    soft: list = field(default_factory=list)       # preferred edge flow (ends may slide)
    boundary: list = field(default_factory=list)   # region boundaries (kept like hard)
    density: list = field(default_factory=list)    # polylines where the density changes
    density_factor: float = 2.0                    # > 1 more polygons, < 1 fewer
    density_radius: float = 0.03                   # fraction of the bounding-box diagonal

    def any(self):
        return bool(self.hard or self.soft or self.boundary or self.density)

    def constrained(self):
        """(polyline, ends_fixed) of all lines embedded as edge chains."""
        return [(p, True) for p in self.hard + self.boundary] + [(p, False) for p in self.soft]


def _resample(poly, spacing):
    p = np.asarray(poly, dtype=np.float64)
    if len(p) < 2:
        return p
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    n = max(2, int(np.ceil(s[-1] / max(spacing, 1e-12))) + 1)
    t = np.linspace(0, s[-1], n)
    return np.stack([np.interp(t, s, p[:, k]) for k in range(3)], 1)


def _closest_on_polyline(poly, q):
    a, b = poly[:-1], poly[1:]
    ab = b - a
    t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
    c = a + t[:, None] * ab
    i = int(np.argmin(np.linalg.norm(c - q, axis=1)))
    return c[i]


def _graph(mesh: TriMesh):
    edges, _ = mesh.edges()
    nb = [[] for _ in range(mesh.n_verts)]
    ln = np.linalg.norm(mesh.verts[edges[:, 0]] - mesh.verts[edges[:, 1]], axis=1)
    for (a, b), d in zip(edges.tolist(), ln.tolist()):
        nb[a].append((b, d))
        nb[b].append((a, d))
    return nb


def _path(nb, src, dst, limit):
    """Shortest edge path src -> dst (Dijkstra, abandoned beyond ``limit``)."""
    if src == dst:
        return [src]
    dist = {src: 0.0}
    prev = {}
    heap = [(0.0, src)]
    while heap:
        d, x = heapq.heappop(heap)
        if x == dst:
            break
        if d > dist.get(x, np.inf) or d > limit:
            continue
        for y, w in nb[x]:
            nd = d + w
            if nd < dist.get(y, np.inf):
                dist[y] = nd
                prev[y] = x
                heapq.heappush(heap, (nd, y))
    if dst not in prev:
        return None
    out = [dst]
    while out[-1] != src:
        out.append(prev[out[-1]])
    return out[::-1]


def embed_polylines(mesh: TriMesh, lines, spacing=None):
    """Embed guide polylines as edge chains.

    ``lines`` is a list of (polyline, ends_fixed). Returns (verts (n, 3) with
    moved vertices, guide edges (k, 2), fixed end vertices (list), stats)."""
    from mathutils.kdtree import KDTree

    v = mesh.verts.copy()
    el = mesh.edge_lengths()
    spacing = float(spacing or (el.mean() if len(el) else 1.0))
    kd = KDTree(len(v))
    for i, c in enumerate(v.tolist()):
        kd.insert(c, i)
    kd.balance()
    nb = _graph(mesh)
    gedges = set()
    ends = []
    used = 0
    failed = 0
    for poly, fixed in lines:
        p = np.asarray(poly, dtype=np.float64)
        if len(p) < 2:
            continue
        samples = _resample(p, spacing)
        snapped = []
        for q in samples.tolist():
            _co, idx, _d = kd.find(q)
            if not snapped or snapped[-1] != idx:
                snapped.append(idx)
        if len(snapped) < 2:
            failed += 1
            continue
        chain = [snapped[0]]
        for a, b in zip(snapped[:-1], snapped[1:]):
            path = _path(nb, a, b, 6.0 * spacing)
            if path is None:
                failed += 1
                continue
            chain.extend(path[1:])
        for a, b in zip(chain[:-1], chain[1:]):
            if a != b:
                gedges.add((min(a, b), max(a, b)))
        for i in set(chain):
            v[i] = _closest_on_polyline(p, v[i])
        used += 1
        if fixed:
            ends += [chain[0], chain[-1]]
    ge = np.array(sorted(gedges), dtype=np.int64).reshape(-1, 2)
    return v, ge, ends, {"lines_embedded": used, "path_failures": failed, "guide_edges": int(len(ge))}


def density_multiplier(points, lines, radius, factor):
    """Per-point density factor: ``factor`` on a density line, 1 beyond ``radius`` (smooth)."""
    pts = np.asarray(points, dtype=np.float64)
    out = np.ones(len(pts))
    if not lines or radius <= 0:
        return out
    near = np.full(len(pts), np.inf)
    for poly in lines:
        p = np.asarray(poly, dtype=np.float64)
        for a, b in zip(p[:-1], p[1:]):
            ab = b - a
            t = np.clip(((pts - a) @ ab) / max(float(ab @ ab), 1e-30), 0, 1)
            d = np.linalg.norm(pts - (a + t[:, None] * ab), axis=1)
            np.minimum(near, d, out=near)
    x = np.clip(1.0 - near / radius, 0.0, 1.0)
    w = x * x * (3.0 - 2.0 * x)
    return 1.0 + (float(factor) - 1.0) * w


def guide_adherence(mesh: TriMesh, lines, tolerance):
    """How closely a result follows guide polylines.

    For samples along every line: distance to the nearest mesh *edge*.
    Returns {mean, max (absolute), share within ``tolerance``}."""
    from mathutils.kdtree import KDTree

    edges, _ = mesh.edges()
    if not len(edges) or not lines:
        return {"mean": None, "max": None, "within": None}
    a = mesh.verts[edges[:, 0]]
    b = mesh.verts[edges[:, 1]]
    mid = 0.5 * (a + b)
    kd = KDTree(len(mid))
    for i, c in enumerate(mid.tolist()):
        kd.insert(c, i)
    kd.balance()
    el = float(np.linalg.norm(b - a, axis=1).mean())
    d_all = []
    for poly in lines:
        for q in _resample(np.asarray(poly, dtype=np.float64), 0.5 * el).tolist():
            idx = [i for _c, i, _d in kd.find_n(q, 8)]
            aa, bb = a[idx], b[idx]
            ab = bb - aa
            t = np.clip(((np.array(q) - aa) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
            d_all.append(float(np.linalg.norm(aa + t[:, None] * ab - q, axis=1).min()))
    d = np.array(d_all)
    return {"mean": float(d.mean()), "max": float(d.max()), "within": float((d <= tolerance).mean())}
