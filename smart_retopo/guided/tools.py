"""Toolbar tools (left toolbar, Edit Mode) with Blender's built-in tool icons.

Each tool starts the matching Guided Retopology operator with the left
mouse button; they only act on a SmartRetopo retopology target."""

from __future__ import annotations

import bpy
from bpy.types import WorkSpaceTool


def _settings(context, layout, keys):
    g = context.scene.smart_retopo_guided
    for k in keys:
        layout.prop(g, k)


class _Base(WorkSpaceTool):
    bl_space_type = "VIEW_3D"
    bl_context_mode = "EDIT_MESH"


class SRGuidedDraw(_Base):
    bl_idname = "smart_retopo.tool_draw"
    bl_label = "SR Draw"
    bl_description = "SmartRetopo: draw an open edge flow on the high-poly surface"
    bl_icon = "ops.gpencil.draw"
    bl_keymap = (("smart_retopo.guided_draw", {"type": "LEFTMOUSE", "value": "PRESS"},
                  {"properties": [("mode", "EDGE"), ("single", True)]}),)

    def draw_settings(context, layout, tool):
        _settings(context, layout, ("vertex_count", "spacing", "auto_connect", "mirror_axis", "guide_type"))


class SRGuidedLoop(_Base):
    bl_idname = "smart_retopo.tool_loop"
    bl_label = "SR Loop"
    bl_description = "SmartRetopo: draw a closed edge loop on the high-poly surface"
    bl_icon = "ops.mesh.loopcut_slide"
    bl_keymap = (("smart_retopo.guided_draw", {"type": "LEFTMOUSE", "value": "PRESS"},
                  {"properties": [("mode", "LOOP"), ("single", True)]}),)

    def draw_settings(context, layout, tool):
        _settings(context, layout, ("vertex_count", "spacing", "mirror_axis", "guide_type"))


class SRGuidedContour(_Base):
    bl_idname = "smart_retopo.tool_contour"
    bl_label = "SR Contour"
    bl_description = "SmartRetopo: draw across an arm, leg, finger or neck to create a cross-section loop"
    bl_icon = "ops.mesh.spin"
    bl_keymap = (("smart_retopo.guided_draw", {"type": "LEFTMOUSE", "value": "PRESS"},
                  {"properties": [("mode", "CONTOUR"), ("single", True)]}),)

    def draw_settings(context, layout, tool):
        _settings(context, layout, ("vertex_count", "mirror_axis", "guide_type"))


class SRGuidedStrip(_Base):
    bl_idname = "smart_retopo.tool_strip"
    bl_label = "SR Strip"
    bl_description = "SmartRetopo: draw a strip of quads along the stroke"
    bl_icon = "ops.curve.extrude_move"
    bl_keymap = (("smart_retopo.guided_draw", {"type": "LEFTMOUSE", "value": "PRESS"},
                  {"properties": [("mode", "STRIP"), ("single", True)]}),)

    def draw_settings(context, layout, tool):
        _settings(context, layout, ("vertex_count", "strip_width", "strip_across", "mirror_axis"))


class SRGuidedGrab(_Base):
    bl_idname = "smart_retopo.tool_grab"
    bl_label = "SR Grab"
    bl_description = "SmartRetopo: drag retopology vertices along the high-poly surface"
    bl_icon = "ops.transform.translate"
    bl_keymap = (("smart_retopo.guided_grab", {"type": "LEFTMOUSE", "value": "PRESS"}, None),)

    def draw_settings(context, layout, tool):
        _settings(context, layout, ("grab_radius",))


class SRGuidedRelax(_Base):
    bl_idname = "smart_retopo.tool_relax"
    bl_label = "SR Relax"
    bl_description = "SmartRetopo: brush to even out retopology vertices on the surface"
    bl_icon = "ops.mesh.vertices_smooth"
    bl_keymap = (("smart_retopo.guided_relax_brush", {"type": "LEFTMOUSE", "value": "PRESS"}, None),)

    def draw_settings(context, layout, tool):
        _settings(context, layout, ("brush_radius", "preserve_boundaries"))


TOOLS = (SRGuidedDraw, SRGuidedLoop, SRGuidedContour, SRGuidedStrip, SRGuidedGrab, SRGuidedRelax)


def register():
    for i, cls in enumerate(TOOLS):
        bpy.utils.register_tool(cls, separator=(i == 0), group=False)


def unregister():
    for cls in reversed(TOOLS):
        try:
            bpy.utils.unregister_tool(cls)
        except (ValueError, RuntimeError, KeyError):
            pass
