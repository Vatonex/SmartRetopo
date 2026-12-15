"""Multi-view image segmentation and 2D-to-3D projection (NumPy + BVH ray casts).

The model is "photographed" from several orthographic directions by ray
casting (no renderer, works in background mode). Every image is segmented in
2D, and the image regions are projected back onto the mesh faces:

* **2D segmentation without AI:** pixels are separated where the depth jumps
  (one part in front of another) or the surface normal bends sharply (a
  crease seen in the image). The remaining pixels form connected regions.
* **2D-to-3D projection:** each face centre is projected into every view in
  which it is visible (depth test against the ray-cast depth); it takes the
  region id found there.
* **Voting:** two neighbouring faces that are visible in a view but lie in
  different regions get a "separated" vote. The share of separating views is
  a boundary cue for the part segmentation (``segmentation.boundary_strength``).

``region_images`` can be replaced by any other 2D segmenter that returns one
integer region id per pixel (-1 = boundary/unknown), e.g. a neural image
segmentation model, without changing the projection and voting.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .mesh_data import TriMesh
from .silhouette import fibonacci_directions, view_basis
from .thin_geometry import build_bvh


@dataclass
class MultiViewSettings:
    views: int = 16
    resolution: int = 192
    crease_deg: float = 35.0        # normal change between neighbouring pixels that separates regions
    depth_jump: float = 3.0         # depth jump in pixel sizes that separates regions
    min_region_px: int = 12         # smaller regions count as boundary
    min_votes: int = 2              # pairs seen together in fewer views get no cue


@dataclass
class View:
    direction: np.ndarray
    u: np.ndarray
    v: np.ndarray
    face: np.ndarray        # (res, res) face index or -1
    depth: np.ndarray       # (res, res)
    normal: np.ndarray      # (res, res, 3)


def render_face_views(mesh: TriMesh, settings: MultiViewSettings, bvh=None):
    """Progress generator: orthographic face-id / depth / normal images."""
    from mathutils import Vector

    if bvh is None:
        bvh = build_bvh(mesh)
    lo, hi = (np.asarray(x, dtype=np.float64) for x in mesh.bbox())
    center = 0.5 * (lo + hi)
    radius = 0.5 * float(np.linalg.norm(hi - lo)) * 1.02
    res = int(settings.resolution)
    pix = 2.0 * radius / res
    coords = (np.arange(res) + 0.5) * pix - radius
    gy, gx = np.meshgrid(coords, coords, indexing="ij")
    far = 4.0 * radius
    views = []
    dirs = fibonacci_directions(settings.views)
    ray_cast = bvh.ray_cast
    for k, d in enumerate(dirs):
        yield k / len(dirs), f"Multi-view: rendering view {k + 1}/{len(dirs)}"
        u, v = view_basis(d)
        base = center + d * (2.0 * radius)
        origins = (base[None, :] + gx.reshape(-1, 1) * u[None, :] + gy.reshape(-1, 1) * v[None, :]).tolist()
        direction = Vector((-d[0], -d[1], -d[2]))
        face = np.full(res * res, -1, dtype=np.int64)
        depth = np.zeros(res * res)
        normal = np.zeros((res * res, 3))
        for i, o in enumerate(origins):
            hit, n, fi, dist = ray_cast(o, direction, far)
            if hit is not None:
                face[i] = fi
                depth[i] = dist
                normal[i] = n[:]
        views.append(View(d, u, v, face.reshape(res, res), depth.reshape(res, res), normal.reshape(res, res, 3)))
    view_frame = (center, radius, pix)
    return views, view_frame


def region_images(view: View, pix: float, settings: MultiViewSettings):
    """2D segmentation of one view without AI: (res, res) region ids, -1 = boundary/background."""
    fg = view.face >= 0
    res = fg.shape[0]
    edge = ~fg
    cos_lim = np.cos(np.radians(settings.crease_deg))
    jump = settings.depth_jump * pix
    for axis in (0, 1):
        a = [slice(None)] * 2
        b = [slice(None)] * 2
        a[axis] = slice(0, res - 1)
        b[axis] = slice(1, res)
        both = fg[tuple(a)] & fg[tuple(b)]
        dz = np.abs(view.depth[tuple(a)] - view.depth[tuple(b)])
        dn = (view.normal[tuple(a)] * view.normal[tuple(b)]).sum(-1)
        cut = both & ((dz > jump) | (dn < cos_lim))
        # mark the farther pixel of a depth jump (the near part keeps its outline)
        far_b = view.depth[tuple(b)] >= view.depth[tuple(a)]
        ea = np.zeros_like(fg)
        eb = np.zeros_like(fg)
        ea[tuple(a)] = cut & ~far_b
        eb[tuple(b)] = cut & far_b
        edge |= ea | eb
    lab = np.where(edge, -1, np.arange(res * res).reshape(res, res))
    # connected components by min-label propagation (4-neighbourhood)
    for _ in range(4 * res):
        old = lab
        m = lab.copy()
        for axis in (0, 1):
            for shift in (1, -1):
                nb = np.roll(lab, shift, axis=axis)
                if shift == 1:
                    sl = [slice(None)] * 2
                    sl[axis] = 0
                    nb[tuple(sl)] = -1
                else:
                    sl = [slice(None)] * 2
                    sl[axis] = -1
                    nb[tuple(sl)] = -1
                ok = (lab >= 0) & (nb >= 0)
                m = np.where(ok & (nb < m), nb, m)
        # pointer jumping: a label is a pixel index, follow it to that pixel's label
        flat = m.ravel()
        ok = flat >= 0
        for _j in range(3):
            flat[ok] = flat[flat[ok]]
        lab = flat.reshape(res, res)
        if np.array_equal(lab, old):
            break
    ids, inv, cnt = np.unique(lab, return_inverse=True, return_counts=True)
    inv = inv.reshape(res, res)
    small = (cnt < settings.min_region_px) | (ids < 0)
    out = np.where(small[inv], -1, inv)
    return out


def project_faces(mesh: TriMesh, view: View, regions, frame, depth_tol_px: float = 2.0):
    """Region id of every face visible in ``view`` (-1 = not visible / boundary)."""
    center, radius, pix = frame
    res = regions.shape[0]
    fc = mesh.face_centers()
    rel = fc - center
    x = rel @ view.u
    y = rel @ view.v
    col = np.floor((x + radius) / pix).astype(np.int64)
    row = np.floor((y + radius) / pix).astype(np.int64)
    inside = (col >= 0) & (col < res) & (row >= 0) & (row < res)
    out = np.full(mesh.n_tris, -1, dtype=np.int64)
    idx = np.flatnonzero(inside)
    r, c = row[idx], col[idx]
    # depth of the face centre along the view ray, compared with the image
    origin_dist = 2.0 * radius - rel[idx] @ view.direction
    best = np.full(len(idx), -1, dtype=np.int64)
    for dr in (0, -1, 1):
        for dc in (0, -1, 1):
            rr = np.clip(r + dr, 0, res - 1)
            cc = np.clip(c + dc, 0, res - 1)
            reg = regions[rr, cc]
            vis = (view.face[rr, cc] >= 0) & (np.abs(view.depth[rr, cc] - origin_dist) < depth_tol_px * pix)
            take = (best < 0) & vis & (reg >= 0)
            best[take] = reg[take]
    out[idx] = best
    return out


def pair_separation(mesh: TriMesh, pairs, settings: MultiViewSettings | None = None, bvh=None):
    """Progress generator: share of views that separate each face pair (p,), and stats."""
    s = settings or MultiViewSettings()
    gen = render_face_views(mesh, s, bvh)
    try:
        while True:
            f, msg = next(gen)
            yield 0.8 * f, msg
    except StopIteration as stop:
        views, frame = stop.value
    sep = np.zeros(len(pairs))
    seen = np.zeros(len(pairs))
    a, b = pairs[:, 0], pairs[:, 1]
    n_regions = []
    for k, view in enumerate(views):
        yield 0.8 + 0.2 * k / len(views), f"Multi-view: projecting view {k + 1}/{len(views)}"
        reg = region_images(view, frame[2], s)
        n_regions.append(int(reg.max()) + 1)
        lab = project_faces(mesh, view, reg, frame)
        both = (lab[a] >= 0) & (lab[b] >= 0)
        seen += both
        sep += both & (lab[a] != lab[b])
    score = np.where(seen >= s.min_votes, sep / np.maximum(seen, 1), 0.0)
    stats = {"views": len(views), "resolution": s.resolution, "regions_per_view": float(np.mean(n_regions)),
             "pairs_seen": float((seen >= s.min_votes).mean())}
    return score, stats
