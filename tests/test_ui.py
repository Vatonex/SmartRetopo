"""Draw every panel with a recording layout and check all referenced
properties and operators exist (panels cannot be drawn in background mode)."""

import sys
import types

import pytest

bpy = pytest.importorskip("bpy")

from test_addon_e2e import addon  # noqa: E402,F401  (installs the add-on)
import models  # noqa: E402


class FakeLayout:
    def __init__(self, log):
        self.log = log
        self.enabled = True
        self.active = True
        self.scale_y = 1.0

    def _child(self, *a, **k):
        return FakeLayout(self.log)

    row = column = box = split = grid_flow = _child

    def prop(self, data, name, **kw):
        assert name in data.bl_rna.properties, f"property '{name}' missing on {data}"
        self.log.append(("prop", name))

    def operator(self, idname, **kw):
        mod, op = idname.split(".")
        assert hasattr(getattr(bpy.ops, mod), op), f"operator {idname} missing"
        bpy.ops.__getattribute__(mod).__getattribute__(op).get_rna_type()
        self.log.append(("op", idname))
        return types.SimpleNamespace()

    def label(self, **kw):
        self.log.append(("label", kw.get("text", "")))

    def separator(self, **kw):
        pass

    def template_list(self, listtype, list_id, data, propname, active_data, active_prop, **kw):
        assert propname in data.bl_rna.properties, f"collection '{propname}' missing on {data}"
        assert active_prop in active_data.bl_rna.properties
        self.log.append(("list", listtype))


def _panel_classes():
    for name, mod in sys.modules.items():
        if name.endswith("smart_retopo.ui.panels") and name.startswith("bl_ext"):
            return mod.classes
    raise AssertionError("panels module not loaded")


def _draw_all():
    log = []
    ctx = bpy.context
    for cls in _panel_classes():
        if not hasattr(cls, "draw"):  # UI lists are drawn by template_list
            continue
        panel = types.SimpleNamespace(layout=FakeLayout(log))
        if hasattr(cls, "draw_header"):
            cls.draw_header(panel, ctx)
        cls.draw(panel, ctx)
    return log


def test_panels_draw_without_errors(addon):  # noqa: F811
    models.reset_scene()
    log = _draw_all()  # no object selected
    assert ("label", "Select a mesh object") in log
    o = models.sphere()
    bpy.context.view_layer.objects.active = o
    log = _draw_all()
    names = {n for k, n in log if k == "op"}
    for op in ("smart_retopo.analyze", "smart_retopo.show_importance", "smart_retopo.paint_importance",
               "smart_retopo.optimize", "smart_retopo.compare", "smart_retopo.bake", "smart_retopo.export_fbx"):
        assert op in names
    bpy.context.scene.smart_retopo.mode = "REBUILD_TOPOLOGY"
    log = _draw_all()
    assert ("label", "This mode is not implemented yet.") not in log
    assert ("label", "Rebuild Topology:") in log
    bpy.context.scene.smart_retopo.mode = "STYLIZED_LOW_POLY"
    log = _draw_all()
    assert ("label", "This mode is not implemented yet.") not in log
    assert ("label", "Stylized Low Poly:") in log
    bpy.context.scene.smart_retopo.mode = "SMART_REDUCTION"
    # results panel with a report
    s = bpy.context.scene.smart_retopo
    s.use_manual_importance = False  # other tests may have changed scene settings
    s.topology = "TRIS"
    s.use_validation = True
    s.n_views = 12
    s.validation_resolution = 64
    s.target_tris = 500
    assert "FINISHED" in bpy.ops.smart_retopo.optimize()
    assert "FINISHED" in bpy.ops.smart_retopo.compare()
    labels = [n for k, n in _draw_all() if k == "label"]
    assert "vs. Decimate (same triangle count)" in labels


def test_every_property_has_a_tooltip(addon):  # noqa: F811
    s = bpy.context.scene.smart_retopo
    for p in s.bl_rna.properties:
        if p.identifier in ("rna_type", "name"):
            continue
        assert p.description.strip(), f"no tooltip for {p.identifier}"


def test_segments_panel_draws_list(addon):  # noqa: F811
    models.reset_scene()
    o = models.ai_creature(voxel=0.04)
    bpy.context.view_layer.objects.active = o
    log = _draw_all()
    assert ("label", "No segments on the active object.") in log
    assert "FINISHED" in bpy.ops.smart_retopo.segment()
    log = _draw_all()
    assert ("list", "SMARTRETOPO_UL_segments") in log
    names = {n for k, n in log if k == "op"}
    for op in ("smart_retopo.segment_select", "smart_retopo.segment_split", "smart_retopo.segment_merge",
               "smart_retopo.segment_assign", "smart_retopo.segment_clear"):
        assert op in names
