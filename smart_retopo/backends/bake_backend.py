"""Baking from the original (high-poly) onto a SmartRetopo result (low-poly).

Everything here uses documented Blender operators and data API:

* UVs: chart segmentation from ``core.uv_charts`` marked as seams, then
  ``bpy.ops.uv.unwrap`` (conformal) and ``bpy.ops.uv.pack_islands``; or
  Blender's ``bpy.ops.uv.smart_project``.
* Normal / AO / high-poly curvature: Cycles ``bpy.ops.object.bake`` with
  "selected to active" from a temporary copy of the original.
* Low-poly curvature / edge wear: rasterised in NumPy (``core.bake_maps``).

The original object is never modified: the high-poly side of the bake is a
temporary object built from the original's (evaluated) mesh data and removed
afterwards. Render settings that the bake changes are restored.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import bmesh
import bpy
import numpy as np

from ..core import bake_maps as bm_
from ..core import uv_charts as uc
from ..core.mesh_data import TriMesh
from . import blender_backend as bb

MAP_NAMES = ("ao", "curvature", "edge_wear", "edge_highlight")   # normal map removed in 0.12
UV_NAME = "SR_UV"
CURV_ATTRIBUTE = "SR_BakeCurvature"
BAKE_MATERIAL_PREFIX = "SR_Bake_"


@dataclass
class BakeSettings:
    resolution: int = 1024
    maps: tuple = MAP_NAMES
    ray_distance: float = 0.02           # fraction of the bounding-box diagonal (AO / curvature from the original)
    ao_source: str = "RESULT"            # RESULT = AO of the optimised mesh itself (default since 0.12),
                                         # ORIGINAL = AO of the high-poly baked onto the result (until 0.11)
    ao_distance: float = 0.06            # fraction of the bounding-box diagonal (until 0.11: 0.2)
    ao_samples: int = 256                # until 0.11: 64
    ao_smooth: float = 2.0               # blur radius (sigma) in texels at 1024 px, inside UV islands; 0 = off
    ao_max_resolution: int = 1024        # AO of the result is baked at most this large and scaled up (0 = off)
    curvature_source: str = "LOW"        # LOW (result edges) or HIGH (original surface)
    curvature_mode: str = "LEGACY"       # LEGACY (until 0.12) or SIGNED / SHARP / BROAD (core/curvature_map.py)
    curvature: object = None             # core.curvature_map.CurvatureSettings for the new modes
    edge_angle_deg: float = 15.0         # LOW: minimum dihedral angle of a wear edge (Soft until 0.10: 40)
    edge_width: float = 0.004            # LOW: line half width, fraction of the diagonal (Soft until 0.10: 0.006)
    edge_style: str = "WORN"             # LOW: WORN = crisp worn lines (default since 0.11), SOFT = smooth band
    edge_variation: float = 1.0          # LOW, WORN: how much thickness, opacity and gaps vary (0.11: 0.7)
    edge_min_chain: float = 0.03         # LOW: drop wear chains shorter than this, fraction of the diagonal
    edge_corner_dots: bool = False       # LOW, WORN: bright dots where edges meet (default until 0.16)
    hl_angle_deg: float = 70.0           # edge highlight: only convex edges from this angle
    hl_tip_deficit_deg: float = 100.0    # edge highlight: pointed tips (angle deficit) get a dot
    hl_width: float = 0.0008             # edge highlight: line half width, fraction of the diagonal (0.16.0: 0.0015)
    hl_length: float = 0.02              # edge highlight: glint length from ends / corners / tips, x diagonal; 0 = whole edge
    hl_min_chain: float = 0.015          # edge highlight: drop chains shorter than this, x diagonal
    hl_variation: float = 0.0            # edge highlight: 0 = clean, even lines
    hl_opacity: float = 0.6              # edge highlight: maximum value of the mask
    hl_glow: float = 1.0                 # look material: emission strength of the highlights
    feature_size: float = 0.01           # HIGH: curvature radius, fraction of the diagonal
    curvature_contrast: float = 4.0      # HIGH
    wear_threshold: float = 0.3
    uv_method: str = "XATLAS"            # XATLAS (legacy), XATLAS_OPT, COMPONENT, SMART or CHARTS
    uv_segment_seams: bool = True        # XATLAS: seams on segment borders (no island crosses a part)
    uv_unwrap: object = None             # XATLAS_OPT / COMPONENT: core.uv_unwrap.UVUnwrapSettings
    recreate_uvs: bool = False
    output_dir: str = ""
    base_name: str = "model"
    margin_px: int = 4                   # dilation into empty texels (and Cycles bake margin)
    edge_supersample: int = 1            # anti-aliasing of edge wear / highlight / legacy curvature (1 = off)
    edge_noise_texels: float = 0.0       # worn noise not finer than this many texels (0 = off, until 0.16)
    preview: bool = False                # live preview: keep the material slots, no files, no UV quality
    uv_precomputed: object = None        # stats of UVs created before the job started (see operators/bake.py)
    warnings: list = field(default_factory=list)


# ------------------------------------------------------------------ helpers
class _Selection:
    """Make objects selected/active for operators, restore afterwards."""

    def __init__(self, context, selected, active):
        self.context = context
        self.selected = selected
        self.active = active

    def __enter__(self):
        vl = self.context.view_layer
        self.prev_sel = [o for o in vl.objects if o is not None and o.select_get()]
        self.prev_active = vl.objects.active
        for o in self.prev_sel:
            o.select_set(False)
        for o in self.selected:
            o.select_set(True)
        vl.objects.active = self.active
        return self

    def __exit__(self, *exc):
        vl = self.context.view_layer
        for o in list(vl.objects):
            if o is not None and o.select_get():
                o.select_set(False)
        for o in self.prev_sel:
            if o.name in vl.objects:
                o.select_set(True)
        if self.prev_active is not None and self.prev_active.name in vl.objects:
            vl.objects.active = self.prev_active
        return False


def _ensure_material_nodes(mat):
    if mat.node_tree is None:  # Blender < 5.0 creates materials without nodes
        mat.use_nodes = True
    return mat.node_tree


def has_uvs(obj):
    return len(obj.data.uv_layers) > 0


def _uv_triangles(me):
    """(m, 3) vertex indices, (m, 3, 2) UVs and (m,) polygon of every loop triangle."""
    me.calc_loop_triangles()
    m = len(me.loop_triangles)
    tv = np.empty(m * 3, dtype=np.int64)
    tl = np.empty(m * 3, dtype=np.int64)
    tp = np.empty(m, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    me.loop_triangles.foreach_get("loops", tl)
    me.loop_triangles.foreach_get("polygon_index", tp)
    uvl = me.uv_layers.active
    uv = np.empty(len(me.loops) * 2, dtype=np.float64)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    return tv.reshape(-1, 3), uv[tl.reshape(-1, 3)], tp


def _verts(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def uv_layout_stats(obj):
    """Measured layout quality of the active UV map of ``obj``."""
    me = obj.data
    tv, uvt, tp = _uv_triangles(me)
    v = _verts(me)
    a3 = 0.5 * np.linalg.norm(np.cross(v[tv[:, 1]] - v[tv[:, 0]], v[tv[:, 2]] - v[tv[:, 0]]), axis=1)
    bmh = bmesh.new()
    try:
        bmh.from_mesh(me)
        uv_layer = bmh.loops.layers.uv.active
        face_island = _uv_island_labels(bmh, uv_layer)
    finally:
        bmh.free()
    stats = uc.uv_layout_stats(uvt, a3, face_island[tp])
    stats["islands"] = int(len(np.unique(face_island))) if len(face_island) else 0
    return stats


def _uv_island_labels(bmh, uv_layer):
    """UV island index of every face (faces sharing UV-connected corners)."""
    parent = list(range(len(bmh.faces)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner = {}
    bmh.faces.index_update()
    for f in bmh.faces:
        for lp in f.loops:
            uv = lp[uv_layer].uv
            key = (lp.vert.index, round(uv.x, 6), round(uv.y, 6))
            o = owner.get(key)
            if o is None:
                owner[key] = f.index
            else:
                ra, rb = find(f.index), find(o)
                if ra != rb:
                    parent[ra] = rb
    roots = np.array([find(i) for i in range(len(bmh.faces))], dtype=np.int64)
    return np.unique(roots, return_inverse=True)[1] if len(roots) else roots


# -------------------------------------------------------------------- UVs
def xatlas_available():
    try:
        import xatlas  # noqa: F401
    except ImportError:
        return False
    return True


def _xatlas_uvs(me, resolution, padding_px, poly_segments=None):
    """UVs from xatlas (MIT, bundled as a wheel). Returns (per-loop uv, stats).

    ``poly_segments`` (one label per polygon, optional): every segment is
    charted separately, so no UV island crosses a segment border and the
    seams lie on the borders of the parts; all charts share one atlas."""
    import xatlas

    me.calc_loop_triangles()
    m = len(me.loop_triangles)
    tv = np.empty(m * 3, dtype=np.int64)
    tl = np.empty(m * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    me.loop_triangles.foreach_get("loops", tl)
    tv = tv.reshape(-1, 3)
    tl = tl.reshape(-1, 3)
    vco = _verts(me).astype(np.float32)
    atlas = xatlas.Atlas()
    if poly_segments is not None:
        tp = np.empty(m, dtype=np.int64)
        me.loop_triangles.foreach_get("polygon_index", tp)
        tri_seg = np.asarray(poly_segments, dtype=np.int64)[tp]
        groups = [np.flatnonzero(tri_seg == g) for g in np.unique(tri_seg)]
        for tri_ids in groups:
            used, local = np.unique(tv[tri_ids], return_inverse=True)
            atlas.add_mesh(vco[used], local.reshape(-1, 3).astype(np.uint32))
    else:
        groups = [np.arange(m)]
        atlas.add_mesh(vco, tv.astype(np.uint32))
    co = xatlas.ChartOptions()
    po = xatlas.PackOptions()
    po.resolution = int(resolution)
    po.padding = int(padding_px)
    po.bilinear = True
    po.rotate_charts = True
    po.bruteForce = True  # about 2 s for 5,000 triangles, 4-5 % more texture used
    atlas.generate(co, po)
    tri_uv = np.zeros((m, 3, 2), dtype=np.float64)
    for gi, tri_ids in enumerate(groups):
        _vmap, idx, uv = atlas[gi]
        if len(idx) != len(tri_ids):
            raise RuntimeError("xatlas changed the triangle count; UVs cannot be mapped back.")
        tri_uv[tri_ids] = np.asarray(uv, dtype=np.float64)[np.asarray(idx, dtype=np.int64)]
    loop_uv = np.zeros((len(me.loops), 2), dtype=np.float64)
    written = np.zeros(len(me.loops), dtype=bool)
    conflicts = 0
    for c in range(3):
        loops = tl[:, c]
        new = tri_uv[:, c]
        clash = written[loops] & (np.abs(loop_uv[loops] - new).max(1) > 1e-6)
        conflicts += int(clash.sum())
        loop_uv[loops] = new
        written[loops] = True
    return loop_uv, {"atlas_count": int(atlas.atlas_count), "quad_corner_conflicts": conflicts,
                     "segments": len(groups) if poly_segments is not None else 0}


def poly_segment_labels(obj, auto=True):
    """Segment label per polygon: the object's ``SR_Segment`` attribute, or (``auto``)
    a fresh segmentation of the mesh itself. None if not available."""
    from ..core import mesh_analysis as ma
    from ..core import segmentation as sg
    from ..core.thin_geometry import local_thickness

    me = obj.data
    attr = me.attributes.get("SR_Segment")
    if attr is not None and attr.domain == "FACE" and attr.data_type == "INT":
        lab = np.empty(len(me.polygons), dtype=np.int32)
        attr.data.foreach_get("value", lab)
        return lab.astype(np.int64), "attribute"
    if not auto:
        return None, None
    tm, pot = bb.mesh_to_trimesh(obj, use_evaluated=False)
    if tm.n_tris < 8:
        return None, None
    tri = ma.run(sg.segment_mesh(tm, sg.SegmentSettings(), None, local_thickness(tm)))
    out = np.zeros(len(me.polygons), dtype=np.int64)
    out[np.asarray(pot)[::-1]] = tri[::-1]
    return out, "computed"


def create_uvs(context, obj, method="XATLAS", resolution=1024, segment_seams=False, unwrap_settings=None):
    """Create a new UV map on ``obj`` (made active). Returns layout stats.

    Methods: XATLAS (legacy default, falls back to SMART if the wheel is missing),
    XATLAS_OPT and COMPONENT (backends/uv_backend.py, merged and validated charts),
    SMART (Blender's Smart UV Project) or CHARTS (planar disc charts)."""
    me = obj.data
    warnings = []
    if method in ("XATLAS", "XATLAS_OPT", "COMPONENT") and not xatlas_available():
        warnings.append("xatlas is not installed; used Smart UV Project instead.")
        method = "SMART"
    uvl = me.uv_layers.get(UV_NAME) or me.uv_layers.new(name=UV_NAME)
    me.uv_layers.active = uvl
    uvl.active_render = True
    if method in ("XATLAS_OPT", "COMPONENT"):
        from ..core import uv_unwrap as uu
        from . import uv_backend as ub

        us = unwrap_settings or uu.UVUnwrapSettings()
        us.method = "OPTIMIZED" if method == "XATLAS_OPT" else "COMPONENT"
        us.resolution = int(resolution)
        segs, seg_src = poly_segment_labels(obj) if us.method == "COMPONENT" else (None, None)
        st = ub.component_unwrap(context, obj, us, segs, uvl)
        stats = uv_layout_stats(obj)
        stats.update({k: v for k, v in st.items() if k != "warnings"})
        stats["segment_source"] = seg_src
        stats["method"] = method
        stats["warnings"] = warnings + st["warnings"]
        return stats
    gap = 2.0 / float(resolution)  # added around every island: about 4 texels between islands
    old_seams = None
    if method == "CHARTS":
        tm, poly_of_tri = bb.mesh_to_trimesh(obj, use_evaluated=False)
        tri_labels = uc.segment_uv_charts(tm)
        poly_label = np.full(len(me.polygons), -1, dtype=np.int64)
        poly_label[poly_of_tri] = tri_labels  # quads: the last triangle wins
        old_seams = np.empty(len(me.edges), dtype=bool)
        me.edges.foreach_get("use_seam", old_seams)
        bmh = bmesh.new()
        try:
            bmh.from_mesh(me)
            bmh.faces.index_update()
            efl = [tuple(poly_label[f.index] for f in e.link_faces) for e in bmh.edges]
            seam = uc.chart_seam_mask(efl)
            for e, sflag in zip(bmh.edges, seam):
                e.seam = bool(sflag)
            bmh.to_mesh(me)
        finally:
            bmh.free()
    if method == "XATLAS":
        segs, seg_src = poly_segment_labels(obj) if segment_seams else (None, None)
        loop_uv, xstats = _xatlas_uvs(me, resolution, max(2, int(round(resolution / 256))), segs)
        xstats["segment_source"] = seg_src
        uvl.data.foreach_set("uv", loop_uv.ravel())
        me.update()
        stats = uv_layout_stats(obj)
        stats.update(xstats)
        stats["method"] = method
        if xstats["atlas_count"] != 1:
            warnings.append(f"xatlas produced {xstats['atlas_count']} atlases; only the first fits the texture.")
        if xstats["quad_corner_conflicts"]:
            warnings.append(f"{xstats['quad_corner_conflicts']} quad corners got two UVs; the last one was kept.")
        stats["warnings"] = warnings
        return stats
    with _Selection(context, [obj], obj):
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            bpy.ops.mesh.select_all(action="SELECT")
            if method == "CHARTS":
                bpy.ops.uv.unwrap(method="CONFORMAL", margin=0.0)
            else:
                bpy.ops.uv.smart_project(angle_limit=np.radians(66.0), island_margin=0.0)
            bpy.ops.uv.select_all(action="SELECT")
            bpy.ops.uv.pack_islands(margin=gap, margin_method="ADD", rotate=True, shape_method="CONCAVE")
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    if old_seams is not None:  # keep the user's seam marks as they were
        me.edges.foreach_set("use_seam", old_seams)
    stats = uv_layout_stats(obj)
    stats["method"] = method
    stats["warnings"] = warnings
    return stats


# ------------------------------------------------------------ temp high-poly
def _make_high_object(context, tm: TriMesh, matrix_world, curv=None, wear=None):
    me = bb.trimesh_to_mesh(tm, "SR_BakeHigh_tmp")
    ob = bpy.data.objects.new("SR_BakeHigh_tmp", me)
    context.scene.collection.objects.link(ob)
    ob.matrix_world = matrix_world.copy()
    if curv is not None:
        col = np.zeros((tm.n_verts, 4), dtype=np.float32)
        col[:, 0] = curv
        col[:, 1] = wear if wear is not None else 0.0
        col[:, 3] = 1.0
        attr = me.color_attributes.new(CURV_ATTRIBUTE, "FLOAT_COLOR", "POINT")
        attr.data.foreach_set("color", col.ravel())
        mat = bpy.data.materials.new("SR_BakeHigh_tmp")
        nt = _ensure_material_nodes(mat)
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        em = nt.nodes.new("ShaderNodeEmission")
        at = nt.nodes.new("ShaderNodeAttribute")
        at.attribute_name = CURV_ATTRIBUTE
        nt.links.new(at.outputs["Color"], em.inputs["Color"])
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        me.materials.clear()
        me.materials.append(mat)
    return ob


def _remove_object(ob):
    me = ob.data
    mats = [m for m in me.materials if m is not None]
    bpy.data.objects.remove(ob, do_unlink=True)
    if me.users == 0:
        bpy.data.meshes.remove(me)
    for m in mats:
        if m.users == 0:
            bpy.data.materials.remove(m)


# --------------------------------------------------------------- material
def _bake_material(obj, base_name, keep_slots=False):
    """One material with an image node per map; replaces the result's slots.

    ``keep_slots`` (live preview): put the material into every existing slot instead,
    so the number of slots and the per-face material indices stay as they are."""
    name = BAKE_MATERIAL_PREFIX + base_name
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = _ensure_material_nodes(mat)
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (300, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    me = obj.data
    if keep_slots and len(me.materials):
        for i in range(len(me.materials)):
            me.materials[i] = mat
        return mat, nt, bsdf
    me.materials.clear()
    me.materials.append(mat)
    if len(me.polygons):
        me.polygons.foreach_set("material_index", np.zeros(len(me.polygons), dtype=np.int32))
    return mat, nt, bsdf


def _image_node(nt, img, label, y):
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    node.label = label
    node.location = (-500, y)
    return node


def _new_image(name, res, float_buffer=False):
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    # float images are written as 16-bit PNG (linear data, no sRGB)
    img = bpy.data.images.new(name, res, res, alpha=False, float_buffer=float_buffer)
    img.colorspace_settings.name = "Non-Color"
    img.generated_color = (0.0, 0.0, 0.0, 1.0)
    return img


def _save_image(img, path):
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()


def _set_pixels(img, gray=None, rgb=None):
    res = img.size[0]
    px = np.ones((res * res, 4), dtype=np.float32)
    if rgb is not None:
        px[:, :3] = rgb.reshape(-1, 3)
    else:
        px[:, :3] = np.asarray(gray, dtype=np.float32).reshape(-1, 1)
    img.pixels.foreach_set(px.ravel())
    img.update()


def _pixels(img):
    res = img.size[0]
    px = np.empty(res * res * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(res, res, 4)


# -------------------------------------------------------------- render state
class _RenderState:
    """Switch the scene to Cycles for baking and restore everything after."""

    def __init__(self, context, keep_visible, low, ao_distance, samples, occlude_self=False):
        self.context = context
        self.occlude_self = occlude_self
        self.keep = set(keep_visible)
        self.low = low
        self.ao_distance = ao_distance
        self.samples = samples

    def __enter__(self):
        sc = self.context.scene
        self.engine = sc.render.engine
        sc.render.engine = "CYCLES"
        cy = sc.cycles
        self.cy = {k: getattr(cy, k) for k in ("samples", "device", "use_denoising") if hasattr(cy, k)}
        cy.samples = int(self.samples)
        cy.device = "CPU"
        if hasattr(cy, "use_denoising"):
            cy.use_denoising = False
        self.temp_world = None
        if sc.world is None:
            self.temp_world = bpy.data.worlds.new("SR_Bake_tmp")
            sc.world = self.temp_world
        self.ao_prev = sc.world.light_settings.distance
        sc.world.light_settings.distance = float(self.ao_distance)
        # other objects in the scene (the original, Decimate copies, other
        # results) overlap the figure and would occlude AO / catch rays
        self.hidden = []
        for o in sc.objects:
            if o not in self.keep and not o.hide_render:
                o.hide_render = True
                self.hidden.append(o)
        # the low-poly must not occlude the high-poly in the AO bake
        self.vis = {}
        self.low_hide_render = self.low.hide_render
        self.low.hide_render = False
        for attr in ("visible_diffuse", "visible_glossy", "visible_transmission",
                     "visible_volume_scatter", "visible_shadow"):
            if self.occlude_self:   # AO of the result itself: it must shadow itself
                break
            if hasattr(self.low, attr):
                self.vis[attr] = getattr(self.low, attr)
                setattr(self.low, attr, False)
        return self

    def __exit__(self, *exc):
        sc = self.context.scene
        for o in self.hidden:
            if o.name in bpy.data.objects:
                o.hide_render = False
        if self.low.name in bpy.data.objects:
            for k, v in self.vis.items():
                setattr(self.low, k, v)
            self.low.hide_render = self.low_hide_render
        if self.temp_world is not None:
            sc.world = None
            bpy.data.worlds.remove(self.temp_world)
        else:
            sc.world.light_settings.distance = self.ao_prev
        for k, v in self.cy.items():
            setattr(sc.cycles, k, v)
        sc.render.engine = self.engine
        return False


def _coverage(verts, tris, uv_tris, res):
    """Texels covered by UV triangles (progress generator; reuses the edge rasteriser)."""
    gen = bm_.rasterize_edge_maps(verts, tris, uv_tris, res, np.zeros((0, 2), dtype=np.int64), np.zeros(0), 1.0)
    try:
        while True:
            next(gen)
            yield 0.72, "AO smoothing"
    except StopIteration as stop:
        return stop.value


def _cycles_bake(context, high, low, bake_type, diag, s: BakeSettings):
    kw = dict(type=bake_type, use_selected_to_active=True, cage_extrusion=s.ray_distance * diag,
              max_ray_distance=2.0 * s.ray_distance * diag, margin=int(s.margin_px), margin_type="EXTEND",
              use_clear=True)
    with _Selection(context, [high, low], low):
        res = bpy.ops.object.bake(**kw)
    if "FINISHED" not in res:
        raise RuntimeError(f"Cycles bake of {bake_type} failed.")


# ------------------------------------------------------------------- main
def bake(context, low, high_tm: TriMesh, s: BakeSettings):
    """Progress generator. Returns a report dict with files and measured stats."""
    import time

    t0 = time.perf_counter()
    res = int(s.resolution)
    if not s.preview:
        os.makedirs(s.output_dir, exist_ok=True)
    report = {"resolution": res, "files": {}, "seconds": {}, "curvature_mode": s.curvature_mode,
              "ao_source": s.ao_source,
              "curvature_source": s.curvature_source}
    diag = high_tm.bbox_diagonal()

    yield 0.02, "UVs"
    t = time.perf_counter()
    if s.uv_precomputed is not None:
        report["uv"] = dict(s.uv_precomputed)
        report["uv"]["created"] = True
        report.setdefault("warnings", []).extend(report["uv"].pop("warnings", []))
    elif s.recreate_uvs or not has_uvs(low):
        report["uv"] = create_uvs(context, low, s.uv_method, res, s.uv_segment_seams, s.uv_unwrap)
        report["uv"]["created"] = True
        report.setdefault("warnings", []).extend(report["uv"].pop("warnings", []))
    else:
        report["uv"] = uv_layout_stats(low)
        report["uv"]["created"] = False
    report["seconds"]["uv"] = time.perf_counter() - t
    # measured UV quality (islands, seams, distortion, overlaps, padding); information only
    if not s.preview:
        from ..core import uv_metrics as um

        t = time.perf_counter()
        tvq, uvq, _ = _uv_triangles(low.data)
        report["uv"]["quality"] = um.uv_quality(_verts(low.data), tvq, uvq, res, max(1, int(s.margin_px) // 2))
        report["seconds"]["uv_quality"] = time.perf_counter() - t

    mat, nt, bsdf = _bake_material(low, s.base_name, keep_slots=s.preview)
    images = {}
    new_curv = s.curvature_mode != "LEGACY"
    for i, name in enumerate(m for m in MAP_NAMES if m in s.maps):
        images[name] = _new_image(f"{s.base_name}_{name}", res, float_buffer=(name == "curvature" and new_curv))
    nodes = {name: _image_node(nt, img, name, 300 - 280 * i) for i, (name, img) in enumerate(images.items())}

    legacy_maps = {"edge_wear"} | ({"curvature"} if not new_curv else set())
    need_high_curv = s.curvature_source == "HIGH" and (legacy_maps & set(images))
    curv = wear = None
    if need_high_curv:
        yield 0.08, "Curvature of the original"
        t = time.perf_counter()
        curv = bm_.high_curvature_values(high_tm, s.feature_size * diag, s.curvature_contrast)
        wear = bm_.edge_wear_from_curvature(curv, s.wear_threshold)
        report["seconds"]["curvature_analysis"] = time.perf_counter() - t

    high = None
    cycles_maps = ["ao"] if "ao" in images and s.ao_source == "ORIGINAL" else []
    if need_high_curv:
        cycles_maps.append("curvature_high")
    try:
        if cycles_maps:
            high = _make_high_object(context, high_tm, low.matrix_world, curv, wear)
            with _RenderState(context, [high, low], low, s.ao_distance * diag, s.ao_samples):
                for j, m in enumerate(cycles_maps):
                    yield 0.1 + 0.6 * j / len(cycles_maps), f"Baking {m} ({res} px)"
                    t = time.perf_counter()
                    if m == "curvature_high":
                        tmp = _new_image(f"{s.base_name}_curv_tmp", res)
                        node = _image_node(nt, tmp, "tmp", -900)
                        nt.nodes.active = node
                        _cycles_bake(context, high, low, "EMIT", diag, s)
                        px = _pixels(tmp)
                        nt.nodes.remove(node)
                        bpy.data.images.remove(tmp)
                        if "curvature" in images and not new_curv:
                            _set_pixels(images["curvature"], gray=px[..., 0])
                        if "edge_wear" in images:
                            _set_pixels(images["edge_wear"], gray=px[..., 1])
                    else:
                        nt.nodes.active = nodes[m]
                        _cycles_bake(context, high, low, "AO", diag, s)
                    report["seconds"][m] = time.perf_counter() - t
    finally:
        if high is not None:
            _remove_object(high)

    if "ao" in images and s.ao_source == "RESULT":
        # AO is soft (and smoothed below): above ao_max_resolution it is baked smaller and
        # scaled up, which is about 4x faster at 2048 px with practically the same result
        ao_res = res if not s.ao_max_resolution or res <= s.ao_max_resolution else int(s.ao_max_resolution)
        yield 0.7, f"Baking ao of the result ({ao_res} px, may take a while)"
        t = time.perf_counter()
        ao_node = nodes["ao"]
        tmp = None
        if ao_res != res:
            tmp = _new_image(f"{s.base_name}_ao_tmp", ao_res)
            ao_node = _image_node(nt, tmp, "ao_tmp", -1200)
        with _RenderState(context, [low], low, s.ao_distance * diag, s.ao_samples, occlude_self=True):
            nt.nodes.active = ao_node
            with _Selection(context, [low], low):
                r = bpy.ops.object.bake(type="AO", use_selected_to_active=False,
                                        margin=max(2, int(s.margin_px) * ao_res // res),
                                        margin_type="EXTEND", use_clear=True)
            if "FINISHED" not in r:
                raise RuntimeError("Cycles bake of AO failed.")
        if tmp is not None:
            _set_pixels(images["ao"], gray=bm_.upscale(_pixels(tmp)[..., 0], res))
            nt.nodes.remove(ao_node)
            bpy.data.images.remove(tmp)
            nt.nodes.active = nodes["ao"]
            report["ao_resolution"] = ao_res
        report["seconds"]["ao"] = time.perf_counter() - t
    if "ao" in images and s.ao_smooth > 0:
        # remove sampling noise: blur inside the UV islands only, then refill the margin
        t = time.perf_counter()
        tv_, uvt_, _ = _uv_triangles(low.data)
        _c, _w, cov_ = yield from _coverage(_verts(low.data), tv_, uvt_, res)
        px = _pixels(images["ao"])[..., 0]
        sm = bm_.masked_blur(px, cov_, s.ao_smooth * res / 1024.0)
        sm, _ = bm_.dilate(sm, cov_, s.margin_px)
        _set_pixels(images["ao"], gray=sm)
        report["seconds"]["ao_smoothing"] = time.perf_counter() - t

    if new_curv and "curvature" in images:
        yield 0.72, f"Signed curvature ({s.curvature_mode.lower()})"
        t = time.perf_counter()
        from ..core import curvature_map as cm

        cs = s.curvature or cm.CurvatureSettings()
        cs.mode = s.curvature_mode
        tv_, uvt_, _ = _uv_triangles(low.data)
        gen = cm.rasterize_curvature(_verts(low.data), tv_, uvt_, res, cs)
        try:
            while True:
                f = next(gen)
                yield 0.72 + 0.03 * f, f"Signed curvature ({s.curvature_mode.lower()})"
        except StopIteration as stop:
            cimg, ccov, cstats = stop.value
        cimg, _ = bm_.dilate(cimg, ccov, s.margin_px)
        _set_pixels(images["curvature"], gray=cimg)
        report["curvature"] = dict(cstats, mode=s.curvature_mode)
        report["seconds"]["curvature"] = time.perf_counter() - t
    if s.curvature_source == "LOW" and (legacy_maps & set(images)):
        yield 0.75, "Edge maps from the result's edges"
        t = time.perf_counter()
        tv, uvt, _ = _uv_triangles(low.data)
        v = _verts(low.data)

        def raster(edges_, strength_, width_, style_, lo, hi):
            gen = bm_.rasterize_edge_maps_ss(v, tv, uvt, res, edges_, strength_, width_,
                                             supersample=s.edge_supersample, wear_threshold=0.0,
                                             noise_texels=s.edge_noise_texels,
                                             style=style_, variation=s.edge_variation,
                                             corner_dots=s.edge_corner_dots)
            try:
                while True:
                    f = next(gen)
                    yield lo + (hi - lo) * f, "Edge maps from the result's edges"
            except StopIteration as stop:
                return stop.value

        if s.edge_style == "WORN":
            # Edge wear: like Blender's cavity shading, faint thin lines from the minimum angle,
            # full strength at 70 degrees, crisp worn lines, highlighted corners.
            edges, strength = bm_.feature_edges(v, tv, s.edge_angle_deg, max(70.0, s.edge_angle_deg + 10.0),
                                                min_chain_length=s.edge_min_chain * diag)
            curv_img = wear_img = None
            if "edge_wear" in images:
                _c, wear_img, cov = yield from raster(edges, strength, s.edge_width * diag, "WORN", 0.75, 0.85)
            if "curvature" in images and not new_curv:
                # the curvature map keeps its look from before 0.11: edges from 40 degrees
                # (full 30 degrees above), band 1.5 x the thinner Worn line width (0.6 % by default)
                ca = max(s.edge_angle_deg, math.degrees(0.6981))   # the old default angle (0.6981 rad)
                ce, cs = bm_.feature_edges(v, tv, ca, ca + 30.0, min_chain_length=s.edge_min_chain * diag)
                cw = round(1.5 * s.edge_width, 12)                   # 0.6 % exactly at the default 0.4 %
                curv_img, _w, cov = yield from raster(ce, cs, cw * diag, "SOFT", 0.85, 0.9)
        else:
            edges, strength = bm_.feature_edges(v, tv, s.edge_angle_deg, s.edge_angle_deg + 30.0,
                                                min_chain_length=s.edge_min_chain * diag)
            curv_img, wear_img, cov = yield from raster(edges, strength, s.edge_width * diag, "SOFT", 0.75, 0.9)
        if "curvature" in images and not new_curv:
            img, _ = bm_.dilate(curv_img, cov, s.margin_px)
            _set_pixels(images["curvature"], gray=img)
        if "edge_wear" in images:
            img, _ = bm_.dilate(wear_img, cov, s.margin_px)
            _set_pixels(images["edge_wear"], gray=img)
        report["feature_edges"] = int(len(edges))
        report["feature_edges_convex"] = int((strength > 0).sum())
        report["seconds"]["edge_maps"] = time.perf_counter() - t

    if "edge_highlight" in images:
        # second, finer mask: only very sharp convex edges and pointed tips (always from the
        # result's geometry), crisp and thin; the look material makes it glow
        yield 0.9, "Edge highlight"
        t = time.perf_counter()
        tvh, uvh, _ = _uv_triangles(low.data)
        vh = _verts(low.data)
        he, hs, tips_ = bm_.highlight_edges(vh, tvh, s.hl_angle_deg, s.hl_tip_deficit_deg, s.hl_min_chain * diag)
        n_tips = int(len(tips_))
        chain_dist = None
        if s.hl_length > 0:
            chain_dist, _anchor = bm_.glint_chain_distance(vh, he, tips_)
        gen = bm_.rasterize_edge_maps_ss(vh, tvh, uvh, res, he, hs, s.hl_width * diag,
                                         supersample=s.edge_supersample, wear_threshold=0.0,
                                         noise_texels=s.edge_noise_texels,
                                         style="WORN", variation=s.hl_variation, chain_dist=chain_dist,
                                         glint_length=s.hl_length * diag, corner_dots=False)
        try:
            while True:
                f = next(gen)
                yield 0.9 + 0.02 * f, "Edge highlight"
        except StopIteration as stop:
            _c, himg, hcov = stop.value
        himg = np.minimum(himg, 1.0) * float(s.hl_opacity)      # maximum opacity of the highlights
        himg, _ = bm_.dilate(himg, hcov, s.margin_px)
        _set_pixels(images["edge_highlight"], gray=himg)
        report["highlight_edges"] = int(len(he))
        report["highlight_tips"] = n_tips
        report["seconds"]["edge_highlight"] = time.perf_counter() - t

    yield 0.92, "Saving images"
    for name, img in images.items():
        if s.preview:                       # live preview: the image stays in memory only
            report["files"][name] = img.name
            continue
        path = os.path.join(s.output_dir, f"{s.base_name}_{name}.png")
        _save_image(img, path)
        report["files"][name] = path
        px = _pixels(img)
        report.setdefault("mean", {})[name] = [float(x) for x in px[..., :3].reshape(-1, 3).mean(0)]

    from . import look_material as lm

    # the bake material shows the whole look: base colour, convex / concave curvature,
    # edge wear and AO with a palette from one colour family
    lm.wire(nt, bsdf, nodes, object_palette_seed(low), glow=s.hl_glow)
    report["material"] = mat.name
    report["seconds"]["total"] = time.perf_counter() - t0
    return report


# -------------------------------------------------------------- preview
PREVIEW_PREFIX = "SR_Preview_"


def object_palette_seed(obj, create=True):
    """The object's look palette (a random one is chosen once and kept until 'New Palette')."""
    from . import look_material as lm

    seed = obj.get(lm.LOOK_KEY)
    if seed is None and create:
        seed = lm.new_seed()
        obj[lm.LOOK_KEY] = seed
    return seed


def _preview_images(obj):
    """Baked images of ``obj``: found through its bake material's image nodes."""
    mat = None
    for slot in obj.material_slots:
        if slot.material and slot.material.name.startswith(BAKE_MATERIAL_PREFIX):
            mat = slot.material
    if mat is None:
        restore = obj.get("sr_preview_restore")
        if restore:
            mat = bpy.data.materials.get(restore[0])
    if mat is None or not mat.use_nodes:
        raise ValueError("No baked maps found on this object. Run Bake Detail Maps first.")
    out = {}
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            for key in MAP_NAMES:
                if n.image.name.endswith("_" + key):
                    out[key] = n.image
    return mat, out


def bake_preview(obj, mode, base_color=(0.55, 0.09, 0.07, 1.0)):
    """Assign a preview material (``mode`` SIGNED / CONVEX / CONCAVE / MATERIAL) or restore
    the bake material (OFF). Materials are never modified, only slot assignments."""
    me = obj.data
    if mode == "OFF":
        restore = obj.get("sr_preview_restore")
        if restore:
            for slot, name in zip(obj.material_slots, list(restore)):
                m = bpy.data.materials.get(name)
                if m is not None:
                    slot.material = m
            del obj["sr_preview_restore"]
        return "Bake material restored."
    bake_mat, imgs = _preview_images(obj)
    if mode in ("SIGNED", "CONVEX", "CONCAVE") and "curvature" not in imgs:
        raise ValueError("No curvature map was baked for this object.")
    name = f"{PREVIEW_PREFIX}{mode.title()}_{obj.name}"
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = _ensure_material_nodes(mat)
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)

    def tex(key, y):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = imgs[key]
        n.location = (-700, y)
        return n.outputs["Color"]

    def math(op, a, b=None, c=None, y=0, x=-300):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        n.location = (x, y)
        for i, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = float(v)
            else:
                nt.links.new(v, n.inputs[i])
        return n.outputs[0]

    def mix(a, b, fac, blend="MIX", y=0, x=300):
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        n.blend_type = blend
        n.location = (x, y)
        sk = {i.identifier: i for i in n.inputs}
        for key, v in (("Factor_Float", fac), ("A_Color", a), ("B_Color", b)):
            if isinstance(v, (tuple, list)):
                sk[key].default_value = v
            elif isinstance(v, (int, float)):
                sk[key].default_value = float(v)
            else:
                nt.links.new(v, sk[key])
        return next(o for o in n.outputs if o.identifier == "Result_Color")

    def curv_parts():
        c = tex("curvature", 300)
        # convex = max(0, 2c - 1), concave = max(0, 1 - 2c)
        convex = math("MAXIMUM", math("MULTIPLY_ADD", c, 2.0, -1.0, y=300), 0.0, y=300, x=-100)
        concave = math("MAXIMUM", math("MULTIPLY_ADD", c, -2.0, 1.0, y=150), 0.0, y=150, x=-100)
        return c, convex, concave

    if mode in ("SIGNED", "CONVEX", "CONCAVE"):
        c, convex, concave = curv_parts()
        em = nt.nodes.new("ShaderNodeEmission")
        em.location = (600, 0)
        nt.links.new({"SIGNED": c, "CONVEX": convex, "CONCAVE": concave}[mode], em.inputs["Color"])
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    else:
        from . import look_material as lm

        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        lm.wire(nt, bsdf, imgs, object_palette_seed(obj))
        out.location = (bsdf.location.x + 400, 0)
    if "sr_preview_restore" not in obj:
        obj["sr_preview_restore"] = [sl.material.name if sl.material else "" for sl in obj.material_slots]
    for slot in obj.material_slots:
        slot.material = mat
    return f"Preview '{mode.lower()}' shown with material {mat.name}; choose Bake Material to restore."
