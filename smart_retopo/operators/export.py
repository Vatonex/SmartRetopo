"""Export FBX (for Unreal Engine) using Blender's built-in FBX exporter."""

from __future__ import annotations

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper


class SMARTRETOPO_OT_export_fbx(bpy.types.Operator, ExportHelper):
    """Export the active object as FBX with settings suitable for Unreal Engine static meshes"""

    bl_idname = "smart_retopo.export_fbx"
    bl_label = "Export FBX"
    bl_options = {"REGISTER"}

    filename_ext = ".fbx"
    filter_glob: StringProperty(default="*.fbx", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = bpy.path.clean_name(context.active_object.name) + ".fbx"
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        if not hasattr(bpy.ops.export_scene, "fbx"):
            self.report({"ERROR"}, "Blender's FBX exporter is not available (enable the FBX format add-on).")
            return {"CANCELLED"}
        obj = context.active_object
        s = context.scene.smart_retopo
        prev_sel = list(context.selected_objects)
        for o in prev_sel:
            o.select_set(False)
        obj.select_set(True)
        try:
            res = bpy.ops.export_scene.fbx(
                filepath=self.filepath,
                use_selection=True,
                object_types={"MESH"},
                use_mesh_modifiers=True,
                mesh_smooth_type="FACE" if s.shading == "FLAT" else "EDGE",
                add_leaf_bones=False,
                bake_anim=False,
                apply_unit_scale=True,
            )
        finally:
            obj.select_set(False)
            for o in prev_sel:
                o.select_set(True)
        if "FINISHED" not in res:
            self.report({"ERROR"}, "FBX export failed.")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Exported '{obj.name}' to {self.filepath}")
        return {"FINISHED"}


classes = (SMARTRETOPO_OT_export_fbx,)
