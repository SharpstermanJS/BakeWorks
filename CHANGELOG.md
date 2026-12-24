# Changelog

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
