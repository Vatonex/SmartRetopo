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


# ------------------------------------------------------- 2nd step: more tools
def test_contour_strip_grab_core():
    snap = _sphere_snap()
    from smart_retopo.backends import blender_backend as bb

    models.reset_scene()
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=2.0)
    tm, _ = bb.mesh_to_trimesh(bpy.context.active_object)
    csnap = gc.SurfaceSnap(build_bvh(tm))
    pts, closed = gc.contour_loop(tm.verts, tm.tris, [[-0.7, 0, 0.3], [0.7, 0, 0.35]], [0, -1, 0], 20, snap=csnap)
    assert closed and len(pts) == 20
    assert np.allclose(np.linalg.norm(pts[:, :2], axis=1), 0.5, atol=0.005)
    c = gc.resample_polyline(np.array([[0.5, 0, -0.5], [0.5, 0, 0.5]]), 6)
    P, F = gc.strip_from_stroke(c, 0.2, 2, csnap)
    assert P.shape == (18, 3) and len(F) == 10
    w = gc.grab_weights(np.array([[0, 0, 0], [0.5, 0, 0], [2, 0, 0.0]]), 0, 1.0)
    assert w[0] == 1.0 and 0 < w[1] < 1 and w[2] == 0.0
    m, ok = gc.mirror_points(np.array([[0.6, 0.0, 0.8]]) / np.linalg.norm([0.6, 0, 0.8]), 0, snap, 0.01)
    assert ok and m[0][0] < 0


def test_contour_strip_mirror_operators(addon):  # noqa: F811
    models.reset_scene()
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=2.0)
    src = bpy.context.active_object
    g = bpy.context.scene.smart_retopo_guided
    g.surface_offset = 0.0
    g.vertex_count = 16
    g.mirror_axis = "NONE"
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    tgt = bpy.context.active_object
    # contour across the cylinder, seen from the front (view along +Y)
    assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(
        points=json.dumps([[-0.7, 0, 0.3], [0.7, 0, 0.3]]), view_dir=json.dumps([0, 1, 0]), mode="CONTOUR")
    bpy.ops.object.mode_set(mode="OBJECT")
    assert len(tgt.data.vertices) == 16 and len(tgt.data.edges) == 16
    bpy.ops.object.mode_set(mode="EDIT")
    # strip along the side, mirrored across X
    g.mirror_axis = "X"
    g.vertex_count = 6
    g.strip_across = 2
    line = [[0.5, 0, -0.8 + 0.1 * i] for i in range(8)]
    assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(line), mode="STRIP")
    bpy.ops.object.mode_set(mode="OBJECT")
    me = tgt.data
    assert len(me.polygons) == 2 * 10
    xs = np.array([p.center[0] for p in me.polygons])
    assert (xs > 0.3).sum() == 10 and (xs < -0.3).sum() == 10       # the strip and its mirror
    co = np.array([v.co[:] for v in me.vertices])
    assert np.allclose(np.linalg.norm(co[:, :2], axis=1), 0.5, atol=0.01)
    g.mirror_axis = "NONE"
    g.vertex_count = 12
    g.strip_across = 1


def test_mirror_skipped_on_asymmetric_model(addon):  # noqa: F811
    models.reset_scene()
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(0, 0, 0))
    a = bpy.context.active_object
    bpy.ops.mesh.primitive_cube_add(size=0.6, location=(1.2, 0, 0))   # a lump on +X only
    b = bpy.context.active_object
    a.select_set(True)
    bpy.context.view_layer.objects.active = a
    bpy.ops.object.join()
    src = bpy.context.active_object
    g = bpy.context.scene.smart_retopo_guided
    g.mirror_axis = "X"
    g.surface_offset = 0.0
    g.vertex_count = 5
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    tgt = bpy.context.active_object
    line = [[1.5, -0.2, z] for z in np.linspace(-0.2, 0.2, 10)]     # on the lump's outer face
    bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(line), mode="EDGE")
    bpy.ops.object.mode_set(mode="OBJECT")
    assert len(tgt.data.vertices) == 5                               # no forced mirror copy
    g.mirror_axis = "NONE"
    g.vertex_count = 12


def test_local_retopology_on_automatic_result(addon):  # noqa: F811
    import bmesh

    models.reset_scene()
    src = models.ai_creature(voxel=0.04)          # closed, manifold surface
    bpy.context.view_layer.objects.active = src
    s = bpy.context.scene.smart_retopo
    s.mode = "SMART_REDUCTION"
    s.use_validation = False
    s.use_segments = False
    s.topology = "TRIS"
    s.target_tris = 800
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    res = bpy.context.active_object
    me = res.data
    n_faces = len(me.polygons)
    bm0 = bmesh.new()
    bm0.from_mesh(me)
    nm_before = sum(1 for e in bm0.edges if not e.is_manifold)
    bm0.free()
    co_before = np.array([v.co[:] for v in me.vertices])
    # select a compact patch of faces around the top of the model
    zc = np.array([p.center[2] for p in me.polygons])
    sel = zc > np.percentile(zc, 90)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.object.mode_set(mode="OBJECT")
    vsel = np.zeros(len(me.vertices), dtype=bool)
    for i in np.flatnonzero(sel):
        vsel[list(me.polygons[i].vertices)] = True
    me.vertices.foreach_set("select", vsel)
    ev = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    me.edges.foreach_set("select", vsel[ev[:, 0]] & vsel[ev[:, 1]])
    me.polygons.foreach_set("select", sel)
    keep_far = np.array([v.co[2] for v in me.vertices]) < np.percentile(zc, 70)
    bpy.ops.object.mode_set(mode="EDIT")
    r = bpy.ops.smart_retopo.guided_local()
    assert "FINISHED" in r
    bpy.ops.object.mode_set(mode="OBJECT")
    bm = bmesh.new()
    bm.from_mesh(me)
    assert nm_before == 0
    assert sum(1 for e in bm.edges if not e.is_manifold) == 0   # no holes, no non-manifold edges
    bm.free()
    co_after = np.array([v.co[:] for v in me.vertices])
    # vertices far from the region are untouched (same coordinates still present)
    far = co_before[keep_far]
    from mathutils.kdtree import KDTree

    kd = KDTree(len(co_after))
    for i, c in enumerate(co_after):
        kd.insert(c, i)
    kd.balance()
    assert max(kd.find(c)[2] for c in far) < 1e-9
    lt = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    assert (lt == 4).sum() > 0                    # the rebuilt region contains quads
    assert len(me.polygons) < n_faces             # 10 % of triangles replaced by fewer quads
    s.target_tris = 5000


def test_toolbar_tools_registered(addon):  # noqa: F811
    from bl_ui.space_toolsystem_common import ToolSelectPanelHelper

    cls = ToolSelectPanelHelper._tool_class_from_space_type("VIEW_3D")
    ids = set()
    for item in cls._tools.get("EDIT_MESH", ()):
        group = (item,) if hasattr(item, "idname") or item is None else item   # ToolDef or a group of them
        for t in group:
            if t is not None and hasattr(t, "idname"):
                ids.add(t.idname)
    for tid in ("smart_retopo.tool_draw", "smart_retopo.tool_loop", "smart_retopo.tool_contour",
                "smart_retopo.tool_strip", "smart_retopo.tool_grab", "smart_retopo.tool_relax"):
        assert tid in ids


# ------------------------------------------- guides in the automatic workflow
def _creature_ring(tm, o, z_world=0.55, scale=1.02, n=200):
    from smart_retopo.core.thin_geometry import build_bvh as _bvh

    mw = np.array(o.matrix_world)
    t = np.linspace(0, 2 * np.pi, n)
    ring_w = np.stack([0.6 * np.cos(t) * scale, 0.45 * np.sin(t) * scale, np.full_like(t, z_world)], 1)
    ring = (ring_w - mw[:3, 3]) @ np.linalg.inv(mw[:3, :3]).T
    return gc.SurfaceSnap(_bvh(tm)).snap(ring)


def test_hard_guides_are_followed_by_smart_reduction_and_rebuild():
    from smart_retopo.backends import blender_backend as bb
    from smart_retopo.core import guides as gd
    from smart_retopo.core import mesh_analysis as ma
    from smart_retopo.core import optimization_loop as ol
    from smart_retopo.core import remeshing as rm

    models.reset_scene()
    o = models.ai_creature(voxel=0.03)
    tm, _ = bb.mesh_to_trimesh(o)
    ring = _creature_ring(tm, o)
    assert ol.OptimizeSettings().guides is None          # default: no guides, unchanged pipeline
    res = {}
    for mode in ("smart", "rebuild"):
        for use in (False, True):
            s = ol.OptimizeSettings()
            s.simplify.target_tris = 1500
            s.quality.enabled = False
            if mode == "rebuild":
                s.rebuild = rm.RemeshSettings(target_tris=1500)
            if use:
                s.guides = gd.Guides(hard=[ring])
            r = ma.run(ol.optimize(tm, s))
            el = float(r.mesh.edge_lengths().mean())
            res[(mode, use)] = gd.guide_adherence(r.mesh, [ring], 0.25 * el)["mean"]
            if use:
                assert r.guides is not None and r.guides["guide_edges"] > 0
    # measured: Smart Reduction about 6x closer, Rebuild about 25 % closer
    assert res[("smart", True)] < 0.4 * res[("smart", False)]
    assert res[("rebuild", True)] < res[("rebuild", False)]


def test_density_guide_adds_triangles_nearby():
    from smart_retopo.backends import blender_backend as bb
    from smart_retopo.core import guides as gd
    from smart_retopo.core import mesh_analysis as ma
    from smart_retopo.core import optimization_loop as ol
    from smart_retopo.core import remeshing as rm

    models.reset_scene()
    o = models.ai_creature(voxel=0.03)
    tm, _ = bb.mesh_to_trimesh(o)
    ring = _creature_ring(tm, o)
    counts = []
    for factor in (1.0, 3.0):
        s = ol.OptimizeSettings()
        s.simplify.target_tris = 1500
        s.quality.enabled = False
        s.rebuild = rm.RemeshSettings(target_tris=1500)
        s.guides = gd.Guides(density=[ring], density_factor=factor, density_radius=0.05)
        r = ma.run(ol.optimize(tm, s))
        near = gd.density_multiplier(r.mesh.face_centers(), [ring], 0.05 * tm.bbox_diagonal(), 2.0) > 1.5
        counts.append(int(near.sum()))
    assert counts[1] > counts[0]


def test_guides_in_optimize_operator_are_opt_in(addon):  # noqa: F811
    models.reset_scene()
    o = models.ai_creature(voxel=0.04)
    bpy.context.view_layer.objects.active = o
    s = bpy.context.scene.smart_retopo
    s.mode = "SMART_REDUCTION"
    s.use_validation = False
    s.use_segments = False
    s.topology = "TRIS"
    s.target_tris = 1200
    g = bpy.context.scene.smart_retopo_guided
    g.surface_offset = 0.0
    g.vertex_count = 24
    g.guide_type = "HARD"
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    from smart_retopo.backends import blender_backend as bb

    tm, _ = bb.mesh_to_trimesh(o)
    ring = _creature_ring(tm, o)
    mw = np.array(o.matrix_world)
    world = (ring @ mw[:3, :3].T + mw[:3, 3]).tolist()
    assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(world), mode="LOOP")
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    g.use_guides_in_auto = False
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    rep_off = json.loads(bpy.context.active_object["smart_retopo_report"])
    assert rep_off["guides"] is None                    # off by default: automatic workflow unchanged
    bpy.context.view_layer.objects.active = o
    g.use_guides_in_auto = True
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    rep_on = json.loads(bpy.context.active_object["smart_retopo_report"])
    assert rep_on["guides"]["guide_edges"] > 0 and rep_on["guides"]["hard_mean_distance_pct"] < 0.5
    g.use_guides_in_auto = False
    g.guide_type = "GEOMETRY"
    g.vertex_count = 12
    s.target_tris = 5000


def test_hybrid_keeps_manual_patch_and_joins(addon):  # noqa: F811
    models.reset_scene()
    o = models.ai_creature(voxel=0.04)
    bpy.context.view_layer.objects.active = o
    s = bpy.context.scene.smart_retopo
    s.n_views = 12
    s.validation_resolution = 64
    g = bpy.context.scene.smart_retopo_guided
    g.surface_offset = 0.0
    g.vertex_count = 16
    g.guide_type = "GEOMETRY"
    g.hybrid_target = 1200
    assert "FINISHED" in bpy.ops.smart_retopo.guided_start()
    tgt = bpy.context.active_object
    from smart_retopo.backends import blender_backend as bb

    tm, _ = bb.mesh_to_trimesh(o)
    mw = np.array(o.matrix_world)
    for zw in (0.45, 0.7):     # two rings on the body, bridged into a manual band
        ring = _creature_ring(tm, o, z_world=zw, scale=1.02, n=120)
        world = (ring @ mw[:3, :3].T + mw[:3, 3]).tolist()
        assert "FINISHED" in bpy.ops.smart_retopo.guided_add_stroke(points=json.dumps(world), mode="LOOP")
    bpy.ops.mesh.select_all(action="SELECT")
    g.bridge_rows = 2
    assert "FINISHED" in bpy.ops.smart_retopo.guided_bridge()
    bpy.ops.object.mode_set(mode="OBJECT")
    manual = np.array([v.co[:] for v in tgt.data.vertices])
    n_manual = len(tgt.data.polygons)
    assert "FINISHED" in bpy.ops.smart_retopo.guided_hybrid()
    hyb = bpy.context.active_object
    info = json.loads(hyb["smart_retopo_hybrid"])
    st = info["stats"]
    assert st["manual_faces"] == n_manual and st["stitched"] == st["manual_borders"] == 2
    assert st["nonmanifold_edges"] == 0
    assert st["boundary_edges"] == 0                     # closed: no holes at the joins
    # the manual vertices are contained unchanged
    hv = np.array([v.co[:] for v in hyb.data.vertices])
    from mathutils.kdtree import KDTree

    kd = KDTree(len(hv))
    for i, c in enumerate(hv):
        kd.insert(c, i)
    kd.balance()
    assert max(kd.find(c)[2] for c in manual) < 1e-6
    assert info["metrics"]["silhouette_iou_min"] > 0.9
    g.bridge_rows = 0
    g.vertex_count = 12
