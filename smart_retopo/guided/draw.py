"""Viewport overlays of Guided Retopology (Blender GPU module).

* the stroke being drawn (yellow),
* guide edges of the target coloured by guide type,
* pinned vertices (red points).
Nothing is drawn in background mode."""

from __future__ import annotations

import bpy
import numpy as np

from . import target as tg

COLORS = {
    0: (0.75, 0.75, 0.75, 0.9),   # geometry
    1: (1.0, 0.25, 0.2, 1.0),     # hard constraint
    2: (0.25, 0.7, 1.0, 1.0),     # soft constraint
    3: (1.0, 0.8, 0.1, 1.0),      # region boundary
    4: (0.4, 1.0, 0.4, 1.0),      # density guide
}
PIN_COLOR = (1.0, 0.1, 0.4, 1.0)
STROKE_COLOR = (1.0, 0.95, 0.2, 1.0)

_overlay_handle = None


def _shader():
    import gpu

    return gpu.shader.from_builtin("UNIFORM_COLOR")


def _draw_lines(coords, color, width=2.0):
    import gpu
    from gpu_extras.batch import batch_for_shader

    if len(coords) < 2:
        return
    sh = _shader()
    batch = batch_for_shader(sh, "LINES", {"pos": coords})
    gpu.state.line_width_set(width)
    gpu.state.depth_test_set("LESS_EQUAL")
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)
    gpu.state.line_width_set(1.0)
    gpu.state.depth_test_set("NONE")


def _draw_points(coords, color, size=7.0):
    import gpu
    from gpu_extras.batch import batch_for_shader

    if not coords:
        return
    sh = _shader()
    batch = batch_for_shader(sh, "POINTS", {"pos": coords})
    gpu.state.point_size_set(size)
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)
    gpu.state.point_size_set(1.0)


def _draw_overlay():
    ctx = bpy.context
    obj = ctx.active_object
    if obj is None or obj.type != "MESH" or tg.source_of(obj) is None:
        return
    me = obj.data
    if obj.mode == "EDIT":
        obj.update_from_editmode()
    n = len(me.vertices)
    if n == 0:
        return
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world)
    co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    ev = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    gt = me.attributes.get(tg.GUIDE_TYPE)
    types = np.zeros(len(me.edges), dtype=np.int32)
    if gt is not None and gt.domain == "EDGE":
        gt.data.foreach_get("value", types)
    for t, color in COLORS.items():
        sel = ev[types == t]
        if t == 0 or not len(sel):
            continue
        _draw_lines(co[sel.ravel()].tolist(), color, 3.0)
    pa = me.attributes.get(tg.PINNED)
    if pa is not None and pa.domain == "POINT":
        pins = np.zeros(n, dtype=bool)
        pa.data.foreach_get("value", pins)
        _draw_points(co[pins].tolist(), PIN_COLOR, 8.0)


def ensure_overlay(on=True):
    global _overlay_handle
    if bpy.app.background:
        return
    if on and _overlay_handle is None:
        _overlay_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_overlay, (), "WINDOW", "POST_VIEW")
    elif not on and _overlay_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_overlay_handle, "WINDOW")
        _overlay_handle = None


def add_stroke_handler(op):
    """Draw the stroke of a running Surface Draw operator."""
    if bpy.app.background:
        return None

    def _draw():
        pts = getattr(op, "_stroke", None)
        if pts and len(pts) >= 2:
            seg = []
            for a, b in zip(pts[:-1], pts[1:]):
                seg += [a, b]
            _draw_lines(seg, STROKE_COLOR, 3.0)

    return bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")


def remove_handler(handle):
    if handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")


def unregister():
    ensure_overlay(False)
