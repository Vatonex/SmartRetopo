"""UV chart segmentation for low-poly results (pure NumPy, no bpy).

Blender's Smart UV Project splits an irregular 5,000-triangle figure into
hundreds of tiny islands. That wastes texture space and creates many normal
map seams. This module groups faces into fewer, larger charts that are

* nearly planar (Variational Shape Approximation on face normals, reused from
  the stylization module), so a conformal / angle-based unwrap of each chart
  has little stretch, and
* topological discs (one connected piece, one boundary loop), so the unwrap of
  every chart is well defined. Charts that are not discs, or whose normals
  spread too far, are bisected until they are.

The seams between charts are marked by the Blender backend, which then calls
Blender's own unwrapper and island packer.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from .mesh_data import TriMesh
from .stylization import _face_neighbours, segment_facets


def _chart_is_disc(tris, faces):
    """True if the faces form a disc: Euler characteristic V - E + F == 1."""
    t = tris[faces]
    n_v = len(np.unique(t))
    e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    n_e = len(np.unique(e, axis=0))
    return n_v - n_e + len(faces) == 1


def _bfs(start, members, nb):
    dist = {start: 0}
    q = deque([start])
    while q:
        f = q.popleft()
        for g in nb[f]:
            if g in members and g not in dist:
                dist[g] = dist[f] + 1
                q.append(g)
    return dist


def _components(faces, nb):
    members = set(faces)
    seen = set()
    out = []
    for f in faces:
        if f in seen:
            continue
        comp = list(_bfs(f, members, nb).keys())
        seen.update(comp)
        out.append(comp)
    return out


def _bisect(faces, nb):
    members = set(faces)
    d0 = _bfs(faces[0], members, nb)
    a = max(d0, key=d0.get)
    da = _bfs(a, members, nb)
    b = max(da, key=da.get)
    db = _bfs(b, members, nb)
    big = len(faces) + 1
    part_a = [f for f in faces if da.get(f, big) <= db.get(f, big)]
    part_b = [f for f in faces if da.get(f, big) > db.get(f, big)]
    if not part_a or not part_b:  # unreachable faces or a single face
        half = len(faces) // 2
        part_a, part_b = faces[:half], faces[half:]
    return part_a, part_b


def segment_uv_charts(mesh: TriMesh, faces_per_chart: int = 60, max_normal_angle_deg: float = 70.0,
                      max_off_area: float = 0.05, seed: int = 11):
    """Per-face chart labels (m,) for UV unwrapping.

    ``faces_per_chart`` sets the initial chart count (``n_tris / faces_per_chart``);
    charts are then split until every chart is a connected disc in which at
    most ``max_off_area`` of the area has a normal more than
    ``max_normal_angle_deg`` away from the chart's mean normal.
    """
    m = mesh.n_tris
    if m == 0:
        return np.zeros(0, dtype=np.int64)
    k = max(1, int(round(m / max(faces_per_chart, 1))))
    fac = segment_facets(mesh, k, seed=seed)
    nb = _face_neighbours(mesh)
    normals = mesh.face_normals()
    areas = mesh.face_areas()
    cos_lim = float(np.cos(np.radians(max_normal_angle_deg)))

    pending = []
    for lab in range(fac.count):
        faces = np.flatnonzero(fac.labels == lab).tolist()
        if faces:
            pending.extend(_components(faces, nb))
    # faces that VSA left unlabelled (should not happen) become their own charts
    for f in np.flatnonzero(fac.labels < 0).tolist():
        pending.append([f])

    charts = []
    while pending:
        faces = pending.pop()
        if len(faces) == 1:
            charts.append(faces)
            continue
        fa = np.asarray(faces)
        mean_n = (normals[fa] * areas[fa, None]).sum(0)
        ln = np.linalg.norm(mean_n)
        # AI meshes keep some noisy faces after reduction, so judge the spread by
        # the area share of strongly deviating faces, not by the single worst one
        if ln > 1e-20:
            off = (normals[fa] @ (mean_n / ln)) < cos_lim
            spread_ok = float(areas[fa][off].sum()) <= max_off_area * float(areas[fa].sum())
        else:
            spread_ok = False
        if spread_ok and _chart_is_disc(mesh.tris, fa):
            charts.append(faces)
            continue
        for part in _bisect(faces, nb):
            pending.extend(_components(part, nb))

    labels = np.full(m, -1, dtype=np.int64)
    for i, faces in enumerate(charts):
        labels[faces] = i
    return labels


def chart_seam_mask(edge_face_labels):
    """Seam flag for every edge given the chart labels of its faces.

    ``edge_face_labels`` is a list of label tuples, one per edge (one entry per
    adjacent face). Boundary edges, non-manifold edges and edges between two
    charts are seams.
    """
    out = np.zeros(len(edge_face_labels), dtype=bool)
    for i, labs in enumerate(edge_face_labels):
        out[i] = len(labs) != 2 or labs[0] != labs[1]
    return out


def uv_layout_stats(uv_tris, tris_3d_area, island=None):
    """Measured quality of a UV layout.

    ``uv_tris`` is (m, 3, 2) UV coordinates per triangle, ``tris_3d_area`` (m,).
    ``island`` (m,) optional UV island of every triangle.
    Returns coverage (fraction of the unit square used), flipped-triangle share
    (within their island)
    and the 5th/95th percentile of the UV-to-3D area ratio normalised by its
    median (1.0 = uniform texel density).
    """
    a = uv_tris[:, 1] - uv_tris[:, 0]
    b = uv_tris[:, 2] - uv_tris[:, 0]
    signed = 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
    area = np.abs(signed)
    coverage = float(area.sum())
    valid = tris_3d_area > 1e-20
    ratio = area[valid] / tris_3d_area[valid]
    med = float(np.median(ratio)) if len(ratio) else 0.0
    if med > 0:
        r = ratio / med
        p5, p95 = (float(x) for x in np.percentile(r, [5, 95]))
    else:
        p5 = p95 = 0.0
    # orientation: a whole island may be mirrored (legal, e.g. xatlas), so count
    # triangles whose orientation disagrees with the majority of their island
    if island is None:
        island = np.zeros(len(signed), dtype=np.int64)
    island = np.asarray(island, dtype=np.int64)
    k = int(island.max()) + 1 if len(island) else 0
    pos = np.bincount(island, weights=(signed > 0).astype(float), minlength=k)
    neg = np.bincount(island, weights=(signed < 0).astype(float), minlength=k)
    flipped = float(np.minimum(pos, neg).sum()) / max(len(signed), 1)
    return {"coverage": coverage, "texel_ratio_p5": p5, "texel_ratio_p95": p95,
            "flipped_share": flipped}
