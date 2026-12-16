"""Human-readable reports in the Blender text block ``SmartRetopo_Report``."""

from __future__ import annotations

import time

import bpy

from ..core.validation import METRIC_LABELS, format_metric

TEXT_NAME = "SmartRetopo_Report"


def _metrics_lines(m, indent="  "):
    lines = []
    for key in METRIC_LABELS:
        if key in m:
            label, val = format_metric(key, m[key])
            lines.append(f"{indent}{label:<36} {val}")
    return lines


def comparison_lines(comp):
    sr = comp["smart_retopo"]
    dec = comp["decimate"]
    lines = [f"  {'Metric':<36} {'SmartRetopo':>12} {'Decimate':>12}  better"]
    lower_better = {"contour_dev_mean_pct", "contour_dev_max_pct", "depth_dev_mean_pct", "image_normal_dev_deg",
                    "chamfer_pct", "hausdorff_pct", "p95_distance_pct", "surface_normal_dev_deg",
                    "degenerate_triangles", "nonmanifold_edges", "lost_islands"}
    higher_better = {"silhouette_iou_mean", "silhouette_iou_min", "visible_edge_recall"}
    for key in METRIC_LABELS:
        if key not in sr or key not in dec:
            continue
        label, a = format_metric(key, sr[key])
        _, b = format_metric(key, dec[key])
        better = ""
        if sr[key] != dec[key]:
            if key in lower_better:
                better = "SR" if sr[key] < dec[key] else "Decimate"
            elif key in higher_better:
                better = "SR" if sr[key] > dec[key] else "Decimate"
        lines.append(f"  {label:<36} {a:>12} {b:>12}  {better}")
    lines.append(f"  {'Processing time (s)':<36} {comp['smart_retopo_seconds']:>12.2f} {comp['decimate_seconds']:>12.2f}")
    return lines


def write_text_report(obj, report):
    txt = bpy.data.texts.get(TEXT_NAME) or bpy.data.texts.new(TEXT_NAME)
    out = [
        "=" * 72,
        f"SmartRetopo report  {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Result object: {obj.name}   Source: {report.get('source')}",
        f"Triangles: {report.get('input_triangles')} -> {report.get('output_triangles')} "
        f"(target {report.get('target_triangles')}), output faces: {report.get('output_faces')}",
        f"Time: {report.get('seconds_total', 0):.1f}s (simplification {report.get('seconds_simplify', 0):.1f}s)",
    ]
    for w in report.get("warnings", []):
        out.append(f"WARNING: {w}")
    reb = report.get("rebuild")
    if reb:
        out.append(f"Rebuild Topology ({reb.get('method')}), measured on the result:")
        out.append(f"  Triangle quality mean / 5th percentile:  {reb['triangle_quality_mean']:.3f} / "
                   f"{reb['triangle_quality_p5']:.3f}  (1 = equilateral)")
        out.append(f"  Interior vertices with valence 6:        {reb['valence6_pct']:.1f}%")
        out.append(f"  Valence <= 3 or >= 9:                    {reb['valence_3_or_9plus_pct']:.1f}%")
        if "feature_edges" in reb:
            out.append(f"  Feature edges kept as lines:             {reb['feature_edges']}")
        out.append(f"  Vertices without safe projection:        {reb.get('projection_failures', 0)}")
    sty = report.get("stylization")
    if sty:
        out.append("Stylized Low Poly (measured on the result):")
        out.append(f"  Planar facet proxies detected:       {sty['facet_proxies']}")
        out.append(f"  Flat regions (normals within 2 deg): {sty['flat_facets']} "
                   f"({sty['triangles_per_facet']:.2f} triangles each)")
        out.append(f"  Area in multi-triangle flat facets:  {100 * sty['area_in_multi_triangle_facets']:.1f}%")
        p95 = (sty.get("timings") or {}).get("detail_filter_p95_pct")
        if p95 is not None:
            out.append(f"  Deviation of the detail filter alone (p95): {p95:.3f}%")
    segs = report.get("segments")
    if segs:
        how = "budgets balanced by measured deviation" if segs.get("budgets_applied") else "measured only"
        out.append(f"Segments ({segs['count']}, {how}); deviation = 95th percentile, % of the model size:")
        out.append(f"  {'Segment':<22} {'Kind':<10} {'Area':>6} {'Input':>8} {'Budget':>7} {'Result':>7} "
                   f"{'Dev.':>7} {'Max':>6}")
        for r in segs["segments"]:
            bud = "-" if r["budget"] is None else str(r["budget"])
            res_ = "-" if r["triangles"] is None else str(r["triangles"])
            dev = "-" if r["p95_deviation_pct"] is None else f"{r['p95_deviation_pct']:.3f}"
            flag = "  (protected)" if r.get("protected") else ""
            out.append(f"  {r['name'][:22]:<22} {r['kind']:<10} {100 * r['area_share']:5.1f}% {r['input_triangles']:>8} "
                       f"{bud:>7} {res_:>7} {dev:>7} {r['max_deviation_pct']:>6.2f}{flag}")
    bake = report.get("bake")
    if bake:
        out.append(f"Baked maps ({bake['resolution']} x {bake['resolution']} px, "
                   f"edge source {bake['curvature_source']}):")
        for name, path in bake["files"].items():
            out.append(f"  {name:<10} {path}")
        uv = bake.get("uv") or {}
        if uv:
            how = f"created ({uv.get('method')})" if uv.get("created") else "existing"
            out.append(f"  UVs {how}: {uv['islands']} islands, {100 * uv['coverage']:.1f}% of the texture used, "
                       f"texel density p5/p95 {uv['texel_ratio_p5']:.2f} / {uv['texel_ratio_p95']:.2f}")
            q = uv.get("quality")
            if q:
                out.append(f"  UV quality (measured): {q['islands']} islands ({q['tiny_islands']} very small), "
                           f"seam length {q['seam_length_rel']:.1f} x diagonal, distortion p95 area "
                           f"{q['area_distortion_p95']:.2f} / angle {q['angular_distortion_p95']:.2f}, "
                           f"{q['flipped_triangles']} flipped, {q['overlap_texels']} overlapping texels, "
                           f"{100 * q['utilization']:.1f}% atlas used")
        if bake.get("curvature"):
            c = bake["curvature"]
            out.append(f"  Curvature: {c['mode'].lower()}, {c['edges_convex']} convex / {c['edges_concave']} "
                       f"concave edges, {c['edges_unreliable']} edges not evaluated (border, non-manifold, "
                       f"inconsistent orientation)")
        for w in bake.get("warnings", []):
            out.append(f"  WARNING: {w}")
        secs = ", ".join(f"{k} {v:.1f}s" for k, v in bake["seconds"].items())
        out.append(f"  Time: {secs}")
    if report.get("metrics"):
        out.append("Quality metrics (measured against the original):")
        out += _metrics_lines(report["metrics"])
    else:
        out.append("Quality metrics: not computed (validation disabled).")
    cands = report.get("candidates") or []
    if len(cands) > 1:
        out.append("Tried candidates:")
        for c in cands:
            state = "passed" if c.get("passed") else ("failed: " + "; ".join(c.get("failures") or []))
            out.append(f"  {c['triangles']:>7} triangles  {state}")
    comp = report.get("comparison")
    if comp:
        out.append(f"Comparison with Blender Decimate (Collapse) at {comp['decimate']['triangles']} triangles "
                   f"(ratio {comp['decimate_ratio']:.5f}):")
        out += comparison_lines(comp)
    out.append("")
    txt.write("\n".join(out) + "\n")
    return txt
