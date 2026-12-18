"""Tests of Rebuild Topology (remeshing, projection, QuadriFlow) on synthetic models."""

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from conftest import load_core  # noqa: E402

load_core()
import models  # noqa: E402
from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import mesh_data as md  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import remeshing as rm  # noqa: E402
from smart_retopo.core import validation as va  # noqa: E402
from smart_retopo.core.projection import SurfaceProjector  # noqa: E402


def _tm(builder):
    models.reset_scene()
    o = builder()
    tm, _ = bb.mesh_to_trimesh(o)
    return tm


def _rebuild(tm, target, quad=None, **kw):
    s = ol.OptimizeSettings()
    s.simplify.target_tris = target
    s.quality.enabled = False
    s.rebuild = rm.RemeshSettings(**kw)
    return ma.run(ol.optimize(tm, s, None, quad))


def test_sphere_gets_regular_triangles():
    tm = _tm(models.sphere)
    r = _rebuild(tm, 800)
    sr = _rebuild(tm, 800)  # deterministic
    assert r.mesh.n_tris == sr.mesh.n_tris
    st = r.rebuild
    plain = ol.OptimizeSettings()
    plain.simplify.target_tris = r.mesh.n_tris
    plain.quality.enabled = False
    q_sr = rm.mesh_quality_stats(ma.run(ol.optimize(tm, plain)).mesh)
    assert st["triangle_quality_mean"] > 0.9 and st["triangle_quality_mean"] > q_sr["triangle_quality_mean"]
    assert st["valence6_pct"] > 60 and st["valence6_pct"] > q_sr["valence6_pct"] + 20
    assert 600 <= r.mesh.n_tris <= 1000
    m = ma.run(va.compare(tm, r.mesh))
    assert m["silhouette_iou_min"] > 0.98 and m["degenerate_triangles"] == 0


def test_cube_keeps_its_corners_and_edges():
    tm = _tm(lambda: models.cube_sharp(noise=0.002))
    r = _rebuild(tm, 300)
    diag = tm.bbox_diagonal()
    assert np.abs(np.array(r.mesh.bbox()) - np.array(tm.bbox())).max() < 0.01 * diag
    m = ma.run(va.compare(tm, r.mesh))
    assert m["p95_distance_pct"] < 0.3 and m["silhouette_iou_min"] > 0.98
    assert r.rebuild["feature_edges"] > 0


def test_projection_does_not_jump_to_the_opposite_side():
    # two parallel plates 0.02 apart; a point just above the lower plate with
    # an upward normal must land on the lower plate's top face (normal +z),
    # not on the closer bottom face of the upper plate (normal -z)
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                  [0, 0, 0.02], [1, 0, 0.02], [1, 1, 0.02], [0, 1, 0.02]], float)
    t = np.array([[0, 1, 2], [0, 2, 3],        # lower plate, normal +z
                  [4, 6, 5], [4, 7, 6]])       # upper plate, normal -z
    proj = SurfaceProjector(md.TriMesh(v, t))
    pts, face, ok = proj.project(np.array([[0.5, 0.5, 0.015]]), np.array([[0.0, 0.0, 1.0]]), 0.1)
    assert ok[0] and face[0] in (0, 1) and abs(pts[0, 2]) < 1e-9
    # no consistent surface in range: the point is kept and reported
    pts, face, ok = proj.project(np.array([[0.5, 0.5, 0.5]]), np.array([[0.0, 0.0, 1.0]]), 0.1)
    assert not ok[0] and face[0] == -1 and pts[0, 2] == 0.5


def test_rebuild_is_valid_on_difficult_inputs():
    for builder, target in ((models.multi_island, 900), (models.nonmanifold, 300), (models.thin_plate, 400),
                            (models.organic, 1500)):
        tm = _tm(builder)
        r = _rebuild(tm, target)
        out = r.mesh
        assert np.isfinite(out.verts).all(), builder.__name__
        m = ma.run(va.compare(tm, out))
        assert m["lost_islands"] == 0, builder.__name__
        assert m["nonmanifold_edges"] <= m["original_nonmanifold_edges"], builder.__name__
        assert m["degenerate_triangles"] == 0, builder.__name__
        assert m["silhouette_iou_min"] > 0.95, builder.__name__
        assert 0.6 * target <= out.n_tris <= 1.4 * target, (builder.__name__, out.n_tris)


def test_quadriflow_produces_quads_on_the_surface():
    from smart_retopo.backends.quadriflow_backend import quadriflow_remesher

    tm = _tm(models.sphere)
    r = _rebuild(tm, 800, quad=quadriflow_remesher)
    assert r.polygons and all(len(p) == 4 for p in r.polygons)
    assert r.mesh.n_tris == 2 * len(r.polygons)
    m = ma.run(va.compare(tm, r.mesh))
    # QuadriFlow is not deterministic even with a fixed seed (internal threads). Measured
    # minimum silhouette IoU over repeated runs: mostly 0.983 - 0.991, outliers 0.907, 0.942,
    # 0.967. The add-on checks QuadriFlow results and falls back if they are bad; this test
    # only checks that it produces quads lying on the surface.
    assert m["silhouette_iou_min"] > 0.88
