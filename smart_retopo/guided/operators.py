"""Operators of Guided Retopology. They only create and edit the separate
target object; the source and the automatic workflow are never touched."""

from __future__ import annotations

import json

import bmesh
import bpy
import numpy as np
from bpy.props import EnumProperty, IntProperty, StringProperty
from mathutils import Vector

from ..utils import logging as slog
from . import core
from . import target as tg


def _session(context):
    """(target, source) for the active object, or (None, None)."""
    o = context.active_object
    if o is None or o.type != "MESH":
        return None, None
    src = tg.source_of(o)
    if src is not None:
        return o, src
    t = tg.find_target(o)
    return (t, o) if t is not None else (None, None)


def _diag(source):
    """Bounding-box diagonal of the source in object space."""
    bb = np.array([c[:] for c in source.bound_box])
    return float(np.linalg.norm(bb.max(0) - bb.min(0))) or 1.0


def _snap(context, source):
    g = context.scene.smart_retopo_guided
    return tg.surface_snap(source, g.surface_offset / 100.0 * _diag(source))


class _GuidedPoll:
    @classmethod
    def poll(cls, context):
        t, s = _session(context)
        return t is not None and s is not None and context.active_object == t


# ------------------------------------------------------------------ setup
class SMARTRETOPO_OT_guided_start(bpy.types.Operator):
    """Start or continue Guided Retopology for the active high-poly model: creates the separate target object '<name>_Retopo' and enters Edit Mode on it. The high-poly model is not changed"""

    bl_idname = "smart_retopo.guided_start"
    bl_label = "Start Guided Retopology"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode in {"OBJECT", "EDIT_MESH"}

    def execute(self, context):
        o = context.active_object
        if tg.source_of(o) is not None:
            t, src = o, tg.source_of(o)
        else:
            src = o
            if len(src.data.polygons) == 0:
                self.report({"ERROR"}, "The active object has no faces to draw on.")
                return {"CANCELLED"}
            t = tg.find_target(src) or tg.create_target(context, src)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        tg.clear_cache()
        for x in context.selected_objects:
            x.select_set(False)
        t.hide_set(False)
        t.select_set(True)
        context.view_layer.objects.active = t
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="VERT")
        self.report({"INFO"}, f"Guided Retopology on '{t.name}' (source '{src.name}')")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_finish(_GuidedPoll, bpy.types.Operator):
    """Leave Edit Mode on the retopology target and report its topology"""

    bl_idname = "smart_retopo.guided_finish"
    bl_label = "Finish"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        t, _src = _session(context)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        me = t.data
        lt = np.empty(len(me.polygons), dtype=np.int32)
        me.polygons.foreach_get("loop_total", lt)
        bm = bmesh.new()
        bm.from_mesh(me)
        nm = sum(1 for e in bm.edges if len(e.link_faces) > 2)
        bm.free()
        msg = (f"'{t.name}': {len(me.vertices)} vertices, {int((lt == 4).sum())} quads, "
               f"{int((lt == 3).sum())} triangles, {int((lt > 4).sum())} n-gons, {nm} non-manifold edges")
        slog.info(msg)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# ---------------------------------------------------------------- strokes
def add_stroke(context, world_points, mode="EDGE"):
    """Process a stroke given as world-space surface points and add it to the
    target. Returns (number of vertices, closed)."""
    t, src = _session(context)
    if t is None:
        raise ValueError("Start Guided Retopology first.")
    g = context.scene.smart_retopo_guided
    diag = _diag(src)
    inv = t.matrix_world.inverted()
    local = np.array([(inv @ Vector(p))[:] for p in world_points], dtype=np.float64)
    if len(local) < 2:
        raise ValueError("The stroke is too short.")
    count = g.vertex_count if g.vertex_count > 0 else None
    el = g.edge_length / 100.0 * diag
    adaptive = g.adaptivity if g.spacing == "ADAPTIVE" else 0.0
    closed = True if mode == "LOOP" else None
    snap = _snap(context, src)
    pts, closed = core.process_stroke(local, snap, count, el, closed, g.snap_distance / 100.0 * diag,
                                      adaptive, g.smooth)
    if mode == "EDGE" and closed and count is None and len(pts) < 3:
        closed = False
    with tg.EditBMesh(t) as eb:
        verts = tg.add_chain(eb, pts, closed, tg.GUIDE_TYPES[g.guide_type],
                             g.snap_distance / 100.0 * diag if g.auto_connect else 0.0)
    return len(verts), closed


class SMARTRETOPO_OT_guided_add_stroke(_GuidedPoll, bpy.types.Operator):
    """Add a stroke from given world-space points (used by the draw tool and for scripting)"""

    bl_idname = "smart_retopo.guided_add_stroke"
    bl_label = "Add Stroke"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    points: StringProperty(name="Points", description="JSON list of world-space [x, y, z] points",
                           options={"SKIP_SAVE"})
    mode: EnumProperty(name="Mode", items=[("EDGE", "Edge", ""), ("LOOP", "Loop", "")], default="EDGE")

    def execute(self, context):
        try:
            n, closed = add_stroke(context, json.loads(self.points or "[]"), self.mode)
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{'Loop' if closed else 'Edge'} with {n} vertices")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_draw(_GuidedPoll, bpy.types.Operator):
    """Draw on the surface of the high-poly model: left mouse = draw a stroke, right mouse / Esc = stop. Navigation (middle mouse, wheel) stays available"""

    bl_idname = "smart_retopo.guided_draw"
    bl_label = "Surface Draw"
    bl_options = {"REGISTER"}

    mode: EnumProperty(name="Mode", items=[("EDGE", "Draw Edge", "Open edge flow"),
                                           ("LOOP", "Draw Loop", "Closed edge loop")], default="EDGE")

    def invoke(self, context, event):
        if context.area is None or context.area.type != "VIEW_3D":
            self.report({"WARNING"}, "Surface Draw needs a 3D Viewport.")
            return {"CANCELLED"}
        t, src = _session(context)
        if context.mode != "EDIT_MESH":
            bpy.ops.object.mode_set(mode="EDIT")
        self._stroke = []
        self._drawing = False
        self._snap = _snap(context, src)
        self._mw = t.matrix_world.copy()
        from . import draw

        self._handle = draw.add_stroke_handler(self)
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Surface Draw: LMB draw  |  RMB / Esc finish  |  MMB / wheel navigate")
        return {"RUNNING_MODAL"}

    def _hit(self, context, event):
        from bpy_extras import view3d_utils

        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None:
            return None
        co = (event.mouse_region_x, event.mouse_region_y)
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
        inv = self._mw.inverted()
        lo = inv @ o
        ld = (inv.to_3x3() @ d).normalized()
        hit = self._snap.ray(lo, ld)
        return None if hit is None else (self._mw @ Vector(hit))[:]

    def modal(self, context, event):
        context.area.tag_redraw()
        if event.type in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "TRACKPADPAN", "TRACKPADZOOM"} or (
                event.type.startswith("NDOF")):
            return {"PASS_THROUGH"}
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            return self._end(context)
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            self._drawing = True
            self._stroke = []
            h = self._hit(context, event)
            if h is not None:
                self._stroke.append(h)
            return {"RUNNING_MODAL"}
        if event.type == "MOUSEMOVE" and self._drawing:
            h = self._hit(context, event)
            if h is not None:
                self._stroke.append(h)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE" and self._drawing:
            self._drawing = False
            if len(self._stroke) >= 2:
                try:
                    n, closed = add_stroke(context, self._stroke, self.mode)
                    bpy.ops.ed.undo_push(message="Guided stroke")
                    self.report({"INFO"}, f"{'Loop' if closed else 'Edge'} with {n} vertices")
                except ValueError as e:
                    self.report({"WARNING"}, str(e))
            self._stroke = []
            return {"RUNNING_MODAL"}
        return {"RUNNING_MODAL"}

    def _end(self, context):
        from . import draw

        draw.remove_handler(self._handle)
        context.workspace.status_text_set(None)
        context.area.tag_redraw()
        return {"FINISHED"}


# ------------------------------------------------------------ bridge / fill
def _chains(eb):
    ch = tg.selected_chains(eb.bm)
    if any(c[0] is None for c in ch):
        raise ValueError("The selection branches. Select simple edge chains or loops.")
    return ch


class SMARTRETOPO_OT_guided_bridge(_GuidedPoll, bpy.types.Operator):
    """Loop Bridge: connect the two selected edge loops (or two open chains) with quads. The direction and start vertex are aligned automatically to avoid twisted faces"""

    bl_idname = "smart_retopo.guided_bridge"
    bl_label = "Loop Bridge"
    bl_options = {"REGISTER", "UNDO"}

    rows: IntProperty(name="Rows", description="Extra edge loops between the chains (equal vertex counts only)",
                      default=-1, min=-1, max=50)

    def execute(self, context):
        t, src = _session(context)
        g = context.scene.smart_retopo_guided
        rows = g.bridge_rows if self.rows < 0 else self.rows
        snap = _snap(context, src)
        try:
            with tg.EditBMesh(t) as eb:
                ch = _chains(eb)
                if len(ch) != 2:
                    raise ValueError(f"Select exactly two edge loops or chains ({len(ch)} selected).")
                (va, ca), (vb, cb) = ch
                if ca != cb:
                    raise ValueError("Select two closed loops or two open chains, not one of each.")
                a = np.array([v.co[:] for v in va])
                b = np.array([v.co[:] for v in vb])
                if len(va) != len(vb) and rows > 0:
                    self.report({"WARNING"}, "Rows need equal vertex counts; bridged without extra rows.")
                    rows = 0
                new, faces, order = core.bridge_chains(a, b, ca, rows, snap)
                lookup = list(va) + [vb[i] for i in order] + [eb.bm.verts.new(p) for p in new.tolist()]
                for e in eb.bm.edges:
                    e.select = False
                made = tg.make_faces(eb, lookup, faces, snap)
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        nq = sum(1 for f in made if len(f.verts) == 4)
        self.report({"INFO"}, f"Bridge: {nq} quads, {len(made) - nq} triangles")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_fill(_GuidedPoll, bpy.types.Operator):
    """Smart Patch Fill: fill the selected closed edge loop with a grid of quads (Coons patch, inner vertices projected onto the surface). Change 'Variant' in the redo panel (F9) to preview other corner layouts"""

    bl_idname = "smart_retopo.guided_fill"
    bl_label = "Smart Patch Fill"
    bl_options = {"REGISTER", "UNDO"}

    variant: IntProperty(name="Variant", description="Alternative corner layout (0 = best)", default=0, min=0,
                         max=7)

    def execute(self, context):
        t, src = _session(context)
        g = context.scene.smart_retopo_guided
        snap = _snap(context, src)
        try:
            with tg.EditBMesh(t) as eb:
                ch = _chains(eb)
                if len(ch) != 1 or not ch[0][1]:
                    raise ValueError("Select one closed edge loop.")
                loop = ch[0][0]
                p = np.array([v.co[:] for v in loop])
                new, faces, info = core.fill_loop(p, snap, self.variant, g.fill_relax)
                bm = eb.bm
                for e in bm.edges:
                    e.select = False
                if new is None:
                    # no quad grid fits (odd vertex count): triangulate and join pairs into quads
                    edges = [bm.edges.get((loop[i], loop[(i + 1) % len(loop)])) for i in range(len(loop))]
                    res = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=edges)
                    tris = [f for f in res["geom"] if isinstance(f, bmesh.types.BMFace)]
                    bmesh.ops.join_triangles(bm, faces=tris, angle_face_threshold=0.7, angle_shape_threshold=0.7)
                    made = [f for f in bm.faces if all(v in set(loop) for v in f.verts)]
                    tg.orient_faces_outward(bm, made, snap)
                    for f in made:
                        f.select = True
                    self.report({"WARNING"}, info["reason"] + "; filled with triangles joined into quads. "
                                "Add or remove one vertex on the loop for a pure quad grid.")
                    return {"FINISHED"}
                lookup = list(loop) + [bm.verts.new(q) for q in new.tolist()]
                made = tg.make_faces(eb, lookup, faces, snap)
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Fill: {info['type']}, {len(made)} faces "
                              f"(variant {self.variant % max(info.get('variants', 1), 1) + 1} of "
                              f"{info.get('variants', 1)})")
        return {"FINISHED"}


# ------------------------------------------------------------ edit tools
class SMARTRETOPO_OT_guided_relax(_GuidedPoll, bpy.types.Operator):
    """Relax the selected vertices (all if none is selected): more even spacing, vertices stay on the high-poly surface; pinned vertices and (optionally) open boundaries stay fixed"""

    bl_idname = "smart_retopo.guided_relax"
    bl_label = "Relax"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        t, src = _session(context)
        g = context.scene.smart_retopo_guided
        snap = _snap(context, src)
        with tg.EditBMesh(t) as eb:
            bm = eb.bm
            bm.verts.index_update()
            bm.verts.ensure_lookup_table()
            sel = [v for v in bm.verts if v.select] or list(bm.verts)
            fixed = np.ones(len(bm.verts), dtype=bool)
            for v in sel:
                fixed[v.index] = bool(v[eb.pin]) or (g.preserve_boundaries and (v.is_boundary or not v.link_faces))
            edges = [(e.verts[0].index, e.verts[1].index) for e in bm.edges]
            p = np.array([v.co[:] for v in bm.verts])
            q = core.relax(p, edges, fixed, g.relax_iterations, snap)
            moved = 0
            for v in sel:
                if not fixed[v.index]:
                    v.co = q[v.index]
                    moved += 1
        self.report({"INFO"}, f"Relaxed {moved} vertices")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_project(_GuidedPoll, bpy.types.Operator):
    """Project the selected vertices (all if none is selected) onto the high-poly surface; pinned vertices stay"""

    bl_idname = "smart_retopo.guided_project"
    bl_label = "Project to Surface"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        t, src = _session(context)
        snap = _snap(context, src)
        with tg.EditBMesh(t) as eb:
            vs = [v for v in eb.bm.verts if v.select] or list(eb.bm.verts)
            vs = [v for v in vs if not v[eb.pin]]
            if vs:
                q = snap.snap(np.array([v.co[:] for v in vs]))
                for v, c in zip(vs, q.tolist()):
                    v.co = c
        self.report({"INFO"}, f"Projected {len(vs)} vertices")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_pin(_GuidedPoll, bpy.types.Operator):
    """Pin or unpin the selected vertices: pinned vertices are kept by Relax and Project"""

    bl_idname = "smart_retopo.guided_pin"
    bl_label = "Pin"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(name="Action", items=[("PIN", "Pin", ""), ("UNPIN", "Unpin", "")], default="PIN")

    def execute(self, context):
        t, _src = _session(context)
        with tg.EditBMesh(t) as eb:
            n = 0
            for v in eb.bm.verts:
                if v.select:
                    v[eb.pin] = self.action == "PIN"
                    n += 1
        self.report({"INFO"}, f"{'Pinned' if self.action == 'PIN' else 'Unpinned'} {n} vertices")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_erase(_GuidedPoll, bpy.types.Operator):
    """Erase the selected vertices (with their edges and faces) from the retopology target"""

    bl_idname = "smart_retopo.guided_erase"
    bl_label = "Erase"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        t, _src = _session(context)
        with tg.EditBMesh(t) as eb:
            vs = [v for v in eb.bm.verts if v.select]
            bmesh.ops.delete(eb.bm, geom=vs, context="VERTS")
        self.report({"INFO"}, f"Erased {len(vs)} vertices")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_resample(_GuidedPoll, bpy.types.Operator):
    """Resample and smooth the selected edge chains without faces to the Vertex Count (or Target Edge Length), projected onto the surface"""

    bl_idname = "smart_retopo.guided_resample"
    bl_label = "Resample"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        t, src = _session(context)
        g = context.scene.smart_retopo_guided
        diag = _diag(src)
        snap = _snap(context, src)
        done = 0
        try:
            with tg.EditBMesh(t) as eb:
                for verts, closed in _chains(eb):
                    if any(v.link_faces for v in verts):
                        continue  # chains that already carry faces are left alone
                    gtype = max((e[eb.gtype] for v in verts for e in v.link_edges), default=0)
                    p = np.array([v.co[:] for v in verts])
                    count = g.vertex_count if g.vertex_count > 0 else None
                    q, _c = core.process_stroke(p, snap, count, g.edge_length / 100.0 * diag, closed, 0.0,
                                                g.adaptivity if g.spacing == "ADAPTIVE" else 0.0, g.smooth)
                    ends = [] if closed else [verts[0], verts[-1]]
                    keep_ends = [v for v in ends if len(v.link_edges) > 1]
                    bmesh.ops.delete(eb.bm, geom=[v for v in verts if v not in keep_ends], context="VERTS")
                    tg.add_chain(eb, q, closed, gtype, 1e-3 * diag if keep_ends else 0.0)
                    done += 1
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Resampled {done} chain(s)")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_set_type(_GuidedPoll, bpy.types.Operator):
    """Set the guide type of the selected edges to the current Guide Type"""

    bl_idname = "smart_retopo.guided_set_type"
    bl_label = "Set Guide Type"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        t, _src = _session(context)
        g = context.scene.smart_retopo_guided
        with tg.EditBMesh(t) as eb:
            n = 0
            for e in eb.bm.edges:
                if e.select:
                    e[eb.gtype] = tg.GUIDE_TYPES[g.guide_type]
                    n += 1
        self.report({"INFO"}, f"{n} edges set to {g.guide_type.title()}")
        return {"FINISHED"}


class SMARTRETOPO_OT_guided_overlay(bpy.types.Operator):
    """Show or hide the colour overlay of guide types and pinned vertices"""

    bl_idname = "smart_retopo.guided_overlay"
    bl_label = "Toggle Guide Overlay"
    bl_options = {"REGISTER"}

    def execute(self, context):
        from . import draw

        g = context.scene.smart_retopo_guided
        g.show_overlay = not g.show_overlay
        draw.ensure_overlay(g.show_overlay)
        for area in context.screen.areas if context.screen else []:
            if area.type == "VIEW_3D":
                area.tag_redraw()
        return {"FINISHED"}


classes = (
    SMARTRETOPO_OT_guided_start,
    SMARTRETOPO_OT_guided_finish,
    SMARTRETOPO_OT_guided_add_stroke,
    SMARTRETOPO_OT_guided_draw,
    SMARTRETOPO_OT_guided_bridge,
    SMARTRETOPO_OT_guided_fill,
    SMARTRETOPO_OT_guided_relax,
    SMARTRETOPO_OT_guided_project,
    SMARTRETOPO_OT_guided_pin,
    SMARTRETOPO_OT_guided_erase,
    SMARTRETOPO_OT_guided_resample,
    SMARTRETOPO_OT_guided_set_type,
    SMARTRETOPO_OT_guided_overlay,
)
