"""Quality metrics comparing an optimised mesh with its original.

Two families of metrics:

1. Image-space metrics from orthographic ray-cast views (no renderer
   needed): for ``n_views`` directions both meshes are ray cast on the same
   pixel grid. Per view we compare

   * silhouette masks           -> Intersection over Union (IoU)
   * silhouette contours        -> mean / max contour distance
   * depth                      -> mean absolute depth difference
   * normals                    -> mean angular difference
   * visible characteristic edges (normal discontinuities in the image)
                                -> recall of the original's edge pixels

2. Object-space metrics from surface sampling and BVH nearest-point queries:
   Chamfer distance, approximate Hausdorff distance, 95th percentile distance
   and normal deviation.

All distances are reported relative to the original bounding-box diagonal
(in percent) and in absolute units. Topology counts (degenerate triangles,
non-manifold edges, islands) are reported as plain numbers.

Uses ``mathutils`` (BVHTree, KDTree, Vector) from Blender.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np

from .mesh_analysis import mesh_statistics
from .mesh_data import TriMesh
from .silhouette import _boundary_of_mask, _dilate, fibonacci_directions, view_basis
from .thin_geometry import build_bvh


@dataclass
class ValidationSettings:
    n_views: int = 12
    resolution: int = 160
    n_samples: int = 30000
    edge_angle_deg: float = 30.0
    seed: int = 1


def render_views(mesh: TriMesh, bvh, dirs, center, radius, resolution):
    """Ray cast ``mesh`` from each direction. Returns list of (mask, depth, normal)."""
    from mathutils import Vector

    pix = 2.0 * radius / resolution
    coords = (np.arange(resolution) + 0.5) * pix - radius
    gy, gx = np.meshgrid(coords, coords, indexing="ij")
    out = []
    ray_cast = bvh.ray_cast
    far = 4.0 * radius
    npx = resolution * resolution
    for d in dirs:
        u, v = view_basis(d)
        base = center + d * (2.0 * radius)
        origins = (base[None, :] + gx.reshape(-1, 1) * u[None, :] + gy.reshape(-1, 1) * v[None, :]).tolist()
        direction = Vector((-d[0], -d[1], -d[2]))
        mask = np.zeros(npx, dtype=bool)
        depth = np.zeros(npx)
        normal = np.zeros((npx, 3))
        hits_i, hits_d, hits_n = [], [], []
        for i, o in enumerate(origins):
            hit, n, _fi, dist = ray_cast(o, direction, far)
            if hit is not None:
                hits_i.append(i)
                hits_d.append(dist)
                hits_n.append(n[:])
        if hits_i:
            mask[hits_i] = True
            depth[hits_i] = hits_d
            normal[hits_i] = hits_n
        out.append((mask.reshape(resolution, resolution), depth.reshape(resolution, resolution),
                    normal.reshape(resolution, resolution, 3)))
    return out


def _edge_pixels(mask, normal, depth, angle_deg, depth_jump):
    """Pixels with a normal discontinuity or a depth jump (visible edges).

    Normals are box-filtered (3x3, inside the mask) first so that pixel-level
    surface noise of AI meshes is not counted as an edge.
    """
    cos_t = math.cos(math.radians(angle_deg))
    m = mask.astype(np.float64)
    pn = np.pad(normal * m[..., None], ((1, 1), (1, 1), (0, 0)))
    acc = np.zeros_like(normal)
    h, w = mask.shape
    for dy in range(3):
        for dx in range(3):
            acc += pn[dy:dy + h, dx:dx + w]
    ln = np.linalg.norm(acc, axis=-1)
    ok = ln > 0
    normal = np.zeros_like(acc)
    normal[ok] = acc[ok] / ln[ok, None]
    e = np.zeros_like(mask)
    for dy, dx in ((0, 1), (1, 0)):
        a = mask[: mask.shape[0] - dy, : mask.shape[1] - dx]
        b = mask[dy:, dx:]
        both = a & b
        na = normal[: mask.shape[0] - dy, : mask.shape[1] - dx]
        nb = normal[dy:, dx:]
        dots = (na * nb).sum(-1)
        da = depth[: mask.shape[0] - dy, : mask.shape[1] - dx]
        db = depth[dy:, dx:]
        jump = both & ((dots < cos_t) | (np.abs(da - db) > depth_jump))
        e[: mask.shape[0] - dy, : mask.shape[1] - dx] |= jump
    return e & ~_boundary_of_mask(mask)  # outline is measured separately


def _contour_distance(ca, cb):
    """Symmetric mean and max distance (pixels) between two contour images."""
    from mathutils.kdtree import KDTree

    pa = np.argwhere(ca)
    pb = np.argwhere(cb)
    if len(pa) == 0 or len(pb) == 0:
        return (0.0, 0.0) if len(pa) == len(pb) else (math.inf, math.inf)

    def one_way(src, dst):
        kd = KDTree(len(dst))
        for i, (y, x) in enumerate(dst.tolist()):
            kd.insert((x, y, 0.0), i)
        kd.balance()
        return np.array([kd.find((x, y, 0.0))[2] for y, x in src.tolist()])

    dab = one_way(pa, pb)
    dba = one_way(pb, pa)
    return 0.5 * (dab.mean() + dba.mean()), max(dab.max(), dba.max())


def sample_surface(mesh: TriMesh, n, rng):
    area = mesh.face_areas()
    total = area.sum()
    if total <= 0 or mesh.n_tris == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    f = rng.choice(mesh.n_tris, size=n, p=area / total)
    r1 = np.sqrt(rng.random(n))
    r2 = rng.random(n)
    t = mesh.tris[f]
    v = mesh.verts
    pts = (v[t[:, 0]] * (1 - r1)[:, None] + v[t[:, 1]] * (r1 * (1 - r2))[:, None]
           + v[t[:, 2]] * (r1 * r2)[:, None])
    return pts, mesh.face_normals()[f]


def _nearest(bvh, pts):
    d = np.empty(len(pts))
    nrm = np.zeros((len(pts), 3))
    fn = bvh.find_nearest
    nl = []
    for i, p in enumerate(pts.tolist()):
        loc, n, _fi, dist = fn(p)
        if loc is None:
            d[i] = math.inf
            nl.append((0.0, 0.0, 0.0))
        else:
            d[i] = dist
            nl.append(n[:])
    if nl:
        nrm[:] = nl
    return d, nrm


def compare(original: TriMesh, optimized: TriMesh, settings: ValidationSettings | None = None,
            original_cache: dict | None = None):
    """Generator computing all metrics; returns a dict (see module doc).

    ``original_cache`` (a dict) can be passed in repeatedly to reuse the
    original's BVH and rendered views when validating several candidates.
    """
    s = settings or ValidationSettings()
    t0 = time.perf_counter()
    cache = original_cache if original_cache is not None else {}
    diag = original.bbox_diagonal()
    lo, hi = original.bbox()
    center = 0.5 * (lo + hi)
    radius = 0.5 * diag * 1.05
    dirs = fibonacci_directions(max(s.n_views, 1))
    key = (s.n_views, s.resolution)
    yield 0.05, "Validation: rendering original"
    if cache.get("key") != key:
        cache.clear()
        cache["key"] = key
        cache["bvh"] = build_bvh(original)
        cache["views"] = render_views(original, cache["bvh"], dirs, center, radius, s.resolution)
        cache["stats"] = mesh_statistics(original)
    bvh_o = cache["bvh"]
    views_o = cache["views"]
    yield 0.35, "Validation: rendering optimised mesh"
    bvh_n = build_bvh(optimized)
    views_n = render_views(optimized, bvh_n, dirs, center, radius, s.resolution)
    pix = 2.0 * radius / s.resolution

    yield 0.65, "Validation: image metrics"
    ious, cmean, cmax, dep, ndev, erec = [], [], [], [], [], []
    for (mo, do, no), (mn, dn, nn) in zip(views_o, views_n):
        inter = mo & mn
        union = mo | mn
        ious.append(inter.sum() / union.sum() if union.any() else 1.0)
        cm, cx = _contour_distance(_boundary_of_mask(mo), _boundary_of_mask(mn))
        cmean.append(cm * pix)
        cmax.append(cx * pix)
        if inter.any():
            dep.append(np.abs(do[inter] - dn[inter]).mean())
            dots = np.clip((no[inter] * nn[inter]).sum(-1), -1, 1)
            ndev.append(np.degrees(np.arccos(dots)).mean())
        eo = _edge_pixels(mo, no, do, s.edge_angle_deg, 4.0 * pix)
        en = _edge_pixels(mn, nn, dn, s.edge_angle_deg, 4.0 * pix)
        if eo.sum() > 0:
            erec.append((eo & _dilate(en, 1)).sum() / eo.sum())

    yield 0.8, "Validation: surface distances"
    rng = np.random.default_rng(s.seed)
    po, _ = sample_surface(original, s.n_samples, rng)
    pn, nrm_n = sample_surface(optimized, s.n_samples, rng)
    d_on, _ = _nearest(bvh_n, po)            # original -> optimised
    d_no, nrm_o_near = _nearest(bvh_o, pn)   # optimised -> original
    dots = np.clip((nrm_n * nrm_o_near).sum(1), -1, 1)
    normal_dev = float(np.degrees(np.arccos(dots)).mean()) if len(dots) else 0.0

    stats_n = mesh_statistics(optimized)
    stats_o = cache["stats"]

    def rel(x):
        return 100.0 * float(x) / diag

    allc = np.concatenate([d_on, d_no]) if len(d_on) + len(d_no) else np.zeros(1)
    m = {
        "triangles": stats_n["triangles"],
        "original_triangles": stats_o["triangles"],
        "views": len(dirs),
        "resolution": s.resolution,
        "silhouette_iou_mean": float(np.mean(ious)),
        "silhouette_iou_min": float(np.min(ious)),
        "contour_dev_mean_pct": rel(np.mean(cmean)),
        "contour_dev_max_pct": rel(np.max(cmax)),
        "depth_dev_mean_pct": rel(np.mean(dep)) if dep else 0.0,
        "image_normal_dev_deg": float(np.mean(ndev)) if ndev else 0.0,
        "visible_edge_recall": float(np.mean(erec)) if erec else 1.0,
        "chamfer_pct": rel(0.5 * (d_on.mean() + d_no.mean())) if len(d_on) and len(d_no) else 0.0,
        "hausdorff_pct": rel(allc.max()),
        "p95_distance_pct": rel(np.percentile(allc, 95)),
        "surface_normal_dev_deg": normal_dev,
        "degenerate_triangles": stats_n["degenerate_triangles"],
        "nonmanifold_edges": stats_n["nonmanifold_edges"],
        "original_nonmanifold_edges": stats_o["nonmanifold_edges"],
        "boundary_edges": stats_n["boundary_edges"],
        "original_boundary_edges": stats_o["boundary_edges"],
        "islands": stats_n["islands"],
        "original_islands": stats_o["islands"],
        "lost_islands": max(0, stats_o["islands"] - stats_n["islands"]),
        "bbox_diagonal": diag,
        "seconds": time.perf_counter() - t0,
    }
    yield 1.0, "Validation done"
    return m


METRIC_LABELS = {
    "triangles": ("Triangles", "{:d}"),
    "silhouette_iou_mean": ("Silhouette IoU (mean)", "{:.4f}"),
    "silhouette_iou_min": ("Silhouette IoU (worst view)", "{:.4f}"),
    "contour_dev_mean_pct": ("Contour deviation mean (% diag)", "{:.3f}"),
    "contour_dev_max_pct": ("Contour deviation max (% diag)", "{:.3f}"),
    "depth_dev_mean_pct": ("Depth deviation mean (% diag)", "{:.3f}"),
    "image_normal_dev_deg": ("Normal deviation, image (deg)", "{:.2f}"),
    "visible_edge_recall": ("Visible edge recall", "{:.3f}"),
    "chamfer_pct": ("Chamfer distance (% diag)", "{:.4f}"),
    "hausdorff_pct": ("Hausdorff approx. (% diag)", "{:.3f}"),
    "p95_distance_pct": ("95th pct distance (% diag)", "{:.3f}"),
    "surface_normal_dev_deg": ("Normal deviation, surface (deg)", "{:.2f}"),
    "degenerate_triangles": ("Degenerate triangles", "{:d}"),
    "nonmanifold_edges": ("Non-manifold edges", "{:d}"),
    "lost_islands": ("Lost mesh islands", "{:d}"),
}


def format_metric(key, value):
    label, fmt = METRIC_LABELS.get(key, (key, "{}"))
    try:
        return label, fmt.format(value)
    except (ValueError, TypeError):
        return label, str(value)
