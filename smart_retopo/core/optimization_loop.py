"""Analysis -> simplification -> validation pipeline with quality feedback.

Iteration strategy
------------------
A single QEM pass towards the target also stores snapshots at larger
triangle counts (target * growth^k). Because QEM processes collapses in a
fixed order, each snapshot is identical to a separate run with that target,
so the feedback loop costs one simplification plus one validation per tried
candidate.

Candidates are validated from the smallest upward. The first candidate that
meets all thresholds is used. If none passes, the candidate with the best
score is used and a warning is returned. Thresholds and metrics are never
faked: if validation is disabled, no quality values are reported.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from . import mesh_analysis as ma
from . import remeshing as rm
from . import segment_budget as sb
from . import segmentation as sg
from . import simplification as sp
from . import stylization as st
from .projection import SurfaceProjector
from . import validation as va
from .mesh_data import TriMesh


@dataclass
class QualitySettings:
    enabled: bool = True
    min_silhouette_iou: float = 0.97
    max_surface_deviation_pct: float = 1.0   # 95th percentile distance, % of diagonal
    max_iterations: int = 4
    growth: float = 1.35
    validation: va.ValidationSettings = field(default_factory=va.ValidationSettings)


@dataclass
class OptimizeSettings:
    analysis: ma.AnalysisSettings = field(default_factory=ma.AnalysisSettings)
    simplify: sp.SimplifySettings = field(default_factory=sp.SimplifySettings)
    quality: QualitySettings = field(default_factory=QualitySettings)
    stylize: st.StylizeSettings | None = None   # set -> Stylized Low Poly mode
    rebuild: rm.RemeshSettings | None = None    # set -> Rebuild Topology mode
    segmentation: object | None = None          # sg.Segmentation of the input -> per-segment budgets
    segment_slack: float = 0.1                  # segments may end this much below their budget
    segment_iterations: int = 1                 # 1 = second pass with error-balanced segment budgets
    guides: object | None = None                # core.guides.Guides from Guided Retopology (optional)


@dataclass
class Candidate:
    target: int
    triangles: int
    metrics: dict | None
    passed: bool | None
    failures: list


@dataclass
class OptimizeResult:
    mesh: object
    source_vertex: np.ndarray
    analysis: ma.AnalysisResult
    simplify: sp.SimplifyResult
    candidates: list
    chosen: Candidate
    warnings: list
    seconds: float
    face_labels: np.ndarray | None = None       # stylized: facet id per face
    stylization: dict | None = None            # stylized: measured facet statistics
    polygons: list | None = None               # rebuild with QuadriFlow: quad faces (mesh = triangulated)
    rebuild: dict | None = None                # rebuild: measured remesh statistics
    segment_labels: np.ndarray | None = None   # segment of every output triangle
    segments: dict | None = None               # per-segment budget / result / deviation report
    guides: dict | None = None                 # guide embedding and measured adherence (only with guides)


def check_thresholds(m: dict, q: QualitySettings, max_dev_pct: float | None = None):
    failures = []
    max_dev = q.max_surface_deviation_pct if max_dev_pct is None else max_dev_pct
    if m["silhouette_iou_min"] < q.min_silhouette_iou:
        failures.append(f"silhouette IoU {m['silhouette_iou_min']:.4f} < {q.min_silhouette_iou:.4f}")
    if m["p95_distance_pct"] > max_dev:
        failures.append(f"surface deviation {m['p95_distance_pct']:.3f}% > {max_dev:.3f}%")
    if m["lost_islands"] > 0:
        failures.append(f"{m['lost_islands']} mesh island(s) lost")
    if m["nonmanifold_edges"] > m["original_nonmanifold_edges"]:
        failures.append("new non-manifold edges")
    return failures


def _score(m: dict, q: QualitySettings, max_dev_pct: float | None = None):
    # lower is better; used only when no candidate passes
    max_dev = q.max_surface_deviation_pct if max_dev_pct is None else max_dev_pct
    return (max(0.0, q.min_silhouette_iou - m["silhouette_iou_min"]) * 100.0
            + max(0.0, m["p95_distance_pct"] - max_dev))


def _sub(gen, lo, hi, prefix=""):
    """Run a progress generator, mapping its fraction into [lo, hi]."""
    try:
        while True:
            f, msg = next(gen)
            yield lo + (hi - lo) * f, prefix + msg
    except StopIteration as stop:
        return stop.value


def _analyze(mesh, settings, manual_importance, warnings, hi):
    analysis = yield from _sub(ma.analyze(mesh, settings.analysis), 0.0, hi)
    importance = analysis.importance
    if manual_importance is not None:
        if len(manual_importance) == mesh.n_verts:
            importance = np.clip(np.asarray(manual_importance, dtype=np.float64), 0, 1)
        else:
            warnings.append("Manual importance map ignored: vertex count does not match the mesh.")
    return analysis, importance


def _checkpoints(target, q: QualitySettings, n_tris):
    out = []
    if q.enabled and q.max_iterations > 1:
        c = float(target)
        for _ in range(q.max_iterations - 1):
            c *= q.growth
            if int(c) < n_tris:
                out.append(int(c))
    return out


def _not_reached_warning(sres, target):
    why = ("the maximum geometry error would be exceeded"
           if sres.limited_by == "error_limit" else "no further valid edge collapse exists")
    return (f"Target of {target} triangles not reached ({sres.mesh.n_tris} triangles): {why}. "
            "Reduction was limited to protect quality.")


def _segment_report(seg, labels_out, budgets, deviation):
    rows = []
    counts = np.bincount(labels_out, minlength=seg.count) if labels_out is not None else None
    for i, s_ in enumerate(seg.segments):
        rows.append({"id": i, "name": s_.name, "kind": s_.kind, "area_share": s_.area_share,
                     "input_triangles": s_.faces,
                     "budget": int(budgets[i]) if budgets is not None else None,
                     "triangles": int(counts[i]) if counts is not None else None,
                     "p95_deviation_pct": float(deviation[i]) if deviation is not None else None,
                     "max_deviation_pct": s_.max_deviation, "protected": s_.protected})
    return {"count": seg.count, "budgets_applied": budgets is not None, "segments": rows}


def _transfer_segments(mesh, seg, result_mesh):
    """Segment labels for a result that was not built by the segment-aware QEM."""
    if result_mesh is None or result_mesh.n_tris == 0:
        return None
    return sg.transfer_labels(mesh, seg.labels, result_mesh)


def optimize(mesh, settings: OptimizeSettings, manual_importance=None, quad_remesher=None):
    seg = settings.segmentation
    if seg is not None and len(seg.labels) != mesh.n_tris:
        raise ValueError("The segmentation does not match the mesh (triangle count differs). Segment again.")
    if settings.stylize is not None or settings.rebuild is not None:
        if settings.stylize is not None:
            res = yield from optimize_stylized(mesh, settings, manual_importance)
        else:
            res = yield from optimize_rebuild(mesh, settings, manual_importance, quad_remesher)
        if settings.guides is not None and settings.guides.any():
            if settings.stylize is not None:
                res.warnings.append("Guide lines are not used in Stylized Low Poly.")
            elif res.rebuild is not None and "guides" in res.rebuild:
                res.guides = res.rebuild["guides"]
        if seg is not None:
            yield 0.99, "Transferring segments"
            res.segment_labels = _transfer_segments(mesh, seg, res.mesh)
            dev = sb.segment_deviation(mesh, seg.labels, res.mesh)
            res.segments = _segment_report(seg, res.segment_labels, None, dev)
            res.warnings.append("Segment budgets are applied in Smart Reduction only; in this mode the "
                                "segments are transferred to the result and measured.")
        return res
    t0 = time.perf_counter()
    warnings = []

    # ---- analysis (0 .. 0.2)
    analysis, importance = yield from _analyze(mesh, settings, manual_importance, warnings, 0.2)

    # ---- simplification (0.2 .. 0.7)
    q = settings.quality
    simp = settings.simplify
    target = max(int(simp.target_tris), 4)
    simp.checkpoints = _checkpoints(target, q, mesh.n_tris)
    seg_arg = None
    budgets = None
    if seg is not None:
        det, prot, _vl = sb.vertex_factors(mesh, seg)
        importance = np.clip(importance * det + 0.5 * prot, 0.0, 1.0)
        seg_arg = (seg.labels, sb.floors(seg))
    # pass 1: QEM with segment floors; pass 2: error-balanced segment budgets
    passes = 2 if (seg is not None and settings.segment_iterations > 0) else 1
    deviation = None
    work, guide_edges, guide_info = mesh, None, None
    if settings.guides is not None and settings.guides.any():
        from . import guides as gd

        lines = settings.guides.constrained()
        if lines:
            # every line pre-aligns the mesh; only hard constraints / region boundaries are kept as chains
            nv, _ge, _ends, guide_info = gd.embed_polylines(mesh, lines)
            work = TriMesh(nv, mesh.tris, mesh.tri_material)
            hard = [(p_, True) for p_ in settings.guides.hard + settings.guides.boundary]
            if hard:
                _nv, guide_edges, _e, _st = gd.embed_polylines(work, hard)
        if settings.guides.density:
            dm = gd.density_multiplier(mesh.verts, settings.guides.density,
                                       settings.guides.density_radius * mesh.bbox_diagonal(),
                                       settings.guides.density_factor)
            importance = np.clip(importance * dm + 0.25 * (dm - 1.0), 0.0, 1.0)
    for pas in range(passes):
        if pas == 1:
            simp.checkpoints = _checkpoints(target, q, mesh.n_tris)
        gen = sp.simplify(work, importance, analysis.edge_feature, simp, segments=seg_arg,
                          guide_edges=guide_edges)
        lo, hi = 0.2 + 0.5 * pas / passes, 0.2 + 0.5 * (pas + 1) / passes
        try:
            while True:
                f, msg = next(gen)
                yield lo + (hi - lo) * f, (f"[segment pass {pas + 1}] " if passes > 1 else "") + msg
        except StopIteration as stop:
            sres = stop.value
        if pas == passes - 1:
            break
        yield hi, "Measuring segments"
        deviation = sb.segment_deviation(mesh, seg.labels, sres.mesh)
        budgets, bw = sb.balance(seg, sres.segment_tris, deviation, sres.mesh.n_tris)
        warnings.extend(bw)
        seg_arg = (seg.labels, np.floor(budgets * (1.0 - settings.segment_slack)).astype(np.int64))
    if not sres.reached_target:
        warnings.append(_not_reached_warning(sres, target))

    # ---- candidate list (smallest first)
    cands = [(target, sres.mesh, sres.source_vertex)]
    for c in sorted(sres.snapshots):
        tm, src = sres.snapshots[c]
        cands.append((c, tm, src))

    def finish_result(idx, tried_list, chosen_c):
        tm_out = cands[idx][1]
        res = OptimizeResult(tm_out, cands[idx][2], analysis, sres, tried_list, chosen_c, warnings,
                             time.perf_counter() - t0)
        if guide_info is not None:
            from . import guides as gd

            kept = settings.guides.hard + settings.guides.boundary
            res.guides = dict(guide_info)
            if kept:
                el = float(tm_out.edge_lengths().mean())
                adh = gd.guide_adherence(tm_out, kept, 0.25 * el)
                diag = mesh.bbox_diagonal()
                res.guides.update({"hard_mean_distance_pct": 100.0 * adh["mean"] / diag,
                                   "hard_max_distance_pct": 100.0 * adh["max"] / diag,
                                   "hard_within_quarter_edge": adh["within"]})
        if seg is not None:
            res.segment_labels = seg.labels[tm_out.source_face]
            dev = sb.segment_deviation(mesh, seg.labels, tm_out)
            res.segments = _segment_report(seg, res.segment_labels, budgets, dev)
            over = [s_.name for s_, d in zip(seg.segments, dev) if d > s_.max_deviation]
            if over:
                warnings.append("Segments above their maximum deviation: " + ", ".join(over)
                                + ". Raise the target or the segment's detail factor.")
        return res

    if not q.enabled:
        ch = Candidate(target, cands[0][1].n_tris, None, None, [])
        yield 1.0, "Done"
        return finish_result(0, [ch], ch)

    # ---- validation loop (0.7 .. 1.0)
    cache = {}
    tried = []
    chosen = None
    chosen_idx = 0
    n = len(cands)
    for i, (tgt, tm, src) in enumerate(cands):
        gen = va.compare(mesh, tm, q.validation, cache)
        try:
            while True:
                f, msg = next(gen)
                yield 0.7 + 0.3 * (i + f) / n, f"[{i + 1}/{n}] {msg}"
        except StopIteration as stop:
            m = stop.value
        fails = check_thresholds(m, q)
        cand = Candidate(tgt, tm.n_tris, m, not fails, fails)
        tried.append(cand)
        if not fails:
            chosen, chosen_idx = cand, i
            break
    if chosen is None:
        best = min(range(len(tried)), key=lambda k: _score(tried[k].metrics, q))
        chosen, chosen_idx = tried[best], best
        warnings.append("No candidate met all quality thresholds within the iteration limit; "
                        f"using the best one ({chosen.triangles} triangles). Failures: "
                        + "; ".join(chosen.failures))
    elif chosen_idx > 0:
        warnings.append(f"Triangle count raised from {target} to {chosen.triangles} to meet the quality thresholds.")
    yield 1.0, "Done"
    return finish_result(chosen_idx, tried, chosen)


# ------------------------------------------------------------ stylized mode
def _stylize_candidate(tm: TriMesh, mid: TriMesh, facets, sty: st.StylizeSettings, diag: float, prot):
    """Label the faces of a reduced mesh with facets and flatten them.
    ``prot`` is the per-vertex protection of ``tm``."""
    labels = st.label_faces(tm, mid, facets)
    fixed = tm.boundary_vertex_mask()
    offset = st.flatten_offset(sty) * diag * (1.0 - 0.8 * prot)
    verts, labels = st.flatten_facets(tm, labels, offset, fixed=fixed)
    return TriMesh(verts, tm.tris, tm.tri_material), labels


def optimize_stylized(mesh, settings: OptimizeSettings, manual_importance=None):
    """Stylized Low Poly pipeline (see ``stylization`` module docstring)."""
    t0 = time.perf_counter()
    warnings = []
    sty = settings.stylize
    q = settings.quality
    simp = settings.simplify
    diag = mesh.bbox_diagonal()
    timings = {}

    # ---- analysis (0 .. 0.15)
    analysis, importance = yield from _analyze(mesh, settings, manual_importance, warnings, 0.15)

    # ---- small detail removal (0.15 .. 0.2)
    yield 0.15, "Removing small surface details"
    t = time.perf_counter()
    protect = st.protection(sty, importance)
    sf_v = None
    if settings.segmentation is not None:
        # per-segment stylization factor: 0 = keep the segment as it is, 2 = twice as strong
        sf_v = sb.vertex_stylize(mesh, settings.segmentation)
        protect = np.clip(1.0 - (1.0 - protect) * sf_v, 0.0, 1.0)
    verts = st.remove_small_details(mesh, sty.detail_scale * diag, sty.small_detail_removal, protect)
    filtered = TriMesh(verts, mesh.tris, mesh.tri_material)
    timings["detail_removal"] = time.perf_counter() - t

    # ---- intermediate reduction (0.2 .. 0.5)
    target = max(int(simp.target_tris), 4)
    checkpoints = _checkpoints(target, q, mesh.n_tris)
    largest = max([target] + checkpoints)
    mid_target = max(3 * largest, 20000)
    t = time.perf_counter()
    if mid_target < 0.8 * mesh.n_tris:
        pre = sp.SimplifySettings(**{**simp.__dict__, "target_tris": mid_target, "checkpoints": [],
                                     "max_error": 0.0})
        sres_a = yield from _sub(sp.simplify(filtered, importance, None, pre), 0.2, 0.5, "Pre-reduction: ")
        mid = sres_a.mesh
        mid_imp = importance[sres_a.source_vertex]
        mid_src = sres_a.source_vertex
    else:
        mid = filtered
        mid_imp = importance
        mid_src = np.arange(mesh.n_verts)
    timings["pre_reduction"] = time.perf_counter() - t

    # ---- planar facet segmentation (0.5 .. 0.6)
    yield 0.5, "Detecting planar facets"
    t = time.perf_counter()
    k = st.facet_count_for_target(target, sty.facet_strength)
    mid_prot = st.protection(sty, mid_imp)
    if sf_v is not None:
        mid_prot = np.clip(1.0 - (1.0 - mid_prot) * sf_v[mid_src], 0.0, 1.0)
    face_prot = mid_prot[mid.tris].mean(axis=1)
    facets = st.segment_facets(mid, k, 1.0 + 15.0 * face_prot, sty.vsa_iterations)
    timings["facet_segmentation"] = time.perf_counter() - t

    # ---- facet-aware reduction to the target (0.6 .. 0.7)
    t = time.perf_counter()
    fs = sp.SimplifySettings(**{**simp.__dict__, "plane_blend": st.plane_blend(sty),
                                "checkpoints": checkpoints})
    planes = (facets.normals[facets.labels], facets.offsets[facets.labels], 1.0 - 0.8 * face_prot)
    sres = yield from _sub(sp.simplify(mid, mid_imp, None, fs, face_planes=planes), 0.6, 0.7,
                           "Facet reduction: ")
    timings["facet_reduction"] = time.perf_counter() - t
    if not sres.reached_target:
        warnings.append(_not_reached_warning(sres, target))
    raw = [(target, sres.mesh, sres.source_vertex)]
    for c in sorted(sres.snapshots):
        raw.append((c,) + tuple(sres.snapshots[c]))

    def finish(idx, cand_list, flat):
        tm, labels = flat
        src = mid_src[raw[idx][2]]
        stats = st.facet_statistics(tm)
        stats.update({
            "facet_proxies": int(facets.count),
            "intermediate_triangles": int(mid.n_tris),
            "timings": timings,
        })
        return OptimizeResult(tm, src, analysis, sres, cand_list, cand_list[-1] if chosen is None else chosen,
                              warnings, time.perf_counter() - t0, face_labels=labels, stylization=stats)

    chosen = None
    if not q.enabled:
        yield 0.75, "Flattening facets"
        flat = _stylize_candidate(raw[0][1], mid, facets, sty, diag, mid_prot[raw[0][2]])
        ch = Candidate(target, flat[0].n_tris, None, None, [])
        chosen = ch
        yield 1.0, "Done"
        return finish(0, [ch], flat)

    # ---- validation loop (0.7 .. 1.0)
    # The detail filter deviates from the original on purpose. Its own
    # deviation is measured and the surface threshold is relaxed to 1.25x of
    # it if needed (reported as a warning, never hidden).
    cache = {}
    n = len(raw) + 1
    base = yield from _sub(va.compare(mesh, filtered, q.validation, cache), 0.7, 0.7 + 0.3 / n,
                           "[detail filter] ")
    max_dev = q.max_surface_deviation_pct
    if 1.25 * base["p95_distance_pct"] > max_dev:
        max_dev = 1.25 * base["p95_distance_pct"]
        warnings.append(f"Small detail removal alone deviates {base['p95_distance_pct']:.3f}% (95th percentile) "
                        f"from the original; the surface threshold was relaxed to {max_dev:.3f}%. "
                        "Lower 'Small Detail Removal' to stay closer to the original.")
    timings["detail_filter_p95_pct"] = base["p95_distance_pct"]
    tried = []
    flats = []
    for i, (tgt, tm0, src0) in enumerate(raw):
        lo = 0.7 + 0.3 * (i + 1) / n
        yield lo, f"[{i + 1}/{len(raw)}] Flattening facets"
        flat = _stylize_candidate(tm0, mid, facets, sty, diag, mid_prot[src0])
        flats.append(flat)
        m = yield from _sub(va.compare(mesh, flat[0], q.validation, cache), lo, lo + 0.3 / n,
                            f"[{i + 1}/{len(raw)}] ")
        fails = check_thresholds(m, q, max_dev)
        cand = Candidate(tgt, flat[0].n_tris, m, not fails, fails)
        tried.append(cand)
        if not fails:
            chosen = cand
            break
    if chosen is None:
        best = min(range(len(tried)), key=lambda j: _score(tried[j].metrics, q, max_dev))
        chosen = tried[best]
        warnings.append("No candidate met all quality thresholds within the iteration limit; "
                        f"using the best one ({chosen.triangles} triangles). Failures: "
                        + "; ".join(chosen.failures))
    elif tried.index(chosen) > 0:
        warnings.append(f"Triangle count raised from {target} to {chosen.triangles} to meet the quality thresholds.")
    idx = tried.index(chosen)
    yield 1.0, "Done"
    return finish(idx, tried, flats[idx])


# ------------------------------------------------------------- rebuild mode
def _triangulate_polys(polys):
    tris = []
    for p in polys:
        for k in range(1, len(p) - 1):
            tris.append((p[0], p[k], p[k + 1]))
    return np.array(tris, dtype=np.int64).reshape(-1, 3)


def optimize_rebuild(mesh, settings: OptimizeSettings, manual_importance=None, quad_remesher=None):
    """Rebuild Topology: Smart Reduction start mesh -> adaptive remeshing
    (or QuadriFlow quads via ``quad_remesher``) -> projection onto the
    original -> validation loop over growing triangle budgets.

    ``quad_remesher(start: TriMesh, target_quads) -> (verts, polygons)`` is
    injected by the Blender layer (QuadriFlow is a Blender operator).
    """
    t0 = time.perf_counter()
    warnings = []
    rs = settings.rebuild
    q = settings.quality
    simp = settings.simplify
    diag = mesh.bbox_diagonal()
    analysis, importance = yield from _analyze(mesh, settings, manual_importance, warnings, 0.15)

    target = max(int(simp.target_tris), 8)
    budgets = [target] + _checkpoints(target, q, 10 ** 12)
    if not q.enabled:
        budgets = [target]
    factor = 3.0 if quad_remesher is not None else 1.5
    starts = [min(int(max(factor * b, 20000 if quad_remesher is not None else 0)), mesh.n_tris) for b in budgets]
    first = starts[0]
    pre = sp.SimplifySettings(**{**simp.__dict__, "target_tris": first, "max_error": 0.0,
                                 "checkpoints": [c for c in starts[1:] if c < mesh.n_tris]})
    if first < mesh.n_tris:
        sres = yield from _sub(sp.simplify(mesh, importance, analysis.edge_feature, pre), 0.15, 0.4,
                               "Start mesh: ")
    else:
        sres = None
    yield 0.4, "Building projection structure"
    proj = SurfaceProjector(mesh, importance)

    def start_mesh(c):
        if sres is None or c >= mesh.n_tris:
            return mesh
        if c == first:
            return sres.mesh
        return sres.snapshots.get(c, (sres.mesh,))[0]

    tried = []
    results = []
    chosen = None
    cache = {}
    n = len(budgets)
    for i, (b, c) in enumerate(zip(budgets, starts)):
        lo = 0.42 + 0.58 * i / n
        span = 0.58 / n
        start = start_mesh(c)
        polys = None
        if quad_remesher is not None:
            yield lo, f"[{i + 1}/{n}] QuadriFlow remeshing ({b // 2} quads)"
            tq = time.perf_counter()
            qv, polys = quad_remesher(start, max(b // 2, 4))
            tris = _triangulate_polys(polys)
            tmp = TriMesh(np.asarray(qv, dtype=np.float64), tris)
            pts, _, ok = proj.project(tmp.verts, tmp.vertex_normals(), 0.02 * diag)
            out = TriMesh(pts, tris)
            stats = rm.mesh_quality_stats(out)
            stats.update({"method": "quadriflow", "quads": len(polys),
                          "projection_failures": int((~ok).sum()), "start_triangles": int(start.n_tris)})
            rres = rm.RemeshResult(out, stats, time.perf_counter() - tq)
        else:
            rset = rm.RemeshSettings(**{**rs.__dict__, "target_tris": b})
            rres = yield from _sub(rm.remesh(start, mesh, importance, rset, proj, settings.guides), lo, lo + 0.7 * span,
                                   f"[{i + 1}/{n}] ")
            rres.stats["method"] = "adaptive_remesh"
        results.append((rres, polys))
        if not q.enabled:
            chosen = Candidate(b, rres.mesh.n_tris, None, None, [])
            tried.append(chosen)
            break
        m = yield from _sub(va.compare(mesh, rres.mesh, q.validation, cache), lo + 0.7 * span, lo + span,
                            f"[{i + 1}/{n}] ")
        fails = check_thresholds(m, q)
        cand = Candidate(b, rres.mesh.n_tris, m, not fails, fails)
        tried.append(cand)
        if not fails:
            chosen = cand
            break
    n_loop = len(tried)   # candidates of the budget loop (a fallback may follow)
    if chosen is None and quad_remesher is not None:
        # QuadriFlow failed the thresholds: try the adaptive remesher (its
        # triangles are joined to quads by the Blender layer) and keep the better one
        yield 0.95, "QuadriFlow failed the quality thresholds: trying adaptive remeshing"
        rset = rm.RemeshSettings(**{**rs.__dict__, "target_tris": target})
        alt_start = start_mesh(starts[0])
        if int(1.5 * target) < alt_start.n_tris:
            src_imp = importance[sres.source_vertex] if sres is not None else importance
            pre2 = sp.SimplifySettings(**{**simp.__dict__, "target_tris": int(1.5 * target), "max_error": 0.0,
                                          "checkpoints": []})
            alt_start = (yield from _sub(sp.simplify(alt_start, src_imp, None, pre2), 0.95, 0.955)).mesh
        alt = yield from _sub(rm.remesh(alt_start, mesh, importance, rset, proj, settings.guides), 0.95, 0.98, "[fallback] ")
        alt.stats["method"] = "adaptive_remesh"
        m = yield from _sub(va.compare(mesh, alt.mesh, q.validation, cache), 0.98, 0.995, "[fallback] ")
        fails = check_thresholds(m, q)
        cand = Candidate(target, alt.mesh.n_tris, m, not fails, fails)
        best_qf = min(tried, key=lambda c_: _score(c_.metrics, q))
        if not fails or _score(m, q) < _score(best_qf.metrics, q):
            warnings.append("QuadriFlow did not meet the quality thresholds "
                            f"({'; '.join(best_qf.failures)}); used adaptive remeshing with joined "
                            "quads instead.")
            tried.append(cand)
            results.append((alt, None))
            if not fails:
                chosen = cand
    if chosen is None:
        best = min(range(len(tried)), key=lambda j: _score(tried[j].metrics, q))
        chosen = tried[best]
        warnings.append("No candidate met all quality thresholds within the iteration limit; "
                        f"using the best one ({chosen.triangles} triangles). Failures: "
                        + "; ".join(chosen.failures))
    elif 0 < tried.index(chosen) < n_loop:
        warnings.append(f"Triangle budget raised from {target} to {chosen.target} to meet the quality thresholds.")
    idx = tried.index(chosen)
    rres, polys = results[idx]
    if rres.stats.get("projection_failures"):
        warnings.append(f"{rres.stats['projection_failures']} vertices could not be projected safely onto the "
                        "original surface and kept their position.")
    if abs(rres.mesh.n_tris - chosen.target) > 0.15 * chosen.target:
        warnings.append(f"Remeshing produced {rres.mesh.n_tris} triangles for a budget of {chosen.target}.")
    sres_out = sres if sres is not None else sp.SimplifyResult(mesh, np.arange(mesh.n_verts), True, "", 0.0, 0,
                                                              {}, 0.0, {})
    yield 1.0, "Done"
    return OptimizeResult(rres.mesh, np.zeros(0, dtype=np.int64), analysis, sres_out, tried, chosen, warnings,
                          time.perf_counter() - t0, polygons=polys, rebuild=rres.stats)
