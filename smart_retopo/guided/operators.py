"""Operators of Guided Retopology. They only create and edit the separate
target object; the source and the automatic workflow are never touched."""

from __future__ import annotations

import json

import bmesh
import bpy
import numpy as np
from bpy.props import EnumProperty, IntProperty, StringProperty
from mathutils import Vector

from ..core.mesh_data import TriMesh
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
MODES = [("EDGE", "Draw Edge", "Open edge flow"), ("LOOP", "Draw Loop", "Closed edge loop"),
         ("CONTOUR", "Contour Loop", "Cross-section loop around an arm, leg, finger or neck: draw across it"),
         ("STRIP", "Draw Strip", "Strip of quads along the stroke")]
AXES = {"X": 0, "Y": 1, "Z": 2}


def _build(mode, local, g, snap, src, diag, view_local):
    """Processed geometry of one stroke: (points, closed, faces or None)."""
    count = g.vertex_count if g.vertex_count > 0 else None
    el = g.edge_length / 100.0 * diag
    adaptive = g.adaptivity if g.spacing == "ADAPTIVE" else 0.0
    if mode == "CONTOUR":
        tm = tg.source_trimesh(src)
        if view_local is None:
            raise ValueError("Contour needs a view direction.")
        pts, closed = core.contour_loop(tm.verts, tm.tris, local, view_local, count, el, snap)
        if pts is None:
            raise ValueError("The stroke does not cross the model.")
        return pts, closed, None
    if mode == "STRIP":
        c, _closed = core.process_stroke(local, snap, count, el, False, 0.0, adaptive, g.smooth)
        pts, faces = core.strip_from_stroke(c, g.strip_width / 100.0 * diag, g.strip_across, snap)
        return pts, False, faces
    closed = True if mode == "LOOP" else None
    pts, closed = core.process_stroke(local, snap, count, el, closed, g.snap_distance / 100.0 * diag,
                                      adaptive, g.smooth)
    return pts, closed, None


def _commit(eb, pts, closed, faces, g, diag, snap):
    gtype = tg.GUIDE_TYPES[g.guide_type]
    if faces is None:
        verts = tg.add_chain(eb, pts, closed, gtype, g.snap_distance / 100.0 * diag if g.auto_connect else 0.0)
        return len(verts)
    lookup = [eb.bm.verts.new(p) for p in np.asarray(pts).tolist()]
    for e in eb.bm.edges:
        e.select = False
    made = tg.make_faces(eb, lookup, faces, snap)
    for f in made:
        for e in f.edges:
            e[eb.gtype] = gtype
    return len(lookup)


def add_stroke(context, world_points, mode="EDGE", view_dir=None):
    """Process a stroke given as world-space surface points and add it to the
    target (with its mirror if Mirror Axis is set). Returns (vertices, closed, mirrored)."""
    t, src = _session(context)
    if t is None:
        raise ValueError("Start Guided Retopology first.")
    g = context.scene.smart_retopo_guided
    diag = _diag(src)
    inv = t.matrix_world.inverted()
    local = np.array([(inv @ Vector(p))[:] for p in world_points], dtype=np.float64)
    if len(local) < 2:
        raise ValueError("The stroke is too short.")
    view_local = None
    if view_dir is not None:
        view_local = np.array((inv.to_3x3() @ Vector(view_dir)).normalized()[:])
    snap = _snap(context, src)
    pts, closed, faces = _build(mode, local, g, snap, src, diag, view_local)
    mirrored = None
    if g.mirror_axis != "NONE":
        ax = AXES[g.mirror_axis]
        if mode == "CONTOUR":
            ml = local.copy()
            ml[:, ax] *= -1.0
            vl = None if view_local is None else view_local * np.where(np.arange(3) == ax, -1.0, 1.0)
            try:
                mpts, mclosed, mfaces = _build(mode, ml, g, snap, src, diag, vl)
                mirrored = (mpts, mclosed, mfaces)
            except ValueError:
                mirrored = False
        else:
            mpts, ok = core.mirror_points(pts, ax, snap, g.snap_distance / 100.0 * diag)
            if ok:
                if faces is not None:
                    faces_m = [list(reversed(f)) for f in faces]
                else:
                    faces_m = None
                mirrored = (mpts, closed, faces_m)
            else:
                mirrored = False
    with tg.EditBMesh(t) as eb:
        n = _commit(eb, pts, closed, faces, g, diag, snap)
        if mirrored:
            n += _commit(eb, *mirrored, g, diag, snap)
    return n, closed, mirrored


class SMARTRETOPO_OT_guided_add_stroke(_GuidedPoll, bpy.types.Operator):
    """Add a stroke from given world-space points (used by the draw tool and for scripting)"""

    bl_idname = "smart_retopo.guided_add_stroke"
    bl_label = "Add Stroke"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    points: StringProperty(name="Points", description="JSON list of world-space [x, y, z] points",
                           options={"SKIP_SAVE"})
    view_dir: StringProperty(name="View Direction", description="JSON world-space view direction (Contour)",
                             options={"SKIP_SAVE"})
    mode: EnumProperty(name="Mode", items=MODES, default="EDGE")

    def execute(self, context):
        try:
            vd = json.loads(self.view_dir) if self.view_dir else None
            n, closed, mirrored = add_stroke(context, json.loads(self.points or "[]"), self.mode, vd)
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        _report_stroke(self, n, closed, mirrored)
        return {"FINISHED"}


def _report_stroke(op, n, closed, mirrored):
    msg = f"{'Loop' if closed else 'Stroke'}: {n} vertices"
    if mirrored is False:
        op.report({"WARNING"}, msg + "; mirror skipped (model not symmetric there)")
    else:
        op.report({"INFO"}, msg + (" incl. mirror" if mirrored else ""))


class SMARTRETOPO_OT_guided_draw(_GuidedPoll, bpy.types.Operator):
    """Draw on the surface of the high-poly model: left mouse = draw a stroke, right mouse / Esc = stop. Navigation (middle mouse, wheel) stays available"""

    bl_idname = "smart_retopo.guided_draw"
    bl_label = "Surface Draw"
    bl_options = {"REGISTER"}

    mode: EnumProperty(name="Mode", items=MODES, default="EDGE")
    single: bpy.props.BoolProperty(name="Single Stroke", default=False, options={"SKIP_SAVE", "HIDDEN"},
                                   description="Started from the toolbar: one stroke per mouse press")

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
        self._view = None
        context.window_manager.modal_handler_add(self)
        if self.single:   # toolbar: the mouse button is already down
            self._drawing = True
            h = self._hit(context, event)
            if h is not None:
                self._stroke.append(h)
        else:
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
        self._view = d[:]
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
                    n, closed, mirrored = add_stroke(context, self._stroke, self.mode, self._view)
                    bpy.ops.ed.undo_push(message="Guided stroke")
                    _report_stroke(self, n, closed, mirrored)
                except ValueError as e:
                    self.report({"WARNING"}, str(e))
            self._stroke = []
            if self.single:
                return self._end(context)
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


def _screen(context, mw, co):
    from bpy_extras import view3d_utils

    p = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, mw @ Vector(co))
    return None if p is None else (p.x, p.y)


RESULT_SOURCE_KEY = "smart_retopo_source"   # set on results of the automatic workflow (read only here)


def _local_source(obj):
    src = tg.source_of(obj)
    if src is None and obj is not None and obj.get(RESULT_SOURCE_KEY):
        src = bpy.data.objects.get(obj[RESULT_SOURCE_KEY])
    return src


def _boundary_loops(region_faces):
    """Ordered boundary loops (lists of BMVerts) of a set of faces."""
    region = set(region_faces)
    bedges = [e for f in region for e in f.edges
              if sum(1 for g in e.link_faces if g in region) == 1]
    adj = {}
    for e in set(bedges):
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    loops, seen = [], set()
    for start in adj:
        if start in seen or len(adj[start]) != 2:
            continue
        loop, prev, cur = [start], None, start
        seen.add(start)
        ok = True
        while True:
            nxts = [w for w in adj[cur] if w is not prev]
            if len(adj[cur]) != 2 or not nxts:
                ok = False
                break
            nxt = nxts[0]
            if nxt is start:
                break
            if nxt in seen:
                ok = False
                break
            loop.append(nxt)
            seen.add(nxt)
            prev, cur = cur, nxt
        if ok:
            loops.append(loop)
    complex_ = any(len(n) != 2 for n in adj.values())
    return loops, complex_


class SMARTRETOPO_OT_guided_local(bpy.types.Operator):
    """Local Retopology: rebuild only the selected faces (Edit Mode). Their outer border is kept and the new faces connect to it: one border = quad grid (Smart Patch Fill), two borders = bridged rings, otherwise triangles joined into quads. Works on a Guided target or on a SmartRetopo result; new vertices are projected onto the high-poly model"""

    bl_idname = "smart_retopo.guided_local"
    bl_label = "Local Retopology"
    bl_options = {"REGISTER", "UNDO"}

    variant: IntProperty(name="Variant", description="Alternative corner layout for one border (0 = best)",
                         default=0, min=0, max=7)
    rows: IntProperty(name="Rows", description="Rings between two borders (-1 = automatic)", default=-1, min=-1,
                      max=50)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return (o is not None and o.type == "MESH" and context.mode == "EDIT_MESH"
                and _local_source(o) is not None)

    def execute(self, context):
        obj = context.active_object
        src = _local_source(obj)
        g = context.scene.smart_retopo_guided
        snap = tg.surface_snap(src, g.surface_offset / 100.0 * _diag(src))
        bm = bmesh.from_edit_mesh(obj.data)
        region = [f for f in bm.faces if f.select]
        if not region:
            self.report({"WARNING"}, "Select the faces to rebuild in Edit Mode.")
            return {"CANCELLED"}
        if len(region) == len(bm.faces):
            self.report({"WARNING"}, "All faces are selected. Select only the region to rebuild.")
            return {"CANCELLED"}
        loops, complex_ = _boundary_loops(region)
        if complex_ or not loops:
            self.report({"WARNING"}, "The border of the selection is not a set of simple loops (it touches "
                                     "itself). Select a cleaner region.")
            return {"CANCELLED"}
        kept = set(v for lp in loops for v in lp)
        border = {bm.edges.get((lp[i], lp[(i + 1) % len(lp)])) for lp in loops for i in range(len(lp))}
        chords = {e for f in region for e in f.edges if e not in border}
        inner = [v for f in region for v in f.verts if v not in kept]
        n_old = len(region)
        bmesh.ops.delete(bm, geom=region, context="FACES_ONLY")
        # edges inside the region that now carry no face (also chords between two border vertices)
        bmesh.ops.delete(bm, geom=[e for e in chords if e.is_valid and not e.link_faces], context="EDGES")
        bmesh.ops.delete(bm, geom=list({v for v in inner if v.is_valid and not v.link_faces}), context="VERTS")
        for x in list(bm.faces) + list(bm.edges) + list(bm.verts):
            x.select = False
        eb = _BMWrap(bm)
        made = []
        info = ""
        if len(loops) == 1:
            loop = loops[0]
            p = np.array([v.co[:] for v in loop])
            new, faces, inf = core.fill_loop(p, snap, self.variant, g.fill_relax)
            if new is not None:
                lookup = list(loop) + [bm.verts.new(q) for q in new.tolist()]
                made = tg.make_faces(eb, lookup, faces, snap)
                info = inf["type"]
        elif len(loops) == 2:
            a, b = loops
            pa = np.array([v.co[:] for v in a])
            pb = np.array([v.co[:] for v in b])
            rows = self.rows
            if rows < 0:
                el = np.mean([np.linalg.norm(np.diff(np.vstack([pa, pa[:1]]), axis=0), axis=1).mean(),
                              np.linalg.norm(np.diff(np.vstack([pb, pb[:1]]), axis=0), axis=1).mean()])
                gap = float(np.linalg.norm(pa.mean(0) - pb.mean(0)))
                rows = max(0, int(round(gap / max(el, 1e-12))) - 1)
            if len(a) != len(b):
                rows = 0
            new, faces, order = core.bridge_chains(pa, pb, True, rows, snap)
            lookup = list(a) + [b[i] for i in order] + [bm.verts.new(q) for q in new.tolist()]
            made = tg.make_faces(eb, lookup, faces, snap)
            info = f"bridge, {rows} rows"
        if not made:
            before = set(bm.faces)
            edges = [e for lp in loops for e in (bm.edges.get((lp[i], lp[(i + 1) % len(lp)]))
                                                  for i in range(len(lp))) if e is not None]
            res = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=edges)
            tris = [f for f in res["geom"] if isinstance(f, bmesh.types.BMFace)]
            bmesh.ops.join_triangles(bm, faces=tris, angle_face_threshold=0.7, angle_shape_threshold=0.7)
            made = [f for f in bm.faces if f not in before]
            info = "triangles joined into quads"
        _match_orientation(bm, [f for f in made if f.is_valid])
        for f in made:
            if f.is_valid:
                f.select = True
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=True)
        nq = sum(1 for f in made if f.is_valid and len(f.verts) == 4)
        self.report({"INFO"}, f"Local Retopology: {n_old} faces -> {len(made)} ({nq} quads), {info}")
        return {"FINISHED"}


def _match_orientation(bm, made):
    """Make the new faces consistent among themselves and with their neighbours
    (a shared edge must run in opposite directions in the two faces)."""
    if not made:
        return
    bmesh.ops.recalc_face_normals(bm, faces=made)
    mset = set(made)
    agree = disagree = 0
    for f in made:
        for lp in f.loops:
            e = lp.edge
            for g in e.link_faces:
                if g in mset:
                    continue
                other = next(l2 for l2 in g.loops if l2.edge == e)
                if other.vert == lp.vert:
                    disagree += 1
                else:
                    agree += 1
    if disagree > agree:
        for f in made:
            f.normal_flip()


class _BMWrap:
    """Minimal EditBMesh stand-in for the shared helpers (no guide layers needed)."""

    def __init__(self, bm):
        self.bm = bm


class SMARTRETOPO_OT_guided_grab(_GuidedPoll, bpy.types.Operator):
    """Grab: drag the retopology vertex under the mouse along the high-poly surface; nearby vertices follow with a smooth falloff (Grab Radius). Pinned vertices stay. Esc / right mouse cancels"""

    bl_idname = "smart_retopo.guided_grab"
    bl_label = "Grab"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        if context.area is None or context.area.type != "VIEW_3D" or context.region_data is None:
            return {"CANCELLED"}
        t, src = _session(context)
        if context.mode != "EDIT_MESH":
            bpy.ops.object.mode_set(mode="EDIT")
        g = context.scene.smart_retopo_guided
        self._snap = _snap(context, src)
        self._mw = t.matrix_world.copy()
        bm = bmesh.from_edit_mesh(t.data)
        pin = bm.verts.layers.bool.get(tg.PINNED)
        mouse = (event.mouse_region_x, event.mouse_region_y)
        best, bd = None, 25.0
        for v in bm.verts:
            sp = _screen(context, self._mw, v.co)
            if sp is None or (pin is not None and v[pin]):
                continue
            d = ((sp[0] - mouse[0]) ** 2 + (sp[1] - mouse[1]) ** 2) ** 0.5
            if d < bd:
                best, bd = v, d
        if best is None:
            self.report({"INFO"}, "No retopology vertex under the mouse.")
            return {"CANCELLED"}
        bm.verts.index_update()
        co = np.array([v.co[:] for v in bm.verts])
        w = core.grab_weights(co, best.index, g.grab_radius / 100.0 * _diag(src))
        if pin is not None:
            w[[v.index for v in bm.verts if v[pin]]] = 0.0
        self._idx = np.flatnonzero(w > 0)
        self._w = w[self._idx]
        self._orig = co[self._idx]
        self._anchor = co[best.index]
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _apply(self, context, delta):
        t = context.active_object
        bm = bmesh.from_edit_mesh(t.data)
        bm.verts.ensure_lookup_table()
        new = self._orig + self._w[:, None] * delta[None, :]
        new = self._snap.snap(new)
        for i, c in zip(self._idx.tolist(), new.tolist()):
            bm.verts[i].co = c
        bmesh.update_edit_mesh(t.data, loop_triangles=False, destructive=False)

    def modal(self, context, event):
        from bpy_extras import view3d_utils

        if event.type == "MOUSEMOVE":
            co = (event.mouse_region_x, event.mouse_region_y)
            o = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, co)
            d = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, co)
            inv = self._mw.inverted()
            hit = self._snap.ray(inv @ o, (inv.to_3x3() @ d).normalized())
            if hit is not None:
                self._apply(context, np.asarray(hit) - self._anchor)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return {"FINISHED"}
        if event.type in {"RIGHTMOUSE", "ESC"}:
            self._apply(context, np.zeros(3))
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


class SMARTRETOPO_OT_guided_relax_brush(_GuidedPoll, bpy.types.Operator):
    """Relax brush: drag over the retopology mesh to even out the vertices under the brush; they stay on the high-poly surface, pinned vertices and (optionally) open boundaries stay"""

    bl_idname = "smart_retopo.guided_relax_brush"
    bl_label = "Relax Brush"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        if context.area is None or context.area.type != "VIEW_3D" or context.region_data is None:
            return {"CANCELLED"}
        t, src = _session(context)
        if context.mode != "EDIT_MESH":
            bpy.ops.object.mode_set(mode="EDIT")
        self._snap = _snap(context, src)
        self._mw = t.matrix_world.copy()
        context.window_manager.modal_handler_add(self)
        self._stroke(context, event)
        return {"RUNNING_MODAL"}

    def _stroke(self, context, event):
        g = context.scene.smart_retopo_guided
        t = context.active_object
        bm = bmesh.from_edit_mesh(t.data)
        bm.verts.index_update()
        pin = bm.verts.layers.bool.get(tg.PINNED)
        mouse = np.array([event.mouse_region_x, event.mouse_region_y], dtype=np.float64)
        under = []
        for v in bm.verts:
            if pin is not None and v[pin]:
                continue
            if g.preserve_boundaries and (v.is_boundary or not v.link_faces):
                continue
            sp = _screen(context, self._mw, v.co)
            if sp is not None and np.hypot(sp[0] - mouse[0], sp[1] - mouse[1]) <= g.brush_radius:
                under.append(v)
        if not under:
            return
        new = []
        for v in under:
            nb = [e.other_vert(v).co for e in v.link_edges]
            if nb:
                avg = sum(nb, Vector()) / len(nb)
                new.append(v.co + 0.5 * (avg - v.co))
            else:
                new.append(v.co.copy())
        q = self._snap.snap(np.array([c[:] for c in new]))
        for v, c in zip(under, q.tolist()):
            v.co = c
        bmesh.update_edit_mesh(t.data, loop_triangles=False, destructive=False)

    def modal(self, context, event):
        if event.type == "MOUSEMOVE":
            self._stroke(context, event)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return {"FINISHED"}
        if event.type in {"RIGHTMOUSE", "ESC"}:
            return {"FINISHED"}
        return {"RUNNING_MODAL"}


def _hybrid_classes():
    from ..operators import common   # existing job runner, used unchanged

    class SMARTRETOPO_OT_guided_hybrid(common.JobOperatorMixin, _GuidedPoll, bpy.types.Operator):
        """Hybrid Retopology: keep the faces of the retopology target exactly as they are, optimise the rest of the high-poly model automatically (Smart Reduction with the settings of the SmartRetopo tab), join both and check the quality. Creates '<name>_Hybrid'"""

        bl_idname = "smart_retopo.guided_hybrid"
        bl_label = "Hybrid Retopology"
        bl_options = {"REGISTER", "UNDO"}

        def make_job(self, context):
            from ..backends import blender_backend as bb

            t, src = _session(context)
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            me = t.data
            polys = [list(p.vertices) for p in me.polygons]
            if not polys:
                raise ValueError("The retopology target has no faces yet. Build manual patches first.")
            mv = np.array([v.co[:] for v in me.vertices])
            tm, _ = bb.mesh_to_trimesh(src, use_evaluated=False)
            el = np.mean([np.linalg.norm(mv[p[i]] - mv[p[(i + 1) % len(p)]]) for p in polys
                          for i in range(len(p))])
            self._names = (t.name, src.name)
            self._data = (tm, mv, polys, float(el))
            return self._job(context.scene)

        def _job(self, scene):
            from ..core import optimization_loop as ol
            from ..core import validation as va
            from . import hybrid

            tm, mv, polys, el = self._data
            yield 0.02, "Hybrid: areas covered by manual patches"
            cov = hybrid.covered_faces(tm, mv, polys, 0.6 * el)
            if cov.all() or not cov.any():
                raise RuntimeError("The manual patches cover " + ("everything" if cov.any() else "nothing")
                                   + " of the model; nothing to combine.")
            rest = hybrid.submesh(tm, ~cov)
            g = scene.smart_retopo_guided
            st = common.optimize_settings(scene.smart_retopo, rest.n_tris)
            st.stylize = None
            st.rebuild = None
            st.quality.enabled = False
            st.simplify.target_tris = int(g.hybrid_target)
            res = yield from _scale(ol.optimize(rest, st), 0.05, 0.75, "Hybrid (automatic part): ")
            yield 0.78, "Hybrid: joining manual and automatic parts"
            verts, out_polys, stats = hybrid.stitch(res.mesh.verts, res.mesh.tris, mv, polys, 6.0 * el)
            tris = []
            for p in out_polys:
                for k in range(1, len(p) - 1):
                    tris.append((p[0], p[k], p[k + 1]))
            joined = TriMesh(np.asarray(verts, dtype=np.float64), np.asarray(tris, dtype=np.int64).reshape(-1, 3))
            yield 0.82, "Hybrid: quality control"
            m = yield from _scale(va.compare(tm, joined, common.validation_settings(scene.smart_retopo)),
                                  0.82, 1.0, "Hybrid QC: ")
            stats.update({"covered_source_faces": int(cov.sum()), "automatic_triangles": int(res.mesh.n_tris),
                          "manual_faces": len(polys)})
            return verts, out_polys, stats, m

        def finish(self, context, result):
            from ..backends import blender_backend as bb

            verts, polys, stats, m = result
            t = bpy.data.objects.get(self._names[0])
            src = bpy.data.objects.get(self._names[1])
            me = bb.polys_to_mesh(verts, polys, f"{src.name}_Hybrid")
            ob = bpy.data.objects.new(f"{src.name}_Hybrid", me)
            for coll in src.users_collection:
                coll.objects.link(ob)
            ob.matrix_world = src.matrix_world.copy()
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
            nm = sum(1 for e in bm.edges if len(e.link_faces) > 2)
            holes = sum(1 for e in bm.edges if len(e.link_faces) == 1)
            bm.to_mesh(me)
            bm.free()
            stats.update({"nonmanifold_edges": nm, "boundary_edges": holes})
            ob["smart_retopo_hybrid"] = json.dumps({"stats": stats, "metrics": m}, default=float)
            for x in context.selected_objects:
                x.select_set(False)
            ob.select_set(True)
            context.view_layer.objects.active = ob
            msg = (f"Hybrid '{ob.name}': {len(polys)} faces ({stats['manual_faces']} manual), "
                   f"{stats['stitched']} of {stats['manual_borders']} borders joined, {holes} open edges, "
                   f"silhouette IoU {m['silhouette_iou_min']:.3f}, deviation {m['p95_distance_pct']:.2f}%")
            slog.info(msg)
            self.report({"WARNING"} if (holes or nm or stats["unmatched"]) else {"INFO"}, msg)
            return {"FINISHED"}

    return (SMARTRETOPO_OT_guided_hybrid,)


def _scale(gen, lo, hi, prefix=""):
    try:
        while True:
            f, msg = next(gen)
            yield lo + (hi - lo) * f, prefix + msg
    except StopIteration as stop:
        return stop.value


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
    SMARTRETOPO_OT_guided_local,
    SMARTRETOPO_OT_guided_grab,
    SMARTRETOPO_OT_guided_relax_brush,
    SMARTRETOPO_OT_guided_overlay,
    *_hybrid_classes(),
)
