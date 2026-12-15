"""Tests of phase 5: UV charts, edge maps and Cycles baking (needs bpy)."""

import os

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from conftest import load_core  # noqa: E402

load_core()
import models  # noqa: E402
from smart_retopo.backends import bake_backend as bk  # noqa: E402
from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import bake_maps as bm  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import mesh_data as md  # noqa: E402
from smart_retopo.core import uv_charts as uc  # noqa: E402


def _cube_tm():
    models.reset_scene()
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    tm, _ = bb.mesh_to_trimesh(bpy.context.active_object)
    return tm


def test_feature_edges_cube_signs():
    tm = _cube_tm()
    e, s = bm.feature_edges(tm.verts, tm.tris, 30.0, 60.0)
    # 12 cube edges, all convex at full strength; triangulation diagonals are flat
    assert len(e) == 12
    assert np.allclose(s, 1.0)
    # a concave edge: fold two triangles the other way
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 1.0]])
    t = np.array([[0, 1, 2], [1, 3, 2]])
    e2, s2 = bm.feature_edges(v, t, 10.0, 40.0)
    assert len(e2) == 5  # 4 boundary edges (convex) + the fold
    fold = [i for i, (a, b) in enumerate(e2.tolist()) if {a, b} == {1, 2}]
    assert len(fold) == 1 and s2[fold[0]] < 0  # valley: concave


def test_rasterize_edge_band_and_dilate():
    # one square (two triangles) mapped to the full UV square, one convex edge at x = 0
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0.0]])
    t = np.array([[0, 1, 2], [0, 2, 3]])
    uv = np.array([[[0.05, 0.05], [0.95, 0.05], [0.95, 0.95]], [[0.05, 0.05], [0.95, 0.95], [0.05, 0.95]]])
    edges = np.array([[0, 3]])
    curv, wear, cov = ma.run(bm.rasterize_edge_maps(v, t, uv, 64, edges, np.array([1.0]), width=0.2))
    row = 32
    xs = np.flatnonzero(cov[row])
    assert wear[row, xs[0]] > 0.95             # on the edge
    assert wear[row, xs[-1]] == 0.0            # far from it
    assert curv[row, xs[-1]] == pytest.approx(0.5)
    assert 0.5 < curv[row, xs[0]] <= 1.0
    assert not cov[0].any()
    img, cov2 = bm.dilate(wear, cov, 3)
    assert cov2.sum() > cov.sum()
    assert img[row, xs[0] - 2] == pytest.approx(wear[row, xs[0]], abs=0.05)


def test_uv_charts_are_discs():
    models.reset_scene()
    o = models.sphere(seg=48, rings=24)
    tm, _ = bb.mesh_to_trimesh(o)
    lab = uc.segment_uv_charts(tm, faces_per_chart=60)
    assert (lab >= 0).all()
    k = lab.max() + 1
    assert 4 <= k < tm.n_tris / 10
    for c in range(k):
        assert uc._chart_is_disc(tm.tris, np.flatnonzero(lab == c))


def test_uv_creation_and_stats():
    models.reset_scene()
    o = models.sphere(seg=48, rings=24)
    methods = ["CHARTS", "SMART"] + (["XATLAS"] if bk.xatlas_available() else [])
    for m in methods:
        while o.data.uv_layers:
            o.data.uv_layers.remove(o.data.uv_layers[0])
        st = bk.create_uvs(bpy.context, o, m, 512)
        assert st["method"] == m
        assert st["islands"] >= 1
        assert 0.2 < st["coverage"] <= 1.0
        assert st["flipped_share"] < 0.01
    # the charts on a sphere are larger than Smart UV Project's islands
    assert o.data.uv_layers.active.name == bk.UV_NAME


def test_bake_restores_scene_and_keeps_original(tmp_path):
    models.reset_scene()
    high = models.cube_sharp(cuts=12, noise=0.004)
    other = models.sphere(seg=16, rings=8)  # overlapping object that must not occlude the bake
    other.hide_render = False
    tm, _ = bb.mesh_to_trimesh(high)
    me = bb.trimesh_to_mesh(_cube_tm_scaled(tm), "low")
    low = bpy.data.objects.new("low", me)
    bpy.context.scene.collection.objects.link(low)
    low.matrix_world = high.matrix_world.copy()
    co_before = np.array([v.co[:] for v in high.data.vertices])
    engine = bpy.context.scene.render.engine
    n_obj = len(bpy.data.objects)
    s = bk.BakeSettings(resolution=128, ao_samples=8, output_dir=str(tmp_path), base_name="t", margin_px=2)
    rep = ma.run(bk.bake(bpy.context, low, tm, s))
    for name in bk.MAP_NAMES:
        assert os.path.getsize(rep["files"][name]) > 100
    # flat-ish noisy cube faces: normal map near (0.5, 0.5, 1) on average
    n = rep["mean"]["normal"]
    assert abs(n[0] - 0.5) < 0.1 and abs(n[1] - 0.5) < 0.1 and n[2] > 0.8
    assert rep["feature_edges_convex"] == 12
    assert 0.0 < rep["mean"]["edge_wear"][0] < 0.5
    assert rep["uv"]["created"]
    # scene restored, temporary objects gone, original unchanged
    assert bpy.context.scene.render.engine == engine
    assert len(bpy.data.objects) == n_obj
    assert not other.hide_render and not low.hide_render
    assert low.visible_shadow and low.visible_diffuse
    assert np.allclose(np.array([v.co[:] for v in high.data.vertices]), co_before)
    assert low.data.materials[0].name == "SR_Bake_t"


def _cube_tm_scaled(tm):
    """A 12-triangle cube matching the bounds of ``tm`` (stands in for a result)."""
    lo, hi = (np.asarray(x, dtype=np.float64) for x in tm.bbox())
    c = (lo + hi) / 2
    h = (hi - lo) / 2
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype=np.float64) * h + c
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    t = []
    for a, b, cc, d in q:
        t += [(a, b, cc), (a, cc, d)]
    return md.TriMesh(v, np.array(t))


def test_wear_chain_filter_drops_short_creases():
    # a long convex fold plus one isolated short crease
    v = np.array([[0, 0, 0], [4, 0, 0], [0, 1, 1], [4, 1, 1], [0, 2, 0], [4, 2, 0],
                  [10, 0, 0], [10.2, 0, 0], [10.1, 0.2, 0.2], [10.1, -0.2, 0.2]], dtype=float)
    t = np.array([[0, 1, 3], [0, 3, 2], [2, 3, 5], [2, 5, 4], [6, 7, 8], [7, 6, 9]])
    e_all, _ = bm.feature_edges(v, t, 30.0, 60.0)
    e_long, s_long = bm.feature_edges(v, t, 30.0, 60.0, min_chain_length=1.0)
    ridge = {tuple(sorted(x)) for x in e_long.tolist() if s_long[e_long.tolist().index(x)] > 0}
    assert (2, 3) in ridge
    assert any({a, b} == {6, 7} for a, b in e_all.tolist())
    assert not any({a, b} == {6, 7} for a, b in e_long.tolist())
