"""Hybrid Retopology: manual patches + automatic optimisation of the rest.

1. The faces of the retopology target are the confirmed manual topology.
2. Source faces covered by them are removed from a copy of the source.
3. The rest is optimised by the existing automatic pipeline
   (``core.optimization_loop.optimize``, called unchanged).
4. Every border loop of the manual patches is joined to the nearest open
   border of the automatic result with a zipper of quads and triangles
   (``core.bridge_chains``).
5. The manual faces are copied verbatim: no automatic step ever moves them.

Pure NumPy + mathutils (BVH); the caller turns the result into an object.
"""

from __future__ import annotations

import numpy as np

from ..core.mesh_data import TriMesh
from ..core.thin_geometry import build_bvh
from . import core


def _poly_tris(polys):
    tris, owner = [], []
    for i, p in enumerate(polys):
        for k in range(1, len(p) - 1):
            tris.append((p[0], p[k], p[k + 1]))
            owner.append(i)
    return np.array(tris, dtype=np.int64).reshape(-1, 3), np.array(owner, dtype=np.int64)


def boundary_loops(n_verts, polys):
    """Ordered border loops (vertex index lists) of a polygon mesh."""
    count = {}
    for p in polys:
        for i in range(len(p)):
            a, b = p[i], p[(i + 1) % len(p)]
            key = (min(a, b), max(a, b))
            count[key] = count.get(key, 0) + 1
    adj = {}
    for (a, b), c in count.items():
        if c == 1:
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
    loops, seen = [], set()
    for st in adj:
        if st in seen or len(adj[st]) != 2:
            continue
        loop, prev, cur = [st], None, st
        seen.add(st)
        while True:
            nx = [w for w in adj[cur] if w != prev]
            if len(adj[cur]) != 2 or not nx:
                loop = None
                break
            nxt = nx[0]
            if nxt == st:
                break
            if nxt in seen:
                loop = None
                break
            loop.append(nxt)
            seen.add(nxt)
            prev, cur = cur, nxt
        if loop and len(loop) >= 3:
            loops.append(loop)
    return loops


def covered_faces(source: TriMesh, manual_verts, manual_polys, tolerance):
    """Source faces lying under the manual patches (not beyond their border)."""
    from mathutils import Vector

    mt, _ = _poly_tris(manual_polys)
    manual = TriMesh(np.asarray(manual_verts, dtype=np.float64), mt)
    bvh = build_bvh(manual)
    loops = boundary_loops(len(manual_verts), manual_polys)
    border_segs = []
    for lp in loops:
        for i in range(len(lp)):
            border_segs.append((manual.verts[lp[i]], manual.verts[lp[(i + 1) % len(lp)]]))
    fc = source.face_centers()
    out = np.zeros(source.n_tris, dtype=bool)
    if border_segs:
        A = np.array([s[0] for s in border_segs])
        B = np.array([s[1] for s in border_segs])
    for i, c in enumerate(fc.tolist()):
        hit = bvh.find_nearest(Vector(c), tolerance)
        if hit[0] is None:
            continue
        q = np.array(hit[0][:])
        if border_segs:
            ab = B - A
            t = np.clip(((q - A) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
            if float(np.linalg.norm(A + t[:, None] * ab - q, axis=1).min()) < 1e-4 * max(tolerance, 1e-12):
                continue   # nearest point is on the patch border: the face lies outside
        out[i] = True
    return out


def submesh(mesh: TriMesh, keep):
    used = np.unique(mesh.tris[keep])
    remap = -np.ones(mesh.n_verts, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return TriMesh(mesh.verts[used], remap[mesh.tris[keep]], mesh.tri_material[keep])


def stitch(auto_verts, auto_tris, manual_verts, manual_polys, max_gap):
    """Join manual border loops to the nearest open borders of the automatic part.

    Returns (verts, polys, stats). Manual vertices/polygons are appended
    unchanged after the automatic ones."""
    av = np.asarray(auto_verts, dtype=np.float64)
    mv = np.asarray(manual_verts, dtype=np.float64)
    off = len(av)
    polys = [list(map(int, t)) for t in np.asarray(auto_tris).tolist()]
    polys += [[off + int(i) for i in p] for p in manual_polys]
    auto_loops = boundary_loops(len(av), [list(t) for t in np.asarray(auto_tris).tolist()])
    man_loops = boundary_loops(len(mv), manual_polys)
    stats = {"manual_borders": len(man_loops), "automatic_borders": len(auto_loops), "stitched": 0,
             "stitch_faces": 0, "unmatched": 0}
    free = list(range(len(auto_loops)))
    for ml in man_loops:
        mp = mv[ml]
        best, bd = None, np.inf
        for j in free:
            d = float(np.linalg.norm(av[auto_loops[j]].mean(0) - mp.mean(0)))
            if d < bd:
                best, bd = j, d
        if best is None or bd > max_gap:
            stats["unmatched"] += 1
            continue
        free.remove(best)
        al = auto_loops[best]
        _new, faces, order = core.bridge_chains(mp, av[al], True, 0, None)
        lookup = [off + i for i in ml] + [al[i] for i in order]
        for f in faces:
            vs = [lookup[i] for i in f]
            if len(set(vs)) >= 3:
                polys.append(vs)
                stats["stitch_faces"] += 1
        stats["stitched"] += 1
    return np.vstack([av, mv]), polys, stats
