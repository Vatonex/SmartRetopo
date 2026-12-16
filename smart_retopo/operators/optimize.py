"""Optimize Mesh and Generate Preview."""

from __future__ import annotations

import bpy
import numpy as np
from bpy.props import BoolProperty

from ..backends import blender_backend as bb
from ..core import optimization_loop as ol
from ..properties import IMPLEMENTED_MODES
from ..utils import logging as slog
from . import common
from . import segments as segments_op
from .report import write_text_report


def _find_preview(src_name):
    for o in bpy.data.objects:
        if o.get(common.RESULT_SOURCE_KEY) == src_name and o.get("smart_retopo_preview"):
            return o
    return None


class SMARTRETOPO_OT_optimize(common.JobOperatorMixin, bpy.types.Operator):
    """Create an optimised copy of the active mesh. The original is never modified"""

    bl_idname = "smart_retopo.optimize"
    bl_label = "Optimize Mesh"
    bl_options = {"REGISTER", "UNDO"}

    preview: BoolProperty(
        name="Preview", default=False, options={"SKIP_SAVE"},
        description="Quick preview without quality validation; replaces the previous preview object")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    @classmethod
    def description(cls, context, props):
        if props and props.preview:
            return "Quick preview of the optimisation without quality validation (replaces the previous preview)"
        return cls.__doc__

    def make_job(self, context):
        s = context.scene.smart_retopo
        if s.mode not in IMPLEMENTED_MODES:
            raise ValueError("This optimization mode is not implemented yet. Use 'Smart Reduction'.")
        src = context.active_object
        if src.get(common.RESULT_SOURCE_KEY):
            raise ValueError("The active object is already a SmartRetopo result. Select the original model.")
        self._src_name = src.name
        tm, pot = common.get_input_polys(src, s)
        manual = None
        if s.use_manual_importance:
            manual = bb.read_vertex_group(src, bb.IMPORTANCE_GROUP)
            if manual is None:
                raise ValueError("'Manual Importance Map' is enabled but the object has no 'SR_Importance' "
                                 "vertex group. Run 'Analyze Mesh' first.")
            if len(manual) != tm.n_verts:
                raise ValueError("The 'SR_Importance' vertex group does not match the evaluated mesh "
                                 "(modifiers change the vertex count). Apply the modifiers or disable "
                                 "'Use Modifiers'.")
        self._tm = tm
        self._settings = common.optimize_settings(s, tm.n_tris, preview=self.preview)
        self._segments = None
        if s.use_segments:
            seg = segments_op.segmentation_for_mesh(src, tm, pot)
            if seg is not None:
                self._settings.segmentation = seg
                self._settings.segment_iterations = 1 if (s.segment_balance and not self.preview) else 0
                self._segments = seg
        g = getattr(context.scene, "smart_retopo_guided", None)
        if g is not None and g.use_guides_in_auto:   # opt-in: guide lines drawn in Guided Retopology
            from ..guided import target as guided_target

            t = guided_target.find_target(src)
            if t is not None:
                gl = guided_target.guide_polylines(t, g.density_factor)
                if gl.any():
                    self._settings.guides = gl
        slog.info(f"Optimizing '{src.name}': {tm.n_tris} -> target {self._settings.simplify.target_tris} triangles")
        quad = None
        if s.mode == "REBUILD_TOPOLOGY" and s.topology == "QUADS" and s.quad_method == "QUADRIFLOW":
            from ..backends.quadriflow_backend import quadriflow_remesher

            quad = quadriflow_remesher
        return ol.optimize(tm, self._settings, manual, quad)

    def finish(self, context, res: ol.OptimizeResult):
        s = context.scene.smart_retopo
        src = bpy.data.objects.get(self._src_name)
        if src is None:
            raise RuntimeError("The source object no longer exists.")
        imp = res.analysis.importance[res.source_vertex] if len(res.source_vertex) else None
        if self.preview:
            name = f"{src.name}_SR_Preview"
            replace = _find_preview(src.name)
        else:
            name = f"{src.name}_SR"
            replace = None
        seg_poly = None
        if res.segment_labels is not None and self._segments is not None:
            seg_poly = res.segment_labels
            if res.polygons is not None:   # QuadriFlow quads: label of the polygon's first triangle
                pot = np.repeat(np.arange(len(res.polygons)), [len(p) - 2 for p in res.polygons])
                seg_poly = segments_op.tri_to_poly_labels(seg_poly, pot, len(res.polygons))
        obj = common.create_result_object(
            context, src, res.mesh, name, importance=imp, shading=s.shading,
            sharp_angle=s.sharp_edge_threshold, topology=s.topology, replace=replace,
            face_labels=res.face_labels, polygons=res.polygons, segment_labels=seg_poly)
        if seg_poly is not None:
            pl = segments_op.read_poly_labels(obj)
            if pl is not None:
                segs = segments_op._measure(res.mesh, res.segment_labels,
                                            [type(x)(**x.__dict__) for x in self._segments.segments])
                segments_op.write_segmentation(obj, pl, segs)
        if self.preview:
            obj["smart_retopo_preview"] = True
            obj.display_type = "WIRE"
            obj.show_in_front = True
        report = {
            "source": src.name,
            "mode": s.mode,
            "preview": bool(self.preview),
            "use_modifiers": bool(s.use_modifiers),
            "input_triangles": self._tm.n_tris,
            "target_triangles": self._settings.simplify.target_tris,
            "output_triangles": res.mesh.n_tris,
            "output_faces": len(obj.data.polygons),
            "topology": s.topology,
            "reached_target": res.simplify.reached_target,
            "estimated_max_error_pct": 100.0 * res.simplify.max_estimated_error / self._tm.bbox_diagonal(),
            "seconds_total": res.seconds,
            "seconds_simplify": res.simplify.seconds,
            "analysis_stats": res.analysis.stats,
            "analysis_timings": res.analysis.timings,
            "rejected_collapses": res.simplify.rejected,
            "warnings": res.warnings,
            "stylization": res.stylization,
            "rebuild": res.rebuild,
            "segments": res.segments,
            "guides": res.guides,
            "validated": res.chosen.metrics is not None,
            "metrics": res.chosen.metrics,
            "candidates": [
                {"target": c.target, "triangles": c.triangles, "passed": c.passed, "failures": c.failures,
                 "metrics": c.metrics}
                for c in res.candidates
            ],
        }
        common.store_report(obj, report)
        for w in res.warnings:
            slog.warning(w)
        if not self.preview:
            write_text_report(obj, report)
            if s.hide_original:
                src.hide_set(True)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        msg = (f"{'Preview' if self.preview else 'Result'} '{obj.name}': {self._tm.n_tris} -> "
               f"{res.mesh.n_tris} triangles in {res.seconds:.1f}s")
        if res.chosen.metrics:
            m = res.chosen.metrics
            msg += f", silhouette IoU {m['silhouette_iou_min']:.3f}, deviation {m['p95_distance_pct']:.2f}%"
        slog.info(msg)
        self.report({"WARNING"} if res.warnings else {"INFO"}, msg + (" - " + res.warnings[0] if res.warnings else ""))
        return {"FINISHED"}


classes = (SMARTRETOPO_OT_optimize,)
