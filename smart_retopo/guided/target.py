"""The retopology target object of Guided Retopology and its BMesh helpers.

The target is a separate mesh object (``<source>_Retopo``) with the same
transform as the high-poly source, so both share one object space. The
source is never modified. Guide information lives on the target mesh:

* edge attribute ``SR_GuideType`` (INT): 0 geometry, 1 hard, 2 soft,
  3 region boundary, 4 density guide (stored for later use; Guide
  Constraints in the automatic modes are not implemented);
* vertex attribute ``SR_Pinned`` (BOOLEAN): pinned vertices are not moved by
  Relax or Project.
"""

from __future__ import annotations

import bmesh
import bpy
import numpy as np

from ..core.thin_geometry import build_bvh
from . import core

SOURCE_KEY = "smart_retopo_guided_source"
GUIDE_TYPE = "SR_GuideType"
PINNED = "SR_Pinned"
GUIDE_TYPES = {"GEOMETRY": 0, "HARD": 1, "SOFT": 2, "BOUNDARY": 3, "DENSITY": 4}


def source_of(target):
    name = target.get(SOURCE_KEY) if target is not None else None
    return bpy.data.objects.get(name) if name else None


def find_target(source):
    for o in bpy.data.objects:
        if o.get(SOURCE_KEY) == source.name and o.type == "MESH":
            return o
    return None


def create_target(context, source):
    """New, empty target object next to ``source`` (same transform and collections)."""
    me = bpy.data.meshes.new(f"{source.name}_Retopo")
    ob = bpy.data.objects.new(f"{source.name}_Retopo", me)
    for coll in source.users_collection:
        coll.objects.link(ob)
    if not source.users_collection:
        context.scene.collection.objects.link(ob)
    ob.parent = source.parent
    ob.matrix_parent_inverse = source.matrix_parent_inverse.copy()
    ob.matrix_world = source.matrix_world.copy()
    ob[SOURCE_KEY] = source.name
    ob.show_in_front = True
    ob.show_wire = True
    me.attributes.new(GUIDE_TYPE, "INT", "EDGE")
    me.attributes.new(PINNED, "BOOLEAN", "POINT")
    return ob


_SNAP_CACHE = {}


def surface_snap(source, offset=0.0):
    """SurfaceSnap on the source's (evaluated) mesh in object space, cached per mesh state."""
    from ..backends import blender_backend as bb

    key = (source.name, source.data.name, len(source.data.vertices), len(source.data.polygons))
    hit = _SNAP_CACHE.get(key)
    if hit is None:
        tm, _ = bb.mesh_to_trimesh(source, use_evaluated=False)
        hit = (build_bvh(tm), tm)
        _SNAP_CACHE.clear()
        _SNAP_CACHE[key] = hit
    return core.SurfaceSnap(hit[0], offset)


def source_trimesh(source):
    """Triangulated source mesh (object space), shared with the surface snap cache."""
    surface_snap(source)
    return next(iter(_SNAP_CACHE.values()))[1]


def clear_cache():
    _SNAP_CACHE.clear()


# ------------------------------------------------------------- bmesh access
class EditBMesh:
    """BMesh of the target: the edit-mode mesh if in Edit Mode, else a copy written back."""

    def __init__(self, obj):
        self.obj = obj

    def __enter__(self):
        me = self.obj.data
        self.edit = self.obj.mode == "EDIT"
        if self.edit:
            self.bm = bmesh.from_edit_mesh(me)
        else:
            self.bm = bmesh.new()
            self.bm.from_mesh(me)
        bm = self.bm
        self.gtype = bm.edges.layers.int.get(GUIDE_TYPE) or bm.edges.layers.int.new(GUIDE_TYPE)
        self.pin = bm.verts.layers.bool.get(PINNED) if hasattr(bm.verts.layers, "bool") else None
        if self.pin is None and hasattr(bm.verts.layers, "bool"):
            self.pin = bm.verts.layers.bool.new(PINNED)
        if self.pin is None:  # very old API: integer layer
            self.pin = bm.verts.layers.int.get(PINNED) or bm.verts.layers.int.new(PINNED)
        return self

    def __exit__(self, exc_type, *exc):
        if exc_type is None:
            self.bm.normal_update()
            if self.edit:
                bmesh.update_edit_mesh(self.obj.data, loop_triangles=False, destructive=True)
            else:
                self.bm.to_mesh(self.obj.data)
                self.obj.data.update()
        if not self.edit:
            self.bm.free()
        return False


def _nearest_vert(bm, p, max_dist, exclude=()):
    best, bd = None, max_dist
    for v in bm.verts:
        if v in exclude:
            continue
        d = (v.co - p).length
        if d <= bd:
            best, bd = v, d
    return best


def add_chain(eb: EditBMesh, pts, closed, guide_type=0, connect_distance=0.0, select=True):
    """Vertices and edges for a processed stroke. With ``connect_distance`` the
    end points of open strokes (or every point within reach) merge with
    existing vertices. Returns the list of BMVerts."""
    from mathutils import Vector

    bm = eb.bm
    if select:
        for e in bm.edges:
            e.select = False
        for v in bm.verts:
            v.select = False
    verts = []
    old = set(bm.verts)
    for i, p in enumerate(np.asarray(pts).tolist()):
        v = None
        is_end = (i == 0 or i == len(pts) - 1) and not closed
        if connect_distance > 0 and is_end:
            v = _nearest_vert(bm, Vector(p), connect_distance)
            if v is not None and v not in old:
                v = None
        if v is None:
            v = bm.verts.new(p)
        verts.append(v)
    bm.verts.ensure_lookup_table()
    pairs = list(zip(verts[:-1], verts[1:]))
    if closed and len(verts) > 2:
        pairs.append((verts[-1], verts[0]))
    for a, b in pairs:
        if a is b:
            continue
        e = bm.edges.get((a, b)) or bm.edges.new((a, b))
        e[eb.gtype] = int(guide_type)
        if select:
            e.select = True
    for v in verts:
        if select:
            v.select = True
    return verts


# --------------------------------------------------------------- chains
def selected_chains(bm):
    """Selected edges grouped into ordered chains: list of (verts, closed)."""
    edges = [e for e in bm.edges if e.select]
    adj = {}
    for e in edges:
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen = set()
    chains = []
    for start in list(adj):
        if start in seen:
            continue
        # walk to one end (or around a loop)
        comp = set()
        stack = [start]
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp.add(x)
            stack.extend(adj[x])
        seen |= comp
        if any(len(adj[v]) > 2 for v in comp):
            chains.append((None, False))  # branching selection
            continue
        ends = [v for v in comp if len(adj[v]) == 1]
        closed = not ends
        first = ends[0] if ends else next(iter(comp))
        order = [first]
        prev = None
        cur = first
        while True:
            nxt = [w for w in adj[cur] if w is not prev]
            if closed and len(order) == len(comp):
                break
            if not nxt:
                break
            w = nxt[0]
            if w is first:
                break
            order.append(w)
            prev, cur = cur, w
        chains.append((order, closed))
    return chains


def orient_faces_outward(bm, faces, snap: core.SurfaceSnap):
    """Flip new faces whose normal points into the source surface."""
    from mathutils import Vector

    for f in faces:
        c = f.calc_center_median()
        hit = snap.bvh.find_nearest(Vector(c))
        if hit[0] is not None and f.normal.length > 0 and f.normal.dot(hit[1]) < 0:
            f.normal_flip()


def make_faces(eb: EditBMesh, vert_lookup, faces, snap):
    bm = eb.bm
    made = []
    for f in faces:
        vs = [vert_lookup[i] for i in f]
        if len(set(vs)) < 3:
            continue
        existing = bm.faces.get(vs)
        if existing is not None:
            continue
        try:
            made.append(bm.faces.new(vs))
        except ValueError:
            continue
    bm.normal_update()
    if snap is not None:
        orient_faces_outward(bm, made, snap)
    for f in made:
        f.select = True
    return made


def guide_polylines(target, density_factor=2.0, density_radius=0.03):
    """``core.guides.Guides`` from the typed edges of a target (object space).

    Edges of one guide type are joined into chains; branching chains are split
    at their branch points."""
    from ..core.guides import Guides

    me = target.data
    if target.mode == "EDIT":
        target.update_from_editmode()
    attr = me.attributes.get(GUIDE_TYPE)
    out = Guides(density_factor=density_factor, density_radius=density_radius)
    if attr is None or attr.domain != "EDGE" or len(me.edges) == 0:
        return out
    types = np.zeros(len(me.edges), dtype=np.int32)
    attr.data.foreach_get("value", types)
    ev = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    names = {1: "hard", 2: "soft", 3: "boundary", 4: "density"}
    for t, name in names.items():
        sel = ev[types == t]
        if not len(sel):
            continue
        adj = {}
        for a, b in sel.tolist():
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
        used = set()
        starts = [v for v in adj if len(adj[v]) != 2] + list(adj)
        for st in starts:
            for nxt in adj[st]:
                if (min(st, nxt), max(st, nxt)) in used:
                    continue
                chain = [st]
                prev, cur = st, nxt
                used.add((min(st, nxt), max(st, nxt)))
                while True:
                    chain.append(cur)
                    if len(adj[cur]) != 2 or cur == st:
                        break
                    nn = [w for w in adj[cur] if w != prev][0]
                    key = (min(cur, nn), max(cur, nn))
                    if key in used:
                        break
                    used.add(key)
                    prev, cur = cur, nn
                if len(chain) >= 2:
                    getattr(out, name).append(co[chain])
    return out
