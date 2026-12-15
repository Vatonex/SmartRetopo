"""View-dependent silhouette relevance.

For many orthographic view directions we determine

* *contour edges*: manifold edges whose two faces point to different sides
  of the view direction (plus boundary edges), and
* the *outer silhouette* of the projected model, from a quick occupancy
  raster of densely splatted surface points.

A vertex that lies on a contour edge which is also on the outer silhouette
in many views shapes the outline of the figure and is important. Interior
contours are ignored: on noisy AI surfaces they appear almost everywhere.
"""

from __future__ import annotations

import numpy as np

from .mesh_data import TriMesh


def fibonacci_directions(n: int):
    """``n`` roughly uniform unit vectors on the sphere."""
    n = max(int(n), 1)
    i = np.arange(n) + 0.5
    phi = np.arccos(1.0 - 2.0 * i / n)
    theta = np.pi * (1.0 + 5.0 ** 0.5) * i
    return np.stack([np.cos(theta) * np.sin(phi), np.sin(theta) * np.sin(phi), np.cos(phi)], axis=1)


def view_basis(d):
    d = d / np.linalg.norm(d)
    up = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(up, d)
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    return u, v


def _sample_surface(mesh: TriMesh, n_points: int, rng):
    area = mesh.face_areas()
    total = area.sum()
    if total <= 0:
        return mesh.verts.copy()
    k = int(min(n_points, max(mesh.n_tris * 2, 1000)))
    f = rng.choice(mesh.n_tris, size=k, p=area / total)
    r1 = np.sqrt(rng.random(k))
    r2 = rng.random(k)
    t = mesh.tris[f]
    v = mesh.verts
    return (v[t[:, 0]] * (1 - r1)[:, None] + v[t[:, 1]] * (r1 * (1 - r2))[:, None]
            + v[t[:, 2]] * (r1 * r2)[:, None])


def _boundary_of_mask(mask):
    """Pixels of ``mask`` that touch a background pixel (4-neighbourhood)."""
    p = np.pad(mask, 1, constant_values=False)
    inner = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return mask & ~inner


def _dilate(mask, r):
    out = mask.copy()
    for _ in range(r):
        p = np.pad(out, 1, constant_values=False)
        out = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return out


def silhouette_importance(mesh: TriMesh, normals=None, n_views: int = 32, resolution: int = 256,
                          seed: int = 0, smoothing: int = 4):
    """Per-vertex silhouette relevance in [0, 1].

    Parameters
    ----------
    normals : face normals to use (filtered normals avoid noisy contours).
    """
    if mesh.n_tris == 0:
        return np.zeros(mesh.n_verts)
    if normals is None:
        normals = mesh.face_normals()
    rng = np.random.default_rng(seed)
    edges, _ = mesh.edges()
    count, f0, f1 = mesh.edge_faces()
    manifold = count == 2
    boundary = count == 1
    pts = _sample_surface(mesh, 400_000, rng)
    pts = np.concatenate([pts, mesh.verts], axis=0)
    dirs = fibonacci_directions(n_views)
    outer_hits = np.zeros(mesh.n_verts)
    center = 0.5 * (mesh.verts.min(0) + mesh.verts.max(0))
    radius = 0.5 * mesh.bbox_diagonal()
    pix = 2.0 * radius / resolution
    for d in dirs:
        facing = normals @ d > 0.0
        contour = boundary.copy()
        contour[manifold] = facing[f0[manifold]] != facing[f1[manifold]]
        if not contour.any():
            continue
        cv = np.zeros(mesh.n_verts, dtype=bool)
        cv[edges[contour, 0]] = True
        cv[edges[contour, 1]] = True
        u, v = view_basis(d)
        # occupancy raster of the projected surface
        rel = pts - center
        px = np.clip(((rel @ u + radius) / pix).astype(np.int64), 0, resolution - 1)
        py = np.clip(((rel @ v + radius) / pix).astype(np.int64), 0, resolution - 1)
        occ = np.zeros((resolution, resolution), dtype=bool)
        occ[py, px] = True
        # close small holes between splatted points
        occ = ~_dilate(~_dilate(occ, 1), 1)
        rim = _dilate(_boundary_of_mask(occ), 1)
        vrel = mesh.verts - center
        vx = np.clip(((vrel @ u + radius) / pix).astype(np.int64), 0, resolution - 1)
        vy = np.clip(((vrel @ v + radius) / pix).astype(np.int64), 0, resolution - 1)
        on_rim = rim[vy, vx]
        outer_hits += cv & on_rim
    n = float(len(dirs))
    # Contour edges on noisy AI surfaces flicker from vertex to vertex; the
    # per-view hits are therefore diffused over the surface before scoring.
    from .curvature import smooth_values

    hits = smooth_values(mesh, outer_hits, smoothing)
    # being on the outer outline in >= 15 % of all views counts as fully relevant
    return np.clip(hits / (0.15 * n), 0.0, 1.0)
