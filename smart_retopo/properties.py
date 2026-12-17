"""Scene-level settings shown in the SmartRetopo sidebar panel."""

from __future__ import annotations

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, StringProperty)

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


def _factor(name, default, key, **kw):
    return FloatProperty(name=name, description=tip(key), default=default, min=0.0, max=1.0,
                         subtype="FACTOR", **kw)


def _live(key):
    """Property update: refresh the live map preview that uses this setting."""
    def update(self, context):
        from .backends import preview_backend

        preview_backend.setting_changed(context, key)
    return update


def _dir_property(name, default, key):
    # Blender 4.5+ warns about "//" unless the property declares blend-relative support;
    # older versions do not know this option
    kw = dict(name=name, description=tip(key), default=default, subtype="DIR_PATH")
    try:
        return StringProperty(options={"PATH_SUPPORTS_BLEND_RELATIVE"}, **kw)
    except TypeError:
        return StringProperty(**kw)


KIND_ITEMS = [
    ("part", "Part", "Generic part"),
    ("head", "Head", "Head or face"),
    ("weapon", "Weapon / Prop", "Long, thin object such as a sword or staff"),
    ("cloth", "Cloth", "Large thin sheet such as a cape or skirt"),
    ("limb", "Limb", "Arm, leg, tail"),
    ("accessory", "Accessory", "Small attached detail"),
]


class SegmentItem(bpy.types.PropertyGroup):
    """One segment (logical face group) of an object."""
    name: StringProperty(name="Name", description=tip("segment_name"))
    kind: EnumProperty(name="Kind", description=tip("segment_kind"), items=KIND_ITEMS, default="part")
    protected: BoolProperty(name="Protect", description=tip("segment_protected"), default=False)
    detail_factor: FloatProperty(name="Detail Factor", description=tip("segment_detail_factor"), default=1.0,
                                 min=0.0, max=3.0, precision=2)
    stylize_factor: FloatProperty(name="Stylization Factor", description=tip("segment_stylize_factor"),
                                  default=1.0, min=0.0, max=2.0, precision=2)
    min_tris: IntProperty(name="Minimum Triangles", description=tip("segment_min_tris"), default=0, min=0)
    max_deviation: FloatProperty(name="Maximum Deviation", description=tip("segment_max_deviation"),
                                 default=1.0, min=0.01, max=20.0, precision=3, subtype="PERCENTAGE")
    color: FloatVectorProperty(name="Colour", subtype="COLOR", size=4, min=0.0, max=1.0,
                               default=(1, 1, 1, 1))
    # measured (read-only in the UI)
    faces: IntProperty(name="Faces", default=0)
    area_share: FloatProperty(name="Area Share", default=0.0)
    relevance: FloatProperty(name="Relevance", default=0.0)
    silhouette: FloatProperty(name="Silhouette", default=0.0)
    edge_protection: FloatProperty(name="Edge Protection", default=0.0)
    complexity: FloatProperty(name="Complexity", default=0.0)
    source: StringProperty(name="Source", default="geometry")


def _apply_uv_preset(self, context):
    from .core.uv_unwrap import UV_PRESETS

    p = UV_PRESETS[self.uv_preset]
    self.uv_island_size = p["island_size"]
    self.uv_seam_minimization = p["seam_minimization"]
    self.uv_max_distortion = p["max_distortion"]
    self.uv_segment_influence = p["segment_influence"]
    self.uv_hidden_preference = p["hidden_preference"]
    self.uv_merge_small = p["merge_small"]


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

    # ---- segments
    segment_count: IntProperty(name="Segments", description=tip("segment_count"), default=16, min=2, max=64)
    segment_detail: _factor("Segment Detail", 0.5, "segment_detail")
    segment_multiview: BoolProperty(name="Multi-view Boundaries", description=tip("segment_multiview"),
                                    default=False)
    use_segments: BoolProperty(name="Use Segments", description=tip("use_segments"), default=True)
    segment_balance: BoolProperty(name="Balance Segment Budgets", description=tip("segment_balance"),
                                  default=True)

    # ---- baking (phase 5)
    bake_resolution: EnumProperty(
        name="Texture Size", description=tip("bake_resolution"),
        items=[("256", "256 x 256", ""), ("512", "512 x 512", ""), ("1024", "1024 x 1024", ""),
               ("2048", "2048 x 2048", "")], default="2048")      # until 0.16: 1024
    bake_antialiasing: IntProperty(name="Edge Anti-Aliasing", description=tip("bake_antialiasing"), default=2,
                                   min=1, max=4, update=_live("bake_antialiasing"))
    bake_padding: IntProperty(name="Padding", description=tip("bake_padding"), default=16, min=2, max=64,
                              subtype="PIXEL", update=_live("bake_padding"))
    bake_ao: BoolProperty(name="Ambient Occlusion", description=tip("bake_ao"), default=True)
    bake_curvature: BoolProperty(name="Curvature Map", description=tip("bake_curvature"), default=True)
    bake_edge_wear: BoolProperty(name="Edge Wear Mask", description=tip("bake_edge_wear"), default=True)
    bake_edge_highlight: BoolProperty(name="Edge Highlight Mask", description=tip("bake_edge_highlight"),
                                      default=True)
    hl_edge_angle: FloatProperty(name="Highlight Edge Angle", description=tip("hl_edge_angle"),
                                 default=1.2217304763960306, min=0.3490658503988659, max=2.792526803190927,
                                 subtype="ANGLE", update=_live("hl_edge_angle"))
    hl_tip_angle: FloatProperty(name="Tip Sharpness", description=tip("hl_tip_angle"), default=1.7453292519943295,
                                min=0.3490658503988659, max=5.235987755982989, subtype="ANGLE",
                                update=_live("hl_tip_angle"))
    hl_width: FloatProperty(name="Highlight Width", description=tip("hl_width"), default=0.08, min=0.02, max=1.0,
                            precision=2, subtype="PERCENTAGE", update=_live("hl_width"))
    hl_length: FloatProperty(name="Highlight Length", description=tip("hl_length"), default=2.0, min=0.0, max=20.0,
                             precision=1, subtype="PERCENTAGE", update=_live("hl_length"))
    hl_min_length: FloatProperty(name="Highlight Min Length", description=tip("hl_min_length"), default=1.5,
                                 min=0.0, max=20.0, precision=1, subtype="PERCENTAGE", update=_live("hl_min_length"))
    hl_variation: _factor("Highlight Variation", 0.0, "hl_variation", update=_live("hl_variation"))
    hl_opacity: _factor("Highlight Opacity", 0.6, "hl_opacity", update=_live("hl_opacity"))
    wear_corner_dots: BoolProperty(name="Corner Dots", description=tip("wear_corner_dots"), default=False,
                                   update=_live("wear_corner_dots"))
    hl_glow: FloatProperty(name="Glow Strength", description=tip("hl_glow"), default=1.0, min=0.0, max=50.0,
                           update=_live("hl_glow"))
    curvature_mode: EnumProperty(update=_live("curvature_mode"), 
        name="Curvature Mode", description=tip("curvature_mode"),
        items=[("LEGACY", "Legacy", tip("curv_legacy")), ("SIGNED", "Signed Curvature", tip("curv_signed")),
               ("SHARP", "Sharp Curvature", tip("curv_sharp")), ("BROAD", "Broad Curvature", tip("curv_broad"))],
        default="LEGACY")
    curv_convex_strength: FloatProperty(update=_live("curv_convex_strength"), name="Convex Strength", description=tip("curv_convex_strength"),
                                        default=1.0, min=0.0, max=4.0)
    curv_concave_strength: FloatProperty(update=_live("curv_concave_strength"), name="Concave Strength", description=tip("curv_concave_strength"),
                                         default=1.0, min=0.0, max=4.0)
    curv_radius: FloatProperty(update=_live("curv_radius"), name="Curvature Radius", description=tip("curv_radius"), default=2.0, min=0.2,
                               max=10.0, precision=2, subtype="PERCENTAGE")
    curv_edge_width: FloatProperty(update=_live("curv_edge_width"), name="Edge Width", description=tip("curv_edge_width"), default=0.4, min=0.05,
                                   max=3.0, precision=2, subtype="PERCENTAGE")
    curv_min_angle: FloatProperty(update=_live("curv_min_angle"), name="Minimum Edge Angle", description=tip("curv_min_angle"),
                                  default=0.17453292519943295, min=0.0, max=1.2217304763960306, subtype="ANGLE")
    curv_micro_filter: FloatProperty(update=_live("curv_micro_filter"), name="Micro Facet Filter", description=tip("curv_micro_filter"), default=1.5,
                                     min=0.0, max=20.0, precision=1, subtype="PERCENTAGE")
    curv_contrast: FloatProperty(update=_live("curv_contrast"), name="Curvature Contrast", description=tip("curv_contrast"), default=1.5,
                                 min=0.25, max=8.0)
    curv_falloff: FloatProperty(update=_live("curv_falloff"), name="Transition Falloff", description=tip("curv_falloff"), default=0.5,
                                min=0.0, max=1.0, subtype="FACTOR")
    curv_smoothing: IntProperty(update=_live("curv_smoothing"), name="Smoothing Iterations", description=tip("curv_smoothing"), default=2,
                                min=0, max=20)
    curv_preview: EnumProperty(
        name="Preview", description=tip("curv_preview"),
        items=[("OFF", "Bake Material", tip("curv_preview_off")), ("SIGNED", "Signed Curvature", tip("curv_preview_signed")),
               ("CONVEX", "Convex Only", tip("curv_preview_convex")), ("CONCAVE", "Concave Only", tip("curv_preview_concave")),
               ("MATERIAL", "Material Preview", tip("curv_preview_material"))], default="OFF")
    curvature_source: EnumProperty(update=_live("curvature_source"), 
        name="Edge Source", description=tip("curvature_source"),
        items=[("LOW", "Result Edges", tip("curvature_low")),
               ("HIGH", "Original Surface", tip("curvature_high"))], default="LOW")
    wear_edge_angle: FloatProperty(update=_live("wear_edge_angle"), name="Wear Edge Angle", description=tip("wear_edge_angle"),
                                   default=0.2618, min=0.0873, max=2.0944, subtype="ANGLE")
    wear_min_length: FloatProperty(update=_live("wear_min_length"), name="Wear Min Length", description=tip("wear_min_length"), default=3.0,
                                   min=0.0, max=30.0, precision=1, subtype="PERCENTAGE")
    wear_style: EnumProperty(update=_live("wear_style"), 
        name="Wear Style", description=tip("wear_style"),
        items=[("WORN", "Worn", tip("wear_worn")), ("SOFT", "Soft", tip("wear_soft"))], default="WORN")
    wear_width: FloatProperty(update=_live("wear_width"), name="Wear Width", description=tip("wear_width"), default=0.4, min=0.05,
                              max=5.0, precision=2, subtype="PERCENTAGE")
    wear_variation: _factor("Wear Variation", 1.0, "wear_variation", update=_live("wear_variation"))
    bake_ray_distance: FloatProperty(update=_live("bake_ray_distance"), name="Ray Distance", description=tip("bake_ray_distance"), default=2.0,
                                     min=0.05, max=20.0, precision=2, subtype="PERCENTAGE")
    ao_source: EnumProperty(update=_live("ao_source"), 
        name="AO Source", description=tip("ao_source"),
        items=[("RESULT", "Result", tip("ao_result")), ("ORIGINAL", "Original", tip("ao_original"))],
        default="RESULT")
    ao_smoothing: FloatProperty(update=_live("ao_smoothing"), name="AO Smoothing", description=tip("ao_smoothing"), default=2.0, min=0.0,
                                max=10.0, precision=1)
    ao_distance: FloatProperty(update=_live("ao_distance"), name="AO Distance", description=tip("ao_distance"), default=6.0, min=0.5,
                               max=100.0, precision=1, subtype="PERCENTAGE")
    ao_samples: IntProperty(update=_live("ao_samples"), name="AO Samples", description=tip("ao_samples"), default=256, min=4, max=4096)
    # ---- map settings tabs and live preview (0.14)
    bake_map_tab: EnumProperty(
        name="Map", description=tip("bake_map_tab"),
        items=[("AO", "AO", tip("tab_ao"), "SHADING_SOLID", 0),
               ("CURVATURE", "Curvature", tip("tab_curvature"), "SPHERECURVE", 1),
               ("EDGE_WEAR", "Edge Wear", tip("tab_edge_wear"), "MOD_EDGESPLIT", 2),
               ("HIGHLIGHT", "Highlight", tip("tab_highlight"), "LIGHT_SUN", 4),
               ("UV", "UVs", tip("tab_uv"), "UV", 3)], default="AO")
    live_resolution: EnumProperty(
        name="Preview Size", description=tip("live_resolution"),
        items=[("256", "256 px", ""), ("512", "512 px", ""), ("1024", "1024 px", "")], default="512",
        update=_live("live_resolution"))
    live_display: EnumProperty(
        name="Show", description=tip("live_display"),
        items=[("MATERIAL", "On Base Color", tip("live_display_material")),
               ("MAP", "Map Only", tip("live_display_map"))], default="MATERIAL", update=_live("live_display"))
    live_curv_view: EnumProperty(
        name="Curvature View", description=tip("live_curv_view"),
        items=[("SIGNED", "Signed", tip("curv_preview_signed")), ("CONVEX", "Convex Only", tip("curv_preview_convex")),
               ("CONCAVE", "Concave Only", tip("curv_preview_concave"))], default="SIGNED",
        update=_live("live_curv_view"))
    uv_method: EnumProperty(
        name="UV Method", description=tip("uv_method"),
        items=[("XATLAS", "Legacy xatlas", tip("uv_xatlas")),
               ("XATLAS_OPT", "Optimized xatlas", tip("uv_xatlas_opt")),
               ("COMPONENT", "Component-aware Unwrap", tip("uv_component")),
               ("SMART", "Smart UV Project", tip("uv_smart")),
               ("CHARTS", "Planar Charts", tip("uv_charts"))], default="COMPONENT")   # until 0.16: XATLAS
    uv_preset: EnumProperty(
        name="UV Preset", description=tip("uv_preset"),
        items=[("PRECISE", "Precise", tip("uv_preset_precise")),
               ("BALANCED", "Balanced", tip("uv_preset_balanced")),
               ("LARGE_COMPONENTS", "Large Components", tip("uv_preset_large"))],
        default="LARGE_COMPONENTS", update=_apply_uv_preset)
    uv_island_size: EnumProperty(
        name="Island Size", description=tip("uv_island_size"),
        items=[("SMALL", "Small", tip("uv_island_small")), ("MEDIUM", "Medium", tip("uv_island_medium")),
               ("LARGE", "Large", tip("uv_island_large"))], default="LARGE")
    uv_seam_minimization: FloatProperty(name="Seam Minimization", description=tip("uv_seam_minimization"),
                                        default=0.9, min=0.0, max=1.0, subtype="FACTOR")
    uv_max_distortion: FloatProperty(name="Maximum UV Distortion", description=tip("uv_max_distortion"),
                                     default=1.6, min=1.05, max=3.0, precision=2)
    uv_segment_influence: FloatProperty(name="Segment Boundary Influence", description=tip("uv_segment_influence"),
                                        default=0.4, min=0.0, max=1.0, subtype="FACTOR")
    uv_hidden_preference: FloatProperty(name="Hidden Seam Preference", description=tip("uv_hidden_preference"),
                                        default=0.6, min=0.0, max=1.0, subtype="FACTOR")
    uv_merge_small: BoolProperty(name="Merge Small Islands", description=tip("uv_merge_small"), default=True)
    uv_uniform_texel: BoolProperty(name="Uniform Texel Density", description=tip("uv_uniform_texel"), default=True)
    uv_padding: IntProperty(name="UV Padding", description=tip("uv_padding"), default=4, min=1, max=32,
                            subtype="PIXEL")
    recreate_uvs: BoolProperty(name="Recreate UVs", description=tip("recreate_uvs"), default=False)
    uv_segment_seams: BoolProperty(name="Seams at Segments", description=tip("uv_segment_seams"), default=True)
    bake_output_dir: _dir_property("Output Folder", "//SmartRetopo_Bake/", "bake_output_dir")


def register():
    bpy.utils.register_class(SegmentItem)
    bpy.utils.register_class(SmartRetopoSettings)
    bpy.types.Scene.smart_retopo = bpy.props.PointerProperty(type=SmartRetopoSettings)
    bpy.types.Object.sr_segments = CollectionProperty(type=SegmentItem)
    bpy.types.Object.sr_segment_index = IntProperty(name="Active Segment", default=0, min=0)


def unregister():
    del bpy.types.Object.sr_segment_index
    del bpy.types.Object.sr_segments
    del bpy.types.Scene.smart_retopo
    bpy.utils.unregister_class(SmartRetopoSettings)
    bpy.utils.unregister_class(SegmentItem)
