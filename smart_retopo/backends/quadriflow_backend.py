"""Quad remeshing with Blender's built-in QuadriFlow (``object.quadriflow_remesh``).

QuadriFlow (Huang et al., SGP 2018) ships with Blender since 2.81 (GPL).
It needs a manifold mesh with consistent normals; AI meshes are often
rejected, so SmartRetopo feeds it the Smart Reduction start mesh, which is
built from collapses only and is manifold if the input edges are. The
result is projected onto the original afterwards (``core.projection``).
QuadriFlow distributes quads uniformly; it does not follow the importance
map.
"""

from __future__ import annotations

import bpy
import numpy as np

from ..core.mesh_data import TriMesh
from . import blender_backend as bb


def quadriflow_remesher(tm: TriMesh, target_quads: int, seed: int = 0):
    """Return (verts (n, 3), polygons list) or raise RuntimeError."""
    me = bb.trimesh_to_mesh(tm, "SR_QuadriFlow_tmp")
    ob = bpy.data.objects.new("SR_QuadriFlow_tmp", me)
    scene = bpy.context.scene
    scene.collection.objects.link(ob)
    try:
        with bpy.context.temp_override(active_object=ob, object=ob, selected_objects=[ob],
                                       selected_editable_objects=[ob]):
            res = bpy.ops.object.quadriflow_remesh(
                target_faces=int(target_quads), use_preserve_sharp=True, use_preserve_boundary=True,
                use_mesh_symmetry=False, seed=int(seed))
        if "FINISHED" not in res:
            raise RuntimeError("QuadriFlow refused the mesh (it must be manifold with consistent normals). "
                               "Use 'Joined Triangles' as quad method.")
        out = ob.data
        n = len(out.vertices)
        co = np.empty(n * 3, dtype=np.float64)
        out.vertices.foreach_get("co", co)
        polys = [tuple(p.vertices) for p in out.polygons]
        if not polys:
            raise RuntimeError("QuadriFlow produced no faces.")
        return co.reshape(-1, 3), polys
    finally:
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        for m in {data, me}:
            if m is not None and m.users == 0:
                bpy.data.meshes.remove(m)
