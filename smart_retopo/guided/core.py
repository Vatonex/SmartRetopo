"""Geometry of Guided Retopology (NumPy + mathutils BVH, no bpy).

Independent of the automatic pipeline: nothing here is imported by the
existing optimisation, analysis, segmentation or baking code.

* stroke processing: smoothing, resampling (uniform or curvature-adaptive),
  closing of nearly closed strokes;
* surface snapping: nearest point on the high-poly surface with an optional
  offset along the surface normal;
* Loop Bridge: connects two chains (closed loops or open strips) with quads;
  orientation and start vertex are chosen to minimise twisting, unequal
  vertex counts are joined with a controlled zipper of quads and triangles;
* Smart Patch Fill: a closed boundary is split into four sides at its
  sharpest corners such that opposite sides match, and filled with a Coons
  patch grid of quads; interior vertices are snapped to the surface and
  relaxed. Several corner layouts are offered as variants;
* Relax: tangential smoothing with re-projection; pinned vertices stay.

The approach follows the ideas of RetopoFlow (GPL-3, CG Cookie / Orange
Turbine: Contours, PolyStrips, Patches) and Bsurfaces (GPL-2+), but the code
is written for SmartRetopo; no code was copied.
"""

from __future__ import annotations

import math

import numpy as np


# ------------------------------------------------------------- polylines
def polyline_length(pts, closed=False):
    p = np.asarray(pts, dtype=np.float64)
    if len(p) < 2:
        return 0.0
    seg = np.linalg.norm(np.diff(np.vstack([p, p[:1]]) if closed else p, axis=0), axis=1)
    return float(seg.sum())


def smooth_polyline(pts, iterations=2, closed=False, factor=0.5):
    """Laplacian smoothing; open strokes keep their end points."""
    p = np.asarray(pts, dtype=np.float64).copy()
    if len(p) < 3:
        return p
    for _ in range(int(iterations)):
        if closed:
            avg = 0.5 * (np.roll(p, 1, axis=0) + np.roll(p, -1, axis=0))
            p = p + factor * (avg - p)
        else:
            avg = 0.5 * (p[:-2] + p[2:])
            p[1:-1] = p[1:-1] + factor * (avg - p[1:-1])
    return p


def _turning(p, closed):
    """Absolute turning angle at every point (0 at open ends)."""
    n = len(p)
    out = np.zeros(n)
    if n < 3:
        return out
    prev = np.roll(p, 1, axis=0)
    nxt = np.roll(p, -1, axis=0)
    a = p - prev
    b = nxt - p
    la = np.linalg.norm(a, axis=1)
    lb = np.linalg.norm(b, axis=1)
    ok = (la > 1e-12) & (lb > 1e-12)
    cos = np.ones(n)
    cos[ok] = (a[ok] * b[ok]).sum(1) / (la[ok] * lb[ok])
    out = np.arccos(np.clip(cos, -1.0, 1.0))
    if not closed:
        out[0] = out[-1] = 0.0
    return out


def resample_polyline(pts, count=None, edge_length=None, closed=False, adaptive=0.0):
    """Resample to ``count`` points (or spacing ``edge_length``).

    ``adaptive`` (0..1) places more points where the stroke bends: the
    parameter spacing is weighted by 1 + 4 * adaptive * normalised turning.
    For closed strokes the first point is not repeated at the end."""
    p = np.asarray(pts, dtype=np.float64)
    if len(p) < 2:
        return p.copy()
    q = np.vstack([p, p[:1]]) if closed else p
    seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
    total = float(seg.sum())
    if total <= 0:
        return p[:1].copy()
    if count is None:
        el = max(float(edge_length or total / 10.0), 1e-9)
        count = max(2 if not closed else 3, int(round(total / el)) + (0 if closed else 1))
    count = int(max(count, 3 if closed else 2))
    w = np.ones(len(seg))
    if adaptive > 0:
        t = _turning(q[:-1] if closed else q, closed)
        tt = 0.5 * (t + np.roll(t, -1)) if closed else 0.5 * (t[:-1] + t[1:])
        if tt.max() > 0:
            w = 1.0 + 4.0 * float(adaptive) * tt / tt.max()
    s = np.concatenate([[0.0], np.cumsum(seg * w)])
    target = np.linspace(0.0, s[-1], count + (1 if closed else 0))
    if closed:
        target = target[:-1]
    out = np.empty((len(target), 3))
    for k in range(3):
        out[:, k] = np.interp(target, s, q[:, k])
    return out


def close_if_near(pts, distance):
    """(points, closed): a stroke whose ends are closer than ``distance`` is closed."""
    p = np.asarray(pts, dtype=np.float64)
    if len(p) >= 4 and np.linalg.norm(p[0] - p[-1]) <= distance:
        return p[:-1] if np.linalg.norm(p[0] - p[-1]) < 1e-12 else p, True
    return p, False


# ---------------------------------------------------------- surface snap
class SurfaceSnap:
    """Snaps points to the nearest surface point of a BVH (object space)."""

    def __init__(self, bvh, offset=0.0):
        self.bvh = bvh
        self.offset = float(offset)

    def snap(self, pts):
        from mathutils import Vector

        p = np.asarray(pts, dtype=np.float64)
        out = p.copy()
        for i, q in enumerate(p.tolist()):
            hit = self.bvh.find_nearest(Vector(q))
            if hit[0] is not None:
                loc = np.array(hit[0][:])
                if self.offset:
                    loc = loc + self.offset * np.array(hit[1][:])
                out[i] = loc
        return out

    def ray(self, origin, direction, max_distance=1e9):
        """First hit along a ray (object space) or None."""
        from mathutils import Vector

        hit = self.bvh.ray_cast(Vector(origin), Vector(direction), max_distance)
        if hit[0] is None:
            return None
        loc = np.array(hit[0][:])
        if self.offset:
            loc = loc + self.offset * np.array(hit[1][:])
        return loc


def process_stroke(raw, snap: SurfaceSnap | None, count=None, edge_length=None, closed=None,
                   close_distance=0.0, adaptive=0.0, smooth=2):
    """Raw surface hits of a stroke -> (resampled, snapped points, closed)."""
    p = np.asarray(raw, dtype=np.float64)
    # drop repeated samples
    if len(p) > 1:
        keep = np.concatenate([[True], np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-9])
        p = p[keep]
    if closed is None:
        p, closed = close_if_near(p, close_distance)
    p = smooth_polyline(p, smooth, closed)
    p = resample_polyline(p, count, edge_length, closed, adaptive)
    if snap is not None:
        p = snap.snap(p)
    return p, bool(closed)


# ---------------------------------------------------------- loop bridge
def _arc_params(p, closed):
    q = np.vstack([p, p[:1]]) if closed else p
    seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    total = s[-1] if s[-1] > 0 else 1.0
    return s[:len(p)] / total


def _sample_at(p, closed, t):
    q = np.vstack([p, p[:1]]) if closed else p
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
    s = s / (s[-1] if s[-1] > 0 else 1.0)
    out = np.empty((len(t), 3))
    for k in range(3):
        out[:, k] = np.interp(t, s, q[:, k])
    return out


def align_chains(a, b, closed):
    """Re-order chain ``b`` (reverse and/or rotate) to run alongside ``a``.

    Returns (index order for b, mean distance). Closed loops try every start
    vertex in both directions; open chains try both directions."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    m = len(b)
    best = (None, math.inf)
    t = np.linspace(0, 1, 64, endpoint=not closed)
    pa = _sample_at(a, closed, t)
    for rev in (False, True):
        base = np.arange(m)[::-1] if rev else np.arange(m)
        starts = range(m) if closed else [0]
        for st in starts:
            order = np.roll(base, -st)
            pb = _sample_at(b[order], closed, t)
            d = float(np.linalg.norm(pa - pb, axis=1).mean())
            if d < best[1]:
                best = (order, d)
    return best


def bridge_chains(a, b, closed, rows=0, snap: SurfaceSnap | None = None):
    """Faces between two chains.

    ``a`` and ``b`` are (n, 3) / (m, 3) point arrays. Returns (new_points (k, 3),
    faces as lists of indices, b_order) where index i < n is a[i], n <= i < n+m
    is b[b_order[i - n]] (i.e. the original b vertex ``b_order[...]``) and
    i >= n + m are new points. With equal counts and ``rows`` > 0, ``rows``
    intermediate loops are inserted (snapped to the surface)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    n, m = len(a), len(b)
    order, _ = align_chains(a, b, closed)
    bo = b[order]
    faces = []
    new_pts = []
    if n == m:
        rings = [list(range(n))]
        for r in range(1, int(rows) + 1):
            w = r / (rows + 1.0)
            ring = (1 - w) * a + w * bo
            if snap is not None:
                ring = snap.snap(ring)
            start = n + m + len(new_pts)
            new_pts.extend(ring.tolist())
            rings.append(list(range(start, start + n)))
        rings.append(list(range(n, n + m)))
        for r0, r1 in zip(rings[:-1], rings[1:]):
            segs = n if closed else n - 1
            for i in range(segs):
                j = (i + 1) % n
                faces.append([r0[i], r0[j], r1[j], r1[i]])
        return np.array(new_pts).reshape(-1, 3), faces, order
    # unequal counts: walk both chains by arc-length parameter (zipper)
    ta = _arc_params(a, closed)
    tb = _arc_params(bo, closed)
    i = j = 0
    end_a = n if closed else n - 1
    end_b = m if closed else m - 1
    while i < end_a or j < end_b:
        ia, ja = i % n, j % m
        na = (ta[i + 1] if i + 1 < n else 1.0) if i < end_a else math.inf
        nb = (tb[j + 1] if j + 1 < m else 1.0) if j < end_b else math.inf
        if i < end_a and j < end_b and abs(na - nb) < 0.5 / max(n, m):
            faces.append([ia, (i + 1) % n, n + (j + 1) % m, n + ja])
            i += 1
            j += 1
        elif na <= nb:
            faces.append([ia, (i + 1) % n, n + ja])
            i += 1
        else:
            faces.append([ia, n + (j + 1) % m, n + ja])
            j += 1
    return np.zeros((0, 3)), faces, order


# ------------------------------------------------------------ patch fill
def _corner_scores(p):
    """Turning angle at every boundary vertex of a closed loop (higher = sharper corner)."""
    return _turning(p, closed=True)


def patch_layouts(n, scores, max_layouts=8):
    """Corner layouts (c0, c1, c2, c3) of a closed loop with ``n`` vertices
    whose opposite sides have equal edge counts (a, b, a, b), best first."""
    if n < 4 or n % 2:
        return []
    half = n // 2
    cands = []
    for a in range(1, half):
        b = half - a
        for c0 in range(n):
            cs = (c0, (c0 + a) % n, (c0 + a + b) % n, (c0 + 2 * a + b) % n)
            score = float(sum(scores[c] for c in cs))
            # prefer square-ish patches: long thin grids (e.g. 1 x 6) only for clearly better corners
            score -= 0.6 * abs(a - b) / half
            cands.append((score, cs, a, b))
    cands.sort(key=lambda x: -x[0])
    out = []
    seen = set()
    for sc, cs, a, b in cands:
        key = frozenset(cs)
        if key in seen:
            continue
        seen.add(key)
        out.append({"corners": cs, "a": a, "b": b, "score": sc})
        if len(out) >= max_layouts:
            break
    return out


def coons_fill(p, layout, snap: SurfaceSnap | None = None, relax_iterations=3):
    """Quad grid inside the loop ``p`` for one corner layout.

    Returns (new_points (k, 3), faces with indices into [boundary..., new...])."""
    p = np.asarray(p, dtype=np.float64)
    n = len(p)
    c0 = layout["corners"][0]
    a, b = layout["a"], layout["b"]
    idx = [(c0 + k) % n for k in range(n)]           # boundary index walking from c0
    bottom = idx[0:a + 1]                            # c0 -> c1
    right = idx[a:a + b + 1]                         # c1 -> c2
    top = idx[a + b:2 * a + b + 1][::-1]             # c3 -> c2 (reversed walk)
    left = (idx[2 * a + b:] + [idx[0]])[::-1]        # c0 -> c3
    grid = -np.ones((b + 1, a + 1), dtype=np.int64)  # grid[v, u] -> point index
    grid[0, :] = bottom
    grid[b, :] = top
    grid[:, 0] = left
    grid[:, a] = right
    P = lambda ids: p[np.asarray(ids)]  # noqa: E731
    C0, C2, C3, C1 = P(bottom), P(top), P(left), P(right)
    # arc-length parameters along the sides for a smoother interior
    u0 = _arc_params(C0, False)
    u2 = _arc_params(C2, False)
    v3 = _arc_params(C3, False)
    v1 = _arc_params(C1, False)
    new = []
    for v in range(1, b):
        for u in range(1, a):
            su = 0.5 * (u0[u] + u2[u])
            sv = 0.5 * (v3[v] + v1[v])
            pt = ((1 - sv) * C0[u] + sv * C2[u] + (1 - su) * C3[v] + su * C1[v]
                  - ((1 - su) * (1 - sv) * C0[0] + su * (1 - sv) * C0[-1]
                     + (1 - su) * sv * C2[0] + su * sv * C2[-1]))
            grid[v, u] = n + len(new)
            new.append(pt)
    new = np.array(new).reshape(-1, 3)
    faces = []
    for v in range(b):
        for u in range(a):
            faces.append([int(grid[v, u]), int(grid[v, u + 1]), int(grid[v + 1, u + 1]), int(grid[v + 1, u])])
    if len(new):
        if snap is not None:
            new = snap.snap(new)
        if relax_iterations:
            allp = np.vstack([p, new])
            fixed = np.zeros(len(allp), dtype=bool)
            fixed[:n] = True
            allp = relax(allp, faces, fixed, relax_iterations, snap)
            new = allp[n:]
    return new, faces


def fill_loop(p, snap: SurfaceSnap | None = None, variant=0, relax_iterations=3):
    """Smart Patch Fill of a closed loop. Returns (new_points, faces, info).

    ``info`` describes the chosen layout (``"grid a x b"``) or the reason why
    no quad grid is possible (odd vertex count); the caller then falls back
    to triangulation."""
    p = np.asarray(p, dtype=np.float64)
    n = len(p)
    if n == 3:
        return np.zeros((0, 3)), [[0, 1, 2]], {"type": "triangle", "variants": 1}
    if n == 4:
        return np.zeros((0, 3)), [[0, 1, 2, 3]], {"type": "quad", "variants": 1}
    layouts = patch_layouts(n, _corner_scores(p))
    if not layouts:
        return None, None, {"type": "none", "reason": f"odd vertex count ({n}): no quad grid fits",
                            "variants": 0}
    lay = layouts[int(variant) % len(layouts)]
    new, faces = coons_fill(p, lay, snap, relax_iterations)
    return new, faces, {"type": f"grid {lay['a']} x {lay['b']}", "variants": len(layouts),
                        "corners": list(lay["corners"])}


# ------------------------------------------------------------------ relax
def relax(points, faces_or_edges, fixed, iterations=5, snap: SurfaceSnap | None = None, factor=0.5):
    """Umbrella smoothing over the edge graph, re-projected to the surface."""
    p = np.asarray(points, dtype=np.float64).copy()
    n = len(p)
    nb = [set() for _ in range(n)]
    for f in faces_or_edges:
        f = list(f)
        for i in range(len(f)):
            x, y = f[i], f[(i + 1) % len(f)]
            if len(f) == 2 and i == 1:
                break
            nb[x].add(y)
            nb[y].add(x)
    fixed = np.asarray(fixed, dtype=bool)
    movable = [i for i in range(n) if not fixed[i] and nb[i]]
    for _ in range(int(iterations)):
        q = p.copy()
        for i in movable:
            q[i] = p[i] + factor * (p[list(nb[i])].mean(0) - p[i])
        if snap is not None and movable:
            q[movable] = snap.snap(q[movable])
        p = q
    return p


# ---------------------------------------------------------------- contour
def plane_section(verts, tris, origin, normal):
    """Intersection polylines of a triangle mesh with a plane.

    Returns a list of (points (k, 3), closed). Each polyline connects the
    crossing points of mesh edges in surface order."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    nrm = np.asarray(normal, dtype=np.float64)
    nrm = nrm / max(np.linalg.norm(nrm), 1e-30)
    d = (v - np.asarray(origin, dtype=np.float64)) @ nrm
    d = np.where(np.abs(d) < 1e-12, 1e-12, d)          # no vertex exactly on the plane
    sd = np.sign(d)[t]
    cross = ~((sd[:, 0] == sd[:, 1]) & (sd[:, 1] == sd[:, 2]))
    if not cross.any():
        return []
    tc = t[cross]
    # each crossing triangle has exactly two crossing edges -> one segment between two edge points
    edge_pt = {}
    seg = []
    for tri in tc.tolist():
        ends = []
        for i in range(3):
            a, b = tri[i], tri[(i + 1) % 3]
            if (d[a] > 0) != (d[b] > 0):
                key = (a, b) if a < b else (b, a)
                if key not in edge_pt:
                    w = d[a] / (d[a] - d[b])
                    edge_pt[key] = v[a] + w * (v[b] - v[a])
                ends.append(key)
        if len(ends) == 2:
            seg.append((ends[0], ends[1]))
    adj = {}
    for a, b in seg:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    # connected components of the segment graph
    comp_of = {}
    comps = []
    for k in adj:
        if k in comp_of:
            continue
        stack, members = [k], []
        comp_of[k] = len(comps)
        while stack:
            x = stack.pop()
            members.append(x)
            for y in adj[x]:
                if y not in comp_of:
                    comp_of[y] = len(comps)
                    stack.append(y)
        comps.append(members)
    out = []
    for members in comps:
        ends = [k for k in members if len(adj[k]) == 1]
        first = ends[0] if ends else members[0]
        chain, prev, cur = [first], None, first
        visited = {first}
        closed = False
        while True:
            nxts = [w for w in adj[cur] if w != prev]
            if not nxts:
                break
            nxt = nxts[0] if nxts[0] not in visited or len(nxts) == 1 else nxts[-1]
            if nxt == first and len(chain) > 2:
                closed = True
                break
            if nxt in visited:
                break
            chain.append(nxt)
            visited.add(nxt)
            prev, cur = cur, nxt
        if len(chain) >= 2:
            out.append((np.array([edge_pt[k] for k in chain]), closed))
    return out


def contour_loop(verts, tris, stroke, view_dir, count=None, edge_length=None, snap: SurfaceSnap | None = None):
    """Cross-section loop around a limb from a short stroke drawn across it.

    The cutting plane contains the stroke direction and the view direction
    (like RetopoFlow Contours); the section piece closest to the stroke
    centre is used. Returns (points, closed) or (None, False)."""
    s = np.asarray(stroke, dtype=np.float64)
    if len(s) < 2:
        return None, False
    direc = s[-1] - s[0]
    nrm = np.cross(direc, np.asarray(view_dir, dtype=np.float64))
    if np.linalg.norm(nrm) < 1e-12:
        return None, False
    center = s.mean(0)
    pieces = plane_section(verts, tris, center, nrm)
    if not pieces:
        return None, False
    best = min(pieces, key=lambda pc: float(np.min(np.linalg.norm(pc[0] - center, axis=1))))
    pts, closed = best
    pts = resample_polyline(pts, count, edge_length, closed)
    if snap is not None:
        pts = snap.snap(pts)
    return pts, closed


# ------------------------------------------------------------------ strip
def strip_from_stroke(center, width, across=1, snap: SurfaceSnap | None = None):
    """Quad strip along a resampled centre line.

    Returns (points (k, 3), faces). Points are laid out row by row: for every
    centre point ``across + 1`` points from the left to the right edge."""
    from mathutils import Vector

    c = np.asarray(center, dtype=np.float64)
    n = len(c)
    if n < 2:
        return np.zeros((0, 3)), []
    tang = np.gradient(c, axis=0)
    tang /= np.maximum(np.linalg.norm(tang, axis=1, keepdims=True), 1e-30)
    normals = np.zeros_like(c)
    if snap is not None:
        for i, p in enumerate(c.tolist()):
            hit = snap.bvh.find_nearest(Vector(p))
            if hit[0] is not None:
                normals[i] = hit[1][:]
    bad = np.linalg.norm(normals, axis=1) < 1e-9
    if bad.any():   # no surface: use a consistent normal from the stroke plane
        ref = np.cross(tang[0], tang[-1]) if n > 2 else np.array([0, 0, 1.0])
        if np.linalg.norm(ref) < 1e-9:
            ref = np.array([0, 0, 1.0]) if abs(tang[0][2]) < 0.9 else np.array([1.0, 0, 0])
        normals[bad] = ref
    side = np.cross(normals, tang)
    side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-30)
    across = max(1, int(across))
    offs = np.linspace(-0.5, 0.5, across + 1) * float(width)
    pts = (c[:, None, :] + side[:, None, :] * offs[None, :, None]).reshape(-1, 3)
    if snap is not None:
        pts = snap.snap(pts)
    m = across + 1
    faces = []
    for i in range(n - 1):
        for j in range(across):
            a = i * m + j
            faces.append([a, a + 1, a + 1 + m, a + m])
    return pts, faces


# ----------------------------------------------------------------- mirror
def mirror_points(pts, axis, snap: SurfaceSnap | None = None, max_distance=None):
    """Mirror points across the object-space plane of ``axis`` (0, 1, 2) and snap
    them to the surface. Returns (points, ok): ``ok`` is False when the mirrored
    stroke lies farther than ``max_distance`` from the surface somewhere (the
    model is not symmetric there); nothing is forced."""
    p = np.asarray(pts, dtype=np.float64).copy()
    p[:, axis] *= -1.0
    if snap is None:
        return p, True
    q = snap.snap(p)
    if max_distance is not None and len(p):
        if float(np.linalg.norm(q - p, axis=1).max()) > max_distance:
            return q, False
    return q, True


# ------------------------------------------------------------------- grab
def grab_weights(points, index, radius):
    """Smooth falloff weights (1 at ``index``, 0 beyond ``radius``)."""
    p = np.asarray(points, dtype=np.float64)
    d = np.linalg.norm(p - p[index], axis=1)
    if radius <= 0:
        w = np.zeros(len(p))
        w[index] = 1.0
        return w
    x = np.clip(1.0 - d / radius, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)
