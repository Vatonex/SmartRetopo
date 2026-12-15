"""Tests of the Stylized Low Poly pipeline on synthetic models (needs bpy)."""

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from conftest import load_core  # noqa: E402

load_core()
import models  # noqa: E402
from smart_retopo.backends import blender_backend as bb  # noqa: E402
from smart_retopo.core import mesh_analysis as ma  # noqa: E402
from smart_retopo.core import mesh_data as md  # noqa: E402
from smart_retopo.core import optimization_loop as ol  # noqa: E402
from smart_retopo.core import stylization as st  # noqa: E402
from smart_retopo.core import validation as va  # noqa: E402


def _tm(builder):
    models.reset_scene()
    o = builder()
    tm, _ = bb.mesh_to_trimesh(o)
    return tm


def _run(tm, target, stylize=True, **sty):
    s = ol.OptimizeSettings()
    s.simplify.target_tris = target
    s.quality.enabled = False
    if stylize:
        s.stylize = st.StylizeSettings(**sty)
    return ma.run(ol.optimize(tm, s))


def test_detail_filter_removes_noise_and_keeps_corners():
    tm = _tm(lambda: models.cube_sharp(noise=0.004))
    diag = tm.bbox_diagonal()
    v = st.remove_small_details(tm, 0.02 * diag, 1.0)
    out = md.TriMesh(v, tm.tris)
    # face normals become axis aligned (noise removed)
    dev_before = 1.0 - np.abs(tm.face_normals()).max(1)
    dev_after = 1.0 - np.abs(out.face_normals()).max(1)
    assert dev_after.mean() < 0.5 * dev_before.mean()
    # the cube does not shrink: the extreme corners stay within 1% of the diagonal
    assert np.abs(np.array(out.bbox()) - np.array(tm.bbox())).max() < 0.01 * diag


def test_vsa_finds_the_six_cube_sides():
    tm = _tm(models.cube_sharp)
    f = st.segment_facets(tm, 6, iterations=10)
    assert f.count == 6
    n = tm.face_normals()
    # every facet is one cube side: proxy normal axis aligned, faces agree
    assert (np.abs(f.normals).max(1) > 0.99).all()
    agree = (n * f.normals[f.labels]).sum(1)
    assert np.percentile(agree, 5) > 0.9


def test_every_island_gets_at_least_four_facets():
    tm = _tm(models.multi_island)
    f = st.segment_facets(tm, 8)
    _, _, tri_island = tm.islands()
    for il in np.unique(tri_island):
        assert len(np.unique(f.labels[tri_island == il])) >= 4


def test_stylized_sphere_has_planar_facets():
    tm = _tm(models.sphere)
    r = _run(tm, 600, facet_strength=0.8, surface_flattening=1.0)
    sr = _run(tm, r.mesh.n_tris, stylize=False)
    a = st.facet_statistics(r.mesh)
    b = st.facet_statistics(sr.mesh)
    # clearly more of the area lies in flat multi-triangle facets than with
    # plain reduction, and there are fewer distinct flat regions
    assert a["area_in_multi_triangle_facets"] > b["area_in_multi_triangle_facets"] + 0.2
    assert a["flat_facets"] < 0.8 * b["flat_facets"]
    assert r.stylization["flat_facets"] == a["flat_facets"]
    m = ma.run(va.compare(tm, r.mesh))
    assert m["silhouette_iou_min"] > 0.95
    assert m["degenerate_triangles"] == 0 and m["lost_islands"] == 0


def test_stylized_result_is_valid_on_difficult_inputs():
    for builder, target in ((models.organic, 1500), (models.multi_island, 900), (models.nonmanifold, 300),
                            (models.thin_plate, 400)):
        tm = _tm(builder)
        r = _run(tm, target)
        out = r.mesh
        assert out.n_tris <= max(target, 1) * 1.05 or not r.simplify.reached_target
        assert len(r.face_labels) == out.n_tris
        assert np.isfinite(out.verts).all()
        assert (out.face_areas() > 0).all(), builder.__name__
        m = ma.run(va.compare(tm, out))
        assert m["lost_islands"] == 0, builder.__name__
        assert m["nonmanifold_edges"] <= m["original_nonmanifold_edges"], builder.__name__
        assert m["silhouette_iou_min"] > 0.9, builder.__name__


def test_flatten_never_flips_faces():
    tm = _tm(models.organic)
    r = _run(tm, 800, stylize=False)
    low = r.mesh
    f = st.segment_facets(low, 120)
    x, lab = st.flatten_facets(low, f.labels, 0.05 * low.bbox_diagonal())
    out = md.TriMesh(x, low.tris)
    assert ((out.face_normals() * low.face_normals()).sum(1) > 0.2).all()
    assert len(lab) == low.n_tris
