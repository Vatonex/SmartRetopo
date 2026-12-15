"""Segments: detect, show, select, merge, split, assign and clear model parts.

The segmentation is stored on the object itself:

* face attribute ``SR_Segment`` (INT, one segment id per polygon),
* colour attribute ``SR_Segment_Color`` (one colour per segment, face corners),
* ``Object.sr_segments`` (list with name, kind and the editable properties).

Everything is ordinary object data, so Blender's undo covers every edit.
"""

from __future__ import annotations

import bpy
import numpy as np

from ..backends import blender_backend as bb
from ..core import mesh_analysis as ma
from ..core import segmentation as sg
from ..utils import logging as slog
from . import common

SEGMENT_ATTRIBUTE = "SR_Segment"
SEGMENT_COLOR = "SR_Segment_Color"
EDITABLE = ("name", "kind", "protected", "detail_factor", "stylize_factor", "min_tris", "max_deviation")


# ------------------------------------------------------------------ storage
def read_poly_labels(obj):
    attr = obj.data.attributes.get(SEGMENT_ATTRIBUTE)
    if attr is None or attr.domain != "FACE" or attr.data_type != "INT":
        return None
    out = np.empty(len(obj.data.polygons), dtype=np.int32)
    attr.data.foreach_get("value", out)
    return out.astype(np.int64)


def poly_to_tri_labels(poly_labels, poly_of_tri):
    return np.asarray(poly_labels, dtype=np.int64)[np.asarray(poly_of_tri, dtype=np.int64)]


def tri_to_poly_labels(tri_labels, poly_of_tri, n_polys):
    """Polygon label = label of its first triangle."""
    out = np.zeros(n_polys, dtype=np.int64)
    pot = np.asarray(poly_of_tri, dtype=np.int64)
    out[pot[::-1]] = np.asarray(tri_labels, dtype=np.int64)[::-1]
    return out


def _items_to_segments(obj):
    segs = []
    for i, it in enumerate(obj.sr_segments):
        segs.append(sg.Segment(id=i, name=it.name, kind=it.kind, faces=it.faces, area_share=it.area_share,
                               relevance=it.relevance, silhouette=it.silhouette,
                               edge_protection=it.edge_protection, complexity=it.complexity,
                               min_tris=it.min_tris, max_deviation=it.max_deviation,
                               detail_factor=it.detail_factor, stylize_factor=it.stylize_factor,
                               protected=it.protected, source=it.source))
    return segs


def write_segmentation(obj, poly_labels, segments):
    """Store labels, colours and the segment list on ``obj``."""
    me = obj.data
    poly_labels = np.asarray(poly_labels, dtype=np.int64)
    k = int(poly_labels.max()) + 1 if len(poly_labels) else 0
    attr = me.attributes.get(SEGMENT_ATTRIBUTE)
    if attr is not None and (attr.domain != "FACE" or attr.data_type != "INT"):
        me.attributes.remove(attr)
        attr = None
    if attr is None:
        attr = me.attributes.new(SEGMENT_ATTRIBUTE, "INT", "FACE")
    attr.data.foreach_set("value", poly_labels.astype(np.int32))
    pal = sg.palette(max(k, 1))
    loop_total = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", loop_total)
    corner_seg = np.repeat(poly_labels, loop_total)
    col = me.color_attributes.get(SEGMENT_COLOR)
    if col is not None and (col.domain != "CORNER" or col.data_type != "BYTE_COLOR"):
        me.color_attributes.remove(col)
        col = None
    if col is None:
        col = me.color_attributes.new(SEGMENT_COLOR, "BYTE_COLOR", "CORNER")
    col.data.foreach_set("color", pal[corner_seg].astype(np.float32).ravel())
    obj.sr_segments.clear()
    for i in range(k):
        it = obj.sr_segments.add()
        seg = segments[i] if i < len(segments) else sg.Segment(i, name=f"Segment {i + 1}")
        it.name = seg.name or f"Segment {i + 1}"
        it.kind = seg.kind if seg.kind in sg.KINDS else "part"
        for key in ("protected", "detail_factor", "stylize_factor", "min_tris", "max_deviation", "faces",
                    "area_share", "relevance", "silhouette", "edge_protection", "complexity", "source"):
            setattr(it, key, getattr(seg, key))
        it.color = tuple(pal[i])
    obj.sr_segment_index = min(obj.sr_segment_index, max(k - 1, 0))
    me.update()


def _measure(tm, tri_labels, segments):
    """Face counts and area shares of the (possibly edited) segments."""
    k = int(tri_labels.max()) + 1 if len(tri_labels) else 0
    area = tm.face_areas()
    total = float(area.sum()) or 1.0
    counts = np.bincount(tri_labels, minlength=k)
    shares = np.bincount(tri_labels, weights=area, minlength=k) / total
    for i, s in enumerate(segments[:k]):
        s.faces = int(counts[i])
        s.area_share = float(shares[i])
    return segments


def segmentation_for_mesh(obj, tm, poly_of_tri):
    """``sg.Segmentation`` for the triangulated input mesh, or None."""
    poly = read_poly_labels(obj)
    if poly is None or len(obj.sr_segments) == 0:
        return None
    if len(poly_of_tri) and int(np.max(poly_of_tri)) >= len(poly):
        raise ValueError("The segments do not match the evaluated mesh (modifiers change the faces). "
                         "Apply the modifiers or disable 'Use Modifiers', then segment again.")
    tri = poly_to_tri_labels(poly, poly_of_tri)
    segs = _items_to_segments(obj)
    k = int(tri.max()) + 1
    while len(segs) < k:
        segs.append(sg.Segment(len(segs), name=f"Segment {len(segs) + 1}"))
    seg = sg.Segmentation(tri, _measure(tm, tri, segs[:k]))
    return seg


def _input(obj, s):
    tm, poly_of_tri = bb.mesh_to_trimesh(obj, use_evaluated=False)
    if tm.n_tris == 0:
        raise ValueError(f"'{obj.name}' has no faces.")
    return tm, poly_of_tri


class _ObjectMode:
    """Run a block in object mode and restore the previous mode."""

    def __init__(self, context):
        self.context = context

    def __enter__(self):
        self.mode = self.context.object.mode if self.context.object else "OBJECT"
        if self.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        return self

    def __exit__(self, *exc):
        if self.mode == "EDIT":
            bpy.ops.object.mode_set(mode="EDIT")
        return False


def _selected_polys(obj):
    sel = np.empty(len(obj.data.polygons), dtype=bool)
    obj.data.polygons.foreach_get("select", sel)
    return np.flatnonzero(sel)


def _remap_segments(obj, old_labels, new_labels):
    """Carry user-edited properties to the new ids (largest overlap wins)."""
    old = _items_to_segments(obj)
    k = int(new_labels.max()) + 1 if len(new_labels) else 0
    out = []
    used = set()
    for j in range(k):
        src = old_labels[new_labels == j]
        if len(src):
            i = int(np.bincount(src).argmax())
            if i < len(old) and i not in used:
                used.add(i)
                s = old[i]
                s.id = j
                out.append(s)
                continue
        out.append(sg.Segment(j, name=f"Segment {j + 1}", source="manual"))
    return out


# --------------------------------------------------------------- operators
def _mesh_poll(context):
    o = context.active_object
    return o is not None and o.type == "MESH" and not o.get(common.RESULT_SOURCE_KEY)


class SMARTRETOPO_OT_segment(common.JobOperatorMixin, bpy.types.Operator):
    """Detect the parts of the model (head, weapon, cloth, limbs ...) from its shape and store them as segments. No AI model is used"""

    bl_idname = "smart_retopo.segment"
    bl_label = "Segment Mesh"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _mesh_poll(context) and context.mode == "OBJECT"

    def make_job(self, context):
        s = context.scene.smart_retopo
        obj = context.active_object
        self._name = obj.name
        tm, pot = _input(obj, s)
        self._tm, self._pot = tm, pot
        self._settings = sg.SegmentSettings(target_segments=s.segment_count, detail=s.segment_detail,
                                            w_view=0.5 if s.segment_multiview else 0.0)
        return self._job(common.analysis_settings(s))

    def _job(self, asettings):
        tm = self._tm
        an = yield from _scaled(ma.analyze(tm, asettings), 0.0, 0.5, "Analysis: ")
        yield 0.5, "Proxy mesh"
        proxy = None
        if tm.n_tris > 1.5 * sg.PROXY_TRIS:
            proxy, _, _ = bb.decimate_reference(tm, sg.PROXY_TRIS)
        uv = _uv_tris(bpy.data.objects[self._name], tm, self._pot)
        labels = yield from _scaled(sg.segment_mesh(tm, self._settings, an.filtered_normals, an.thickness,
                                                    uv_tris=uv, proxy=proxy), 0.55, 0.95)
        seg = sg.build_segmentation(tm, labels, an.signals, an.importance, an.thickness)
        return seg

    def finish(self, context, seg):
        obj = bpy.data.objects.get(self._name)
        if obj is None:
            raise RuntimeError("The object no longer exists.")
        poly = tri_to_poly_labels(seg.labels, self._pot, len(obj.data.polygons))
        write_segmentation(obj, poly, seg.segments)
        _show(context, obj, True)
        kinds = {}
        for x in seg.segments:
            kinds[x.kind] = kinds.get(x.kind, 0) + 1
        msg = f"{seg.count} segments (" + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())) + ")"
        slog.info(f"Segment Mesh '{obj.name}': {msg}")
        self.report({"INFO"}, msg)
        return {"FINISHED"}


def _scaled(gen, lo, hi, prefix=""):
    try:
        while True:
            f, msg = next(gen)
            yield lo + (hi - lo) * f, prefix + msg
    except StopIteration as stop:
        return stop.value


def _uv_tris(obj, tm, poly_of_tri):
    """UVs per triangle corner of the active UV map, or None (no UVs / mismatch)."""
    me = obj.data
    if not me.uv_layers or me.uv_layers.active is None:
        return None
    me.calc_loop_triangles()
    m = len(me.loop_triangles)
    if m != tm.n_tris:
        return None
    tv = np.empty(m * 3, dtype=np.int64)
    tl = np.empty(m * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    me.loop_triangles.foreach_get("loops", tl)
    if not np.array_equal(tv.reshape(-1, 3), tm.tris):
        return None
    uv = np.empty(len(me.loops) * 2, dtype=np.float64)
    me.uv_layers.active.data.foreach_get("uv", uv)
    return uv.reshape(-1, 2)[tl.reshape(-1, 3)]


def _show(context, obj, on=None):
    col = obj.data.color_attributes.get(SEGMENT_COLOR)
    if col is None:
        return False
    obj.data.color_attributes.active_color = col
    shown = False
    for area in context.screen.areas if context.screen else []:
        if area.type != "VIEW_3D":
            continue
        for space in area.spaces:
            if space.type == "VIEW_3D":
                sh = space.shading
                if on is False or (on is None and sh.type == "SOLID" and sh.color_type == "VERTEX"):
                    sh.color_type = "MATERIAL"
                else:
                    sh.type = "SOLID"
                    sh.color_type = "VERTEX"
                    shown = True
        area.tag_redraw()
    return shown


class SMARTRETOPO_OT_show_segments(bpy.types.Operator):
    """Show or hide the segments as colours in the viewport (Solid shading, attribute colours)"""

    bl_idname = "smart_retopo.show_segments"
    bl_label = "Show Segments"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        if obj.data.color_attributes.get(SEGMENT_COLOR) is None:
            self.report({"WARNING"}, "No segments on this object. Run 'Segment Mesh' first.")
            return {"CANCELLED"}
        shown = _show(context, obj)
        self.report({"INFO"}, "Segments shown" if shown else "Segments hidden")
        return {"FINISHED"}


class _EditBase:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return (o is not None and o.type == "MESH" and len(o.sr_segments) > 0
                and context.mode in {"OBJECT", "EDIT_MESH"})

    def apply(self, context, obj, labels):
        raise NotImplementedError

    def execute(self, context):
        obj = context.active_object
        with _ObjectMode(context):
            labels = read_poly_labels(obj)
            if labels is None:
                self.report({"WARNING"}, "No segments on this object.")
                return {"CANCELLED"}
            try:
                new = self.apply(context, obj, labels)
            except ValueError as e:
                self.report({"WARNING"}, str(e))
                return {"CANCELLED"}
            if new is None:
                return {"CANCELLED"}
            segs = _remap_segments(obj, labels, new)
            tm, pot = _input(obj, context.scene.smart_retopo)
            _measure(tm, poly_to_tri_labels(new, pot), segs)
            write_segmentation(obj, new, segs)
        self.report({"INFO"}, f"{len(obj.sr_segments)} segments")
        return {"FINISHED"}


class SMARTRETOPO_OT_segment_select(bpy.types.Operator):
    """Select the faces of the active segment in Edit Mode"""

    bl_idname = "smart_retopo.segment_select"
    bl_label = "Select Segment"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _EditBase.poll(context)

    def execute(self, context):
        obj = context.active_object
        with _ObjectMode(context):
            labels = read_poly_labels(obj)
            if labels is None:
                return {"CANCELLED"}
            sel = labels == obj.sr_segment_index
            obj.data.polygons.foreach_set("select", sel)
            # vertices/edges follow the face selection
            vsel = np.zeros(len(obj.data.vertices), dtype=bool)
            for p in np.flatnonzero(sel).tolist():
                vsel[list(obj.data.polygons[p].vertices)] = True
            obj.data.vertices.foreach_set("select", vsel)
            esel = np.empty(len(obj.data.edges) * 2, dtype=np.int32)
            obj.data.edges.foreach_get("vertices", esel)
            esel = esel.reshape(-1, 2)
            obj.data.edges.foreach_set("select", vsel[esel[:, 0]] & vsel[esel[:, 1]])
            obj.data.update()
        if context.mode != "EDIT_MESH":
            bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        self.report({"INFO"}, f"{int(sel.sum())} faces selected")
        return {"FINISHED"}


class SMARTRETOPO_OT_segment_merge(_EditBase, bpy.types.Operator):
    """Merge all segments that contain selected faces (Edit Mode) into one"""

    bl_idname = "smart_retopo.segment_merge"
    bl_label = "Merge Selected Segments"

    def apply(self, context, obj, labels):
        sel = _selected_polys(obj)
        ids = np.unique(labels[sel]) if len(sel) else []
        if len(ids) < 2:
            raise ValueError("Select faces of at least two segments in Edit Mode.")
        return sg.merge_segments(labels, ids)


class SMARTRETOPO_OT_segment_assign(_EditBase, bpy.types.Operator):
    """Make the selected faces (Edit Mode) a new segment"""

    bl_idname = "smart_retopo.segment_assign"
    bl_label = "Selection to New Segment"

    def apply(self, context, obj, labels):
        sel = _selected_polys(obj)
        if not len(sel):
            raise ValueError("Select the faces of the new segment in Edit Mode.")
        if len(sel) == len(labels):
            raise ValueError("All faces are selected.")
        return sg.assign_faces(labels, sel)


class SMARTRETOPO_OT_segment_split(_EditBase, bpy.types.Operator):
    """Split the active segment into two parts along its strongest crease or thickness change"""

    bl_idname = "smart_retopo.segment_split"
    bl_label = "Split Segment"

    def apply(self, context, obj, labels):
        s = context.scene.smart_retopo
        tm, pot = _input(obj, s)
        tri = poly_to_tri_labels(labels, pot)
        seg_id = int(obj.sr_segment_index)
        if not (tri == seg_id).any():
            raise ValueError("The active segment has no faces.")
        proxy = None
        if tm.n_tris > 1.5 * sg.PROXY_TRIS:
            proxy, _, _ = bb.decimate_reference(tm, sg.PROXY_TRIS)
        settings = sg.SegmentSettings(detail=s.segment_detail)
        new_tri = sg.split_segment_proxy(tm, tri, seg_id, proxy, settings)
        new = tri_to_poly_labels(new_tri, pot, len(labels))
        if int(new.max()) == int(labels.max()):
            raise ValueError("No clear split found in this segment. Use 'Selection to New Segment' instead.")
        return new


class SMARTRETOPO_OT_segment_clear(bpy.types.Operator):
    """Remove the segments from the object (the mesh itself is not changed)"""

    bl_idname = "smart_retopo.segment_clear"
    bl_label = "Clear Segments"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        obj = context.active_object
        me = obj.data
        a = me.attributes.get(SEGMENT_ATTRIBUTE)
        if a is not None:
            me.attributes.remove(a)
        c = me.color_attributes.get(SEGMENT_COLOR)
        if c is not None:
            _show(context, obj, False)
            me.color_attributes.remove(me.color_attributes.get(SEGMENT_COLOR))
        obj.sr_segments.clear()
        self.report({"INFO"}, "Segments removed")
        return {"FINISHED"}


classes = (
    SMARTRETOPO_OT_segment,
    SMARTRETOPO_OT_show_segments,
    SMARTRETOPO_OT_segment_select,
    SMARTRETOPO_OT_segment_merge,
    SMARTRETOPO_OT_segment_assign,
    SMARTRETOPO_OT_segment_split,
    SMARTRETOPO_OT_segment_clear,
)
