"""Save / reset presets."""

from __future__ import annotations

import bpy

from .. import presets_io


class SMARTRETOPO_OT_preset_save(bpy.types.Operator):
    """Save the current values into the selected preset (stored in your user configuration)"""

    bl_idname = "smart_retopo.preset_save"
    bl_label = "Save Preset"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.smart_retopo
        if s.preset == "CUSTOM":
            self.report({"WARNING"}, "Choose the preset to overwrite first.")
            return {"CANCELLED"}
        path = presets_io.save_preset(s, s.preset)
        self.report({"INFO"}, f"Preset saved to {path}")
        return {"FINISHED"}


class SMARTRETOPO_OT_preset_reset(bpy.types.Operator):
    """Delete your saved preset changes and return to the built-in preset values"""

    bl_idname = "smart_retopo.preset_reset"
    bl_label = "Reset Presets"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        removed = presets_io.reset_user_presets()
        s = context.scene.smart_retopo
        if s.preset != "CUSTOM":
            presets_io.apply_preset(s, s.preset)
        self.report({"INFO"}, "User presets removed" if removed else "No user presets to remove")
        return {"FINISHED"}


classes = (SMARTRETOPO_OT_preset_save, SMARTRETOPO_OT_preset_reset)
