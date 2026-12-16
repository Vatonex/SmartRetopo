"""Guided Retopology: interactive, drawing-based retopology on the surface of
the high-poly model. A separate module with its own sidebar tab, settings and
target object; it does not change the automatic workflow."""

from __future__ import annotations

import bpy

from . import draw, operators, properties, tools, ui

_classes = (*operators.classes, *ui.classes)


def register():
    properties.register()
    for c in _classes:
        bpy.utils.register_class(c)
    tools.register()


def unregister():
    tools.unregister()
    draw.unregister()
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
    properties.unregister()
