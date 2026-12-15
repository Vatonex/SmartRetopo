"""Multi-scale curvature and protrusion analysis.

Curvature is estimated as the normal displacement between a vertex and its
position after ``k`` steps of Laplacian smoothing ("difference of
smoothings"). Dividing by the diffusion radius makes the value dimensionless
(roughly the bending angle over that radius). Several scales are evaluated:
small scales capture details, large scales capture the overall form.

For the importance map we are mostly interested in *distinctive* curvature:
tips of horns, claws, noses, ridges, deep cavities. A uniformly curved sphere
is curved everywhere but has no distinctive point. Distinctiveness is the
amount by which the curvature at a vertex exceeds the average curvature of
its wider neighbourhood.
"""

from __future__ import annotations

import numpy as np

from .mesh_data import TriMesh


def neighbour_mean(mesh: TriMesh, values, include_self=False):
    """Uniform 1-ring mean of per-vertex values (scalar or vector)."""
    indptr, idx = mesh.vertex_adjacency()
    deg = np.diff(indptr)
    vals = np.asarray(values)
    row = np.repeat(np.arange(mesh.n_verts), deg)
    if vals.ndim == 1:
        acc = np.zeros(mesh.n_verts)
        np.add.at(acc, row, vals[idx])
    else:
        acc = np.zeros((mesh.n_verts,) + vals.shape[1:])
        np.add.at(acc, row, vals[idx])
    d = deg.astype(np.float64)
    if include_self:
        acc = acc + vals
        d = d + 1.0
    d[d == 0] = 1.0
    if vals.ndim == 1:
        out = acc / d
    else:
        out = acc / d[:, None]
    isolated = deg == 0
    if isolated.any():
        out[isolated] = vals[isolated]
    return out


def smooth_values(mesh: TriMesh, values, iterations):
    v = np.asarray(values, dtype=np.float64)
    for _ in range(iterations):
        v = neighbour_mean(mesh, v, include_self=True)
    return v


def multiscale_curvature(mesh: TriMesh, scales=(2, 8, 24)):
    """Signed, dimensionless curvature at several scales.

    Returns dict scale -> (n,) signed curvature (positive = convex bump).
    """
    el = mesh.edge_lengths()
    mean_edge = float(el.mean()) if len(el) else 1.0
    vn = mesh.vertex_normals()
    p = mesh.verts.copy()
    out = {}
    done = 0
    for s in sorted(scales):
        steps = s - done
        p = smooth_values(mesh, p, steps)
        done = s
        disp = ((mesh.verts - p) * vn).sum(1)
        radius = mean_edge * np.sqrt(s)
        out[s] = disp / max(radius, 1e-12)
    return out


def distinctive_curvature(mesh: TriMesh, curv_by_scale, gain=4.0):
    """Curvature that stands out from its neighbourhood, in [0, 1].

    Uses |c| minus a wider average of |c| at each scale, keeps the maximum
    over scales.
    """
    result = np.zeros(mesh.n_verts)
    for s, c in curv_by_scale.items():
        a = np.abs(c)
        wide = smooth_values(mesh, a, max(2, int(s)))
        excess = np.clip(a - wide, 0.0, None)
        result = np.maximum(result, np.clip(excess * gain, 0.0, 1.0))
    return result


def curvature_magnitude(curv_by_scale, gain=2.0):
    """Plain curvature magnitude (max over scales), mapped to [0, 1]."""
    m = None
    for c in curv_by_scale.values():
        a = np.abs(c)
        m = a if m is None else np.maximum(m, a)
    if m is None:
        return None
    return 1.0 - np.exp(-gain * m)
