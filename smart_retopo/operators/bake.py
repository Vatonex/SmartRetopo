"""Bake Detail Maps: normal, AO, curvature and edge wear from the original onto a result."""

from __future__ import annotations

import os

import bpy

from ..backends import bake_backend as bk
from ..backends import blender_backend as bb
from ..utils import logging as slog
from . import common
from .compare import _result_and_source
from .report import write_text_report


def _output_dir(path):
    if path.startswith("//") and not bpy.data.filepath:
        raise ValueError("Save the .blend file first, or choose an absolute output folder for the baked maps.")
    out = bpy.path.abspath(path)
    if not out:
        raise ValueError("Choose an output folder for the baked maps.")
    return os.path.normpath(out)


def uv_unwrap_settings(s, res):
    from ..core.uv_unwrap import UVUnwrapSettings

    return UVUnwrapSettings(island_size=s.uv_island_size, seam_minimization=s.uv_seam_minimization,
                            max_distortion=s.uv_max_distortion, segment_influence=s.uv_segment_influence,
                            hidden_preference=s.uv_hidden_preference, merge_small=s.uv_merge_small,
                            uniform_texel=s.uv_uniform_texel, padding_px=s.uv_padding, resolution=int(res))


def curvature_settings(s):
    from ..core.curvature_map import CurvatureSettings

    return CurvatureSettings(convex_strength=s.curv_convex_strength, concave_strength=s.curv_concave_strength,
                             radius=s.curv_radius / 100.0, edge_width=s.curv_edge_width / 100.0,
                             min_edge_angle_deg=float(s.curv_min_angle) * 57.29577951308232,
                             micro_filter=s.curv_micro_filter / 100.0, contrast=s.curv_contrast,
                             falloff=s.curv_falloff, smoothing_iterations=s.curv_smoothing)


def bake_settings(s, base_name, output_dir) -> bk.BakeSettings:
    maps = tuple(m for m, on in (("ao", s.bake_ao), ("curvature", s.bake_curvature),
                                 ("edge_wear", s.bake_edge_wear),
                                 ("edge_highlight", s.bake_edge_highlight)) if on)
    res = int(s.bake_resolution)
    return bk.BakeSettings(
        resolution=res, maps=maps,
        ray_distance=s.bake_ray_distance / 100.0, ao_distance=s.ao_distance / 100.0, ao_samples=s.ao_samples,
        ao_source=s.ao_source, ao_smooth=s.ao_smoothing,
        curvature_source=s.curvature_source, edge_angle_deg=float(s.wear_edge_angle) * 57.29577951308232,
        edge_width=s.wear_width / 100.0, edge_min_chain=s.wear_min_length / 100.0,
        edge_style=s.wear_style, edge_variation=s.wear_variation, uv_method=s.uv_method, recreate_uvs=s.recreate_uvs, uv_segment_seams=s.uv_segment_seams,
        uv_unwrap=uv_unwrap_settings(s, res),
        curvature_mode=s.curvature_mode, curvature=curvature_settings(s),
        hl_angle_deg=float(s.hl_edge_angle) * 57.29577951308232, hl_tip_deficit_deg=float(s.hl_tip_angle) * 57.29577951308232,
        hl_width=s.hl_width / 100.0, hl_length=s.hl_length / 100.0, hl_min_chain=s.hl_min_length / 100.0, hl_variation=s.hl_variation, hl_opacity=s.hl_opacity,
        edge_corner_dots=s.wear_corner_dots,
        hl_glow=s.hl_glow,
        output_dir=output_dir, base_name=base_name, margin_px=int(s.bake_padding),
        edge_supersample=max(1, min(int(s.bake_antialiasing), 4096 // res)),
        edge_noise_texels=4.0 if s.bake_antialiasing > 1 else 0.0)


def prepare_uvs(context, obj, bs):
    """Create UVs that need edit-mode operators (Optimized xatlas, Component-aware,
    Smart UV Project, Planar Charts) right away, in the operator call itself.

    The bake job then runs step by step from a UI timer; switching to edit mode and
    unwrapping from inside such a timer can crash Blender, so it never happens there.
    Legacy xatlas needs no operator and stays inside the job."""
    if bs.uv_method == "XATLAS" or not (bs.recreate_uvs or not bk.has_uvs(obj)):
        return
    if context.workspace:
        context.workspace.status_text_set("SmartRetopo: creating UVs (Blender does not respond for a moment)")
    try:
        bs.uv_precomputed = bk.create_uvs(context, obj, bs.uv_method, int(bs.resolution), bs.uv_segment_seams,
                                          bs.uv_unwrap)
    finally:
        if context.workspace:
            context.workspace.status_text_set(None)
    bs.recreate_uvs = False


class SMARTRETOPO_OT_bake(common.JobOperatorMixin, bpy.types.Operator):
    """Bake normal, ambient occlusion, curvature and edge wear maps from the original onto the active result. Creates UVs if needed. The original is not modified"""

    bl_idname = "smart_retopo.bake"
    bl_label = "Bake Detail Maps"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def make_job(self, context):
        s = context.scene.smart_retopo
        res_obj, src = _result_and_source(context)
        bs = bake_settings(s, bpy.path.clean_name(res_obj.name), _output_dir(s.bake_output_dir))
        if not bs.maps:
            raise ValueError("Enable at least one map to bake.")
        report = common.load_report(res_obj) or {}
        use_mod = report.get("use_modifiers", s.use_modifiers)
        high, _ = bb.mesh_to_trimesh(src, use_evaluated=bool(use_mod))
        if high.n_tris == 0:
            raise ValueError(f"'{src.name}' has no faces.")
        self._res_name = res_obj.name
        from ..backends import preview_backend as pv

        if pv.active_map(res_obj) is not None:      # the final bake replaces the live preview
            pv.deactivate(res_obj)
        prepare_uvs(context, res_obj, bs)
        return bk.bake(context, res_obj, high, bs)

    def finish(self, context, bake_report):
        res_obj = bpy.data.objects.get(self._res_name)
        if res_obj is None:
            raise RuntimeError("The result object no longer exists.")
        report = common.load_report(res_obj) or {}
        report["bake"] = bake_report
        common.store_report(res_obj, report)
        write_text_report(res_obj, report)
        sec = bake_report["seconds"]["total"]
        n = len(bake_report["files"])
        folder = os.path.dirname(next(iter(bake_report["files"].values())))
        msg = f"Baked {n} map(s) at {bake_report['resolution']} px in {sec:.1f} s to {folder}"
        uv = bake_report.get("uv", {})
        if uv.get("created"):
            msg += f"; new UVs: {uv['islands']} islands, {uv['coverage'] * 100:.0f}% of the texture used"
        slog.info(msg)
        for w in bake_report.get("warnings", []):
            slog.warning(w)
            self.report({"WARNING"}, w)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SMARTRETOPO_OT_bake_preview(bpy.types.Operator):
    """Show the baked maps of the active result: curvature views or a material preview as intended for Unreal. Existing materials are not changed; "Bake Material" restores the slots"""

    bl_idname = "smart_retopo.bake_preview"
    bl_label = "Bake Preview"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        s = context.scene.smart_retopo
        obj = context.active_object
        try:
            msg = bk.bake_preview(obj, s.curv_preview)
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, msg)
        return {"FINISHED"}


_TAB_MAP = {"AO": "ao", "CURVATURE": "curvature", "EDGE_WEAR": "edge_wear", "HIGHLIGHT": "edge_highlight"}


class SMARTRETOPO_OT_live_preview(bpy.types.Operator):
    """Show or hide a live preview of this map on the active object. While it is shown, every change of the map's settings updates it shortly afterwards. Materials are not changed, only re-assigned; hiding the preview restores them"""

    bl_idname = "smart_retopo.live_preview"
    bl_label = "Live Map Preview"
    bl_options = {"REGISTER", "UNDO"}

    map: bpy.props.EnumProperty(items=[("AO", "AO", ""), ("CURVATURE", "Curvature", ""),
                                       ("EDGE_WEAR", "Edge Wear", ""), ("HIGHLIGHT", "Highlight", "")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        from ..backends import preview_backend as pv

        obj = context.active_object
        m = _TAB_MAP[self.map]
        if pv.active_map(obj) == m:
            pv.deactivate(obj)
            self.report({"INFO"}, "Live preview off; materials restored.")
            return {"FINISHED"}
        try:
            msg = pv.compute(context, obj, m)
        except (ValueError, RuntimeError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SMARTRETOPO_OT_live_refresh(bpy.types.Operator):
    """Compute the live preview again with the current settings"""

    bl_idname = "smart_retopo.live_refresh"
    bl_label = "Refresh Preview"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        from ..backends import preview_backend as pv

        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT" and pv.active_map(o) is not None

    def execute(self, context):
        from ..backends import preview_backend as pv

        obj = context.active_object
        try:
            msg = pv.compute(context, obj, pv.active_map(obj))
        except (ValueError, RuntimeError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SMARTRETOPO_OT_create_uvs(bpy.types.Operator):
    """Create new UVs on the active object with the UV settings above (the bake uses them unless Recreate UVs is on). An active live preview is updated"""

    bl_idname = "smart_retopo.create_uvs"
    bl_label = "Create UVs Now"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        from ..backends import preview_backend as pv

        s = context.scene.smart_retopo
        obj = context.active_object
        res = int(s.bake_resolution)
        st = bk.create_uvs(context, obj, s.uv_method, res, s.uv_segment_seams, uv_unwrap_settings(s, res))
        for w in st.get("warnings", []):
            self.report({"WARNING"}, w)
        msg = f"UVs created ({s.uv_method}): {st['islands']} islands"
        if pv.active_map(obj) is not None:
            msg += "; " + pv.compute(context, obj, pv.active_map(obj))
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SMARTRETOPO_OT_new_palette(bpy.types.Operator):
    """Pick another random colour palette (one colour family: base, convex, concave and edge wear colour) for the look of the active object's bake material and live preview"""

    bl_idname = "smart_retopo.new_palette"
    bl_label = "New Palette"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH"

    def execute(self, context):
        from ..backends import look_material as lm
        from ..backends import preview_backend as pv

        obj = context.active_object
        obj[lm.LOOK_KEY] = lm.new_seed()
        n = pv.recolor(obj)
        self.report({"INFO"}, f"New palette applied to {n} material(s)." if n else
                    "New palette stored; it is used by the next bake or preview.")
        return {"FINISHED"}


classes = (SMARTRETOPO_OT_new_palette, SMARTRETOPO_OT_bake, SMARTRETOPO_OT_bake_preview, SMARTRETOPO_OT_live_preview,
           SMARTRETOPO_OT_live_refresh, SMARTRETOPO_OT_create_uvs)
