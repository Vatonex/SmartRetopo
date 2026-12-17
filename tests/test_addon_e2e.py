"""End-to-end test: install the built ZIP as an extension and run every operator.

Run with the ``bpy`` module (pip install bpy) or inside Blender:
    python -m pytest tests/test_addon_e2e.py
"""

import json
import os
import subprocess
import sys

import pytest

bpy = pytest.importorskip("bpy")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import models  # noqa: E402


def _ensure_extensions_enabled_repo():
    repos = bpy.context.preferences.extensions.repos
    for r in repos:
        if r.module == "user_default":
            return r.module
    r = repos.new(name="User Default", module="user_default")
    return r.module


@pytest.fixture(scope="module")
def addon():
    zpath = subprocess.check_output([sys.executable, os.path.join(ROOT, "scripts", "build_zip.py")],
                                    text=True).strip().splitlines()[-1]
    models.reset_scene()
    repo = _ensure_extensions_enabled_repo()
    res = bpy.ops.extensions.package_install_files(filepath=zpath, repo=repo, enable_on_install=True)
    assert "FINISHED" in res
    assert hasattr(bpy.types.Scene, "smart_retopo"), "add-on did not register"
    yield
    bpy.ops.extensions.package_uninstall(repo_index=_repo_index(repo), pkg_id="smart_retopo")


def _repo_index(module):
    for i, r in enumerate(bpy.context.preferences.extensions.repos):
        if r.module == module:
            return i
    return 0


def _snapshot(obj):
    me = obj.data
    import numpy as np

    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    return len(me.vertices), len(me.polygons), co.tobytes(), tuple(obj.matrix_world.col[3])


def test_full_workflow(addon, tmp_path):
    models.reset_scene()
    src = models.ai_creature(voxel=0.02)
    src.location = (1.0, 2.0, 0.5)
    src.rotation_euler = (0.1, 0.2, 0.3)
    src.scale = (1.5, 1.5, 1.5)
    bpy.context.view_layer.update()
    before = _snapshot(src)
    n_tris = sum(len(p.vertices) - 2 for p in src.data.polygons)
    s = bpy.context.scene.smart_retopo

    # presets
    s.preset = "SMALL_ENEMY"
    assert s.target_tris == 3000
    s.preset = "BOSS_ENEMY"
    assert s.target_tris == 25000
    s.target_tris = 2500
    s.n_views = 12
    s.validation_resolution = 96

    bpy.context.view_layer.objects.active = src
    assert "FINISHED" in bpy.ops.smart_retopo.analyze()
    assert src.vertex_groups.get("SR_Importance") is not None
    assert src.data.color_attributes.get("SR_Importance_Color") is not None
    assert json.loads(src["smart_retopo_analysis"])["triangles"] == n_tris

    # preview twice -> only one preview object
    assert "FINISHED" in bpy.ops.smart_retopo.optimize(preview=True)
    bpy.context.view_layer.objects.active = src
    assert "FINISHED" in bpy.ops.smart_retopo.optimize(preview=True)
    previews = [o for o in bpy.data.objects if o.get("smart_retopo_preview")]
    assert len(previews) == 1

    # real optimisation
    bpy.context.view_layer.objects.active = src
    s.use_manual_importance = True  # uses the analysed vertex group
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    res = bpy.context.active_object
    assert res is not src and res.get("smart_retopo_source") == src.name
    rep = json.loads(res["smart_retopo_report"])
    assert rep["validated"] and rep["metrics"]["triangles"] == rep["output_triangles"]
    assert rep["output_triangles"] <= n_tris
    # transform / pivot preserved
    for a, b in zip(res.matrix_world, src.matrix_world):
        assert tuple(a) == pytest.approx(tuple(b))
    # original untouched
    assert _snapshot(src) == before

    # compare with original + decimate
    assert "FINISHED" in bpy.ops.smart_retopo.compare()
    rep = json.loads(res["smart_retopo_report"])
    comp = rep["comparison"]
    assert abs(comp["decimate"]["triangles"] - rep["output_triangles"]) <= max(2, 0.01 * rep["output_triangles"])
    assert bpy.data.texts.get("SmartRetopo_Report") is not None
    assert any(o.get("smart_retopo_decimate_of") == src.name for o in bpy.data.objects)

    # bake detail maps onto the result (phase 5)
    bpy.context.view_layer.objects.active = res
    s.bake_output_dir = "//bake/"  # relative path in an unsaved file -> clear error, nothing baked
    with pytest.raises(RuntimeError):
        bpy.ops.smart_retopo.bake()
    s.bake_output_dir = str(tmp_path / "bake")
    assert s.bake_resolution == "2048" and s.uv_method == "COMPONENT"      # defaults since 0.16
    s.uv_method = "XATLAS"                          # the legacy path is checked first
    s.bake_resolution = "256"
    s.ao_samples = 8
    engine = bpy.context.scene.render.engine
    assert "FINISHED" in bpy.ops.smart_retopo.bake()
    bake = json.loads(res["smart_retopo_report"])["bake"]
    assert set(bake["files"]) == {"ao", "curvature", "edge_wear", "edge_highlight"}
    for path in bake["files"].values():
        assert os.path.getsize(path) > 100
    assert bake["uv"]["created"] and res.data.uv_layers.active.name == "SR_UV"
    # xatlas comes as a bundled wheel and must be installed with the extension
    assert bake["uv"]["method"] == "XATLAS", bake.get("warnings")
    assert bake["uv"]["flipped_share"] == 0.0
    assert bpy.context.scene.render.engine == engine
    assert not any(o.name.startswith("SR_BakeHigh_tmp") for o in bpy.data.objects)
    assert _snapshot(src) == before
    out = str(tmp_path / "baked.fbx")
    assert "FINISHED" in bpy.ops.smart_retopo.export_fbx(filepath=out)
    assert os.path.getsize(out) > 1000

    # new UV method + signed curvature (0.13): presets fill the settings, maps are 16-bit
    s.uv_method = "COMPONENT"
    s.uv_preset = "PRECISE"
    assert s.uv_island_size == "SMALL"
    s.uv_preset = "LARGE_COMPONENTS"
    assert s.uv_island_size == "LARGE" and s.uv_seam_minimization == pytest.approx(0.9)
    s.recreate_uvs = True
    s.curvature_mode = "SHARP"
    co_before = [v.co[:] for v in res.data.vertices]
    no_before = [c for p in res.data.polygons for c in p.normal[:]]
    assert "FINISHED" in bpy.ops.smart_retopo.bake()
    bake = json.loads(res["smart_retopo_report"])["bake"]
    assert bake["uv"]["method"] == "COMPONENT", bake.get("warnings")
    assert bake["uv"]["quality"]["flipped_triangles"] == 0
    assert bake["curvature_mode"] == "SHARP" and "curvature" in bake
    with open(bake["files"]["curvature"], "rb") as fh:
        assert fh.read(32)[24] == 16                       # PNG bit depth
    # geometry and normals of the result unchanged by the unwrap
    assert [v.co[:] for v in res.data.vertices] == co_before
    assert [c for p in res.data.polygons for c in p.normal[:]] == pytest.approx(no_before)
    bake_mat = res.material_slots[0].material.name
    # the bake material shows the whole look with a palette from one colour family
    nt = res.material_slots[0].material.node_tree
    for key in ("col_base", "col_convex", "col_concave", "col_edge_wear", "mix_ao", "mix_wear", "mix_concave",
                "mix_convex", "convex", "concave", "col_highlight", "mix_highlight", "hl_rough", "str_glow"):
        assert nt.nodes.get("SR_Look_" + key) is not None, key
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    assert not bsdf.inputs["Normal"].is_linked and bsdf.inputs["Base Color"].is_linked
    assert bsdf.inputs["Emission Strength"].is_linked and bsdf.inputs["Roughness"].is_linked
    s.hl_glow = 7.0                                  # glow updates the material at once
    assert nt.nodes["SR_Look_str_glow"].outputs[0].default_value == pytest.approx(7.0)
    s.hl_glow = 3.0
    col_before = tuple(nt.nodes["SR_Look_col_base"].outputs[0].default_value)
    assert "FINISHED" in bpy.ops.smart_retopo.new_palette()
    assert tuple(nt.nodes["SR_Look_col_base"].outputs[0].default_value) != col_before
    for mode in ("SIGNED", "CONVEX", "CONCAVE", "MATERIAL"):
        s.curv_preview = mode
        assert "FINISHED" in bpy.ops.smart_retopo.bake_preview()
        assert res.material_slots[0].material.name.startswith("SR_Preview_")
        assert bpy.data.materials.get(bake_mat) is not None
    s.curv_preview = "OFF"
    assert "FINISHED" in bpy.ops.smart_retopo.bake_preview()
    assert res.material_slots[0].material.name == bake_mat
    s.uv_method = "XATLAS"
    s.curvature_mode = "LEGACY"
    s.recreate_uvs = False

    # live map preview (0.14): toggle per map, update on setting change, restore materials
    pv = next(m for n, m in sys.modules.items() if n.endswith("smart_retopo.backends.preview_backend"))
    mats_before = [m.name for m in res.data.materials]
    s.live_resolution = "256"
    for tab in ("AO", "CURVATURE", "EDGE_WEAR"):
        assert "FINISHED" in bpy.ops.smart_retopo.live_preview(map=tab)
        assert pv.active_map(res) == {"AO": "ao", "CURVATURE": "curvature", "EDGE_WEAR": "edge_wear"}[tab]
        assert res.data.materials[0].name.startswith("SR_LivePreview_")
    img = bpy.data.images[f"SRLive_{bpy.path.clean_name(res.name)}_edge_wear"]
    before_px = list(img.pixels[:])
    s.wear_edge_angle = 1.0                         # far fewer edges -> different mask
    pv.run_pending_now(bpy.context)
    img = bpy.data.images[f"SRLive_{bpy.path.clean_name(res.name)}_edge_wear"]
    assert list(img.pixels[:]) != before_px
    s.live_display = "MAP"
    assert "FINISHED" in bpy.ops.smart_retopo.live_refresh()
    assert "FINISHED" in bpy.ops.smart_retopo.live_preview(map="EDGE_WEAR")    # toggle off
    assert pv.active_map(res) is None
    assert [m.name for m in res.data.materials] == mats_before
    assert not any(i.name.startswith("SRLive_") for i in bpy.data.images)
    assert not any(f.startswith("SRLive") for f in os.listdir(str(tmp_path / "bake")))   # no files written
    # the final bake turns an active preview off first
    assert "FINISHED" in bpy.ops.smart_retopo.live_preview(map="AO")
    assert "FINISHED" in bpy.ops.smart_retopo.bake()
    assert pv.active_map(res) is None and res.data.materials[0].name.startswith("SR_Bake_")
    s.uv_method = "COMPONENT"
    assert "FINISHED" in bpy.ops.smart_retopo.create_uvs()
    s.uv_method = "XATLAS"
    s.wear_edge_angle = 0.2617993877991494
    s.live_display = "MATERIAL"

    # quads + smooth shading
    bpy.context.view_layer.objects.active = src
    s.topology = "QUADS"
    s.shading = "SMOOTH_SHARP"
    s.use_validation = False
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    q = bpy.context.active_object
    assert any(len(p.vertices) == 4 for p in q.data.polygons)
    assert json.loads(q["smart_retopo_report"])["metrics"] is None  # nothing reported if not measured

    # export
    out = str(tmp_path / "figure.fbx")
    assert "FINISHED" in bpy.ops.smart_retopo.export_fbx(filepath=out)
    assert os.path.getsize(out) > 1000

    # result object cannot be optimised again
    bpy.context.view_layer.objects.active = q
    with pytest.raises(RuntimeError):
        bpy.ops.smart_retopo.optimize()

    # Stylized Low Poly: new object with facet attribute and measured stats
    bpy.context.view_layer.objects.active = src
    s.mode = "STYLIZED_LOW_POLY"
    s.use_validation = True
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    sty = bpy.context.active_object
    assert sty is not src and sty.get("smart_retopo_source") == src.name
    assert "SR_Facet" in sty.data.attributes
    rep = json.loads(sty["smart_retopo_report"])
    assert rep["mode"] == "STYLIZED_LOW_POLY" and rep["validated"]
    assert rep["stylization"]["flat_facets"] > 0
    for a, b in zip(sty.matrix_world, src.matrix_world):
        assert tuple(a) == pytest.approx(tuple(b))

    # Rebuild Topology: triangles, joined quads and QuadriFlow quads
    for topo, method in (("TRIS", "JOIN"), ("QUADS", "JOIN"), ("QUADS", "QUADRIFLOW")):
        bpy.context.view_layer.objects.active = src
        s.mode = "REBUILD_TOPOLOGY"
        s.topology = topo
        s.quad_method = method
        s.use_validation = topo == "TRIS"
        assert "FINISHED" in bpy.ops.smart_retopo.optimize()
        rb = bpy.context.active_object
        assert rb is not src and rb.get("smart_retopo_source") == src.name
        rep = json.loads(rb["smart_retopo_report"])
        assert rep["mode"] == "REBUILD_TOPOLOGY" and rep["rebuild"]["triangle_quality_mean"] > 0.5
        sizes = [len(p.vertices) for p in rb.data.polygons]
        if method == "QUADRIFLOW":
            assert set(sizes) == {4}
        elif topo == "QUADS":
            assert 4 in sizes
        else:
            assert set(sizes) == {3}
    s.mode = "SMART_REDUCTION"
    s.topology = "TRIS"

    # original still untouched at the end (except the added importance group/colours)
    assert _snapshot(src) == before


def test_operators_support_undo(addon):
    mods = [m for n, m in sys.modules.items() if n.endswith("smart_retopo.operators.analyze")
            or n.endswith("smart_retopo.operators.optimize") or n.endswith("smart_retopo.operators.compare")]
    assert len(mods) == 3
    for m in mods:
        for cls in m.classes:
            if cls.bl_idname in ("smart_retopo.analyze", "smart_retopo.optimize", "smart_retopo.compare"):
                assert "UNDO" in cls.bl_options


def _set_face_selection(obj, mask):
    obj.data.polygons.foreach_set("select", mask)
    obj.data.update()


def test_segments_workflow(addon):
    import numpy as np

    models.reset_scene()
    src = models.ai_creature(voxel=0.025)
    bpy.context.view_layer.objects.active = src
    before = _snapshot(src)
    s = bpy.context.scene.smart_retopo
    s.mode = "SMART_REDUCTION"
    s.topology = "TRIS"
    s.use_manual_importance = False
    s.use_validation = False
    s.segment_count = 10
    assert "FINISHED" in bpy.ops.smart_retopo.segment()
    k = len(src.sr_segments)
    assert 4 <= k <= 14
    attr = src.data.attributes.get("SR_Segment")
    assert attr is not None and attr.domain == "FACE"
    assert src.data.color_attributes.get("SR_Segment_Color") is not None
    assert sum(1 for it in src.sr_segments if it.kind == "head") == 1
    assert "FINISHED" in bpy.ops.smart_retopo.show_segments()
    # geometry unchanged by segmenting (only attributes were added)
    assert _snapshot(src)[:3] == before[:3]

    lab = np.empty(len(src.data.polygons), dtype=np.int32)
    attr.data.foreach_get("value", lab)
    # merge: select faces of segments 0 and 1
    _set_face_selection(src, (lab == 0) | (lab == 1))
    assert "FINISHED" in bpy.ops.smart_retopo.segment_merge()
    assert len(src.sr_segments) == k - 1
    # selection to new segment
    lab = np.empty(len(src.data.polygons), dtype=np.int32)
    src.data.attributes["SR_Segment"].data.foreach_get("value", lab)
    sel = np.zeros(len(lab), dtype=bool)
    sel[np.flatnonzero(lab == lab.max())[:30]] = True
    _set_face_selection(src, sel)
    assert "FINISHED" in bpy.ops.smart_retopo.segment_assign()
    assert len(src.sr_segments) == k
    # split the largest segment
    src.sr_segment_index = int(np.argmax([it.faces for it in src.sr_segments]))
    n_before = len(src.sr_segments)
    assert "FINISHED" in bpy.ops.smart_retopo.segment_split()
    assert len(src.sr_segments) == n_before + 1
    # select in edit mode and come back
    assert "FINISHED" in bpy.ops.smart_retopo.segment_select()
    assert bpy.context.mode == "EDIT_MESH"
    bpy.ops.object.mode_set(mode="OBJECT")
    # protect the head, then optimize with segments
    head = [i for i, it in enumerate(src.sr_segments) if it.kind == "head"]
    if head:
        src.sr_segments[head[0]].protected = True
    s.target_tris = 1500
    bpy.context.view_layer.objects.active = src
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    res = bpy.context.active_object
    rep = json.loads(res["smart_retopo_report"])
    assert rep["segments"]["count"] == len(src.sr_segments)
    assert sum(r["triangles"] for r in rep["segments"]["segments"]) == rep["output_triangles"]
    assert res.data.attributes.get("SR_Segment") is not None
    assert len(res.sr_segments) == len(src.sr_segments)
    if head:
        assert res.sr_segments[head[0]].protected
    # quads keep the segment attribute
    bpy.context.view_layer.objects.active = src
    s.topology = "QUADS"
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    q = bpy.context.active_object
    assert q.data.attributes.get("SR_Segment") is not None
    s.topology = "TRIS"
    # clearing removes everything again
    bpy.context.view_layer.objects.active = src
    assert "FINISHED" in bpy.ops.smart_retopo.segment_clear()
    assert src.data.attributes.get("SR_Segment") is None and len(src.sr_segments) == 0
    assert _snapshot(src)[:3] == before[:3]
