"""Multi-scale feature-edge detection.

AI-generated meshes are noisy: almost every edge has some dihedral angle, and
real creases are usually spread over several narrow, slightly bent triangle
strips instead of one sharp edge. Using raw dihedral angles would therefore
either detect noise everywhere or miss rounded creases.

We use *bilateral normal filtering* (Zheng et al., "Bilateral Normal Filtering
for Mesh Denoising", IEEE TVCG 2011): face normals are averaged with their
neighbours, weighted by spatial distance and by normal similarity. Small
oscillations are smoothed away, while large normal jumps (true creases) are
kept and even concentrated onto a single edge. Feature strength is then the
dihedral angle between *filtered* normals. Running the filter with more
iterations equals analysing at a coarser scale; ``min_feature_size`` controls
this.
"""

from __future__ import annotations

import numpy as np

from .mesh_data import TriMesh, _connected_components


def bilateral_filter_normals(mesh: TriMesh, iterations: int = 6, sigma_r: float = 0.35):
    """Return bilaterally filtered, unit-length face normals (m, 3)."""
    n = mesh.face_normals().copy()
    if mesh.n_tris == 0 or iterations <= 0:
        return n
    pairs, _ = mesh.face_adjacency_pairs()
    if len(pairs) == 0:
        return n
    c = mesh.face_centers()
    area = mesh.face_areas()
    i = np.concatenate([pairs[:, 0], pairs[:, 1]])
    j = np.concatenate([pairs[:, 1], pairs[:, 0]])
    dist = np.linalg.norm(c[i] - c[j], axis=1)
    sigma_s = max(float(dist.mean()), 1e-12)
    ws = area[j] * np.exp(-(dist * dist) / (2.0 * sigma_s * sigma_s))
    inv2r = 1.0 / (2.0 * sigma_r * sigma_r)
    for _ in range(iterations):
        diff = n[i] - n[j]
        wr = np.exp(-(diff * diff).sum(1) * inv2r)
        w = ws * wr
        acc = n * area[:, None]  # self term
        np.add.at(acc, i, n[j] * w[:, None])
        ln = np.linalg.norm(acc, axis=1)
        ok = ln > 1e-20
        n[ok] = acc[ok] / ln[ok, None]
    return n


def iterations_for_scale(mesh: TriMesh, min_feature_size: float) -> int:
    """Number of filter iterations so that structures smaller than
    ``min_feature_size`` (absolute length) are treated as noise.

    Diffusion radius grows roughly with sqrt(iterations) * edge length.
    """
    el = mesh.edge_lengths()
    mean_edge = float(el.mean()) if len(el) else 1.0
    if mean_edge <= 0:
        return 3
    ratio = min_feature_size / mean_edge
    return int(np.clip(np.ceil(ratio * ratio), 2, 40))


def edge_dihedral(mesh: TriMesh, normals):
    """Dihedral angle (radians) and convexity sign for every edge.

    Returns
    -------
    angle : (k,) 0 for boundary / non-manifold-only edges
    convex : (k,) +1 convex, -1 concave, 0 flat / undefined
    """
    edges, _ = mesh.edges()
    count, f0, f1 = mesh.edge_faces()
    k = len(edges)
    angle = np.zeros(k)
    convex = np.zeros(k, dtype=np.int8)
    ok = (f0 >= 0) & (f1 >= 0)
    if not ok.any():
        return angle, convex
    n0 = normals[f0[ok]]
    n1 = normals[f1[ok]]
    cosang = np.clip((n0 * n1).sum(1), -1.0, 1.0)
    angle[ok] = np.arccos(cosang)
    # convex if the centre of face 1 lies behind the plane of face 0
    c = mesh.face_centers()
    s = ((c[f1[ok]] - c[f0[ok]]) * n0).sum(1)
    conv = np.where(s < 0, 1, np.where(s > 0, -1, 0)).astype(np.int8)
    convex[ok] = conv
    return angle, convex


def detect_feature_edges(mesh: TriMesh, sharp_angle_deg: float = 35.0,
                         min_feature_size: float | None = None, sigma_r: float = 0.35):
    """Detect relevant feature edges with a multi-scale test.

    An edge is a feature if its dihedral angle on the *filtered* normals is
    large. The final strength is a smooth ramp between 0.5x and 1x the
    threshold, so weak creases get partial protection.

    Returns dict with ``strength`` (k,) in [0,1], ``angle`` (filtered, rad),
    ``raw_angle`` (rad), ``convex`` (k,), ``filtered_normals`` (m,3),
    ``iterations``.
    """
    if min_feature_size is None:
        min_feature_size = 0.01 * mesh.bbox_diagonal()
    it = iterations_for_scale(mesh, min_feature_size)
    fn = bilateral_filter_normals(mesh, iterations=it, sigma_r=sigma_r)
    angle, convex = edge_dihedral(mesh, fn)
    raw_angle, _ = edge_dihedral(mesh, mesh.face_normals())
    thr = np.radians(max(sharp_angle_deg, 1.0))
    lo = 0.5 * thr
    t = np.clip((angle - lo) / (thr - lo), 0.0, 1.0)
    strength = t * t * (3.0 - 2.0 * t)  # smoothstep
    # An edge whose raw angle is tiny cannot be a crease even if filtering
    # moved normals (happens next to creases spread over several faces);
    # require at least some raw evidence.
    strength *= np.clip(raw_angle / (0.25 * thr), 0.0, 1.0)
    return {
        "strength": strength,
        "angle": angle,
        "raw_angle": raw_angle,
        "convex": convex,
        "filtered_normals": fn,
        "iterations": it,
    }


def filter_short_chains(mesh: TriMesh, strength, min_length, threshold=0.3):
    """Attenuate feature edges that do not belong to a long connected chain.

    Real creases (armour plates, blade edges, folds of a hood) form long
    chains of feature edges. Noise on AI meshes produces many short,
    isolated fragments. Each connected chain keeps its strength in
    proportion to ``total length / min_length`` (capped at 1).
    """
    sel = strength > threshold
    if not sel.any() or min_length <= 0:
        return strength
    edges, _ = mesh.edges()
    e = edges[sel]
    length = mesh.edge_lengths()[sel]
    labels = _connected_components(mesh.n_verts, e)
    comp = labels[e[:, 0]]
    total = np.bincount(comp, weights=length, minlength=mesh.n_verts)
    out = strength.copy()
    out[sel] *= np.clip(total[comp] / min_length, 0.0, 1.0)
    return out


def vertex_max_from_edges(mesh: TriMesh, edge_values):
    edges, _ = mesh.edges()
    out = np.zeros(mesh.n_verts)
    np.maximum.at(out, edges[:, 0], edge_values)
    np.maximum.at(out, edges[:, 1], edge_values)
    return out
