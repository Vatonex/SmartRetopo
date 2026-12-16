"""UV methods "Optimized xatlas" and "Component-aware Unwrap" (Blender side).

Both start from xatlas charts and merge neighbouring charts (see
core/uv_unwrap.py). Every merge is unwrapped with Blender's own unwrapper
(MINIMUM_STRETCH, Blender's SLIM, by default) and only kept if the merged island has no flipped
triangles, no self-overlap and stays below the distortion limit. Islands that
fail even before merging keep their xatlas UVs. The 3D geometry, topology and
normals are never changed; the user's seam marks are restored afterwards.

* OPTIMIZED: geometry only (concave creases preferred as seams), merges small
  islands and, with Seam Minimization, bad seams.
* COMPONENT: additionally uses the SmartRetopo segments (part borders preferred
  as seams, soft) and the visibility of the surface from many directions
  (hardly visible edges preferred).
"""

from __future__ import annotations

import time

import bpy
import numpy as np

from ..core import uv_metrics as um
from ..core import uv_unwrap as uu
from ..core.silhouette import fibonacci_directions


def build_graph(me):
    nv = len(me.vertices)
    co = np.empty(nv * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ne = len(me.edges)
    ev = np.empty(ne * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ev)
    np_ = len(me.polygons)
    ls = np.empty(np_, dtype=np.int64)
    lt = np.empty(np_, dtype=np.int64)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    le = np.empty(len(me.loops), dtype=np.int64)
    me.loops.foreach_get("edge_index", le)
    pn = np.empty(np_ * 3)
    pc = np.empty(np_ * 3)
    pa = np.empty(np_)
    me.polygons.foreach_get("normal", pn)
    me.polygons.foreach_get("center", pc)
    me.polygons.foreach_get("area", pa)
    poly_edges = [le[s:s + t] for s, t in zip(ls.tolist(), lt.tolist())]
    return uu.PolyGraph(co, ev.reshape(-1, 2), poly_edges, pn.reshape(-1, 3), pc.reshape(-1, 3), pa)


def _loop_tris(me):
    me.calc_loop_triangles()
    m = len(me.loop_triangles)
    tv = np.empty(m * 3, dtype=np.int64)
    tl = np.empty(m * 3, dtype=np.int64)
    tp = np.empty(m, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    me.loop_triangles.foreach_get("loops", tl)
    me.loop_triangles.foreach_get("polygon_index", tp)
    return tv.reshape(-1, 3), tl.reshape(-1, 3), tp


def poly_visibility(graph: uu.PolyGraph, tris, n_dirs: int = 64):
    """Per polygon: cosine-weighted share of directions over its normal from which
    the polygon is not hidden by the model itself (1 = fully open, 0 = enclosed).
    ``tris`` are the mesh's loop triangles (vertex indices)."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    verts = graph.verts
    bvh = BVHTree.FromPolygons(verts.tolist(), np.asarray(tris).tolist(), all_triangles=True, epsilon=0.0)
    dirs = fibonacci_directions(n_dirs)
    diag = float(np.linalg.norm(verts.max(0) - verts.min(0)))
    eps = 1e-4 * diag
    far = 2.0 * diag
    vis = np.ones(graph.n_polys)
    dv = [Vector(d) for d in dirs.tolist()]
    for p in range(graph.n_polys):
        n = graph.poly_normal[p]
        w = dirs @ n
        sel = np.flatnonzero(w > 0.05)
        if len(sel) == 0:
            continue
        o = Vector((graph.poly_center[p] + n * eps).tolist())
        free = 0.0
        tot = 0.0
        for k in sel.tolist():
            hit = bvh.ray_cast(o, dv[k], far)[0]
            tot += w[k]
            if hit is None:
                free += w[k]
        vis[p] = free / max(tot, 1e-12)
    return vis


def xatlas_poly_charts(me, tv, tp, settings_options=None):
    """xatlas charts over the whole mesh: chart label per polygon and per-loop UVs."""
    import xatlas

    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    atlas = xatlas.Atlas()
    atlas.add_mesh(co.reshape(-1, 3).astype(np.float32), tv.astype(np.uint32))
    co_ = xatlas.ChartOptions()
    for k, v in (settings_options or {}).items():
        setattr(co_, k, v)
    po = xatlas.PackOptions()
    po.resolution = 1024
    po.padding = 4
    atlas.generate(co_, po)
    _vmap, idx, uv = atlas[0]
    tri_uv = np.asarray(uv, dtype=np.float64)[np.asarray(idx, dtype=np.int64)]
    lab, _seam, _e, _c = um.uv_islands(tv, tri_uv)
    poly_chart = np.full(len(me.polygons), -1, dtype=np.int64)
    poly_chart[tp[::-1]] = lab[::-1]           # quads: the first triangle's chart
    return poly_chart, tri_uv


# chart options of the xatlas start charts (sweep in docs/UV_MAPPING.md: they change
# the island count by a few percent only; these were never worse than the defaults)
XATLAS_START_OPTIONS = {"max_cost": 8.0, "normal_deviation_weight": 0.25}


class _EditUV:
    """Helpers to mark seams, select polygons and run Blender's unwrap."""

    def __init__(self, context, obj, method):
        self.context = context
        self.obj = obj
        self.me = obj.data
        self.method = method

    def unwrap(self, seam_mask, poly_select):
        me = self.me
        me.edges.foreach_set("use_seam", seam_mask.astype(bool))
        me.polygons.foreach_set("select", poly_select.astype(bool))
        me.update()
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            bpy.ops.uv.unwrap(method=self.method, fill_holes=False, correct_aspect=True, margin=0.0)
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")

    def read(self, uv_name):
        # layer references become invalid after edit mode: look it up by name each time
        uvl = self.me.uv_layers[uv_name]
        uv = np.empty(len(self.me.loops) * 2)
        uvl.data.foreach_get("uv", uv)
        return uv.reshape(-1, 2)


def _chart_ok(verts, tv, tl, loop_uv, tris_of, max_d):
    tris = tris_of
    uvt = loop_uv[tl[tris]]
    ad, gd, flips = uu.island_distortion(verts, tv[tris], uvt)
    if flips:
        return False, (ad, gd, flips, 1.0)
    ov = uu.island_self_overlap(uvt)
    ok = ov == 0 and ad <= max_d and gd <= max_d
    return ok, (ad, gd, flips, ov)


def component_unwrap(context, obj, s: uu.UVUnwrapSettings, poly_segments=None, uv_layer=None, log=None):
    """Create UVs on ``obj`` (in ``uv_layer``, made active). Returns stats."""
    from .bake_backend import _Selection

    t0 = time.perf_counter()
    me = obj.data
    stats = {"method": s.method, "warnings": []}
    uv_name = (uv_layer or me.uv_layers.active).name
    me.uv_layers.active = me.uv_layers[uv_name]
    tv, tl, tp = _loop_tris(me)
    graph = build_graph(me)
    verts = graph.verts
    tris_of_poly = [[] for _ in range(graph.n_polys)]
    for t, p in enumerate(tp.tolist()):
        tris_of_poly[p].append(t)
    tris_of_poly = [np.asarray(x, dtype=np.int64) for x in tris_of_poly]

    t = time.perf_counter()
    chart, x_tri_uv = xatlas_poly_charts(me, tv, tp, XATLAS_START_OPTIONS)
    stats["xatlas_charts"] = int(chart.max()) + 1
    stats["seconds_xatlas"] = time.perf_counter() - t
    vis = None
    if s.method == "COMPONENT":
        t = time.perf_counter()
        vis = poly_visibility(graph, tv)
        stats["seconds_visibility"] = time.perf_counter() - t
    else:
        poly_segments = None
    good = uu.seam_goodness(graph, s, poly_segments, vis)

    # chart label = smallest polygon index of the chart (stable while the chart is unchanged)
    def canon(ch):
        out = np.empty_like(ch)
        first = {}
        for p, c in enumerate(ch.tolist()):
            if c not in first:
                first[c] = p
        for p, c in enumerate(ch.tolist()):
            out[p] = first[c]
        return out

    chart = canon(chart)
    cuts = np.zeros(len(graph.edges), dtype=bool)
    old_seams = np.empty(len(me.edges), dtype=bool)
    me.edges.foreach_get("use_seam", old_seams)
    old_sel = np.empty(len(me.polygons), dtype=bool)
    me.polygons.foreach_get("select", old_sel)
    ed = _EditUV(context, obj, s.unwrap_method)
    max_d = float(s.max_distortion)

    def members(c):
        return np.flatnonzero(chart == c)

    def tris_of(polys):
        return np.concatenate([tris_of_poly[p] for p in polys.tolist()]) if len(polys) else np.zeros(0, int)

    rounds = 0
    tried = accepted = 0
    with _Selection(context, [obj], obj):
        # 1) unwrap the start charts, find the ones Blender cannot unwrap validly
        ed.unwrap(uu.chart_border_edges(graph, chart), np.ones(graph.n_polys, dtype=bool))
        luv = ed.read(uv_name)
        # validated UVs per loop: only ever filled from checks that passed (SLIM results
        # depend on what is unwrapped together, so nothing is unwrapped again afterwards)
        valid_uv = luv.copy()
        bad_start = set()
        for c in np.unique(chart).tolist():
            ok, _m = _chart_ok(verts, tv, tl, luv, tris_of(members(c)), 1e9)   # validity only
            if not ok:
                bad_start.add(c)
        # 1b) repair: split invalid start charts until every part unwraps without
        # flips and self-overlap (a single triangle always does)
        n_split = 0
        queue = [members(c) for c in sorted(bad_start)]
        while queue:
            polys = queue.pop()
            parts = uu.bisect_polys(graph, polys)
            if len(parts) < 2 or min(len(x) for x in parts) == 0:     # cannot split further
                parts = [np.asarray([p], dtype=np.int64) for p in polys.tolist()]
            n_split += 1
            for part in parts:
                chart[part] = int(part.min())
            sel = np.zeros(graph.n_polys, dtype=bool)
            sel[polys] = True
            ed.unwrap(uu.chart_border_edges(graph, chart), sel)
            luv = ed.read(uv_name)
            for part in parts:
                tr = tris_of(part)
                ok, _m = _chart_ok(verts, tv, tl, luv, tr, 1e9)
                if ok or len(part) == 1:
                    lp = tl[tr].ravel()
                    valid_uv[lp] = luv[lp]
                    if not ok:
                        stats["warnings"].append("A single triangle has a degenerate UV.")
                else:
                    queue.append(part)
        stats["repair_splits"] = n_split
        chart = canon(chart)
        rejected = set()
        frozen = set()
        # 2) merge rounds
        for rounds in range(1, int(s.max_rounds) + 1):
            area = {c: float(graph.poly_area[chart == c].sum()) for c in np.unique(chart).tolist()}
            cands = uu.merge_candidates(graph, chart, good, s, rejected,
                                        _AreaLookup(area))
            cands = [(pr, a, b) for pr, a, b in cands if a not in frozen and b not in frozen]
            picked = uu.pick_disjoint(cands)
            if not picked:
                break
            new_chart = chart.copy()
            new_cuts = cuts.copy()
            trial = []
            for a, b in picked:
                tgt, src = min(a, b), max(a, b)
                new_chart[chart == src] = tgt
                polys = np.flatnonzero(new_chart == tgt)
                # recompute the cuts of the merged chart from scratch
                eids = np.unique(np.concatenate([graph.poly_edges[p] for p in polys.tolist()]))
                new_cuts[eids] = False
                cut = uu.cut_to_disc(graph, polys, good)
                if cut is None:
                    new_chart[chart == src] = src
                    rejected.add((a, b))
                    continue
                new_cuts[cut] = True
                trial.append((a, b, tgt, polys))
            if not trial:
                continue
            tried += len(trial)
            sel = np.zeros(graph.n_polys, dtype=bool)
            for _a, _b, _t, polys in trial:
                sel[polys] = True
            seams = uu.chart_border_edges(graph, new_chart) | new_cuts
            ed.unwrap(seams, sel)
            luv = ed.read(uv_name)
            for a, b, tgt, polys in trial:
                ok, _m = _chart_ok(verts, tv, tl, luv, tris_of(polys), max_d)
                if ok:
                    chart[polys] = tgt
                    lp = tl[tris_of(polys)].ravel()
                    valid_uv[lp] = luv[lp]
                    eids = np.unique(np.concatenate([graph.poly_edges[p] for p in polys.tolist()]))
                    cuts[eids] = new_cuts[eids]
                    accepted += 1
                    rejected = {r for r in rejected if tgt not in r}
                else:
                    rejected.add((a, b))
        # 3) write the validated UVs; every chart is moved to its own place first, so two
        # charts can never share a UV coordinate at a common vertex (the packer would
        # then treat them as one island)
        fallback = 0
        # (a few UV units apart would put them into other UDIM tiles, which the packer
        # handles separately; a shift of 1e-3 per chart is far above Blender's UV
        # connection limit of 1e-4 and keeps everything near the first tile)
        for k, c in enumerate(np.unique(chart).tolist()):
            lp = tl[tris_of(members(c))].ravel()
            valid_uv[lp] = valid_uv[lp] + np.array([1e-3 * (k + 1), 0.0])
        me.uv_layers[uv_name].data.foreach_set("uv", valid_uv.ravel())
        # 4) uniform texel density and packing (Blender's packer, margin in UV space)
        me.polygons.foreach_set("select", np.ones(graph.n_polys, dtype=bool))
        me.update()
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            bpy.ops.uv.select_all(action="SELECT")
            if s.uniform_texel:
                bpy.ops.uv.average_islands_scale()
            bpy.ops.uv.pack_islands(udim_source="CLOSEST_UDIM", rotate=True, scale=True, margin_method="FRACTION",
                                    margin=float(s.padding_px) / float(s.resolution), shape_method="CONCAVE")
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    me.edges.foreach_set("use_seam", old_seams)
    me.polygons.foreach_set("select", old_sel)
    me.update()
    # final check of the packed layout, island by island
    final = ed.read(uv_name)[tl]
    lab, _seam, _e, _c = um.uv_islands(tv, final)
    bad = 0
    for i in np.unique(lab).tolist():
        m = lab == i
        _ad, _gd, flips = uu.island_distortion(verts, tv[m], final[m])
        if flips or uu.island_self_overlap(final[m]):
            bad += 1
    if bad:
        stats["warnings"].append(f"{bad} UV island(s) still have a flipped or overlapping triangle.")
    stats["invalid_islands"] = int(bad)
    stats.update({
        "charts": int(len(np.unique(chart))),
        "merge_rounds": int(rounds),
        "merges_tried": int(tried),
        "merges_accepted": int(accepted),
        "invalid_start_charts": int(len(bad_start)),
        "fallback_islands": int(fallback),
        "cut_edges": int(cuts.sum()),
        "seconds": time.perf_counter() - t0,
    })
    return stats


class _AreaLookup:
    """Array-like view of a {chart label: area} dict for merge_candidates."""

    def __init__(self, d):
        self.d = d

    def __getitem__(self, k):
        return self.d[int(k)]
