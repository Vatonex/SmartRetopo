"""Tooltip texts for every user-facing parameter (single source of truth)."""

TIPS = {
    # mode
    "mode": "Optimization strategy",
    "mode_smart": "Feature-aware weighted QEM reduction: keeps silhouette, sharp edges and thin parts",
    "mode_rebuild": ("Builds a new, regular polygon structure: adaptive remeshing (denser where the importance "
                     "map and curvature need it), feature lines kept, vertices projected safely onto the original"),
    "quad_method": "How quads are made in Rebuild Topology (Smart Reduction / Stylized always join triangles)",
    "quad_join": "Pairs of triangles are joined into quads (quad-dominant, keeps the adaptive density)",
    "quad_quadriflow": ("Blender's built-in QuadriFlow: pure quads with even size and flow lines, projected onto the "
                        "original. Does not follow the importance map; needs a manifold start mesh"),
    "rebuild_adaptivity": ("Rebuild Topology: 0 = evenly sized triangles, 1 = much smaller triangles in important "
                           "and strongly curved regions"),
    "remesh_iterations": "Rebuild Topology: number of split / collapse / flip / relax / project rounds",
    "mode_stylized": ("Faceted low-poly look: removes small details, detects planar facets and makes them "
                      "flat, while keeping silhouette, creases and important regions"),
    "preset": "Starting values for typical board-game figures. Values can be changed and saved afterwards",
    # target
    "target_mode": "Define the goal as an absolute triangle count or as a percentage of the original",
    "target_tris": "Desired triangle count. This is a goal, not a guarantee: if reaching it would damage "
                   "the shape, SmartRetopo stops earlier or raises the count and tells you why",
    "target_percent": "Desired triangle count as a percentage of the original triangle count",
    "topology": "Output polygon type. Quads are created by joining suitable triangle pairs after reduction",
    "max_geometry_error": "Maximum estimated local shape error per collapse, in percent of the model's "
                          "bounding-box diagonal. 0 disables the limit",
    # protection
    "silhouette_protection": "How strongly geometry that forms the outline (seen from many directions) is kept",
    "sharp_edge_protection": "How strongly creases and hard edges are kept. Detected on noise-filtered normals, "
                             "so small AI artefacts are not treated as edges. Above 0.8, edges are additionally "
                             "pinned in place (good for weapons and props, can cost accuracy on organic figures)",
    "head_priority": "Extra detail for the top part of the figure (head, face, ears, helmet). A simple height-based "
                     "rule for upright figures, not a face detection. Set to 0 for objects that are not figures",
    "thin_protection": "How strongly thin parts (wings, blades, ears, capes) are kept from collapsing",
    "detail_preservation": "How strongly distinctive local shapes (tips, horns, noses, deep cavities) are kept",
    "island_protection": "Never delete separate mesh parts; every island keeps a minimum number of triangles",
    "boundary_protection": "How strongly open borders (holes, edges of single-sided surfaces) are kept",
    "use_manual_importance": "Use the painted 'SR_Importance' vertex group instead of recomputing it. "
                             "Run 'Analyze Mesh' first, then paint in Weight Paint mode",
    # stylization
    "surface_flattening": ("Stylized Low Poly: how far vertices may move to make facets exactly planar "
                           "(0 = barely, 1 = up to 1% of the model size). Important regions move less"),
    "facet_strength": ("Stylized Low Poly: size of the flat facets. Higher = fewer, larger planes "
                       "(about 2 triangles per facet at 0, about 10 at 1)"),
    "small_detail_removal": ("Stylized Low Poly: strength of the feature-preserving filter that removes "
                             "bumps, noise and cloth folds smaller than the Minimum Feature Size. Creases are kept"),
    "min_feature_size": "Structures smaller than this (percent of the bounding-box diagonal) count as noise "
                        "during edge and curvature analysis. Raise it for noisy AI meshes",
    "sharp_edge_threshold": "Angle (on noise-filtered normals) above which an edge counts as a sharp feature",
    # quality
    "use_validation": "Compare result and original from many orthographic views and on the surface; "
                      "raise the triangle count automatically if thresholds are missed",
    "n_views": "Number of orthographic view directions used for silhouette comparison (minimum 12)",
    "validation_resolution": "Pixel resolution of each comparison view. Higher is more precise but slower",
    "min_silhouette_similarity": "Minimum silhouette Intersection-over-Union (worst view) between result and original",
    "min_silhouette_similarity_stylized": ("Stylized Low Poly: minimum silhouette IoU (worst view). Lower than in "
                                           "Smart Reduction because faceting turns round outlines into straight "
                                           "edges on purpose; higher values add triangles and weaken the style"),
    "max_surface_deviation": "Maximum allowed surface distance (95th percentile, percent of bounding-box diagonal)",
    "max_iterations": "How many increasingly larger triangle counts may be tried if quality thresholds are missed",
    # output
    "shading": "Flat: every triangle shaded flat (faceted look). Smooth + Sharp: smooth shading with "
               "detected feature edges marked sharp",
    "use_modifiers": "Use the mesh with its modifiers applied (as shown in the viewport) as input",
    "hide_original": "Hide the original object after creating the result (it is never modified)",
    "keep_decimate_object": "Keep the Decimate comparison mesh as a separate object for visual comparison",
}


def tip(key):
    return TIPS.get(key, "")
