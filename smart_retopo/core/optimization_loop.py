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
from . import simplification as sp
from . import validation as va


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


def check_thresholds(m: dict, q: QualitySettings):
    failures = []
    if m["silhouette_iou_min"] < q.min_silhouette_iou:
        failures.append(f"silhouette IoU {m['silhouette_iou_min']:.4f} < {q.min_silhouette_iou:.4f}")
    if m["p95_distance_pct"] > q.max_surface_deviation_pct:
        failures.append(f"surface deviation {m['p95_distance_pct']:.3f}% > {q.max_surface_deviation_pct:.3f}%")
    if m["lost_islands"] > 0:
        failures.append(f"{m['lost_islands']} mesh island(s) lost")
    if m["nonmanifold_edges"] > m["original_nonmanifold_edges"]:
        failures.append("new non-manifold edges")
    return failures


def _score(m: dict, q: QualitySettings):
    # lower is better; used only when no candidate passes
    return (max(0.0, q.min_silhouette_iou - m["silhouette_iou_min"]) * 100.0
            + max(0.0, m["p95_distance_pct"] - q.max_surface_deviation_pct))


def optimize(mesh, settings: OptimizeSettings, manual_importance=None):
    t0 = time.perf_counter()
    warnings = []

    # ---- analysis (0 .. 0.2)
    gen = ma.analyze(mesh, settings.analysis)
    try:
        while True:
            f, msg = next(gen)
            yield 0.2 * f, msg
    except StopIteration as stop:
        analysis = stop.value
    importance = analysis.importance
    if manual_importance is not None:
        if len(manual_importance) == mesh.n_verts:
            importance = np.clip(np.asarray(manual_importance, dtype=np.float64), 0, 1)
        else:
            warnings.append("Manual importance map ignored: vertex count does not match the mesh.")

    # ---- simplification (0.2 .. 0.7)
    q = settings.quality
    simp = settings.simplify
    target = max(int(simp.target_tris), 4)
    checkpoints = []
    if q.enabled and q.max_iterations > 1:
        c = float(target)
        for _ in range(q.max_iterations - 1):
            c *= q.growth
            if int(c) < mesh.n_tris:
                checkpoints.append(int(c))
    simp.checkpoints = checkpoints
    gen = sp.simplify(mesh, importance, analysis.edge_feature, simp)
    try:
        while True:
            f, msg = next(gen)
            yield 0.2 + 0.5 * f, msg
    except StopIteration as stop:
        sres = stop.value
    if not sres.reached_target:
        why = ("the maximum geometry error would be exceeded"
               if sres.limited_by == "error_limit" else "no further valid edge collapse exists")
        warnings.append(f"Target of {target} triangles not reached ({sres.mesh.n_tris} triangles): {why}. "
                        "Reduction was limited to protect quality.")

    # ---- candidate list (smallest first)
    cands = [(target, sres.mesh, sres.source_vertex)]
    for c in sorted(sres.snapshots):
        tm, src = sres.snapshots[c]
        cands.append((c, tm, src))

    if not q.enabled:
        ch = Candidate(target, cands[0][1].n_tris, None, None, [])
        yield 1.0, "Done"
        return OptimizeResult(cands[0][1], cands[0][2], analysis, sres, [ch], ch, warnings,
                              time.perf_counter() - t0)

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
    return OptimizeResult(cands[chosen_idx][1], cands[chosen_idx][2], analysis, sres, tried, chosen, warnings,
                          time.perf_counter() - t0)
