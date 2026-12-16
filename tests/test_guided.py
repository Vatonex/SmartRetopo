"""Tests of Guided Retopology (needs bpy). The interactive Surface Draw modal
operator cannot run in background mode; its stroke pipeline is tested through
``smart_retopo.guided_add_stroke`` with the same processing."""

import json
import math
import sys

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from conftest import load_core  # noqa: E402

load_core()
import models  # noqa: E402
from smart_retopo.core.mesh_data import TriMesh  # noqa: E402
from smart_retopo.core.thin_geometry import build_bvh  # noqa: E402
from smart_retopo.guided import core as gc  # noqa: E402


def _circle(n, r=1.0, z=0.0, start=0.0, reverse=False):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False) + start
    if reverse:
        t = t[::-1]
    return np.stack([r * np.cos(t), r * np.sin(t), np.full(n, z)], 1)


def _sphere_snap(radius=1.0):
    models.reset_scene()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=radius)
    o = bpy.context.active_object
    from smart_retopo.backends import blender_backend as bb

    tm, _ = bb.mesh_to_trimesh(o)
    return gc.SurfaceSnap(build_bvh(tm))


# ------------------------------------------------------------------ core
def test_resample_and_close():
    t = np.linspace(0, 2 * np.pi, 200)
    raw = np.stack([np.cos(t), np.sin(t), np.zeros_like(t)], 1)
    p, closed = gc.process_stroke(raw, None, count=16, close_distance=0.05)
    assert closed and len(p) == 16
    seg = np.linalg.norm(np.diff(np.vstack([p, p[:1]]), axis=0), axis=1)
    assert seg.std() / seg.mean() < 0.05            # uniform spacing
    line = np.stack([np.linspace(0, 1, 50), np.zeros(50), np.zeros(50)], 1)
    q, closed = gc.process_stroke(line, None, edge_length=0.1)
    assert not closed and len(q) == 11
    assert np.allclose(q[0], line[0]) and np.allclose(q[-1], line[-1])
    # adaptive spacing puts more points near the bend of an L-shaped stroke
    lshape = np.vstack([np.stack([np.linspace(0, 1, 50), np.zeros(50), np.zeros(50)], 1),
                        np.stack([np.ones(50), np.linspace(0, 1, 50), np.zeros(50)], 1)[1:]])
    qa = gc.resample_polyline(lshape, 21, adaptive=1.0)
    near = np.linalg.norm(qa - [1, 0, 0], axis=1) < 0.25
    qu = gc.resample_polyline(lshape, 21)
    assert near.sum() > (np.linalg.norm(qu - [1, 0, 0], axis=1) < 0.25).sum()


def test_bridge_aligns_twisted_and_reversed_loops():
    a = _circle(12, z=0.0)
    for start, rev in ((0.0, False), (2.1, False), (0.9, True)):
        b = _circle(12, z=1.0, start=start, reverse=rev)
        new, faces, order = gc.bridge_chains(a, b, closed=True)
        assert len(faces) == 12 and len(new) == 0
        bo = b[order]
        # every rung (a[i] -> b[order[i]]) is nearly vertical: no twist
        d = np.linalg.norm((bo - a)[:, :2], axis=1)
        assert d.max() < 0.6, (start, rev, d.max())


def test_bridge_rows_and_unequal_counts():
    snap = _sphere_snap()
    a = snap.snap(_circle(16, r=0.9, z=-0.3))
    b = snap.snap(_circle(16, r=0.9, z=0.3))
    new, faces, _o = gc.bridge_chains(a, b, True, rows=2, snap=snap)
    assert len(new) == 32 and len(faces) == 48
    assert np.allclose(np.linalg.norm(new, axis=1), 1.0, atol=0.01)   # rows lie on the sphere
    c = _circle(10, r=0.9, z=0.3)
    _n, faces2, _o = gc.bridge_chains(a, c, True)
    used_a = {i for f in faces2 for i in f if i < 16}
    used_c = {i - 16 for f in faces2 for i in f if i >= 16}
    assert used_a == set(range(16)) and used_c == set(range(10))
    assert all(len(f) in (3, 4) for f in faces2)


def test_patch_fill_square_grid_and_odd_loop():
    # square boundary 4 x 4 edges on the plane z = 0
    side = np.linspace(0, 1, 5)[:-1]
    loop = np.vstack([np.stack([side, np.zeros(4), np.zeros(4)], 1),
                      np.stack([np.ones(4), side, np.zeros(4)], 1),
                      np.stack([1 - side, np.ones(4), np.zeros(4)], 1),
                      np.stack([np.zeros(4), 1 - side, np.zeros(4)], 1)])
    new, faces, info = gc.fill_loop(loop, None, relax_iterations=0)
    assert info["type"] == "grid 4 x 4" and len(faces) == 16 and len(new) == 9
    assert np.allclose(new[:, 2], 0.0)
    assert sorted(np.round(new[:, 0], 6).tolist()) == sorted([0.25, 0.5, 0.75] * 3)
    # each boundary vertex is used, interior vertices have 4 faces each
    use = np.bincount(np.array(faces).ravel(), minlength=25)
    assert (use[16:] == 4).all() and (use[:16] >= 1).all()
    new2, faces2, info2 = gc.fill_loop(loop[:-1], None)
    assert new2 is None and info2["type"] == "none"
    assert info["variants"] >= 1


def test_patch_fill_on_sphere_projects_inner_points():
    snap = _sphere_snap()
    loop = snap.snap(_circle(16, r=0.6, z=0.8))
    new, faces, info = gc.fill_loop(loop, snap, relax_iterations=3)
    assert info["type"].startswith("grid")
    assert np.allclose(np.linalg.norm(new, axis=1), 1.0, atol=0.01)
    assert all(len(f) == 4 for f in faces)


def test_relax_keeps_fixed_points_and_surface():
    snap = _sphere_snap()
    pts = snap.snap(np.random.default_rng(0).normal(size=(30, 3)))
    edges = [(i, (i + 1) % 30) for i in range(30)]
    fixed = np.zeros(30, dtype=bool)
    fixed[::5] = True
    q = gc.relax(pts, edges, fixed, 5, snap)
    assert np.allclose(q[fixed], pts[fixed])
    assert np.allclose(np.linalg.norm(q, axis=1), 1.0, atol=0.01)


# ------------------------------------------------------------- add-on (e2e)
from test_addon_e2e import addon  # noqa: E402,F401


def _guided_ops_module():
    for name, mod in sys.modules.items():
        if name.startswith("bl_ext") and name.endswith("smart_retopo.guided.operators"):
            return mod
    raise AssertionError("guided operators not loaded")


def _ring_world(obj, n, z, r):
    t = np.linspace(0, 2 * np.pi, 3 * n, endpoint=False)
    pts = np.stack([r * np.cos(t), r * np.sin(t), np.full_like(t, z)], 1)
    mw = np.array(obj.matrix_world)
    return (pts @ mw[:3, :3].T + mw[:3, 3]).tolist()


def test_guided_workflow_on_cylinder_like_part(addon):  # noqa: F811
    models.reset_scene()
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=2.0, location=(0.3, -0.2, 1.0))
    src = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=8)
    bpy.ops.object.mode_set(mode="OBJECT")
    co_before = np.array([v.co[:] for v in src.data.vertices])
    g = bpy.context.scene.smart_retopo_guided
    g.vertex_count = 16
    g.surface_offset = 0.0
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    tgt = bpy.context.active_object
    assert tgt is not src and bpy.context.mode == "EDIT_MESH"
    # two loops around the cylinder, drawn as surface points
    for z in (-0.6, 0.4):
        pts = _ring_world(src, 16, z, 0.5)
        assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(pts), mode="LOOP")
    bpy.ops.mesh.select_all(action="SELECT")
    g.bridge_rows = 3
    assert "FINISHED" in bpy.ops.smart_retopo.guided_bridge()
    bpy.ops.object.mode_set(mode="OBJECT")
    me = tgt.data
    assert len(me.polygons) == 16 * 4 and all(len(p.vertices) == 4 for p in me.polygons)
    co = np.array([v.co[:] for v in me.vertices])
    r = np.linalg.norm(co[:, :2], axis=1)
    assert np.allclose(r, 0.5, atol=0.01)                     # on the cylinder surface
    # faces point outwards (away from the axis)
    for p in me.polygons:
        c = np.array(p.center[:])
        assert np.dot(np.array(p.normal[:2]), c[:2]) > 0
    # cap: top loop + fill
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    t = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    mw = np.array(src.matrix_world)
    cap = np.stack([0.35 * np.cos(t), 0.35 * np.sin(t), np.full_like(t, 1.0)], 1) @ mw[:3, :3].T + mw[:3, 3]
    assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(cap.tolist()), mode="LOOP")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_fill()
    bpy.ops.object.mode_set(mode="OBJECT")
    assert len(me.polygons) == 64 + 16
    # relax / project / pin / resample / erase work and keep the topology valid
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    co_all = np.array([v.co[:] for v in me.vertices])
    bpy.ops.object.mode_set(mode="EDIT")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_pin(action="PIN")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_relax()
    bpy.ops.object.mode_set(mode="OBJECT")
    assert np.array_equal(np.array([v.co[:] for v in me.vertices]), co_all)   # all pinned: nothing moves
    bpy.ops.object.mode_set(mode="EDIT")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_pin(action="UNPIN")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_relax()
    assert "FINISHED" in bpy.ops.smart_retopo.guided_project()
    assert "FINISHED" in bpy.ops.smart_retopo.guided_finish()
    co2 = np.array([v.co[:] for v in me.vertices])
    assert len(co2) == len(co_all)
    # the source is untouched
    assert np.array_equal(np.array([v.co[:] for v in src.data.vertices]), co_before)
    # open edge stroke + resample, then erase it
    bpy.ops.object.mode_set(mode="EDIT")
    line = (np.stack([np.full(20, 0.5), np.zeros(20), np.linspace(-0.9, -0.7, 20)], 1) @ mw[:3, :3].T
            + mw[:3, 3]).tolist()
    n_before = len(me.vertices)
    assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(line), mode="EDGE")
    g.vertex_count = 5
    assert "FINISHED" in bpy.ops.smart_retopo.guided_resample()
    bpy.ops.object.mode_set(mode="OBJECT")
    assert len(me.vertices) == n_before + 5
    bpy.ops.object.mode_set(mode="EDIT")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_erase()
    bpy.ops.object.mode_set(mode="OBJECT")
    assert len(me.vertices) == n_before


def test_guide_types_and_odd_fill_fallback(addon):  # noqa: F811
    models.reset_scene()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0)
    src = bpy.context.active_object
    g = bpy.context.scene.smart_retopo_guided
    g.surface_offset = 0.0
    g.guide_type = "HARD"
    g.vertex_count = 15
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    tgt = bpy.context.active_object
    pts = _ring_world(src, 15, 0.7, math.sqrt(1 - 0.49))
    assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(pts), mode="LOOP")
    assert "FINISHED" in bpy.ops.smart_retopo.guided_fill()   # 15 vertices: triangle/quad fallback
    bpy.ops.object.mode_set(mode="OBJECT")
    gt = np.zeros(len(tgt.data.edges), dtype=np.int32)
    tgt.data.attributes["SR_GuideType"].data.foreach_get("value", gt)
    assert (gt == 1).sum() == 15
    assert len(tgt.data.polygons) > 0
    g.guide_type = "GEOMETRY"
    g.vertex_count = 12


def test_existing_panels_unchanged_and_guided_panel_draws(addon):  # noqa: F811
    import types

    import test_ui

    models.reset_scene()
    o = models.sphere()
    bpy.context.view_layer.objects.active = o
    log = test_ui._draw_all()                      # the existing SmartRetopo tab
    names = {n for k, n in log if k == "op"}
    for op in ("smart_retopo.analyze", "smart_retopo.optimize", "smart_retopo.compare", "smart_retopo.bake",
               "smart_retopo.export_fbx", "smart_retopo.segment"):
        assert op in names
    assert not any(n.startswith("smart_retopo.guided") for n in names)   # guided tools live in their own tab
    gui = next(m for n, m in sys.modules.items() if n.startswith("bl_ext") and n.endswith("smart_retopo.guided.ui"))

    def draw_guided():
        glog = []
        for cls in gui.classes:
            if hasattr(cls, "poll") and not cls.poll(bpy.context):
                continue
            cls.draw(types.SimpleNamespace(layout=test_ui.FakeLayout(glog)), bpy.context)
        return {n for k, n in glog if k == "op"}

    assert "smart_retopo.guided_start" in draw_guided()
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    ops = draw_guided()
    for op in ("smart_retopo.guided_draw", "smart_retopo.guided_bridge", "smart_retopo.guided_fill",
               "smart_retopo.guided_relax", "smart_retopo.guided_erase", "smart_retopo.guided_pin",
               "smart_retopo.guided_finish"):
        assert op in ops
    bpy.ops.object.mode_set(mode="OBJECT")
