"""Add-on preferences."""

from __future__ import annotations

import logging

import bpy
from bpy.props import BoolProperty


def _on_debug(self, context):
    logging.getLogger("smart_retopo").setLevel(logging.DEBUG if self.debug_logging else logging.INFO)


class SmartRetopoPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    debug_logging: BoolProperty(
        name="Debug Logging", default=False, update=_on_debug,
        description="Write detailed messages to the system console")

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "debug_logging")
        col.label(text="Warnings and errors are also written to the text block 'SmartRetopo_Log'.")


def register():
    bpy.utils.register_class(SmartRetopoPreferences)


def unregister():
    bpy.utils.unregister_class(SmartRetopoPreferences)
