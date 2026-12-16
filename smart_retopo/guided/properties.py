"""Settings of Guided Retopology (separate from the automatic workflow's settings)."""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

TIPS = {
    "vertex_count": "Vertices per drawn stroke or loop (0 = use Target Edge Length)",
    "edge_length": "Target edge length in percent of the model size, used when Vertex Count is 0",
    "spacing": "Vertex distribution along a stroke",
    "spacing_uniform": "Equal distances along the stroke",
    "spacing_adaptive": "More vertices where the stroke bends",
    "adaptivity": "Adaptive spacing: how strongly bends attract vertices",
    "smooth": "Smoothing passes applied to the drawn stroke before resampling",
    "snap_distance": ("Connect distance in percent of the model size: stroke ends this close to existing vertices "
                      "join them, and strokes whose ends are this close become closed loops"),
    "surface_offset": "Distance of new vertices above the surface (percent of the model size), avoids z-fighting",
    "auto_connect": "Join stroke ends to existing vertices within the Snap Distance",
    "guide_type": "Type stored on newly drawn edges (shown in its own colour)",
    "bridge_rows": "Loop Bridge: extra edge loops between the two chains (equal vertex counts only)",
    "fill_relax": "Smart Patch Fill: relax passes for the new inner vertices (re-projected to the surface)",
    "relax_iterations": "Relax: smoothing passes (vertices stay on the surface)",
    "preserve_boundaries": "Relax: keep open boundary vertices fixed",
    "show_overlay": "Draw guide types and pinned vertices in colour in the viewport",
    "strip_width": "Draw Strip: width of the quad strip in percent of the model size",
    "strip_across": "Draw Strip: quads across the strip (Quad Density)",
    "mirror_axis": ("Mirror Draw: also add every stroke mirrored across this object axis, projected onto the "
                    "opposite surface. Skipped where the model is not symmetric (farther than the Snap Distance)"),
    "grab_radius": "Grab: radius of the falloff in percent of the model size (0 = only the grabbed vertex)",
    "brush_radius": "Relax brush: radius in pixels",
    "use_guides_in_auto": ("Use the typed guide lines of this model's retopology target in 'Optimize Mesh' "
                           "(Smart Reduction and Rebuild Topology). Off: the automatic workflow ignores them"),
    "density_factor": "Density Guides: polygon density near the line (2 = twice as dense, 0.5 = half)",
    "hybrid_target": "Hybrid: triangles for the automatically optimised rest of the model",
}


class GuidedSettings(bpy.types.PropertyGroup):
    vertex_count: IntProperty(name="Vertex Count", description=TIPS["vertex_count"], default=12, min=0, max=500)
    edge_length: FloatProperty(name="Target Edge Length", description=TIPS["edge_length"], default=2.0,
                               min=0.05, max=50.0, precision=2, subtype="PERCENTAGE")
    spacing: EnumProperty(name="Spacing", description=TIPS["spacing"],
                          items=[("UNIFORM", "Uniform", TIPS["spacing_uniform"]),
                                 ("ADAPTIVE", "Adaptive", TIPS["spacing_adaptive"])], default="UNIFORM")
    adaptivity: FloatProperty(name="Adaptivity", description=TIPS["adaptivity"], default=0.5, min=0.0, max=1.0,
                              subtype="FACTOR")
    smooth: IntProperty(name="Stroke Smoothing", description=TIPS["smooth"], default=2, min=0, max=20)
    snap_distance: FloatProperty(name="Snap Distance", description=TIPS["snap_distance"], default=2.0, min=0.0,
                                 max=20.0, precision=2, subtype="PERCENTAGE")
    surface_offset: FloatProperty(name="Surface Offset", description=TIPS["surface_offset"], default=0.05,
                                  min=0.0, max=5.0, precision=3, subtype="PERCENTAGE")
    auto_connect: BoolProperty(name="Auto Connect", description=TIPS["auto_connect"], default=True)
    guide_type: EnumProperty(
        name="Guide Type", description=TIPS["guide_type"],
        items=[("GEOMETRY", "Geometry", "Plain retopology edges"),
               ("HARD", "Hard Constraint", "Edge flow that must be kept"),
               ("SOFT", "Soft Constraint", "Preferred direction of the topology"),
               ("BOUNDARY", "Region Boundary", "Border between optimisation regions"),
               ("DENSITY", "Density Guide", "Area that needs more or fewer polygons")],
        default="GEOMETRY")
    bridge_rows: IntProperty(name="Bridge Rows", description=TIPS["bridge_rows"], default=0, min=0, max=50)
    fill_relax: IntProperty(name="Fill Relax", description=TIPS["fill_relax"], default=3, min=0, max=50)
    relax_iterations: IntProperty(name="Relax Iterations", description=TIPS["relax_iterations"], default=5, min=1,
                                  max=100)
    preserve_boundaries: BoolProperty(name="Preserve Boundaries", description=TIPS["preserve_boundaries"],
                                      default=True)
    strip_width: FloatProperty(name="Strip Width", description=TIPS["strip_width"], default=4.0, min=0.1,
                               max=50.0, precision=2, subtype="PERCENTAGE")
    strip_across: IntProperty(name="Quad Density", description=TIPS["strip_across"], default=1, min=1, max=20)
    mirror_axis: EnumProperty(name="Mirror Axis", description=TIPS["mirror_axis"],
                              items=[("NONE", "Off", ""), ("X", "X", ""), ("Y", "Y", ""), ("Z", "Z", "")],
                              default="NONE")
    grab_radius: FloatProperty(name="Grab Radius", description=TIPS["grab_radius"], default=3.0, min=0.0,
                               max=50.0, precision=2, subtype="PERCENTAGE")
    brush_radius: IntProperty(name="Brush Radius", description=TIPS["brush_radius"], default=40, min=5, max=400)
    use_guides_in_auto: BoolProperty(name="Use Guides in Optimize Mesh", description=TIPS["use_guides_in_auto"],
                                     default=False)
    density_factor: FloatProperty(name="Density Factor", description=TIPS["density_factor"], default=2.0,
                                  min=0.1, max=10.0)
    hybrid_target: IntProperty(name="Hybrid Triangles", description=TIPS["hybrid_target"], default=4000, min=50)
    show_overlay: BoolProperty(name="Guide Overlay", description=TIPS["show_overlay"], default=True)


def register():
    bpy.utils.register_class(GuidedSettings)
    bpy.types.Scene.smart_retopo_guided = bpy.props.PointerProperty(type=GuidedSettings)


def unregister():
    del bpy.types.Scene.smart_retopo_guided
    bpy.utils.unregister_class(GuidedSettings)
