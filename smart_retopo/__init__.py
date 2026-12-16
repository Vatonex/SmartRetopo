"""SmartRetopo - feature-aware polygon reduction for stylised game figures.

Phase 1 (implemented): mesh analysis, importance map, feature-aware weighted
QEM reduction, multi-view validation with automatic triangle-count
adjustment, comparison with Blender's Decimate modifier, FBX export.
See README.md for the full feature status.
"""

bl_info = {
    "name": "SmartRetopo",
    "author": "SmartRetopo contributors",
    "version": (0, 10, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar (N) > SmartRetopo",
    "description": "Feature-aware polygon reduction for AI-generated high-poly models",
    "category": "Mesh",
}

import bpy  # noqa: E402

from . import preferences, properties  # noqa: E402
from .operators import analyze, bake, compare, export, optimize, presets, segments  # noqa: E402
from .ui import panels  # noqa: E402
from . import guided  # noqa: E402  (Guided Retopology: separate module, own tab)

_classes = (
    *analyze.classes,
    *optimize.classes,
    *compare.classes,
    *segments.classes,
    *bake.classes,
    *export.classes,
    *presets.classes,
    *panels.classes,
)


def register():
    preferences.register()
    properties.register()
    for c in _classes:
        bpy.utils.register_class(c)
    guided.register()


def unregister():
    guided.unregister()
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
    properties.unregister()
    preferences.unregister()
