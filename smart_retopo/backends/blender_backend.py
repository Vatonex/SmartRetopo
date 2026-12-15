"""Conversion between Blender data and SmartRetopo's NumPy meshes.

This is the only module of the core pipeline that touches ``bpy``. It uses
``foreach_get`` / ``foreach_set`` for fast bulk transfer.
"""

from __future__ import annotations

import numpy as np

import bpy

from ..core.mesh_data import TriMesh

IMPORTANCE_GROUP = "SR_Importance"
IMPORTANCE_COLOR = "SR_Importance_Color"


def mesh_to_trimesh(obj, use_evaluated=False, depsgraph=None):
    """Triangulated copy of an object's mesh in object (local) space.

    Returns (TriMesh, poly_of_tri) where ``poly_of_tri`` maps each triangle to
    its Blender polygon.
    """
    if use_evaluated:
        depsgraph = depsgraph or bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        me = eval_obj.to_mesh()
        try:
            return _mesh_arrays(me)
        finally:
            eval_obj.to_mesh_clear()
    return _mesh_arrays(obj.data)


def _mesh_arrays(me):
    me.calc_loop_triangles()
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    nt = len(me.loop_triangles)
    tv = np.empty(nt * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", tv)
    tp = np.empty(nt, dtype=np.int32)
    me.loop_triangles.foreach_get("polygon_index", tp)
    mats = np.zeros(nt, dtype=np.int32)
    if len(me.polygons):
        pm = np.empty(len(me.polygons), dtype=np.int32)
        me.polygons.foreach_get("material_index", pm)
        mats = pm[tp]
    tm = TriMesh(co.reshape(-1, 3).astype(np.float64), tv.reshape(-1, 3).astype(np.int64), mats)
    return tm, tp


def trimesh_to_mesh(tm: TriMesh, name: str, materials=None):
    """Create a new Blender mesh datablock from a TriMesh."""
    me = bpy.data.meshes.new(name)
    nv, nt = tm.n_verts, tm.n_tris
    me.vertices.add(nv)
    me.vertices.foreach_set("co", tm.verts.astype(np.float32).ravel())
    me.loops.add(nt * 3)
    me.loops.foreach_set("vertex_index", tm.tris.astype(np.int32).ravel())
    me.polygons.add(nt)
    me.polygons.foreach_set("loop_start", np.arange(0, nt * 3, 3, dtype=np.int32))
    if nt:
        me.polygons.foreach_set("material_index", tm.tri_material.astype(np.int32))
    if materials:
        for m in materials:
            me.materials.append(m)
    me.update(calc_edges=True)
    me.validate(clean_customdata=False)
    return me


def polys_to_mesh(verts, polys, name: str, materials=None):
    """Create a Blender mesh from vertices and polygons of any size."""
    me = bpy.data.meshes.new(name)
    verts = np.asarray(verts, dtype=np.float32)
    sizes = np.array([len(p) for p in polys], dtype=np.int32)
    loops = np.array([i for p in polys for i in p], dtype=np.int32)
    me.vertices.add(len(verts))
    me.vertices.foreach_set("co", verts.ravel())
    me.loops.add(len(loops))
    me.loops.foreach_set("vertex_index", loops)
    me.polygons.add(len(polys))
    starts = np.zeros(len(polys), dtype=np.int32)
    if len(polys) > 1:
        starts[1:] = np.cumsum(sizes)[:-1]
    me.polygons.foreach_set("loop_start", starts)
    if materials:
        for m in materials:
            me.materials.append(m)
    me.update(calc_edges=True)
    me.validate(clean_customdata=False)
    return me


def decimate_reference(tm: TriMesh, target_tris: int, max_steps: int = 8, tolerance: float = 0.005):
    """Blender's Decimate modifier (Collapse) on a temporary copy of ``tm``.

    The ratio is searched so that the result has (almost) exactly
    ``target_tris`` triangles, allowing a fair comparison at identical
    triangle counts. Returns (TriMesh, ratio, seconds) where ``seconds`` is
    the time of the single evaluation that produced the returned mesh.
    """
    import time

    me = trimesh_to_mesh(tm, "SR_tmp_decimate_src")
    tmp = bpy.data.objects.new("SR_tmp_decimate", me)
    bpy.context.scene.collection.objects.link(tmp)
    try:
        mod = tmp.modifiers.new("SR_Decimate", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.use_collapse_triangulate = True
        n0 = tm.n_tris
        ratio = min(1.0, target_tris / max(n0, 1))
        best = None
        lo, hi = 0.0, 1.0
        for _ in range(max_steps):
            t0 = time.perf_counter()
            mod.ratio = ratio
            dg = bpy.context.evaluated_depsgraph_get()
            dg.update()
            res, _ = mesh_to_trimesh(tmp, use_evaluated=True, depsgraph=dg)
            dt = time.perf_counter() - t0
            if best is None or abs(res.n_tris - target_tris) < abs(best[0].n_tris - target_tris):
                best = (res, ratio, dt)
            if abs(res.n_tris - target_tris) <= max(2, tolerance * target_tris):
                break
            if res.n_tris > target_tris:
                hi = ratio
            else:
                lo = ratio
            # secant-like step, kept inside the bracket
            guess = ratio * target_tris / max(res.n_tris, 1)
            ratio = guess if lo < guess < hi else 0.5 * (lo + hi)
        return best
    finally:
        bpy.data.objects.remove(tmp, do_unlink=True)
        bpy.data.meshes.remove(me, do_unlink=True)


def join_to_quads(me, face_angle_deg=40.0, shape_angle_deg=40.0):
    """Join suitable triangle pairs into quads (bmesh.ops.join_triangles)."""
    import math

    import bmesh

    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        bmesh.ops.join_triangles(
            bm, faces=bm.faces[:],
            angle_face_threshold=math.radians(face_angle_deg),
            angle_shape_threshold=math.radians(shape_angle_deg),
        )
        bm.to_mesh(me)
    finally:
        bm.free()
    me.update()


def apply_shading(me, shading="FLAT", sharp_angle=0.61):
    """FLAT: all faces flat. SMOOTH_SHARP: smooth faces, edges above
    ``sharp_angle`` (radians) marked sharp."""
    import bmesh

    n = len(me.polygons)
    if shading == "FLAT":
        me.polygons.foreach_set("use_smooth", np.zeros(n, dtype=bool))
        me.update()
        return
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        for f in bm.faces:
            f.smooth = True
        for e in bm.edges:
            e.smooth = not (e.is_manifold and e.calc_face_angle(0.0) > sharp_angle)
        bm.to_mesh(me)
    finally:
        bm.free()
    me.update()


def write_vertex_group(obj, name, values):
    """Write per-vertex weights (n,) into a vertex group (created if needed)."""
    vg = obj.vertex_groups.get(name)
    if vg is None:
        vg = obj.vertex_groups.new(name=name)
    values = np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0)
    # group by identical weight to reduce API calls (weights are quantised)
    q = np.round(values * 1000.0).astype(np.int32)
    order = np.argsort(q, kind="stable")
    qs = q[order]
    cuts = np.nonzero(np.diff(qs))[0] + 1
    for chunk in np.split(order, cuts):
        if len(chunk) == 0:
            continue
        vg.add(chunk.tolist(), float(q[chunk[0]]) / 1000.0, "REPLACE")
    return vg


def read_vertex_group(obj, name):
    """Per-vertex weights of a vertex group (0 for unassigned), or None."""
    vg = obj.vertex_groups.get(name)
    if vg is None:
        return None
    idx = vg.index
    me = obj.data
    out = np.zeros(len(me.vertices))
    for v in me.vertices:
        for g in v.groups:
            if g.group == idx:
                out[v.index] = g.weight
                break
    return out


def write_color_attribute(obj, name, rgba):
    me = obj.data
    attr = me.color_attributes.get(name)
    if attr is not None and (attr.domain != "POINT" or attr.data_type != "FLOAT_COLOR"):
        me.color_attributes.remove(attr)
        attr = None
    if attr is None:
        attr = me.color_attributes.new(name, "FLOAT_COLOR", "POINT")
    attr.data.foreach_set("color", np.asarray(rgba, dtype=np.float32).ravel())
    return attr
