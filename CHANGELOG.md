# Changelog

Versions 0.4.3–0.4.6 describe the local iterations combined in v0.4.6 Beta. They were not separate GitHub releases. The v0.4.2 and v0.3.2 release archives and tags remain unchanged.

## v0.4.6 Beta

### Fixed and added

- Validate selected underlying geometry for every disconnected decal piece. Parenting is optional; stale parent/Data Transfer hints are automatically reassigned when a unique host is found, with a message in Blender and the bake report.
- Support disconnected or mirrored pieces of one decal on different verified hosts while retaining the complete evaluated decal source and per-object compositing isolation.
- Check real retained decal alpha coverage before expensive normal/material passes. Missing/ambiguous hosts and zero coverage produce actionable errors instead of silently omitting decals. Cache and reuse the alpha pass; ordinary opaque assets add no decal passes or cache work.
- Add optional `bakeworks_receiver` for an explicit selected host, subject to geometric and coverage validation.
- Show compact failure summaries, with an independent Error Details accordion below Advanced and an Open Full Log button. Explanations and saved paths stay out of the main status. Details start collapsed, clear on a new bake and success, and handle missing logs without losing the explanation.
- Give geometry and target projection failures appropriate summaries while retaining per-object counts and technical diagnostics in the log. Material, file/texture, UV and decal errors use their own summaries.

### Preserved and limitations

- The final error/UI refinements change reporting and state only; bake thresholds and the worker success path are unchanged. They do not repair warped/non-planar surfaces or move all geometry validation before baking.
- Decal contact checks use bounded samples. Tiny contact areas or one connected decal spanning several hosts may require preparation, splitting or explicit assignment.
- Retain source mesh/material/hierarchy preservation, original shading normals, existing atlas/PBR workflow, GLB material modes and Bake to Target projection/cages.

## v0.4.5 — local iteration

- Add Advanced > Export Options > Material Handling below Bake to Target settings, using the existing Export GLB button.
- Default Single Material exports one material slot/Texture Set, disabling optical transmission only on the temporary export copy. Coverage opacity is independent and retained; supported base PBR, emission and coat properties remain.
- Preserve Transmission keeps the v0.4.4 render-class/scalar-IOR material splitting with shared atlas images.
- Both modes share geometry and UVs, need no rebake, and leave the Blender output and texture data unchanged. Report scalar-IOR fallback for nonuniform/unproved IOR maps, export-only opaque transmission, geometric AO and importer differences explicitly.
- Verify one Painter Texture Set in Single Material mode and the existing Unreal-compatible opaque/transmission split in Preserve Transmission. Import success does not certify identical advanced-lobe rendering.

## v0.4.4 — local iteration

- Extend evaluated Principled material support for coat weight/roughness, transmission, IOR, specular parameters and applicable coat tint/IOR and diffuse-roughness data, retaining maps or constants as needed.
- Bake a separate coat normal only when the base and coat fields cannot share one; preserve emission and alpha-aware decal normal/material compositing. Skip unused optional maps/passes and use proven constant-channel fills.
- Keep one Blender mesh, material and atlas. In GLB, share atlas textures across only the material slots needed for opaque/transmissive classes or scalar IOR regions.
- Retain transmission separately from coverage opacity. Fade geometric AO contribution with transmission in Blender and transmission-preserving export; keep the original AO image, unlit base color and HDR emission.
- Export supported glTF coat/transmission/IOR/specular/volume/emissive-strength features, with explicit format/importer approximation reports. Glass thickness is an estimate, not a lossless volume bake.
- Recover up to sixteen small regular-Bake projection gaps from real samples in the same UV footprint/shading chart and matching source. Unsupported gaps remain errors; Bake to Target retains its recovery restrictions.
- Keep native Cycles normal extraction. The experimental direct/neutral-normal shortcut was not proved equivalent and is not enabled.
- Validate the 13 evaluated materials in the mixed frosted-glass fixture, both bake workflows and optional-channel fixtures. Painter and Unreal standard PBR imports work, with the advanced coat/glass limitations documented below and in the README. No universal material-equivalence claim is made.

## v0.4.3 — local iteration

- Separate positive-area self-overlaps within projected regular-Bake UV charts before packing. Add UV seams as needed while retaining evaluated geometry, topology, normals and matching-source isolation.
- Copy evaluated floating-point corner normals exactly where Blender supports their representation, retaining the existing fallback and normal/tangent guards.
- Include UV self-overlap repair counts in bake reports. This is UV preparation, not physical repair of intersecting meshes.
- Clarify the existing explicit DECAL role for arrays wrapping multiple sides. Bake to Target retains its supplied atlas and high-to-low projection behavior.

## v0.4.2 Beta

### Added

- Export GLB for an existing BakeWorks output, using Blender's native glTF exporter with embedded PBR textures, normals and tangents. No rebake is required.
- Export-only material preparation with direct base color, separate occlusion, native channel packing, HDR emission handling, and temporary DirectX-to-OpenGL normal conversion based on explicit bake metadata.

### Fixed

- Bake button registration that could leave Bake disabled while Bake to Target remained available.
- Evaluated corner-normal preservation through output transforms, joining, triangulation and UV generation, including mixed custom-normal storage formats.
- Per-object base-channel sampling in Bake, preventing nearby selected components from replacing another component's material or normal detail.
- Shared output normal/tangent validation for Bake and Bake to Target. Target mode retains multi-source projection, target UVs and cage correspondence.
- Small UV-edge misses through compatible-chart vector transport and bounded rebaking of actual source samples. Recovery preserves the matching cage subset and reports unresolved misses.

### Preserved behavior

- One final normal map with alpha-aware floating decal compositing.
- Evaluated source geometry, original source/target preservation, progress, cancellation, cleanup, and verified output publication.
- Existing padding controls, normal conventions and Blender AO preview.

### Known limitations

- GLB export omits transmission/translucency and optional Blender material lobes outside its six-map PBR model. Transmissive parts can import opaque; emission is included. Transmission is not converted into alpha opacity.
- Fine shader detail can remain visibly grainy at low atlas resolutions. Complete visual parity for arbitrary procedural materials is not certified.
- Arbitrary vector-only BSDF normal graphs are unverified; base normal extraction uses native Cycles normal baking with Normal Map/Bump nodes.
- CPU baking and edge recovery can be slow and memory intensive. This release includes no performance optimization pass.
- Previous BakeWorks outputs cannot yet be used as Bake sources for adding another decal.

## v0.3.2 — previous release

The previous release remains unchanged. It provides selected-asset Bake, Bake to Target, target triangulation/cage support, masked decal compositing, padding controls and output publication.
