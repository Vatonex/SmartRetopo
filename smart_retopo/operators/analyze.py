"""Analyze Mesh, Show Importance Map, Paint Importance Map."""

from __future__ import annotations

import json

import bpy

from ..backends import blender_backend as bb
from ..core import mesh_analysis as ma
from ..utils import logging as slog
from . import common


class SMARTRETOPO_OT_analyze(common.JobOperatorMixin, bpy.types.Operator):
    """Analyse the active mesh (edges, curvature, silhouette, thin parts) and build the importance map"""

    bl_idname = "smart_retopo.analyze"
    bl_label = "Analyze Mesh"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def make_job(self, context):
        s = context.scene.smart_retopo
        obj = context.active_object
        self._obj_name = obj.name
        self._tm = common.get_input(obj, s)
        return ma.analyze(self._tm, common.analysis_settings(s))

    def finish(self, context, result):
        obj = bpy.data.objects.get(self._obj_name)
        if obj is None:
            raise RuntimeError("The analysed object no longer exists.")
        stored = common.importance_maps_to_object(obj, self._tm, result.importance)
        info = dict(result.stats)
        info["timings"] = result.timings
        info["stored_on_object"] = stored
        obj[common.ANALYSIS_KEY] = json.dumps(info, default=common._json_default)
        msg = (f"Analysed {result.stats['triangles']} triangles in {result.timings['total']:.1f}s: "
               f"{result.stats['feature_edges']} feature edges, {result.stats['islands']} island(s), "
               f"{result.stats['nonmanifold_edges']} non-manifold edges.")
        if not stored:
            msg += (" The importance map could not be stored as vertex group because the object's modifiers "
                    "change the vertex count; apply the modifiers to paint it manually.")
            self.report({"WARNING"}, msg)
        else:
            self.report({"INFO"}, msg)
        slog.info(msg)
        return {"FINISHED"}


class SMARTRETOPO_OT_show_importance(bpy.types.Operator):
    """Toggle the viewport display of the importance map (blue = unimportant, red = important)"""

    bl_idname = "smart_retopo.show_importance"
    bl_label = "Show Importance Map"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        me = obj.data
        attr = me.color_attributes.get(bb.IMPORTANCE_COLOR)
        if attr is None:
            self.report({"WARNING"}, "No importance map on this object. Run 'Analyze Mesh' first.")
            return {"CANCELLED"}
        # refresh colours from the (possibly hand-painted) vertex group
        w = bb.read_vertex_group(obj, bb.IMPORTANCE_GROUP)
        if w is not None:
            from ..core.importance_map import heat_colors

            bb.write_color_attribute(obj, bb.IMPORTANCE_COLOR, heat_colors(w))
            attr = me.color_attributes.get(bb.IMPORTANCE_COLOR)
        me.color_attributes.active_color = attr
        shown = False
        for area in context.screen.areas if context.screen else []:
            if area.type != "VIEW_3D":
                continue
            for space in area.spaces:
                if space.type == "VIEW_3D":
                    sh = space.shading
                    if sh.type == "SOLID" and sh.color_type == "VERTEX":
                        sh.color_type = "MATERIAL"
                    else:
                        sh.type = "SOLID"
                        sh.color_type = "VERTEX"
                        shown = True
            area.tag_redraw()
        self.report({"INFO"}, "Importance map shown" if shown else "Importance map hidden")
        return {"FINISHED"}


class SMARTRETOPO_OT_paint_importance(bpy.types.Operator):
    """Switch to Weight Paint mode on the 'SR_Importance' group to edit the importance map by hand"""

    bl_idname = "smart_retopo.paint_importance"
    bl_label = "Paint Importance Map"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        vg = obj.vertex_groups.get(bb.IMPORTANCE_GROUP)
        if vg is None:
            self.report({"WARNING"}, "No 'SR_Importance' vertex group. Run 'Analyze Mesh' first.")
            return {"CANCELLED"}
        obj.vertex_groups.active_index = vg.index
        if context.mode != "PAINT_WEIGHT":
            bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        context.scene.smart_retopo.use_manual_importance = True
        self.report({"INFO"}, "Paint importance (1 = keep detail, 0 = reduce freely). "
                              "'Manual Importance Map' has been enabled.")
        return {"FINISHED"}


classes = (SMARTRETOPO_OT_analyze, SMARTRETOPO_OT_show_importance, SMARTRETOPO_OT_paint_importance)
