"""Regression check of every existing automatic workflow.

Installs the built add-on ZIP like a user would, then runs the operators of
the automatic workflows on fixed input models with the add-on's default
settings and records fingerprints (SHA-256 of the result geometry, labels and
baked pixels) plus key measured values:

* default values of every setting and the presets,
* Analyze Mesh, Segment Mesh (incl. multi-view option),
* Optimize Mesh: Smart Reduction (with quality control), with segments,
  Rebuild Topology (triangles, joined quads), Stylized Low Poly, Preview,
* Compare With Original,
* Bake Detail Maps (UVs, normal, AO, curvature, edge wear),
* Export FBX (success and file size).

Usage:
    python scripts/regression_check.py record  <out.json> [--meshy]
    python scripts/regression_check.py compare <baseline.json> <out.json> [--meshy]

``--meshy`` adds the Dorfwachen-Hauptmann FBX from the repository root (slow).
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import bpy  # noqa: E402
import numpy as np  # noqa: E402

import models  # noqa: E402


def sha(arr):
    a = np.ascontiguousarray(arr)
    return hashlib.sha256(a.tobytes() + str(a.dtype).encode() + str(a.shape).encode()).hexdigest()[:16]


def mesh_fp(obj):
    me = obj.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    lt = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    out = {"verts": len(me.vertices), "faces": len(me.polygons), "geometry": sha(co) + sha(lv) + sha(lt)}
    for name in ("SR_Segment", "SR_Facet"):
        a = me.attributes.get(name)
        if a is not None:
            v = np.empty(len(me.polygons), dtype=np.int32)
            a.data.foreach_get("value", v)
            out[name] = sha(v)
    vg = obj.vertex_groups.get("SR_Importance")
    if vg is not None:
        w = np.array([next((g.weight for g in v.groups if g.group == vg.index), 0.0) for v in me.vertices],
                     dtype=np.float32)
        out["importance"] = sha(w)
    if me.uv_layers:
        uv = np.empty(len(me.loops) * 2, dtype=np.float32)
        me.uv_layers.active.data.foreach_get("uv", uv)
        out["uv"] = sha(uv)
    return out


def report_values(obj):
    rep = json.loads(obj.get("smart_retopo_report", "{}") or "{}")
    keep = {}
    for k in ("output_triangles", "target_triangles", "reached_target", "validated", "warnings"):
        if k in rep:
            keep[k] = rep[k]
    m = rep.get("metrics") or {}
    for k in ("silhouette_iou_min", "chamfer_pct", "hausdorff_pct", "p95_distance_pct", "nonmanifold_edges",
              "lost_islands"):
        if k in m:
            keep["m_" + k] = round(float(m[k]), 6)
    if rep.get("candidates"):
        keep["candidates"] = [(c["target"], c["triangles"], c["passed"]) for c in rep["candidates"]]
    if rep.get("segments"):
        keep["segments"] = [(r["budget"], r["triangles"], round(r["p95_deviation_pct"] or 0, 6))
                            for r in rep["segments"]["segments"]]
    if rep.get("stylization"):
        keep["flat_facets"] = rep["stylization"].get("flat_facets")
    if rep.get("rebuild"):
        keep["rebuild_quality"] = round(rep["rebuild"].get("triangle_quality_mean", 0), 6)
    if rep.get("comparison"):
        c = rep["comparison"]
        keep["cmp_sr_chamfer"] = round(c["smart_retopo"]["chamfer_pct"], 6)
        keep["cmp_dec_chamfer"] = round(c["decimate"]["chamfer_pct"], 6)
    return keep


def install_addon():
    zpath = subprocess.check_output([sys.executable, os.path.join(ROOT, "scripts", "build_zip.py")],
                                    text=True).strip().splitlines()[-1]
    repos = bpy.context.preferences.extensions.repos
    mod = next((r.module for r in repos if r.module == "user_default"), None)
    if mod is None:
        mod = repos.new(name="User Default", module="user_default").module
    assert "FINISHED" in bpy.ops.extensions.package_install_files(filepath=zpath, repo=mod, enable_on_install=True)
    return mod


def defaults_fp():
    s = bpy.context.scene.smart_retopo
    out = {}
    for p in s.bl_rna.properties:
        if p.identifier in ("rna_type", "name"):
            continue
        v = getattr(s, p.identifier)
        try:
            v = list(v)
        except TypeError:
            pass
        out[p.identifier] = v if not isinstance(v, float) else round(v, 6)
    presets = os.path.join(ROOT, "smart_retopo", "presets", "presets.json")
    with open(presets, "rb") as fh:
        out["presets.json"] = hashlib.sha256(fh.read()).hexdigest()[:16]
    return out


def reset_settings():
    s = bpy.context.scene.smart_retopo
    for p in s.bl_rna.properties:
        if p.identifier not in ("rna_type", "name") and not p.is_readonly:
            s.property_unset(p.identifier)


def run_case(name, build, results, tmp, quick):
    out = {}
    models.reset_scene()
    reset_settings()
    s = bpy.context.scene.smart_retopo
    if quick:   # keep synthetic cases fast: fewer, smaller validation views
        s.n_views = 12
        s.validation_resolution = 96
    src = build()
    src.name = name
    ctx = bpy.context

    def act(o):
        for x in ctx.selected_objects:
            x.select_set(False)
        ctx.view_layer.objects.active = o
        o.select_set(True)

    act(src)
    assert "FINISHED" in bpy.ops.smart_retopo.analyze()
    out["analyze"] = mesh_fp(src)
    assert "FINISHED" in bpy.ops.smart_retopo.segment()
    out["segment"] = mesh_fp(src)
    out["segment_items"] = [(it.name, it.kind, it.faces) for it in src.sr_segments]
    s.segment_multiview = True
    assert "FINISHED" in bpy.ops.smart_retopo.segment()
    out["segment_multiview"] = mesh_fp(src)
    s.segment_multiview = False
    assert "FINISHED" in bpy.ops.smart_retopo.segment()

    def optimize(tag, **props):
        for k, v in props.items():
            setattr(s, k, v)
        act(src)
        assert "FINISHED" in bpy.ops.smart_retopo.optimize()
        r = ctx.active_object
        out[tag] = mesh_fp(r)
        out[tag + "_report"] = report_values(r)
        return r

    s.use_segments = False
    res = optimize("smart")
    act(res)
    assert "FINISHED" in bpy.ops.smart_retopo.compare()
    out["compare"] = report_values(res)
    s.bake_resolution = "256"
    s.ao_samples = 16
    s.bake_output_dir = os.path.join(tmp, name)
    act(res)
    assert "FINISHED" in bpy.ops.smart_retopo.bake()
    rep = json.loads(res["smart_retopo_report"])["bake"]
    pix = {}
    for m, path in rep["files"].items():
        img = bpy.data.images.load(path)
        p = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(p)
        pix[m] = sha(np.round(p, 4))
        bpy.data.images.remove(img)
    out["bake"] = {"pixels": pix, "uv": {k: rep["uv"][k] for k in ("method", "islands", "coverage")},
                   "mesh": mesh_fp(res)}
    fbx = os.path.join(tmp, name + ".fbx")
    act(res)
    assert "FINISHED" in bpy.ops.smart_retopo.export_fbx(filepath=fbx)
    out["export_fbx_bytes"] = os.path.getsize(fbx) > 1000
    s.use_segments = True
    optimize("smart_segments")
    s.use_segments = False
    optimize("rebuild", mode="REBUILD_TOPOLOGY")
    optimize("rebuild_quads", mode="REBUILD_TOPOLOGY", topology="QUADS")
    s.topology = "TRIS"
    optimize("stylized", mode="STYLIZED_LOW_POLY")
    s.mode = "SMART_REDUCTION"
    act(src)
    assert "FINISHED" in bpy.ops.smart_retopo.optimize(preview=True)
    out["preview"] = mesh_fp(ctx.active_object)
    results[name] = out
    print(name, "done", flush=True)


def record(path, meshy):
    install_addon()
    results = {"defaults": defaults_fp()}
    with tempfile.TemporaryDirectory() as tmp:
        def cube():
            o = models.cube_sharp(cuts=24, noise=0.002)
            return o

        def creature():
            return models.ai_creature(voxel=0.03)

        bpy.context.scene.smart_retopo.target_tris = 600
        run_case("cube", lambda: _with_target(cube, 600), results, tmp, quick=True)
        run_case("creature", lambda: _with_target(creature, 1500), results, tmp, quick=True)
        if meshy:
            fbx = [f for f in sorted(os.listdir(ROOT)) if f.endswith(".fbx") and "hauptmann" in f]

            def hauptmann():
                bpy.ops.import_scene.fbx(filepath=os.path.join(ROOT, fbx[0]))
                o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
                bpy.context.scene.smart_retopo.target_tris = 5000
                return o

            run_case("hauptmann", hauptmann, results, tmp, quick=False)
    with open(path, "w") as fh:
        json.dump(results, fh, indent=1, sort_keys=True)
    return results


def _with_target(build, target):
    o = build()
    bpy.context.scene.smart_retopo.target_tris = target
    return o


def _diff(a, b, path=""):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}/{k}: new")
            elif k not in b:
                out.append(f"{path}/{k}: missing")
            else:
                out += _diff(a[k], b[k], f"{path}/{k}")
    elif a != b:
        out.append(f"{path}: {a!r} -> {b!r}")
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    meshy = "--meshy" in sys.argv
    if args[0] == "record":
        record(args[1], meshy)
    elif args[0] == "compare":
        with open(args[1]) as fh:
            base = json.load(fh)
        cur = json.loads(json.dumps(record(args[2], meshy), sort_keys=True))  # same types as the stored file
        diffs = _diff(base, cur)
        # new settings added by an extension are reported, but are not changes of existing ones
        print("REGRESSION RESULT:", "IDENTICAL" if not diffs else f"{len(diffs)} DIFFERENCE(S)")
        for d in diffs:
            print("  ", d)


if __name__ == "__main__":
    main()
