"""Tests of the geometric core on synthetic models (needs the bpy module)."""

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from conftest import load_core  # noqa: E402

load_core()
import models  # noqa: E402
from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import mesh_data as md  # noqa: E402
from smart_retopo.core import simplification as sp  # noqa: E402
from smart_retopo.core import validation as va  # noqa: E402


def _tm(builder):
    models.reset_scene()
    o = builder()
    tm, _ = bb.mesh_to_trimesh(o)
    return tm


def _simplify(tm, target, **kw):
    a = ma.run(ma.analyze(tm))
    r = ma.run(sp.simplify(tm, a.importance, a.edge_feature, sp.SimplifySettings(target_tris=target, **kw)))
    return a, r


def test_topology_basics():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    t = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
    tm = md.TriMesh(v, t)
    stats = ma.mesh_statistics(tm)
    assert stats["edges"] == 6 and stats["boundary_edges"] == 0 and stats["nonmanifold_edges"] == 0
    assert stats["islands"] == 1
    tri2 = md.TriMesh(np.vstack([v, v + 5]), np.vstack([t, t + 4]))
    assert ma.mesh_statistics(tri2)["islands"] == 2


def test_cube_feature_edges_found_despite_noise():
    tm = _tm(lambda: models.cube_sharp(cuts=20, noise=0.003))
    a = ma.run(ma.analyze(tm))
    edges, _ = tm.edges()
    p = tm.verts[edges]
    # an edge lies on a cube edge if both ends have two coordinates near +-1
    on_cube_edge = ((np.abs(np.abs(p) - 1.0) < 0.02).sum(axis=2) >= 2).all(axis=1)
    strong = a.edge_feature > 0.5
    recall = (strong & on_cube_edge).sum() / on_cube_edge.sum()
    precision = (strong & on_cube_edge).sum() / max(strong.sum(), 1)
    assert recall > 0.8, recall
    assert precision > 0.8, precision


def test_sphere_has_no_feature_edges_and_uniform_importance():
    tm = _tm(models.sphere)
    a = ma.run(ma.analyze(tm))
    assert (a.edge_feature > 0.5).sum() == 0
    # no distinctive regions on a sphere except the UV poles' triangle fans
    assert np.percentile(a.signals["detail"], 95) < 0.2


def test_cube_reduction_keeps_shape_exactly():
    tm = _tm(lambda: models.cube_sharp(cuts=30))
    _, r = _simplify(tm, 12)
    assert r.reached_target
    out = r.mesh
    assert out.n_tris == 12
    # all vertices remain on the cube corners
    assert np.allclose(np.abs(out.verts), 1.0, atol=1e-6)


def test_islands_are_kept():
    tm = _tm(models.multi_island)
    a, r = _simplify(tm, 100)
    assert ma.mesh_statistics(r.mesh)["islands"] == ma.mesh_statistics(tm)["islands"] == 8


def test_nonmanifold_and_boundary_preserved():
    tm = _tm(models.nonmanifold)
    s0 = ma.mesh_statistics(tm)
    assert s0["nonmanifold_edges"] == 1
    _, r = _simplify(tm, 500)
    s1 = ma.mesh_statistics(r.mesh)
    assert s1["nonmanifold_edges"] == 1
    assert s1["degenerate_triangles"] == 0
    # outer border of the grid is still a square of the same size
    lo, hi = r.mesh.bbox()
    assert np.allclose(lo[:2], [-1, -1], atol=1e-4) and np.allclose(hi[:2], [1, 1], atol=1e-4)


def test_thin_plate_detected_and_not_collapsed():
    tm = _tm(models.thin_plate)
    a, r = _simplify(tm, 200)
    # vertices on the large faces must be detected as thin (rim vertices have
    # sideways normals and see the full plate width, so they are not thin)
    faces = np.abs(tm.verts[:, 2]) > 0.0149
    assert a.stats["thin_vertices"] >= 0.95 * faces.sum()
    # importance from thinness is concentrated on the rim, not the flat inside
    rim = faces & (np.abs(tm.verts[:, :2]).max(axis=1) > 0.95)
    inner = faces & (np.abs(tm.verts[:, :2]).max(axis=1) < 0.5)
    assert a.signals["thin"][rim].mean() > 2.0 * a.signals["thin"][inner].mean()
    m = ma.run(va.compare(tm, r.mesh, va.ValidationSettings(n_views=12, resolution=96)))
    assert m["silhouette_iou_min"] > 0.97
    assert m["hausdorff_pct"] < 1.0
    # thickness of the plate is kept (no faces pushed through each other)
    z = r.mesh.verts[:, 2]
    assert z.max() - z.min() == pytest.approx(0.03, rel=0.05)


def test_error_limit_stops_reduction():
    tm = _tm(models.sphere)
    _, r = _simplify(tm, 50, max_error=0.002)
    assert not r.reached_target
    assert r.limited_by == "error_limit"
    assert r.mesh.n_tris > 50


def test_no_degenerate_or_flipped_faces():
    tm = _tm(lambda: models.ai_creature(voxel=0.025))
    _, r = _simplify(tm, 1500)
    s = ma.mesh_statistics(r.mesh)
    assert s["degenerate_triangles"] == 0
    assert s["nonmanifold_edges"] == 0
    # orientation stays consistent: signed volume keeps its sign and magnitude
    def vol(m):
        p = m.verts[m.tris]
        return np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6.0
    assert vol(r.mesh) == pytest.approx(vol(tm), rel=0.03)


def test_validation_identical_mesh_is_perfect():
    tm = _tm(models.organic)
    m = ma.run(va.compare(tm, tm, va.ValidationSettings(n_views=12, resolution=64, n_samples=5000)))
    assert m["silhouette_iou_min"] == pytest.approx(1.0)
    assert m["chamfer_pct"] < 1e-6
    assert m["lost_islands"] == 0
