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
    assert "normal" not in rep["files"]        # the normal map was removed in 0.12
    hl = np.array(bpy.data.images["t_edge_highlight"].pixels[:]).reshape(-1, 4)[:, 0]
    assert 0.0 < hl.max() <= 0.6 + 1e-3        # highlight capped at 60 % opacity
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


def test_worn_edge_style_is_crisp_and_varies():
    # long strip mapped to the UV square, convex edge along x = 0 (3D length 4)
    v = np.array([[0, 0, 0], [0.4, 0, 0], [0.4, 4, 0], [0, 4, 0.0]])
    t = np.array([[0, 1, 2], [0, 2, 3]])
    uv = np.array([[[0.02, 0.02], [0.98, 0.02], [0.98, 0.98]], [[0.02, 0.02], [0.98, 0.98], [0.02, 0.98]]])
    edges = np.array([[0, 3]])
    _c, soft, cov = ma.run(bm.rasterize_edge_maps(v, t, uv, 256, edges, np.array([1.0]), width=0.03))
    _c, worn, _ = ma.run(bm.rasterize_edge_maps(v, t, uv, 256, edges, np.array([1.0]), width=0.03,
                                               style="WORN", variation=0.7))
    band = cov & (np.arange(256)[None, :] < 40)         # the 40 texel columns next to the edge
    sv, wv = soft[band], worn[band]
    # soft: many in-between values (blurred); worn: mostly off or clearly on (crisp)
    mid_soft = ((sv > 0.05) & (sv < 0.5)).mean()
    on = wv[wv > 0.05]
    mid_worn = ((wv > 0.05) & (wv < 0.5 * max(wv.max(), 1e-9))).mean()
    assert mid_worn < 0.5 * mid_soft
    # thickness and opacity vary along the edge, and there are worn-off gaps
    per_row_width = (worn[:, :40] > 0.05).sum(1)[cov[:, 5]]
    assert per_row_width.std() > 0.5
    assert (per_row_width == 0).mean() > 0.02           # gaps
    assert on.std() > 0.05                              # opacity varies
    # variation 0: an even, clean line of constant width
    _c, even, _ = ma.run(bm.rasterize_edge_maps(v, t, uv, 256, edges, np.array([1.0]), width=0.03,
                                               style="WORN", variation=0.0))
    w0 = (even[:, :40] > 0.5).sum(1)[cov[:, 5]]
    assert w0.std() < 0.6 and (w0 > 0).all()


def test_worn_corners_are_highlighted():
    # three convex edges meet at the cube corner (0,0,0); the line ends must reach it
    tm = _cube_tm()
    e, s = bm.feature_edges(tm.verts, tm.tris, 15.0, 70.0)
    c = bm.corner_vertices(e, s, tm.n_verts)
    assert (c > 0).sum() == 8 and np.allclose(c[c > 0], 1.0)   # all 8 cube corners
    # a flat strip has no corners
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0.0]])
    e2, s2 = bm.feature_edges(v, np.array([[0, 1, 2], [0, 2, 3]]), 15.0, 70.0)
    assert (bm.corner_vertices(e2, s2, 4) == 0).all()


def test_corner_dots_are_optional_and_off_adds_nothing():
    tm = _cube_tm()
    # weak edges (90 degrees of a 170 degree ramp): thinner, fainter lines, so a dot would show
    e, s_ = bm.feature_edges(tm.verts, tm.tris, 15.0, 170.0)
    uv = np.zeros((tm.n_tris, 3, 2))
    k = int(np.ceil(np.sqrt(tm.n_tris)))
    for f in range(tm.n_tris):
        i, j = divmod(f, k)
        uv[f] = (np.array([[0.05, 0.05], [0.95, 0.05], [0.05, 0.95]]) + [i, j]) / k
    w = 0.02 * tm.bbox_diagonal()
    _c, on, _ = ma.run(bm.rasterize_edge_maps(tm.verts, tm.tris, uv, 256, e, s_, w, style="WORN",
                                              variation=0.0, corner_dots=True))
    _c, off, _ = ma.run(bm.rasterize_edge_maps(tm.verts, tm.tris, uv, 256, e, s_, w, style="WORN",
                                               variation=0.0, corner_dots=False))
    assert np.all(off <= on + 1e-12) and on.sum() > off.sum()     # the dots only ever added light


def test_masked_blur_stays_inside_islands():
    rng = np.random.default_rng(0)
    img = np.zeros((64, 64))
    cov = np.zeros((64, 64), dtype=bool)
    cov[10:30, 10:30] = True
    img[cov] = 0.5 + 0.2 * rng.standard_normal(cov.sum())
    img[40:50, 40:50] = 7.0                      # outside the island: must not leak in or change
    out = bm.masked_blur(img, cov, 2.0)
    assert out[cov].std() < 0.5 * img[cov].std()  # noise reduced
    assert abs(out[cov].mean() - img[cov].mean()) < 0.02
    assert np.array_equal(out[~cov], img[~cov])
    assert np.array_equal(bm.masked_blur(img, cov, 0.0), img)


def test_ao_of_the_result_darkens_inner_corners(tmp_path):
    models.reset_scene()
    # an inner corner: floor + wall, both as one open mesh (the "result")
    v = np.array([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0], [-1, 1, 2], [1, 1, 2.0]])
    t = np.array([[0, 1, 2], [0, 2, 3], [3, 2, 5], [3, 5, 4]])
    low_tm = md.TriMesh(v, t)
    me = bb.trimesh_to_mesh(low_tm, "corner")
    low = bpy.data.objects.new("corner", me)
    bpy.context.scene.collection.objects.link(low)
    s = bk.BakeSettings(resolution=128, maps=("ao",), ao_samples=32, ao_distance=0.5, output_dir=str(tmp_path),
                        base_name="corner", margin_px=2)
    assert s.ao_source == "RESULT"
    rep = ma.run(bk.bake(bpy.context, low, low_tm, s))
    assert rep["ao_source"] == "RESULT" and "ao_smoothing" in rep["seconds"]
    img = bpy.data.images["corner_ao"]
    px = np.empty(128 * 128 * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    ao = px.reshape(128, 128, 4)[..., 0]
    # sample the floor near the wall and far from it through the UVs of the floor triangles
    tv, uvt, _ = bk._uv_triangles(low.data)
    vco = bk._verts(low.data)

    def ao_at(p):
        for f in range(len(tv)):
            a, b, c = vco[tv[f]]
            n = np.cross(b - a, c - a)
            # barycentric coordinates of p in triangle f
            m = np.array([b - a, c - a, n]).T
            w1, w2, _ = np.linalg.solve(m, p - a)
            if w1 >= 0 and w2 >= 0 and w1 + w2 <= 1:
                uv = uvt[f, 0] + w1 * (uvt[f, 1] - uvt[f, 0]) + w2 * (uvt[f, 2] - uvt[f, 0])
                return ao[int(uv[1] * 128), int(uv[0] * 128)]
        raise AssertionError("point not on the mesh")

    assert ao_at(np.array([0.0, 0.9, 0.0])) < ao_at(np.array([0.0, -0.8, 0.0])) - 0.1


def test_look_palette_is_one_colour_family_and_ordered():
    import colorsys

    from smart_retopo.backends import look_material as lm
    for seed in range(1, 40):
        pal = lm.palette(seed)
        assert pal == lm.palette(seed)                          # reproducible

        def srgb(c):
            return [x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055 for x in c[:3]]

        hsv = {k: colorsys.rgb_to_hsv(*srgb(c)) for k, c in pal.items()}
        h0 = hsv["base"][0]
        for k, (h, s, v) in hsv.items():
            d = min(abs(h - h0), 1 - abs(h - h0))
            assert d < 0.05 or s < 0.05, (seed, k)            # same hue family
        assert hsv["concave"][2] < hsv["base"][2] < hsv["convex"][2] <= 1.0
        assert hsv["edge_wear"][2] > hsv["base"][2] and hsv["edge_wear"][1] < hsv["base"][1]
    assert lm.palette(1) != lm.palette(2)


def _box_tris():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=float)
    f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return v, np.array([t for a, b, c, d in f for t in ((a, b, c), (a, c, d))])


def test_edge_highlight_keeps_only_sharp_edges_and_tips():
    v, t = _box_tris()
    e, st, tips = bm.highlight_edges(v, t, 70.0, 100.0)
    assert len(tips) == 0 and len(e) == 12 and np.all(st == 1.0)  # 12 cube edges (90 degrees)
    e, st, tips = bm.highlight_edges(v, t, 95.0, 80.0)           # no edge that sharp; corners: 90 deficit
    assert len(tips) == 8 and len(e) == 0                          # tips are anchors, no dots
    d = bm.vertex_angle_deficit(v, t)
    assert np.allclose(d, 90.0)
    # a thin spike: four long sides meeting in a point
    sv = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0.5, 0.5, 6.0]], float)
    stri = np.array([[0, 2, 1], [0, 3, 2], [0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]])
    d = bm.vertex_angle_deficit(sv, stri)
    assert d[4] > 250 and d[:4].max() < d[4]
    e, st, tips = bm.highlight_edges(sv, stri, 170.0, 200.0)
    assert list(tips) == [4] and not np.any(e[:, 0] == e[:, 1]) if len(e) else list(tips) == [4]


def test_glint_length_fades_highlights_away_from_corners():
    # one straight chain of 10 edges: anchors only at both ends
    v = np.array([[i * 0.1, 0.0, 0.0] for i in range(11)])
    e = np.array([[i, i + 1] for i in range(10)])
    dist, anchor = bm.glint_chain_distance(v, e, np.zeros(0, dtype=int))
    assert anchor[0] and anchor[10] and not anchor[1:10].any()
    assert np.allclose(dist, [min(i, 10 - i) * 0.1 for i in range(11)])
    # a sharp bend becomes an anchor, a tip too
    v2 = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [2, 1, 0]], float)
    dist, anchor = bm.glint_chain_distance(v2, np.array([[0, 1], [1, 2], [2, 3]]), np.array([3]))
    assert anchor.all()


def test_supersampled_edges_match_plain_at_one_and_stay_in_range():
    tm = _cube_tm()
    e, s_ = bm.feature_edges(tm.verts, tm.tris, 15.0, 70.0)
    uv = np.zeros((tm.n_tris, 3, 2))
    k = int(np.ceil(np.sqrt(tm.n_tris)))
    for f in range(tm.n_tris):
        i, j = divmod(f, k)
        uv[f] = (np.array([[0.05, 0.05], [0.95, 0.05], [0.05, 0.95]]) + [i, j]) / k
    w = 0.02 * tm.bbox_diagonal()
    kw = dict(style="WORN", variation=1.0, corner_dots=False)
    plain = ma.run(bm.rasterize_edge_maps(tm.verts, tm.tris, uv, 128, e, s_, w, **kw))
    one = ma.run(bm.rasterize_edge_maps_ss(tm.verts, tm.tris, uv, 128, e, s_, w, supersample=1, **kw))
    assert all(np.array_equal(a, b) for a, b in zip(plain, one))          # 1 = unchanged behaviour
    c2, w2, cov2 = ma.run(bm.rasterize_edge_maps_ss(tm.verts, tm.tris, uv, 128, e, s_, w, supersample=2,
                                                    noise_texels=4.0, **kw))
    assert w2.shape == (128, 128) and 0.0 <= w2.min() and w2.max() <= 1.0
    assert np.array_equal(cov2, plain[2] | cov2) or cov2.sum() >= plain[2].sum() * 0.9
    # anti-aliased lines have intermediate values along their borders
    assert ((w2 > 0.05) & (w2 < 0.95)).sum() > ((plain[1] > 0.05) & (plain[1] < 0.95)).sum()


def test_upscale_keeps_values_and_size():
    img = np.random.default_rng(0).random((8, 8))
    up = bm.upscale(img, 16)
    assert up.shape == (16, 16) and up.min() >= img.min() - 1e-12 and up.max() <= img.max() + 1e-12
    assert np.array_equal(bm.upscale(img, 8), img)
    flat = bm.upscale(np.full((4, 4), 0.3), 32)
    assert np.allclose(flat, 0.3)
