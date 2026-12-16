"""Own sidebar tab "SR Guided" for Guided Retopology (the "SmartRetopo" tab is unchanged)."""

from __future__ import annotations

import bpy

from . import target as tg


class _GBase:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SR Guided"


def _session(context):
    o = context.active_object
    if o is None or o.type != "MESH":
        return None, None
    s = tg.source_of(o)
    if s is not None:
        return o, s
    t = tg.find_target(o)
    return (t, o) if t else (None, None)


class SMARTRETOPO_PT_guided(_GBase, bpy.types.Panel):
    bl_label = "Guided Retopology"

    def draw(self, context):
        layout = self.layout
        t, s = _session(context)
        box = layout.box()
        col = box.column(align=True)
        col.label(text="Workflows:", icon="INFO")
        col.label(text="Automatic: tab 'SmartRetopo' (unchanged)")
        col.label(text="Guided: this tab, drawing on the surface")
        col.label(text="Hybrid: manual patches + automatic rest")
        if t is None:
            layout.label(text="Select the high-poly model.")
            row = layout.row()
            row.scale_y = 1.3
            row.operator("smart_retopo.guided_start", text="Start Guided Retopology", icon="GREASEPENCIL")
            return
        col = layout.column(align=True)
        col.label(text=f"Source: {s.name}", icon="MESH_DATA")
        col.label(text=f"Target: {t.name} ({len(t.data.polygons)} faces)", icon="MOD_REMESH")
        row = layout.row(align=True)
        if context.active_object != t or context.mode != "EDIT_MESH":
            row.operator("smart_retopo.guided_start", text="Continue (Edit Target)", icon="EDITMODE_HLT")
        else:
            row.operator("smart_retopo.guided_finish", icon="CHECKMARK")


class SMARTRETOPO_PT_guided_tools(_GBase, bpy.types.Panel):
    bl_label = "Tools"
    bl_parent_id = "SMARTRETOPO_PT_guided"

    @classmethod
    def poll(cls, context):
        t, _s = _session(context)
        return t is not None

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.label(text="Draw on the surface:")
        grid = col.grid_flow(columns=2, align=True)
        grid.scale_y = 1.3
        for mode, text, icon in (("EDGE", "Draw", "GREASEPENCIL"), ("LOOP", "Loop", "MESH_CIRCLE"),
                                 ("CONTOUR", "Contour", "MESH_CYLINDER"), ("STRIP", "Strip", "MESH_PLANE")):
            op = grid.operator("smart_retopo.guided_draw", text=text, icon=icon)
            op.mode = mode
        col.separator()
        col.label(text="Build faces:")
        grid = col.grid_flow(columns=2, align=True)
        grid.scale_y = 1.3
        grid.operator("smart_retopo.guided_bridge", text="Bridge", icon="MOD_SKIN")
        grid.operator("smart_retopo.guided_fill", text="Fill", icon="MESH_GRID")
        grid.operator("smart_retopo.guided_local", text="Local Rebuild", icon="MOD_REMESH")
        col.separator()
        col.label(text="Edit:")
        grid = col.grid_flow(columns=2, align=True)
        grid.scale_y = 1.3
        grid.operator("smart_retopo.guided_relax", text="Relax", icon="MOD_SMOOTH")
        grid.operator("smart_retopo.guided_project", text="Project", icon="SNAP_FACE")
        grid.operator("smart_retopo.guided_resample", text="Resample", icon="IPO_LINEAR")
        grid.operator("smart_retopo.guided_erase", text="Erase", icon="X")
        op = grid.operator("smart_retopo.guided_pin", text="Pin", icon="PINNED")
        op.action = "PIN"
        op = grid.operator("smart_retopo.guided_pin", text="Unpin", icon="UNPINNED")
        op.action = "UNPIN"
        box = layout.box()
        b = box.column(align=True)
        b.label(text="Toolbar (T, Edit Mode): SR Draw, SR Loop,", icon="TOOL_SETTINGS")
        b.label(text="SR Contour, SR Strip, SR Grab, SR Relax")


class SMARTRETOPO_PT_guided_hybrid(_GBase, bpy.types.Panel):
    bl_label = "Hybrid & Automatic"
    bl_parent_id = "SMARTRETOPO_PT_guided"

    @classmethod
    def poll(cls, context):
        t, _s = _session(context)
        return t is not None

    def draw(self, context):
        g = context.scene.smart_retopo_guided
        col = self.layout.column()
        col.prop(g, "hybrid_target")
        row = col.row()
        row.scale_y = 1.3
        row.operator("smart_retopo.guided_hybrid", icon="MOD_BOOLEAN")
        col.separator()
        col.prop(g, "use_guides_in_auto")
        sub = col.column()
        sub.active = g.use_guides_in_auto
        sub.prop(g, "density_factor")
        sub.label(text="Applies to 'Optimize Mesh' in the SmartRetopo tab")


class SMARTRETOPO_PT_guided_settings(_GBase, bpy.types.Panel):
    bl_label = "Settings"
    bl_parent_id = "SMARTRETOPO_PT_guided"

    def draw(self, context):
        g = context.scene.smart_retopo_guided
        col = self.layout.column()
        col.prop(g, "vertex_count")
        sub = col.column()
        sub.active = g.vertex_count == 0
        sub.prop(g, "edge_length")
        col.prop(g, "spacing")
        sub = col.column()
        sub.active = g.spacing == "ADAPTIVE"
        sub.prop(g, "adaptivity")
        col.prop(g, "smooth")
        col.prop(g, "snap_distance")
        col.prop(g, "surface_offset")
        col.prop(g, "auto_connect")
        col.prop(g, "mirror_axis")
        col.separator()
        col.prop(g, "strip_width")
        col.prop(g, "strip_across")
        col.prop(g, "grab_radius")
        col.prop(g, "brush_radius")
        col.separator()
        col.prop(g, "guide_type")
        col.operator("smart_retopo.guided_set_type", icon="BRUSH_DATA")
        col.separator()
        col.prop(g, "bridge_rows")
        col.prop(g, "fill_relax")
        col.prop(g, "relax_iterations")
        col.prop(g, "preserve_boundaries")
        row = col.row()
        row.operator("smart_retopo.guided_overlay",
                     text="Hide Guide Colours" if g.show_overlay else "Show Guide Colours", icon="OVERLAY")


classes = (SMARTRETOPO_PT_guided, SMARTRETOPO_PT_guided_tools, SMARTRETOPO_PT_guided_hybrid,
           SMARTRETOPO_PT_guided_settings)
