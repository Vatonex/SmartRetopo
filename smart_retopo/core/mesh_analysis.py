"""Full geometric analysis of an input mesh.

``analyze`` is a generator: it yields ``(fraction, message)`` progress tuples
so the Blender operator can show progress and allow cancelling, and finally
returns an :class:`AnalysisResult` via ``StopIteration.value``. Use
:func:`run` to execute it synchronously.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from . import curvature as curv
from . import feature_detection as fd
from . import importance_map as im
from . import silhouette as sil
from . import thin_geometry as thin
from .mesh_data import TriMesh, triangle_quality


@dataclass
class AnalysisSettings:
    sharp_angle_deg: float = 35.0
    min_feature_size: float = 0.01      # fraction of bounding-box diagonal
    thin_threshold: float = 0.03        # fraction of bounding-box diagonal
    silhouette_views: int = 32
    head_fraction: float = 0.14         # top part of the figure (by height) treated as head
    up_axis: int = 2                    # 0=X, 1=Y, 2=Z (object space)
    weights: im.ImportanceWeights = field(default_factory=im.ImportanceWeights)
    compute_thickness: bool = True


@dataclass
class AnalysisResult:
    importance: np.ndarray                 # (n,) per vertex, [0, 1]
    edge_feature: np.ndarray               # (k,) per edge, [0, 1]
    signals: dict                          # name -> (n,) values in [0, 1]
    stats: dict                            # human-readable statistics
    filtered_normals: np.ndarray
    edge_convex: np.ndarray
    timings: dict
    thickness: np.ndarray | None = None    # (n,) shape diameter per vertex (inf = none found)


def mesh_statistics(mesh: TriMesh):
    edges, _ = mesh.edges()
    count, _, _ = mesh.edge_faces()
    n_islands, _, tri_label = mesh.islands()
    used = mesh.used_vertex_mask()
    diag = mesh.bbox_diagonal()
    area = mesh.face_areas()
    degenerate = int((area <= (1e-10 * diag * diag)).sum())
    q = triangle_quality(mesh.verts, mesh.tris) if mesh.n_tris else np.zeros(0)
    # islands that actually contain faces
    face_islands = int(len(np.unique(tri_label))) if mesh.n_tris else 0
    return {
        "vertices": int(mesh.n_verts),
        "triangles": int(mesh.n_tris),
        "edges": int(len(edges)),
        "boundary_edges": int((count == 1).sum()),
        "nonmanifold_edges": int((count > 2).sum()),
        "loose_vertices": int((~used).sum()),
        "islands": face_islands,
        "islands_including_loose": int(n_islands),
        "degenerate_triangles": degenerate,
        "low_quality_triangles": int((q < 0.1).sum()),
        "bbox_diagonal": float(diag),
        "surface_area": float(area.sum()),
        "mean_edge_length": float(mesh.edge_lengths().mean()) if len(edges) else 0.0,
    }


def analyze(mesh: TriMesh, settings: AnalysisSettings | None = None):
    s = settings or AnalysisSettings()
    timings = {}
    t0 = time.perf_counter()
    yield 0.02, "Topology"
    stats = mesh_statistics(mesh)
    diag = stats["bbox_diagonal"]
    timings["topology"] = time.perf_counter() - t0

    yield 0.15, "Feature edges (multi-scale)"
    t = time.perf_counter()
    feat = fd.detect_feature_edges(mesh, s.sharp_angle_deg, s.min_feature_size * diag)
    edge_feature = fd.filter_short_chains(mesh, feat["strength"], 5.0 * s.min_feature_size * diag)
    sharp_v = fd.vertex_max_from_edges(mesh, edge_feature)
    timings["features"] = time.perf_counter() - t

    yield 0.35, "Curvature (multi-scale)"
    t = time.perf_counter()
    # small scales only: faces, fingers, claws, horn tips. Large bulges
    # (chest plates, muscles) are handled well by the QEM error itself.
    cs = curv.multiscale_curvature(mesh, scales=(2, 6))
    detail = curv.distinctive_curvature(mesh, cs)
    timings["curvature"] = time.perf_counter() - t

    yield 0.5, "Silhouette"
    t = time.perf_counter()
    silv = sil.silhouette_importance(mesh, feat["filtered_normals"], n_views=s.silhouette_views)
    timings["silhouette"] = time.perf_counter() - t

    thin_s = None
    th = None
    if s.compute_thickness:
        yield 0.65, "Thin geometry"
        t = time.perf_counter()
        stride = 1 if mesh.n_verts <= 150_000 else 2
        th = thin.local_thickness(mesh, stride=stride)
        thin_s = thin.thin_score(th, s.thin_threshold * diag)
        stats["thin_vertices"] = int((thin_s > 0.5).sum())
        # The flat inside of a thin part (cape, blade) needs no extra
        # triangles; its rim and tips do. Rims are where thin parts meet
        # sharp edges or the outline.
        rim = np.clip(2.0 * curv.smooth_values(mesh, np.maximum(sharp_v, silv), 2), 0.0, 1.0)
        thin_s = thin_s * rim
        timings["thin"] = time.perf_counter() - t

    yield 0.9, "Importance map"
    boundary_v = mesh.boundary_vertex_mask().astype(np.float64)
    count, _, _ = mesh.edge_faces()
    edges, _ = mesh.edges()
    nm = count > 2
    if nm.any():  # non-manifold vertices are protected like boundaries
        boundary_v[edges[nm, 0]] = 1.0
        boundary_v[edges[nm, 1]] = 1.0
    signals = {
        "silhouette": silv,
        "sharp_edges": sharp_v,
        "detail": detail,
        "boundary": boundary_v,
    }
    if thin_s is not None:
        signals["thin"] = thin_s
    signals["head"] = im.head_region(mesh, s.head_fraction, s.up_axis)
    importance = im.combine(mesh, signals, s.weights)
    stats["feature_edges"] = int((edge_feature > 0.5).sum())
    stats["mean_importance"] = float(importance.mean()) if len(importance) else 0.0
    stats["filter_iterations"] = int(feat["iterations"])
    timings["total"] = time.perf_counter() - t0
    yield 1.0, "Done"
    return AnalysisResult(
        importance=importance,
        edge_feature=edge_feature,
        signals=signals,
        stats=stats,
        filtered_normals=feat["filtered_normals"],
        edge_convex=feat["convex"],
        timings=timings,
        thickness=th,
    )


def run(gen):
    """Drive a progress generator to completion and return its result."""
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        return stop.value
