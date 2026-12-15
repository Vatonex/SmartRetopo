"""Compare With Original (and with Blender's Decimate modifier)."""

from __future__ import annotations

import bpy

from ..backends import blender_backend as bb
from ..core import validation as va
from ..utils import logging as slog
from . import common
from .report import write_text_report


def _result_and_source(context):
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        raise ValueError("Select a SmartRetopo result object.")
    src_name = obj.get(common.RESULT_SOURCE_KEY)
    if not src_name:
        raise ValueError("The active object is not a SmartRetopo result. Run 'Optimize Mesh' first "
                         "and keep the result selected.")
    src = bpy.data.objects.get(src_name)
    if src is None:
        raise ValueError(f"The original object '{src_name}' no longer exists.")
    return obj, src


class SMARTRETOPO_OT_compare(common.JobOperatorMixin, bpy.types.Operator):
    """Measure the active result against its original and against Blender's Decimate modifier at the same triangle count"""

    bl_idname = "smart_retopo.compare"
    bl_label = "Compare With Original"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def make_job(self, context):
        s = context.scene.smart_retopo
        res_obj, src = _result_and_source(context)
        self._res_name = res_obj.name
        self._src_name = src.name
        report = common.load_report(res_obj) or {}
        # use the same input as the optimisation did
        use_mod = report.get("use_modifiers", s.use_modifiers)
        orig, _ = bb.mesh_to_trimesh(src, use_evaluated=bool(use_mod))
        result, _ = bb.mesh_to_trimesh(res_obj, use_evaluated=False)
        self._orig, self._result = orig, result
        self._vs = common.validation_settings(s)
        return self._job()

    def _job(self):
        cache = {}
        yield 0.02, "Decimate reference"
        dec, ratio, dec_seconds = bb.decimate_reference(self._orig, self._result.n_tris)
        self._dec = dec
        out = {}
        for i, (name, tm) in enumerate((("smart_retopo", self._result), ("decimate", dec))):
            gen = va.compare(self._orig, tm, self._vs, cache)
            try:
                while True:
                    f, msg = next(gen)
                    yield 0.05 + 0.95 * (i + f) / 2.0, f"{name}: {msg}"
            except StopIteration as stop:
                out[name] = stop.value
        return {"smart_retopo": out["smart_retopo"], "decimate": out["decimate"], "decimate_ratio": ratio,
                "decimate_seconds": dec_seconds}

    def finish(self, context, comp):
        s = context.scene.smart_retopo
        res_obj = bpy.data.objects.get(self._res_name)
        src = bpy.data.objects.get(self._src_name)
        if res_obj is None or src is None:
            raise RuntimeError("Result or original object no longer exists.")
        report = common.load_report(res_obj) or {"source": src.name}
        comp["smart_retopo_seconds"] = float(report.get("seconds_total", 0.0))
        report["comparison"] = comp
        if not report.get("metrics"):
            report["metrics"] = comp["smart_retopo"]
            report["validated"] = True
        common.store_report(res_obj, report)
        if s.keep_decimate_object:
            old = None
            for o in bpy.data.objects:
                if o.get(common.DECIMATE_KEY) == src.name:
                    old = o
                    break
            dobj = common.create_result_object(context, src, self._dec, f"{src.name}_Decimate",
                                               shading=s.shading, sharp_angle=s.sharp_edge_threshold,
                                               topology="TRIS", replace=old)
            del dobj[common.RESULT_SOURCE_KEY]
            dobj[common.DECIMATE_KEY] = src.name
            dobj.hide_set(True)
        write_text_report(res_obj, report)
        sr, dec = comp["smart_retopo"], comp["decimate"]
        msg = (f"IoU(worst view) SR {sr['silhouette_iou_min']:.4f} vs Decimate {dec['silhouette_iou_min']:.4f}; "
               f"Chamfer SR {sr['chamfer_pct']:.3f}% vs {dec['chamfer_pct']:.3f}%. "
               "Full table in the 'SmartRetopo_Report' text.")
        slog.info(msg)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


classes = (SMARTRETOPO_OT_compare,)
