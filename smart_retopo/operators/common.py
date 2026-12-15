"""Shared operator helpers: settings conversion, modal job runner, result objects."""

from __future__ import annotations

import json
import time
import traceback

import numpy as np

import bpy

from ..backends import blender_backend as bb
from ..core import importance_map as im
from ..core import mesh_analysis as ma
from ..core import optimization_loop as ol
from ..core import remeshing as rm
from ..core import simplification as sp
from ..core import stylization as st
from ..core import validation as va
from ..utils import logging as slog

RESULT_SOURCE_KEY = "smart_retopo_source"
REPORT_KEY = "smart_retopo_report"
ANALYSIS_KEY = "smart_retopo_analysis"
DECIMATE_KEY = "smart_retopo_decimate_of"
FACET_ATTRIBUTE = "SR_Facet"


# ----------------------------------------------------------- settings mapping
def analysis_settings(s) -> ma.AnalysisSettings:
    return ma.AnalysisSettings(
        sharp_angle_deg=float(np.degrees(s.sharp_edge_threshold)),
        min_feature_size=s.min_feature_size / 100.0,
        weights=im.ImportanceWeights(
            silhouette=s.silhouette_protection,
            sharp_edges=s.sharp_edge_protection,
            thin=s.thin_protection,
            detail=s.detail_preservation,
            boundary=s.boundary_protection,
            head=s.head_priority,
        ),
    )


def feature_constraint_weight(s):
    """Sharp Edge Protection above 0.8 additionally pins feature edges with
    QEM constraint planes (0 at 0.8, 4 at 1.0). Below it, sharp edges are
    protected through the importance map only, which measured better on
    organic AI characters (see docs/BENCHMARK.md)."""
    return 4.0 * max(0.0, s.sharp_edge_protection - 0.8) / 0.2


def target_count(s, n_tris):
    if s.target_mode == "PERCENT":
        return max(8, int(round(n_tris * s.target_percent / 100.0)))
    return int(s.target_tris)


def optimize_settings(s, n_tris, preview=False) -> ol.OptimizeSettings:
    simp = sp.SimplifySettings(
        target_tris=target_count(s, n_tris),
        max_error=s.max_geometry_error / 100.0,
        boundary_weight=8.0 * s.boundary_protection,
        feature_weight=feature_constraint_weight(s),
        island_min_tris=8 if s.island_protection else 0,
    )
    q = ol.QualitySettings(
        enabled=bool(s.use_validation) and not preview,
        min_silhouette_iou=(s.min_silhouette_similarity_stylized if s.mode == "STYLIZED_LOW_POLY"
                            else s.min_silhouette_similarity),
        max_surface_deviation_pct=s.max_surface_deviation,
        max_iterations=s.max_iterations,
        validation=va.ValidationSettings(n_views=s.n_views, resolution=s.validation_resolution),
    )
    sty = None
    if s.mode == "STYLIZED_LOW_POLY":
        sty = stylize_settings(s)
    reb = None
    if s.mode == "REBUILD_TOPOLOGY":
        reb = rm.RemeshSettings(adaptivity=s.rebuild_adaptivity, iterations=s.remesh_iterations,
                                feature_angle_deg=float(np.degrees(s.sharp_edge_threshold)),
                                island_min_tris=8 if s.island_protection else 0)
    return ol.OptimizeSettings(analysis=analysis_settings(s), simplify=simp, quality=q, stylize=sty, rebuild=reb)


def stylize_settings(s) -> st.StylizeSettings:
    return st.StylizeSettings(
        surface_flattening=s.surface_flattening,
        facet_strength=s.facet_strength,
        small_detail_removal=s.small_detail_removal,
        detail_scale=s.min_feature_size / 100.0,
    )


def validation_settings(s) -> va.ValidationSettings:
    return va.ValidationSettings(n_views=s.n_views, resolution=s.validation_resolution)


# ---------------------------------------------------------------- input mesh
def get_input_polys(obj, s):
    """(TriMesh, poly_of_tri) of ``obj`` in object space, checked like ``get_input``."""
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a mesh object.")
    tm, pot = bb.mesh_to_trimesh(obj, use_evaluated=bool(s.use_modifiers))
    if tm.n_tris == 0:
        raise ValueError(f"'{obj.name}' has no faces.")
    if not np.isfinite(tm.verts).all():
        raise ValueError(f"'{obj.name}' contains invalid (NaN/Inf) vertex coordinates.")
    return tm, pot


def get_input(obj, s):
    """Triangulated input mesh of ``obj`` in object space."""
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a mesh object.")
    tm, _ = bb.mesh_to_trimesh(obj, use_evaluated=bool(s.use_modifiers))
    if tm.n_tris == 0:
        raise ValueError(f"'{obj.name}' has no faces.")
    if not np.isfinite(tm.verts).all():
        raise ValueError(f"'{obj.name}' contains invalid (NaN/Inf) vertex coordinates.")
    return tm


def importance_maps_to_object(obj, tm, importance):
    """Store importance on ``obj`` if its base mesh matches ``tm`` vertex-wise."""
    if len(obj.data.vertices) != tm.n_verts:
        return False
    bb.write_vertex_group(obj, bb.IMPORTANCE_GROUP, importance)
    bb.write_color_attribute(obj, bb.IMPORTANCE_COLOR, im.heat_colors(importance))
    return True


# --------------------------------------------------------------- result object
def create_result_object(context, src, tm, name, importance=None, shading="FLAT",
                         sharp_angle=0.61, topology="TRIS", replace=None, face_labels=None, polygons=None,
                         segment_labels=None):
    """New object next to ``src`` with identical transform, parent and collections."""
    if replace is not None:
        old_mesh = replace.data
        bpy.data.objects.remove(replace, do_unlink=True)
        if old_mesh.users == 0:
            bpy.data.meshes.remove(old_mesh)
    if polygons is not None:
        me = bb.polys_to_mesh(tm.verts, polygons, name, materials=[m for m in src.data.materials])
    else:
        me = bb.trimesh_to_mesh(tm, name, materials=[m for m in src.data.materials])
    obj = bpy.data.objects.new(name, me)
    for coll in src.users_collection:
        coll.objects.link(obj)
    if not src.users_collection:
        context.scene.collection.objects.link(obj)
    obj.parent = src.parent
    obj.parent_type = src.parent_type
    obj.matrix_parent_inverse = src.matrix_parent_inverse.copy()
    obj.matrix_world = src.matrix_world.copy()
    if importance is not None and len(importance) == tm.n_verts:
        bb.write_vertex_group(obj, bb.IMPORTANCE_GROUP, importance)
        bb.write_color_attribute(obj, bb.IMPORTANCE_COLOR, im.heat_colors(importance))
    if face_labels is not None and len(face_labels) == len(me.polygons):
        attr = me.attributes.new(FACET_ATTRIBUTE, "INT", "FACE")
        attr.data.foreach_set("value", np.asarray(face_labels, dtype=np.int32))
    if segment_labels is not None and len(segment_labels) == len(me.polygons):
        # written before quads are joined: a joined quad keeps the value of one of its triangles
        sattr = me.attributes.new("SR_Segment", "INT", "FACE")
        sattr.data.foreach_set("value", np.asarray(segment_labels, dtype=np.int32))
    if topology == "QUADS" and polygons is None:
        bb.join_to_quads(me)
    bb.apply_shading(me, shading, sharp_angle)
    obj[RESULT_SOURCE_KEY] = src.name
    return obj


def store_report(obj, report: dict):
    obj[REPORT_KEY] = json.dumps(report, default=_json_default)


def load_report(obj):
    if obj is None or REPORT_KEY not in obj:
        return None
    try:
        return json.loads(obj[REPORT_KEY])
    except (TypeError, ValueError):
        return None


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


# ----------------------------------------------------------------- job runner
class JobOperatorMixin:
    """Runs ``self.make_job(context)`` (a progress generator) either modally
    (interactive: progress bar, ESC cancels, UI stays responsive) or
    synchronously (scripts / background mode). Subclasses implement
    ``make_job`` and ``finish(context, result)``."""

    _timer = None
    _job = None
    _t_start = 0.0
    time_budget = 0.08  # seconds of work per timer tick

    def execute(self, context):
        try:
            job = self.make_job(context)
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        try:
            result = ma.run(job)
        except Exception as e:  # noqa: BLE001 - report every failure to the user
            return self._fail(e)
        return self._finish_safe(context, result)

    def invoke(self, context, event):
        if bpy.app.background:
            return self.execute(context)
        try:
            self._job = self.make_job(context)
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self._t_start = time.perf_counter()
        wm = context.window_manager
        wm.progress_begin(0, 100)
        self._timer = wm.event_timer_add(0.01, window=context.window)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            self._cleanup(context)
            slog.info(f"{self.bl_label}: cancelled by user")
            self.report({"WARNING"}, f"{self.bl_label} cancelled. Nothing was changed.")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        t_end = time.perf_counter() + self.time_budget
        try:
            while time.perf_counter() < t_end:
                frac, msg = next(self._job)
                context.window_manager.progress_update(int(frac * 100))
                if context.workspace:
                    context.workspace.status_text_set(f"SmartRetopo: {msg} ({int(frac * 100)}%)  -  ESC to cancel")
        except StopIteration as stop:
            self._cleanup(context)
            return self._finish_safe(context, stop.value)
        except Exception as e:  # noqa: BLE001
            self._cleanup(context)
            return self._fail(e)
        return {"RUNNING_MODAL"}

    def _cleanup(self, context):
        wm = context.window_manager
        if self._timer is not None:
            wm.event_timer_remove(self._timer)
            self._timer = None
        wm.progress_end()
        if context.workspace:
            context.workspace.status_text_set(None)
        if self._job is not None:
            self._job.close()  # runs the job's cleanup (e.g. temporary bake objects) on ESC
        self._job = None

    def _finish_safe(self, context, result):
        try:
            return self.finish(context, result)
        except Exception as e:  # noqa: BLE001
            return self._fail(e)

    def _fail(self, e):
        slog.error(f"{self.bl_label} failed: {e}\n{traceback.format_exc()}")
        self.report({"ERROR"}, f"{self.bl_label} failed: {e} (details in the SmartRetopo_Log text)")
        return {"CANCELLED"}
