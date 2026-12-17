"""SmartRetopo panel in the 3D Viewport sidebar (N panel)."""

from __future__ import annotations

import json

import bpy
import numpy as np

from ..core.validation import format_metric
from ..operators import common
from ..properties import IMPLEMENTED_MODES

CATEGORY = "SmartRetopo"


class _Base:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY


class SMARTRETOPO_PT_main(_Base, bpy.types.Panel):
    bl_label = "SmartRetopo"
    bl_idname = "SMARTRETOPO_PT_main"

    def draw(self, context):
        s = context.scene.smart_retopo
        layout = self.layout
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            layout.label(text="Select a mesh object", icon="INFO")
        else:
            me = obj.data
            box = layout.box()
            box.label(text=obj.name, icon="OBJECT_DATA")
            row = box.row()
            row.label(text=f"Vertices: {len(me.vertices):,}")
            row.label(text=f"Triangles: {_triangle_count(me):,}")
            if obj.get(common.RESULT_SOURCE_KEY):
                box.label(text=f"Result of: {obj[common.RESULT_SOURCE_KEY]}", icon="LINKED")
        layout.prop(s, "mode")
        if s.mode not in IMPLEMENTED_MODES:
            layout.label(text="This mode is not implemented yet.", icon="ERROR")
        row = layout.row(align=True)
        row.prop(s, "preset")
        row.operator("smart_retopo.preset_save", text="", icon="FILE_TICK")
        row.operator("smart_retopo.preset_reset", text="", icon="LOOP_BACK")


class SMARTRETOPO_PT_target(_Base, bpy.types.Panel):
    bl_label = "Target Geometry"
    bl_parent_id = "SMARTRETOPO_PT_main"

    def draw(self, context):
        s = context.scene.smart_retopo
        col = self.layout.column()
        col.prop(s, "target_mode", expand=True)
        if s.target_mode == "COUNT":
            col.prop(s, "target_tris")
        else:
            col.prop(s, "target_percent")
        col.prop(s, "topology")
        if s.mode == "REBUILD_TOPOLOGY":
            if s.topology == "QUADS":
                col.prop(s, "quad_method")
            col.label(text="Rebuild Topology:", icon="MOD_REMESH")
            col.prop(s, "rebuild_adaptivity", slider=True)
            col.prop(s, "remesh_iterations")
        col.prop(s, "max_geometry_error")
        col.prop(s, "shading")
        col.prop(s, "use_modifiers")


class SMARTRETOPO_PT_protection(_Base, bpy.types.Panel):
    bl_label = "Geometry Protection"
    bl_parent_id = "SMARTRETOPO_PT_main"

    def draw(self, context):
        s = context.scene.smart_retopo
        col = self.layout.column()
        col.prop(s, "silhouette_protection", slider=True)
        col.prop(s, "sharp_edge_protection", slider=True)
        col.prop(s, "thin_protection", slider=True)
        col.prop(s, "detail_preservation", slider=True)
        col.prop(s, "boundary_protection", slider=True)
        col.prop(s, "head_priority", slider=True)
        col.prop(s, "island_protection")
        row = col.row(align=True)
        row.prop(s, "use_manual_importance")
        row.operator("smart_retopo.paint_importance", text="", icon="BRUSH_DATA")


class SMARTRETOPO_PT_stylization(_Base, bpy.types.Panel):
    bl_label = "Stylization / Analysis Scale"
    bl_parent_id = "SMARTRETOPO_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s = context.scene.smart_retopo
        col = self.layout.column()
        col.label(text="Used by the analysis:")
        col.prop(s, "min_feature_size")
        col.prop(s, "sharp_edge_threshold")
        col.separator()
        sub = col.column()
        if s.mode == "STYLIZED_LOW_POLY":
            sub.label(text="Stylized Low Poly:", icon="MOD_DECIM")
        else:
            sub.label(text="Only used in 'Stylized Low Poly' mode", icon="INFO")
            sub.enabled = False
        sub.prop(s, "surface_flattening", slider=True)
        sub.prop(s, "facet_strength", slider=True)
        sub.prop(s, "small_detail_removal", slider=True)


class SMARTRETOPO_PT_quality(_Base, bpy.types.Panel):
    bl_label = "Quality Control"
    bl_parent_id = "SMARTRETOPO_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(context.scene.smart_retopo, "use_validation", text="")

    def draw(self, context):
        s = context.scene.smart_retopo
        col = self.layout.column()
        col.active = s.use_validation
        col.prop(s, "n_views")
        col.prop(s, "validation_resolution")
        if s.mode == "STYLIZED_LOW_POLY":
            col.prop(s, "min_silhouette_similarity_stylized")
        else:
            col.prop(s, "min_silhouette_similarity")
        col.prop(s, "max_surface_deviation")
        col.prop(s, "max_iterations")


class SMARTRETOPO_UL_segments(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        sw = row.row()
        sw.scale_x = 0.3
        sw.prop(item, "color", text="", emboss=False)
        row.prop(item, "name", text="", emboss=False)
        row.label(text=f"{100 * item.area_share:.0f}%")
        row.prop(item, "protected", text="", icon="LOCKED" if item.protected else "UNLOCKED", emboss=False)


class SMARTRETOPO_PT_segments(_Base, bpy.types.Panel):
    bl_label = "Segments"
    bl_parent_id = "SMARTRETOPO_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(context.scene.smart_retopo, "use_segments", text="")

    def draw(self, context):
        s = context.scene.smart_retopo
        obj = context.active_object
        col = self.layout.column()
        row = col.row(align=True)
        row.prop(s, "segment_count")
        row.prop(s, "segment_detail", text="Detail")
        col.prop(s, "segment_multiview")
        row = col.row(align=True)
        row.scale_y = 1.2
        row.operator("smart_retopo.segment", icon="MOD_EXPLODE")
        row.operator("smart_retopo.show_segments", text="", icon="COLOR")
        if obj is None or obj.type != "MESH" or len(obj.sr_segments) == 0:
            col.label(text="No segments on the active object.")
            return
        col.template_list("SMARTRETOPO_UL_segments", "", obj, "sr_segments", obj, "sr_segment_index", rows=5)
        grid = col.grid_flow(columns=2, align=True)
        grid.operator("smart_retopo.segment_select", text="Select", icon="RESTRICT_SELECT_OFF")
        grid.operator("smart_retopo.segment_split", text="Split", icon="MOD_EDGESPLIT")
        grid.operator("smart_retopo.segment_merge", text="Merge Selected", icon="AUTOMERGE_ON")
        grid.operator("smart_retopo.segment_assign", text="Selection to New", icon="ADD")
        idx = obj.sr_segment_index
        if 0 <= idx < len(obj.sr_segments):
            it = obj.sr_segments[idx]
            box = col.box()
            b = box.column()
            b.prop(it, "kind")
            b.prop(it, "protected")
            b.prop(it, "detail_factor")
            b.prop(it, "stylize_factor")
            b.prop(it, "min_tris")
            b.prop(it, "max_deviation")
            b.label(text=f"{it.faces:,} faces, {100 * it.area_share:.1f}% of the surface")
            b.label(text=f"Relevance {it.relevance:.2f}, silhouette {it.silhouette:.2f}, edges {it.edge_protection:.2f}")
        col.prop(s, "segment_balance")
        col.operator("smart_retopo.segment_clear", icon="X")


class SMARTRETOPO_PT_bake(_Base, bpy.types.Panel):
    bl_label = "Baking"
    bl_parent_id = "SMARTRETOPO_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        from ..backends import preview_backend as pv

        s = context.scene.smart_retopo
        obj = context.active_object
        col = self.layout.column()
        col.prop(s, "bake_resolution")
        row = col.row(align=True)
        row.prop(s, "bake_antialiasing", text="Anti-Aliasing")
        row.prop(s, "bake_padding")
        row = col.row(align=True)
        row.prop(s, "bake_ao")
        row.prop(s, "bake_curvature")
        row = col.row(align=True)
        row.prop(s, "bake_edge_wear")
        row.prop(s, "bake_edge_highlight", text="Highlight")
        col.separator()
        row = col.row(align=True)
        row.prop(s, "bake_map_tab", expand=True)
        box = col.box().column()
        tab = s.bake_map_tab
        live = pv.active_map(obj) if obj is not None and obj.type == "MESH" else None
        tab_map = {"AO": "ao", "CURVATURE": "curvature", "EDGE_WEAR": "edge_wear",
                   "HIGHLIGHT": "edge_highlight"}.get(tab)
        if tab_map:
            on = live == tab_map
            r = box.row(align=True)
            op = r.operator("smart_retopo.live_preview", text="Preview On" if on else "Preview Off",
                            icon="HIDE_OFF" if on else "HIDE_ON", depress=on)
            op.map = tab
            r.prop(s, "live_resolution", text="")
            if on:
                r.operator("smart_retopo.live_refresh", text="", icon="FILE_REFRESH")
                box.prop(s, "live_display")
                if s.live_display == "MATERIAL":
                    box.operator("smart_retopo.new_palette", icon="COLOR")
                elif tab_map == "curvature":
                    box.prop(s, "live_curv_view")
                msg = pv.status(obj)
                if msg:
                    box.label(text=msg, icon="INFO")
            box.separator()
        if tab == "AO":
            sub = box.column()
            sub.active = s.bake_ao
            sub.prop(s, "ao_source")
            sub.prop(s, "ao_distance")
            sub.prop(s, "ao_samples")
            sub.prop(s, "ao_smoothing")
            r = sub.column()
            r.active = s.ao_source == "ORIGINAL"
            r.prop(s, "bake_ray_distance")
        elif tab == "CURVATURE":
            sub = box.column()
            sub.active = s.bake_curvature
            sub.prop(s, "curvature_mode")
            if s.curvature_mode != "LEGACY":
                sub.prop(s, "curv_convex_strength")
                sub.prop(s, "curv_concave_strength")
                r = sub.column()
                r.active = s.curvature_mode in {"SIGNED", "BROAD"}
                r.prop(s, "curv_radius")
                r = sub.column()
                r.active = s.curvature_mode in {"SIGNED", "SHARP"}
                r.prop(s, "curv_edge_width")
                r.prop(s, "curv_falloff")
                sub.prop(s, "curv_min_angle")
                sub.prop(s, "curv_micro_filter")
                sub.prop(s, "curv_contrast")
                sub.prop(s, "curv_smoothing")
            else:
                sub.prop(s, "curvature_source")
                r = sub.column()
                r.active = s.curvature_source == "HIGH"
                r.prop(s, "bake_ray_distance")
        elif tab == "EDGE_WEAR":
            sub = box.column()
            sub.active = s.bake_edge_wear
            sub.prop(s, "curvature_source")
            if s.curvature_source == "LOW":
                sub.prop(s, "wear_style")
                sub.prop(s, "wear_edge_angle")
                sub.prop(s, "wear_min_length")
                sub.prop(s, "wear_width")
                if s.wear_style == "WORN":
                    sub.prop(s, "wear_variation")
                    sub.prop(s, "wear_corner_dots")
            else:
                sub.prop(s, "bake_ray_distance")
        elif tab == "HIGHLIGHT":
            sub = box.column()
            sub.active = s.bake_edge_highlight
            sub.prop(s, "hl_edge_angle")
            sub.prop(s, "hl_tip_angle")
            sub.prop(s, "hl_width")
            sub.prop(s, "hl_length")
            sub.prop(s, "hl_min_length")
            sub.prop(s, "hl_variation")
            sub.prop(s, "hl_opacity")
            sub.prop(s, "hl_glow")
        else:
            box.prop(s, "uv_method")
            box.prop(s, "recreate_uvs")
            sub = box.row()
            sub.active = s.uv_method == "XATLAS"
            sub.prop(s, "uv_segment_seams")
            if s.uv_method in {"XATLAS_OPT", "COMPONENT"}:
                b2 = box.box().column()
                b2.prop(s, "uv_preset")
                b2.prop(s, "uv_island_size")
                b2.prop(s, "uv_seam_minimization")
                b2.prop(s, "uv_max_distortion")
                sub = b2.column()
                sub.active = s.uv_method == "COMPONENT"
                sub.prop(s, "uv_segment_influence")
                sub.prop(s, "uv_hidden_preference")
                b2.prop(s, "uv_merge_small")
                b2.prop(s, "uv_uniform_texel")
                b2.prop(s, "uv_padding")
            box.operator("smart_retopo.create_uvs", icon="UV")
        col.separator()
        row = col.row(align=True)
        row.label(text="Baked Maps:")
        row.prop(s, "curv_preview", text="")
        row.operator("smart_retopo.bake_preview", text="Show", icon="SHADING_TEXTURE")
        row.operator("smart_retopo.new_palette", text="", icon="COLOR")
        col.prop(s, "bake_output_dir")


class SMARTRETOPO_PT_actions(_Base, bpy.types.Panel):
    bl_label = "Actions"
    bl_parent_id = "SMARTRETOPO_PT_main"

    def draw(self, context):
        s = context.scene.smart_retopo
        col = self.layout.column(align=True)
        col.operator("smart_retopo.analyze", icon="VIEWZOOM")
        row = col.row(align=True)
        row.operator("smart_retopo.show_importance", icon="COLOR")
        row.operator("smart_retopo.paint_importance", text="Paint", icon="BRUSH_DATA")
        col.separator()
        op = col.operator("smart_retopo.optimize", text="Generate Preview", icon="HIDE_OFF")
        op.preview = True
        big = col.row(align=True)
        big.scale_y = 1.4
        op = big.operator("smart_retopo.optimize", text="Optimize Mesh", icon="MOD_DECIM")
        op.preview = False
        col.separator()
        col.operator("smart_retopo.compare", icon="ARROW_LEFTRIGHT")
        col.prop(s, "keep_decimate_object")
        col.prop(s, "hide_original")
        col.separator()
        col.operator("smart_retopo.bake", icon="TEXTURE")
        col.operator("smart_retopo.export_fbx", icon="EXPORT")


class SMARTRETOPO_PT_results(_Base, bpy.types.Panel):
    bl_label = "Results"
    bl_parent_id = "SMARTRETOPO_PT_main"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        rep = common.load_report(obj)
        if rep is None:
            if obj is not None and common.ANALYSIS_KEY in obj:
                try:
                    a = json.loads(obj[common.ANALYSIS_KEY])
                except ValueError:
                    a = None
                if a:
                    col = layout.column(align=True)
                    col.label(text="Last analysis:")
                    for k in ("triangles", "feature_edges", "islands", "boundary_edges", "nonmanifold_edges",
                              "degenerate_triangles", "thin_vertices"):
                        if k in a:
                            col.label(text=f"  {k.replace('_', ' ').capitalize()}: {a[k]:,}")
                    return
            layout.label(text="No results for the active object.")
            return
        col = layout.column(align=True)
        col.label(text=f"{rep['input_triangles']:,} -> {rep['output_triangles']:,} triangles "
                       f"(target {rep['target_triangles']:,})")
        col.label(text=f"Time: {rep.get('seconds_total', 0):.1f}s")
        for w in rep.get("warnings", []):
            for chunk in _wrap(w, 48):
                col.label(text=chunk, icon="ERROR")
        reb = rep.get("rebuild")
        if reb:
            col.label(text=f"Triangle quality {reb['triangle_quality_mean']:.2f}, "
                           f"valence 6: {reb['valence6_pct']:.0f}%")
        sty = rep.get("stylization")
        if sty:
            col.label(text=f"Flat facets: {sty['flat_facets']:,} "
                           f"({100 * sty['area_in_multi_triangle_facets']:.0f}% of area in multi-triangle facets)")
        segr = rep.get("segments")
        if segr:
            devs = [r["p95_deviation_pct"] for r in segr["segments"] if r["p95_deviation_pct"] is not None]
            if devs:
                worst = max(segr["segments"], key=lambda r: r["p95_deviation_pct"] or 0.0)
                col.label(text=f"{segr['count']} segments, largest deviation {max(devs):.3f}% ({worst['name']})")
        bake = rep.get("bake")
        if bake:
            col.label(text=f"Baked {len(bake['files'])} map(s), {bake['resolution']} px, "
                           f"{bake['seconds']['total']:.1f}s", icon="TEXTURE")
        m = rep.get("metrics")
        if not m:
            col.label(text="Quality not validated.")
        else:
            box = layout.box()
            bc = box.column(align=True)
            for key in ("silhouette_iou_min", "contour_dev_mean_pct", "chamfer_pct", "hausdorff_pct",
                        "p95_distance_pct", "surface_normal_dev_deg", "visible_edge_recall",
                        "degenerate_triangles", "nonmanifold_edges", "lost_islands"):
                if key in m:
                    label, val = format_metric(key, m[key])
                    row = bc.row()
                    row.label(text=label)
                    row.label(text=val)
        comp = rep.get("comparison")
        if comp:
            box = layout.box()
            box.label(text="vs. Decimate (same triangle count)")
            bc = box.column(align=True)
            row = bc.row()
            row.label(text="")
            row.label(text="SR")
            row.label(text="Decimate")
            for key in ("silhouette_iou_min", "chamfer_pct", "hausdorff_pct", "visible_edge_recall",
                        "surface_normal_dev_deg"):
                label, a = format_metric(key, comp["smart_retopo"][key])
                _, b = format_metric(key, comp["decimate"][key])
                row = bc.row()
                row.label(text=label.split(" (")[0])
                row.label(text=a)
                row.label(text=b)
        layout.label(text="Details: Text Editor > SmartRetopo_Report", icon="TEXT")


def _triangle_count(me):
    n = len(me.polygons)
    if n == 0:
        return 0
    lt = np.empty(n, dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    return int((lt - 2).sum())


def _wrap(text, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


classes = (
    SMARTRETOPO_PT_main,
    SMARTRETOPO_PT_target,
    SMARTRETOPO_PT_protection,
    SMARTRETOPO_PT_stylization,
    SMARTRETOPO_PT_quality,
    SMARTRETOPO_UL_segments,
    SMARTRETOPO_PT_segments,
    SMARTRETOPO_PT_bake,
    SMARTRETOPO_PT_actions,
    SMARTRETOPO_PT_results,
)
