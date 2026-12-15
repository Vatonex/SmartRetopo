"""Scene-level settings shown in the SmartRetopo sidebar panel."""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from . import presets_io
from .ui.tooltips import tip

IMPLEMENTED_MODES = {"SMART_REDUCTION", "REBUILD_TOPOLOGY", "STYLIZED_LOW_POLY"}

PRESET_ITEMS = [
    ("CUSTOM", "Custom", "Your own values"),
    ("SIMPLE_NPC", "Simple NPC", "3,000 triangles, moderate protection"),
    ("DETAILED_NPC", "Detailed NPC", "5,000 triangles, more detail"),
    ("SMALL_ENEMY", "Small Enemy", "3,000 triangles, strong silhouette protection"),
    ("STANDARD_ENEMY", "Standard Enemy", "8,000 triangles"),
    ("PLAYABLE_CHARACTER", "Playable Character", "12,000 triangles, high protection"),
    ("BOSS_ENEMY", "Boss Enemy", "25,000 triangles, highest protection"),
]


def _on_preset(self, context):
    if self.preset != "CUSTOM":
        presets_io.apply_preset(self, self.preset)


def _factor(name, default, key):
    return FloatProperty(name=name, description=tip(key), default=default, min=0.0, max=1.0,
                         subtype="FACTOR")


class SmartRetopoSettings(bpy.types.PropertyGroup):
    # ---- mode / presets
    mode: EnumProperty(
        name="Optimization Mode", description=tip("mode"),
        items=[
            ("SMART_REDUCTION", "Smart Reduction", tip("mode_smart")),
            ("REBUILD_TOPOLOGY", "Rebuild Topology", tip("mode_rebuild")),
            ("STYLIZED_LOW_POLY", "Stylized Low Poly", tip("mode_stylized")),
        ],
        default="SMART_REDUCTION",
    )
    preset: EnumProperty(name="Preset", description=tip("preset"), items=PRESET_ITEMS,
                         default="CUSTOM", update=_on_preset)

    # ---- target geometry
    target_mode: EnumProperty(
        name="Target", description=tip("target_mode"),
        items=[("COUNT", "Triangle Count", ""), ("PERCENT", "Percentage", "")], default="COUNT")
    target_tris: IntProperty(name="Target Triangle Count", description=tip("target_tris"),
                             default=5000, min=8, soft_max=50000)
    target_percent: FloatProperty(name="Target Reduction Percentage", description=tip("target_percent"),
                                  default=5.0, min=0.01, max=100.0, subtype="PERCENTAGE")
    topology: EnumProperty(name="Topology", description=tip("topology"),
                           items=[("TRIS", "Triangles", ""), ("QUADS", "Quads (joined)", "")], default="TRIS")
    quad_method: EnumProperty(
        name="Quad Method", description=tip("quad_method"),
        items=[("JOIN", "Joined Triangles", tip("quad_join")),
               ("QUADRIFLOW", "QuadriFlow (pure quads)", tip("quad_quadriflow"))],
        default="JOIN")
    rebuild_adaptivity: _factor("Adaptive Density", 0.6, "rebuild_adaptivity")
    remesh_iterations: IntProperty(name="Remesh Iterations", description=tip("remesh_iterations"),
                                   default=6, min=1, max=20)
    max_geometry_error: FloatProperty(name="Maximum Geometry Error", description=tip("max_geometry_error"),
                                      default=0.0, min=0.0, soft_max=5.0, precision=3, subtype="PERCENTAGE")

    # ---- protection
    silhouette_protection: _factor("Silhouette Protection", 0.8, "silhouette_protection")
    sharp_edge_protection: _factor("Sharp Edge Protection", 0.8, "sharp_edge_protection")
    thin_protection: _factor("Thin Geometry Protection", 0.7, "thin_protection")
    detail_preservation: _factor("Detail Preservation", 0.5, "detail_preservation")
    boundary_protection: _factor("Boundary Protection", 0.8, "boundary_protection")
    head_priority: _factor("Head Priority", 0.5, "head_priority")
    island_protection: BoolProperty(name="Mesh Island Protection", description=tip("island_protection"),
                                    default=True)
    use_manual_importance: BoolProperty(name="Manual Importance Map", description=tip("use_manual_importance"),
                                        default=False)

    # ---- stylization / analysis scale
    surface_flattening: _factor("Surface Flattening", 0.5, "surface_flattening")
    facet_strength: _factor("Facet Strength", 0.5, "facet_strength")
    small_detail_removal: _factor("Small Detail Removal", 0.5, "small_detail_removal")
    min_feature_size: FloatProperty(name="Minimum Feature Size", description=tip("min_feature_size"),
                                    default=1.0, min=0.05, max=10.0, precision=2, subtype="PERCENTAGE")
    sharp_edge_threshold: FloatProperty(name="Sharp Edge Threshold", description=tip("sharp_edge_threshold"),
                                        default=0.6109, min=0.0873, max=2.618, subtype="ANGLE")

    # ---- quality control
    use_validation: BoolProperty(name="Multi-view Validation", description=tip("use_validation"), default=True)
    n_views: IntProperty(name="Number of Camera Views", description=tip("n_views"), default=12, min=12, max=64)
    validation_resolution: IntProperty(name="View Resolution", description=tip("validation_resolution"),
                                       default=160, min=64, max=512)
    min_silhouette_similarity: FloatProperty(name="Minimum Silhouette Similarity",
                                             description=tip("min_silhouette_similarity"),
                                             default=0.97, min=0.5, max=1.0, precision=3)
    min_silhouette_similarity_stylized: FloatProperty(
        name="Minimum Silhouette Similarity", description=tip("min_silhouette_similarity_stylized"),
        default=0.95, min=0.5, max=1.0, precision=3)
    max_surface_deviation: FloatProperty(name="Maximum Surface Deviation", description=tip("max_surface_deviation"),
                                         default=1.0, min=0.01, max=20.0, precision=2, subtype="PERCENTAGE")
    max_iterations: IntProperty(name="Maximum Optimization Iterations", description=tip("max_iterations"),
                                default=4, min=1, max=10)

    # ---- output
    shading: EnumProperty(name="Shading", description=tip("shading"),
                          items=[("FLAT", "Flat", ""), ("SMOOTH_SHARP", "Smooth + Sharp Edges", "")],
                          default="FLAT")
    use_modifiers: BoolProperty(name="Use Modifiers", description=tip("use_modifiers"), default=True)
    hide_original: BoolProperty(name="Hide Original", description=tip("hide_original"), default=True)
    keep_decimate_object: BoolProperty(name="Keep Decimate Comparison Object",
                                       description=tip("keep_decimate_object"), default=True)


def register():
    bpy.utils.register_class(SmartRetopoSettings)
    bpy.types.Scene.smart_retopo = bpy.props.PointerProperty(type=SmartRetopoSettings)


def unregister():
    del bpy.types.Scene.smart_retopo
    bpy.utils.unregister_class(SmartRetopoSettings)
