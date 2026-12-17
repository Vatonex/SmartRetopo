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
    # baking (phase 5)
    "bake_resolution": "Size of every baked texture in pixels",
    "bake_ao": "Ambient occlusion of the original, baked onto the result (Cycles)",
    "bake_curvature": "Curvature map: 0.5 grey = flat, brighter = convex edges, darker = concave edges",
    "bake_edge_wear": ("Mask for worn, highlighted edges in Unreal (white = edge). Use it to lighten or tint "
                       "convex edges of the single-colour figure in the material"),
    "bake_edge_highlight": ("Second, finer edge mask: only very sharp convex edges and pointed tips, thin and "
                            "crisp. The look material makes these places glossy and glowing (emission); in Unreal "
                            "drive Emissive and Roughness with it"),
    "tab_highlight": "Edge highlight mask settings (sharp edges and tips that glow)",
    "hl_edge_angle": "Only convex edges at least this sharp get a highlight line (full strength 20 degrees above)",
    "hl_tip_angle": ("Pointed tips are where glints start (no dots are drawn): angle deficit at the vertex "
                     "(360 degrees minus the sum of its corner angles; a cube corner has 90, thin spikes 150 and more)"),
    "hl_opacity": "Maximum value of the highlight mask (0.6 = the brightest highlight is 60 %)",
    "wear_corner_dots": "Bright dots where three or more edges meet (the look until 0.16); off = clean lines only",
    "hl_width": "Half width of the highlight lines in percent of the model size (thinner than edge wear)",
    "hl_length": ("Glint length: the highlight only shines near the ends, corners and tips of a sharp edge chain "
                  "and fades out along the edge after this distance (percent of the model size); 0 = whole edge"),
    "hl_min_length": "Drops connected chains of sharp edges shorter than this (percent of the model size)",
    "hl_variation": "0 = clean, even lines; higher values let thickness and opacity vary like edge wear",
    "hl_glow": "Emission strength of the highlights in the look material (preview in Blender; not baked)",
    "bake_antialiasing": ("Samples per texel side for edge wear, edge highlight and the legacy curvature "
                          "(2 = 4 samples per texel): smooth, clean lines and island borders, and the wear noise is kept "
                          "coarser than 4 texels so lines do not turn into striped zippers. 1 = one sample, no "
                          "limit (until 0.16, faster). Capped so that the internal size stays at most 4096 px"),
    "bake_padding": ("How far the colours of every UV island are extended into the empty texels around it "
                     "(pixels at the bake resolution). A wide padding stops dark or ragged seams when Blender "
                     "or Unreal shows the texture smaller (mipmaps). Until 0.16: 2 px at 1024, 4 px at 2048"),
    "bake_map_tab": "Which map's settings are shown below",
    "tab_ao": "Ambient occlusion settings",
    "tab_curvature": "Curvature map settings",
    "tab_edge_wear": "Edge wear mask settings",
    "tab_uv": "UV settings (used when UVs are created)",
    "live_resolution": ("Resolution of the live preview. Widths are given in model size, so lines look as in the "
                        "final bake, only less sharp; larger sizes take longer"),
    "live_display": "How the live preview is shown on the result",
    "live_display_material": ("The whole look: a base colour with convex / concave curvature, edge wear and AO, "
                              "palette from one colour family (New Palette picks another)"),
    "live_display_map": "Only the map itself as grey values",
    "live_curv_view": "Which part of the curvature map the live preview shows (Map Only)",
    "curvature_mode": ("How the curvature map is computed. Legacy = the map until 0.12 (soft bands on result "
                       "edges). The new modes compute a signed curvature of the result's geometry: 0.5 grey = "
                       "flat, white = convex, black = concave, 16-bit, the same angle gives the same grey on "
                       "every model"),
    "curv_legacy": "The curvature map as until 0.12 (unchanged)",
    "curv_signed": "Edge lines plus the larger bends of the surface (narrow and wide kernel)",
    "curv_sharp": "Only the geometric edges, as narrow, clearly defined lines (for angular low-poly figures)",
    "curv_broad": "Only the larger bends: wide, smooth transitions; small facet edges cancel out",
    "curv_convex_strength": "Multiplier for convex (bright) curvature",
    "curv_concave_strength": "Multiplier for concave (dark) curvature",
    "curv_radius": "Width of the wide kernel (Broad and Signed) in percent of the model size",
    "curv_edge_width": "Width of the edge lines (Sharp and Signed) in percent of the model size; independent of the texture resolution",
    "curv_min_angle": "Edges flatter than this angle are ignored (coplanar triangle edges, noise)",
    "curv_micro_filter": "Drops connected chains of same-sign edges shorter than this (percent of the model size): tiny facets",
    "curv_contrast": "An edge of 90 degrees / contrast reaches full white or black",
    "curv_falloff": "Shape of the edge lines: 1 = soft Gaussian, 0 = crisp transition",
    "curv_smoothing": "Smooths the edge angles along their chains (evens out irregular AI facets); 0 = off",
    "curv_preview": "Show the baked maps on the result: separate curvature views or a material as intended for Unreal",
    "curv_preview_off": "The bake material (as after baking)",
    "curv_preview_signed": "The signed curvature map as grey",
    "curv_preview_convex": "Convex part: max(0, 2 x curvature - 1)",
    "curv_preview_concave": "Concave part: max(0, 1 - 2 x curvature)",
    "curv_preview_material": ("Single base colour x AO, convex curvature lightens, concave curvature darkens, "
                              "edge wear brightens the edges. Curvature is never used as a normal"),
    "curvature_source": "Where curvature and edge wear come from",
    "curvature_low": ("The sharp edges of the optimized mesh itself: crisp lines exactly on the edges that a "
                      "flat-shaded figure shows in Unreal (recommended)"),
    "curvature_high": ("Multi-scale curvature of the original surface, baked with Cycles. Shows broad convex "
                       "areas; on noisy AI meshes this is blotchy rather than a clean edge line"),
    "wear_edge_angle": ("Result Edges: edges whose faces meet at less than this angle get no line. Worn: lines "
                        "fade in from here and reach full strength at 70 degrees, like Blender's cavity shading "
                        "(Soft: full strength 30 degrees above; until 0.10 the default was 40 degrees)"),
    "wear_width": ("Result Edges: half width of the edge line in percent of the model size (Worn: the widest "
                   "parts; until 0.10 the Soft default was 0.6)"),
    "wear_style": "Look of the edge wear mask",
    "wear_worn": ("Crisp lines whose thickness and opacity change along the edge, with chipped gaps: "
                  "worn, hand-painted look (default)"),
    "wear_soft": "Smooth band that fades out from the edge (the look until version 0.10)",
    "wear_variation": "Worn: how much thickness, opacity and gaps vary (0 = even, clean lines)",
    "bake_ray_distance": ("How far (percent of the model size) the bake looks outward and inward from the result "
                          "to find the original surface. Raise it if parts of the maps stay empty"),
    "ao_distance": ("Ambient occlusion search distance, in percent of the model size (until 0.11: 20 %). "
                    "Larger = deeper, broader shadows"),
    "ao_source": "Which surface the ambient occlusion comes from",
    "ao_result": ("The optimised mesh itself: shadows follow its facets and the gaps between plates, "
                  "clean and matching the low-poly look (default)"),
    "ao_original": "The high-poly original, baked onto the result (until 0.11): also small rounded details",
    "ao_smoothing": ("Removes sampling noise from the AO: blur radius in texels (at 1024 px, scaled with the "
                     "texture size), only inside UV islands. 0 = off"),
    "ao_samples": "Cycles samples for the AO bake (more = less noise, slower; until 0.11: 64)",
    "uv_method": "How UV coordinates are created when the result has none (or Recreate UVs is on)",
    "uv_charts": ("Splits the result into nearly flat, disc-shaped charts, unwraps them conformally and packs "
                  "them. About 40% fewer islands and seams than Smart UV Project, but slightly less texture "
                  "space used and a few overlapping triangles (under 1%)"),
    "uv_xatlas_opt": ("xatlas charts, then small islands and bad seams are merged and unwrapped again with "
                      "Blender's Minimum Stretch; every merged island is checked (no overlap, no flipped "
                      "triangle, distortion below the limit). Geometry only, no segments"),
    "uv_component": ("Like Optimized xatlas, but seams prefer concave creases, part (segment) borders and "
                     "hardly visible places (measured with rays from many directions). Segment borders are a "
                     "preference, not a forced cut. Closed rings such as arms get one seam on the hidden side"),
    "uv_preset": "Starting values for the settings below (Optimized xatlas and Component-aware Unwrap)",
    "uv_preset_precise": "Low distortion, more islands allowed",
    "uv_preset_balanced": "Balance between island count and distortion",
    "uv_preset_large": "Few large islands and few seams, moderate distortion allowed (for single-colour figures)",
    "uv_island_size": "Largest share of the surface a single UV island may cover",
    "uv_island_small": "Up to 4 % of the surface per island",
    "uv_island_medium": "Up to 15 % of the surface per island",
    "uv_island_large": "No limit",
    "uv_seam_minimization": ("0 = only merge small islands; 1 = remove every seam that is not at a good place "
                             "(concave crease, part border, hidden), as far as the distortion limit allows"),
    "uv_max_distortion": ("Largest allowed distortion per island (95th percentile of area and angle "
                          "distortion, 1.0 = none). Merges above it are rejected"),
    "uv_segment_influence": "How strongly part (segment) borders are preferred as seam places (0 = ignored)",
    "uv_hidden_preference": "How strongly hardly visible edges are preferred as seam places (0 = ignored)",
    "uv_merge_small": "Always try to merge islands smaller than 0.2 % of the surface into a neighbour",
    "uv_uniform_texel": "Scale all islands to the same texel density before packing",
    "uv_padding": "Space between islands in pixels at the bake resolution (Optimized xatlas, Component-aware)",
    "uv_smart": "Blender's Smart UV Project followed by island packing",
    "uv_xatlas": ("xatlas (MIT, bundled): about half as many islands and seams as Smart UV Project, even texel "
                  "density, no overlapping triangles (recommended)"),
    "wear_min_length": ("Result Edges: connected edge chains shorter than this (percent of the model size) get no "
                        "wear. Removes scattered dashes from small noisy creases"),
    "uv_segment_seams": "xatlas only: cut UV seams along the detected model parts (SR_Segment, computed automatically if missing) so parts like breastplate, cape or boots get their own UV islands and seams fall into creases between parts",
    "recreate_uvs": "Create new UVs even if the result already has a UV map",
    "bake_output_dir": ("Folder for the PNG files. '//' means next to the .blend file (save the file first) "
                        "- or choose an absolute folder"),
    # segments
    "segment_count": "Number of segments the automatic segmentation aims for",
    "segment_detail": "0 = a few large parts, 1 = many small parts (scale of the first over-segmentation)",
    "segment_multiview": ("Also segment 16 ray-cast images of the model (depth jumps and creases in 2D) and project "
                          "the image regions back onto the faces as an extra boundary hint. Adds about 0.5 s. "
                          "Measured on the test figure: no clear improvement, so it is off by default"),
    "use_segments": ("Use the object's segments in Optimize Mesh: protected segments and detail factors, "
                     "a minimum per segment, no pinching at segment borders"),
    "segment_balance": ("Smart Reduction: a second pass gives segments with a larger measured deviation more "
                        "triangles and accurate segments fewer. Takes about twice as long"),
    "segment_name": "Name of the segment",
    "segment_kind": "Kind of part. Suggested from the shape; it is only a label and can be changed",
    "segment_protected": "Keep this segment more detailed (more triangles, less stylization)",
    "segment_detail_factor": "Scales the importance map inside this segment: 0 = reduce freely, 2 = keep more detail",
    "segment_stylize_factor": "Stylized Low Poly: 0 = leave this segment unstylized, 2 = twice as strong",
    "segment_min_tris": "Minimum triangles for this segment in the result (0 = automatic)",
    "segment_max_deviation": ("Maximum 95th-percentile deviation of this segment (percent of the model size). "
                              "Exceeding it gives a warning"),
}


def tip(key):
    return TIPS.get(key, "")
