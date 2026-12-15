"""Synthetic test models, built with Blender operators (background mode).

Every function returns a new mesh object in the current scene. The
"AI-like" models imitate typical AI-generator output: one dense,
irregularly triangulated, slightly noisy surface (voxel remesh + noise).
"""

import bmesh
import bpy
import numpy as np


def _apply_all(obj):
    bpy.context.view_layer.objects.active = obj
    for m in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)


def _triangulate(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="BEAUTY", ngon_method="BEAUTY")
    bm.to_mesh(obj.data)
    bm.free()


def _noise(obj, amplitude, seed=0):
    """Displace vertices along their normals (AI-style surface noise)."""
    me = obj.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    no = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("normal", no)
    rng = np.random.default_rng(seed)
    co = co.reshape(-1, 3) + no.reshape(-1, 3) * rng.normal(0, amplitude, (n, 1))
    me.vertices.foreach_set("co", co.ravel().astype(np.float32))
    me.update()


def _join(objs, name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = name
    return o


def _voxel(obj, size):
    m = obj.modifiers.new("remesh", "REMESH")
    m.mode = "VOXEL"
    m.voxel_size = size
    _apply_all(obj)


def cube_sharp(cuts=40, noise=0.0):
    bpy.ops.mesh.primitive_cube_add(size=2)
    o = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=cuts)
    bpy.ops.object.mode_set(mode="OBJECT")
    _triangulate(o)
    if noise:
        _noise(o, noise)
    o.name = "cube_sharp"
    return o


def sphere(seg=128, rings=64):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=rings, radius=1)
    o = bpy.context.active_object
    _triangulate(o)
    o.name = "sphere"
    return o


def thin_plate(cuts=60):
    bpy.ops.mesh.primitive_cube_add(size=2)
    o = bpy.context.active_object
    o.scale = (1.0, 1.0, 0.015)
    bpy.ops.object.transform_apply(scale=True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=cuts)
    bpy.ops.object.mode_set(mode="OBJECT")
    _triangulate(o)
    o.name = "thin_plate"
    return o


def spikes(n=6):
    """Sphere with cone horns, voxel-remeshed into one surface."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.8)
    parts = [bpy.context.active_object]
    rng = np.random.default_rng(3)
    for i in range(n):
        d = rng.normal(size=3)
        d /= np.linalg.norm(d)
        bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.18, radius2=0.0, depth=0.9,
                                        location=tuple(d * 1.1))
        c = bpy.context.active_object
        c.rotation_mode = "QUATERNION"
        c.rotation_quaternion = _quat_to(d)
        parts.append(c)
    o = _join(parts, "spikes")
    _voxel(o, 0.012)
    _triangulate(o)
    return o


def _quat_to(d):
    from mathutils import Vector

    return Vector((0, 0, 1)).rotation_difference(Vector(d))


def organic(levels=3):
    bpy.ops.mesh.primitive_monkey_add()
    o = bpy.context.active_object
    m = o.modifiers.new("s", "SUBSURF")
    m.levels = levels
    m.render_levels = levels
    _apply_all(o)
    _triangulate(o)
    o.name = "organic"
    return o


def multi_island():
    parts = []
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=1)
    parts.append(bpy.context.active_object)
    for i in range(6):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=0.08, location=(1.3 + 0.25 * i, 0, 0))
        parts.append(bpy.context.active_object)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.5, minor_radius=0.05, location=(0, 0, 1.3))
    parts.append(bpy.context.active_object)
    o = _join(parts, "multi_island")
    _triangulate(o)
    return o


def nonmanifold():
    """Grid plane (open boundary) plus a fin sharing an edge (3 faces per edge)."""
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=60, y_subdivisions=60, size=2)
    o = bpy.context.active_object
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table()
    # fin: two triangles sharing an existing interior edge (makes it non-manifold)
    e = None
    for ed in bm.edges:
        if not ed.is_boundary and abs(ed.verts[0].co.x) < 0.05 and abs(ed.verts[0].co.y) < 0.05:
            e = ed
            break
    a, b = e.verts
    top = bm.verts.new((a.co + b.co) / 2 + type(a.co)((0, 0, 0.5)))
    bm.faces.new((a, b, top))
    bm.to_mesh(o.data)
    bm.free()
    _triangulate(o)
    o.name = "nonmanifold"
    return o


def ai_creature(voxel=0.01, noise=0.0015, parts_out=None):
    """Body, head, horns, thin wings and an armour plate merged into one
    dense, noisy, irregular triangle surface (AI-generator style).

    ``parts_out`` (list): receives (name, verts (n, 3) world space, tris) of
    every primitive before merging, as ground truth for segmentation tests."""
    parts = []
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.6, location=(0, 0, 0.6))
    b = bpy.context.active_object
    b.scale = (1.0, 0.75, 1.15)
    parts.append(b)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.35, location=(0, -0.25, 1.55))
    parts.append(bpy.context.active_object)
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.09, radius2=0.0, depth=0.6,
                                        location=(0.22 * sx, -0.2, 1.95), rotation=(0.0, 0.5 * sx, 0.0))
        parts.append(bpy.context.active_object)
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0.95 * sx, 0.35, 1.0), rotation=(0.0, 0.35 * sx, 0.0))
        w = bpy.context.active_object
        w.scale = (1.1, 0.03, 0.7)
        parts.append(w)
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.12, depth=0.7, location=(0.3 * sx, 0, -0.1))
        parts.append(bpy.context.active_object)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, -0.42, 0.75))
    a = bpy.context.active_object
    a.scale = (0.7, 0.12, 0.6)
    parts.append(a)
    for p in parts:
        bpy.context.view_layer.objects.active = p
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    if parts_out is not None:
        names = ["body", "head", "horn_l", "wing_l", "leg_l", "horn_r", "wing_r", "leg_r", "plate"]  # sx = -1 first
        for name, p in zip(names, parts):
            mw = np.array(p.matrix_world)
            co = np.array([v.co[:] for v in p.data.vertices])
            co = co @ mw[:3, :3].T + mw[:3, 3]
            tris = []
            for poly in p.data.polygons:
                vs = list(poly.vertices)
                tris += [(vs[0], vs[i], vs[i + 1]) for i in range(1, len(vs) - 1)]
            parts_out.append((name, co, np.array(tris)))
    o = _join(parts, "ai_creature")
    _voxel(o, voxel)
    _triangulate(o)
    if noise:
        _noise(o, noise)
    return o


ALL = {
    "cube_sharp": lambda: cube_sharp(noise=0.002),
    "sphere": sphere,
    "thin_plate": thin_plate,
    "spikes": spikes,
    "organic": organic,
    "multi_island": multi_island,
    "nonmanifold": nonmanifold,
    "ai_creature": ai_creature,
}


def reset_scene():
    """Remove all objects and meshes (keeps add-ons and preferences loaded)."""
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for m in list(bpy.data.meshes):
        bpy.data.meshes.remove(m)
    for t in list(bpy.data.texts):
        bpy.data.texts.remove(t)
