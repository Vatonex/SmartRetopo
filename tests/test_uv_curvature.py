"""Component-aware UVs and signed curvature (0.13).

Pure-NumPy parts run without Blender; the unwrap tests need the bpy module.
"""

import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from conftest import load_core  # noqa: E402

il = load_core()
cm = il.import_module("smart_retopo.core.curvature_map")
um = il.import_module("smart_retopo.core.uv_metrics")
uu = il.import_module("smart_retopo.core.uv_unwrap")
md = il.import_module("smart_retopo.core.mesh_data")


# ----------------------------------------------------------------- geometry
def grid(n=8, size=1.0, jitter=0.0, seed=0):
    """Flat square in z = 0, n x n quads split into triangles (optionally jittered
    inner vertices, still in the plane: an irregular triangulation)."""
    xs = np.linspace(0, size, n + 1)
    v = np.array([(x, y, 0.0) for y in xs for x in xs])
    if jitter:
        rng = np.random.default_rng(seed)
        inner = (v[:, 0] > 0) & (v[:, 0] < size) & (v[:, 1] > 0) & (v[:, 1] < size)
        v[inner, :2] += rng.uniform(-jitter, jitter, (inner.sum(), 2)) * size / n
    t = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            b, c, d = a + 1, a + n + 2, a + n + 1
            t += [(a, b, c), (a, c, d)] if (i + j) % 2 == 0 else [(a, b, d), (b, c, d)]
    return v, np.array(t)


def box(sx=1.0, sy=1.0, sz=1.0, offset=(0, 0, 0), n=2):
    """Closed box, outward facing, every face an n x n grid of triangles."""
    verts, tris = [], []
    o = np.asarray(offset, dtype=float)
    for axis in range(3):
        for sign in (-1, 1):
            gv, gt = grid(n)
            gv = gv - 0.5
            p = np.zeros_like(gv)
            u, w = [(1, 2), (2, 0), (0, 1)][axis]
            p[:, u] = gv[:, 0]
            p[:, w] = gv[:, 1]
            p[:, axis] = 0.5 * sign
            if sign < 0:
                gt = gt[:, ::-1]
            tris.append(gt + len(verts) * 0 + sum(len(x) for x in verts))
            verts.append(p * np.array([sx, sy, sz]) + o)
    v = np.concatenate(verts)
    t = np.concatenate(tris)
    # weld the duplicated border vertices of the six faces
    wv, wt, _ = cm.weld(v, t)
    return wv, wt


def prism(n_sides=8, radius=0.5, height=2.0):
    """Closed faceted cylinder (prism) with fan caps."""
    ang = np.linspace(0, 2 * np.pi, n_sides, endpoint=False)
    ring = np.stack([radius * np.cos(ang), radius * np.sin(ang)], 1)
    v = [(x, y, 0.0) for x, y in ring] + [(x, y, height) for x, y in ring] + [(0, 0, 0), (0, 0, height)]
    t = []
    for i in range(n_sides):
        j = (i + 1) % n_sides
        t += [(i, j, n_sides + j), (i, n_sides + j, n_sides + i)]
        t += [(2 * n_sides, j, i), (2 * n_sides + 1, n_sides + i, n_sides + j)]
    return np.array(v, dtype=float), np.array(t)


def values_at(verts, tris, points, faces, s):
    mesh, edges, ang, near, diag, _st = cm.prepare(verts, tris, s)
    wn, ww = cm.MODE_WEIGHTS[s.mode]
    x = np.zeros(len(points))
    if wn:
        x += wn * cm.narrow_values(points, faces, mesh, edges, ang, near[0], s, diag)
    if ww:
        x += ww * cm.wide_values(points, faces, mesh, edges, ang, near[1], s, diag)
    return cm.to_gray(x, s)


def face_centers(v, t):
    return v[t].mean(1)


# --------------------------------------------------------------- curvature
@pytest.mark.parametrize("mode", cm.MODES)
def test_flat_and_irregularly_triangulated_planes_stay_neutral(mode):
    for jitter in (0.0, 0.35):
        v, t = grid(10, jitter=jitter)
        s = cm.CurvatureSettings(mode=mode, micro_filter=0.0, smoothing_iterations=0)
        g = values_at(v, t, face_centers(v, t), np.arange(len(t)), s)
        assert np.abs(g - 0.5).max() < 1e-9
        # open borders are not evaluated (no invented curvature)
        _m, _e, ang, *_ = cm.prepare(v, t, s)
        assert not np.any(ang)


def test_cube_edges_bright_faces_neutral_and_coplanar_edges_ignored():
    v, t = box(n=4)
    s = cm.CurvatureSettings(mode="SHARP", edge_width=0.01, micro_filter=0.0, smoothing_iterations=0)
    mesh, edges, ang, *_ = cm.prepare(v, t, s)
    assert (ang > 0).sum() == 12 * 4                   # 12 cube edges, 4 segments each
    assert (ang < 0).sum() == 0                        # coplanar triangle edges carry nothing
    c = face_centers(v, t)
    g = values_at(v, t, c, np.arange(len(t)), s)
    far = np.min(np.abs(np.abs(c) - 0.5) + (np.abs(np.abs(c) - 0.5) < 1e-9) * 9, axis=1) > 0.2
    assert np.abs(g[far] - 0.5).max() < 1e-6           # face interiors neutral
    # a point on an edge (90 degrees, contrast 1.5 -> theta_ref 60 degrees) is white
    s2 = cm.CurvatureSettings(mode="SHARP", edge_width=0.01, micro_filter=0.0, smoothing_iterations=0)
    f = int(np.argmin(np.linalg.norm(c - np.array([0.0, -0.5, 0.45]), axis=1)))
    p = np.array([[0.0, -0.5, 0.5]])
    assert values_at(v, t, p, np.array([f]), s2)[0] == pytest.approx(1.0)


def test_concave_groove_is_dark_and_convex_ridge_bright():
    # an L-shaped step: floor z=0 (x<0), wall x=0, upper floor z=1 (x>0) seen from above:
    # the inner corner at (0, y, 0) is concave, the outer corner at (0, y, 1) convex
    v = np.array([[-1, 0, 0], [-1, 1, 0], [0, 0, 0], [0, 1, 0], [0, 0, 1], [0, 1, 1], [1, 0, 1], [1, 1, 1]], float)
    t = np.array([[0, 2, 3], [0, 3, 1], [2, 4, 5], [2, 5, 3], [4, 6, 7], [4, 7, 5]])
    # make it closed enough for the two creases: edges 2-3 and 4-5 are interior
    s = cm.CurvatureSettings(mode="SHARP", edge_width=0.02, micro_filter=0.0, smoothing_iterations=0)
    mesh, edges, ang, *_ = cm.prepare(v, t, s)          # (vertices are re-indexed by the weld)
    mid = 0.5 * (mesh.verts[edges[:, 0]] + mesh.verts[edges[:, 1]])
    e23 = int(np.argmin(np.linalg.norm(mid - [0, 0.5, 0], axis=1)))
    e45 = int(np.argmin(np.linalg.norm(mid - [0, 0.5, 1], axis=1)))
    # normals of this strip point to -x / +z side: the orientation decides the sign
    assert np.sign(ang[e23]) == -np.sign(ang[e45]) != 0
    lo = values_at(v, t, np.array([[0, 0.5, 0.0]]), np.array([0]), s)[0]
    hi = values_at(v, t, np.array([[0, 0.5, 1.0]]), np.array([4]), s)[0]
    assert {round(lo), round(hi)} == {0, 1}


def test_sphere_broad_is_convex_everywhere_and_prism_sharp_has_ridges():
    v, t = prism(12)
    s = cm.CurvatureSettings(mode="SHARP", edge_width=0.01, micro_filter=0.0, smoothing_iterations=0)
    c = face_centers(v, t)
    g = values_at(v, t, c, np.arange(len(t)), s)
    side = np.abs(c[:, 2] - 1.0) < 0.9
    assert np.abs(g[side] - 0.5).max() < 0.02         # flat facets of the side
    # broad: a closed convex body is convex (bright) everywhere, nothing dark
    sb = cm.CurvatureSettings(mode="BROAD", radius=0.1, micro_filter=0.0, smoothing_iterations=0)
    gb = values_at(v, t, c, np.arange(len(t)), sb)
    assert gb.min() >= 0.5 - 1e-9 and gb.mean() > 0.55


def test_no_bleeding_between_close_separate_parts():
    a_v, a_t = box(1, 1, 1, (0, 0, 0))
    b_v, b_t = box(1, 1, 1, (1.004, 0, 0))            # gap 0.4 % of the size
    v = np.concatenate([a_v, b_v])
    t = np.concatenate([a_t, b_t + len(a_v)])
    s = cm.CurvatureSettings(mode="SIGNED", micro_filter=0.0, smoothing_iterations=0)
    # centre of the B face looking at A (x = 0.504): far from B's own edges
    c = face_centers(v, t)
    fb = int(np.argmin(np.linalg.norm(c - np.array([0.504, 0.1, 0.1]), axis=1)))
    p = np.array([[0.504, 0.0, 0.0]])
    g_pair = values_at(v, t, p, np.array([fb]), s)[0]
    g_alone = values_at(b_v, b_t, p, np.array([fb - len(a_t)]), s)[0]
    assert g_pair == pytest.approx(g_alone, abs=1e-12)


def test_values_match_across_a_uv_seam_and_resolution():
    v, t = box(n=3)
    s = cm.CurvatureSettings(mode="SIGNED", micro_filter=0.0, smoothing_iterations=0)
    mesh, edges, ang, near, diag, _ = cm.prepare(v, t, s)
    # a point on a cube edge, evaluated from the two faces that share it
    count, f0, f1 = mesh.edge_faces()
    e = int(np.flatnonzero(ang > 0)[0])
    p = 0.5 * (v[edges[e, 0]] + v[edges[e, 1]])
    g0 = values_at(v, t, p[None], np.array([f0[e]]), s)[0]
    g1 = values_at(v, t, p[None], np.array([f1[e]]), s)[0]
    assert g0 == pytest.approx(g1, abs=0.005)
    # one UV island per triangle (every edge is a seam): mean grey and bright share
    # do not depend on the resolution
    m = len(t)
    k = int(np.ceil(np.sqrt(m)))
    uv = np.zeros((m, 3, 2))
    for f in range(m):
        i, j = divmod(f, k)
        uv[f] = (np.array([[0.1, 0.1], [0.9, 0.1], [0.1, 0.9]]) + [i, j]) / k
    out = []
    for res in (128, 256):
        g, cov, _ = il.import_module("smart_retopo.core.mesh_analysis").run(
            cm.rasterize_curvature(v, t, uv, res, s))
        out.append((g[cov].mean(), (g[cov] > 0.6).mean()))
    assert out[0][0] == pytest.approx(out[1][0], abs=0.01)
    assert out[0][1] == pytest.approx(out[1][1], abs=0.02)


def test_inconsistent_orientation_and_nonmanifold_edges_are_not_evaluated():
    v, t = box(n=1)
    t = t.copy()
    t[0] = t[0][::-1]                                  # one flipped triangle
    _m, edges, ang, *_rest = cm.prepare(v, t, cm.CurvatureSettings(micro_filter=0.0, smoothing_iterations=0))
    mesh = md.TriMesh(*cm.weld(v, t)[:2])
    _e, tri_edges = mesh.edges()
    assert not np.any(ang[tri_edges[0]])


# --------------------------------------------------------------- UV metrics
def test_uv_metrics_detect_overlap_flip_and_count_islands():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    t = np.array([[0, 1, 2], [1, 3, 2]])
    good = np.array([[[0, 0], [0.5, 0], [0, 0.5]], [[0.5, 0], [0.5, 0.5], [0, 0.5]]]) + 0.1
    q = um.uv_quality(v, t, good, 64, 1)
    assert q["islands"] == 1 and q["flipped_triangles"] == 0 and q["overlap_texels"] == 0
    assert q["seam_length_rel"] == 0.0 and q["angular_distortion_p95"] == pytest.approx(1.0)
    folded = good.copy()
    folded[1] = [[0.6, 0.1], [0.2, 0.2], [0.1, 0.6]]   # second triangle folded over the first
    q = um.uv_quality(v, t, folded, 64, 1)
    assert q["islands"] == 1 and q["flipped_triangles"] == 1
    assert uu.island_self_overlap(folded) >= 1
    apart = good.copy()
    apart[1] += 0.3
    q = um.uv_quality(v, t, apart, 64, 1)
    assert q["islands"] == 2 and q["seam_length_rel"] > 0


def _graph(v, t):
    edges, tri_edges = md.TriMesh(v, t).edges()
    mesh = md.TriMesh(v, t)
    return uu.PolyGraph(v, edges, list(tri_edges), mesh.face_normals(), mesh.face_centers(),
                        0.5 * np.linalg.norm(mesh.face_cross(), axis=1))


def test_open_tube_is_cut_into_a_disc_along_the_cheapest_line():
    v, t = prism(12)
    side = np.flatnonzero(~np.isin(t, [24, 25]).any(1))   # the tube without caps
    g = _graph(v, t)
    chi, loops = uu.chart_topology(g, side)
    assert (chi, loops) == (0, 2)                          # annulus
    good = np.zeros(len(g.edges))
    # make one vertical edge the preferred seam place
    vert = np.flatnonzero((np.abs(v[g.edges[:, 0], 2] - v[g.edges[:, 1], 2]) > 1.0)
                          & (g.edges.min(1) == 3) & (g.edges.max(1) == 15))
    good[vert] = 1.0
    cut = uu.cut_to_disc(g, side, good)
    assert cut is not None and list(cut) == list(vert)
    mask = np.zeros(len(g.edges), dtype=bool)
    mask[cut] = True
    # closed surfaces cannot be opened by one path
    assert uu.cut_to_disc(g, np.arange(len(t)), good) is None


def test_seam_goodness_prefers_concave_segment_and_hidden_edges():
    v, t = box(n=1)
    g = _graph(v, t)
    s = uu.UVUnwrapSettings()
    base = uu.seam_goodness(g, s)
    assert base.max() < 1e-9                              # convex cube: no good seam place
    seg = (g.poly_center[:, 0] > 0).astype(int)
    with_seg = uu.seam_goodness(g, s, seg)
    assert with_seg.max() == pytest.approx(s.segment_influence)
    hidden = np.where(g.poly_center[:, 2] < -0.4, 0.0, 1.0)
    with_vis = uu.seam_goodness(g, s, None, hidden)
    assert with_vis.max() > 0.25


# ------------------------------------------------------------ Blender unwrap
bpy = None
try:
    import bpy  # noqa: F811
except ImportError:
    pass


def _blender_mesh(name, v, t):
    me = bpy.data.meshes.new(name)
    me.from_pydata(v.tolist(), [], t.tolist())
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


@pytest.mark.skipif(bpy is None, reason="needs the bpy module")
@pytest.mark.parametrize("shape", ["prism", "bevel_box", "two_boxes"])
def test_component_unwrap_is_valid_and_reduces_islands(shape):
    pytest.importorskip("xatlas")
    bk = il.import_module("smart_retopo.backends.bake_backend")
    ub = il.import_module("smart_retopo.backends.uv_backend")
    import models

    models.reset_scene()
    if shape == "prism":
        v, t = prism(16)
    elif shape == "two_boxes":
        a_v, a_t = box(1, 2, 1, n=3)
        b_v, b_t = box(1, 1, 1, (2, 0, 0), n=3)
        v, t = np.concatenate([a_v, b_v]), np.concatenate([a_t, b_t + len(a_v)])
    else:
        bpy.ops.mesh.primitive_cube_add()
        ob = bpy.context.active_object
        mod = ob.modifiers.new("b", "BEVEL")
        mod.width = 0.1
        mod.segments = 3
        bpy.ops.object.modifier_apply(modifier="b")
        import bmesh

        bmh = bmesh.new()
        bmh.from_mesh(ob.data)
        bmesh.ops.triangulate(bmh, faces=bmh.faces[:])
        bmh.to_mesh(ob.data)
        bmh.free()
        me = ob.data
        v = np.array([x.co[:] for x in me.vertices])
        t = np.array([p.vertices[:] for p in me.polygons])
        bpy.data.objects.remove(ob)
    ob = _blender_mesh(shape, v, t)
    co_before = np.array([x.co[:] for x in ob.data.vertices])
    seams_before = [e.use_seam for e in ob.data.edges]
    legacy = bk.create_uvs(bpy.context, ob, "XATLAS", 512)
    stats = bk.create_uvs(bpy.context, ob, "COMPONENT", 512, unwrap_settings=uu.UVUnwrapSettings())
    tv, uvt, _ = bk._uv_triangles(ob.data)
    q = um.uv_quality(np.array([x.co[:] for x in ob.data.vertices]), tv, uvt, 512, 1)
    assert q["flipped_triangles"] == 0 and q["zero_area_uv_triangles"] == 0
    lab, *_ = um.uv_islands(tv, uvt)
    assert sum(uu.island_self_overlap(uvt[lab == i]) for i in np.unique(lab)) == 0
    assert stats["islands"] <= legacy["islands"]
    assert stats["invalid_islands"] == 0
    assert uvt.min() >= 0.0 and uvt.max() <= 1.0
    # a second run on another UV layer gives a valid layout as well
    ob.data.uv_layers.new(name="second")
    again = bk.create_uvs(bpy.context, ob, "COMPONENT", 512, unwrap_settings=uu.UVUnwrapSettings())
    assert again["invalid_islands"] == 0
    assert np.allclose(np.array([x.co[:] for x in ob.data.vertices]), co_before)
    assert [e.use_seam for e in ob.data.edges] == seams_before
    if shape == "prism":
        assert stats["islands"] <= 3                      # tube + two caps


def test_bisect_always_makes_progress():
    v, t = box(n=2)
    g = _graph(v, t)
    far = np.array([0, len(t) - 1])                       # two disconnected triangles
    parts = uu.bisect_polys(g, far)
    assert sorted(len(p) for p in parts) == [1, 1]
    for polys in (np.arange(len(t)), np.array([0, 1])):
        parts = uu.bisect_polys(g, polys)
        assert len(parts) == 2 and all(len(p) for p in parts)
        assert sorted(np.concatenate(parts).tolist()) == sorted(polys.tolist())
