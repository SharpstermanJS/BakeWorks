# BakeWorks v0.4.6 Beta

An update from v0.4.2 that broadens material baking, improves UV/decal handling, adds configurable GLB material handling, and makes failures easier to understand.

## Changes since v0.4.2

- **UV preparation:** regular Bake separates self-overlapping projected UV charts while preserving evaluated geometry and shading. This does not repair every intersecting bevel or warped face.
- **Broader materials:** retain supported coat, transmission, IOR, specular and other Principled inputs as maps or constants. Generate a separate coat normal only when needed, skip unused optional channels, and keep unlit base color and HDR emission.
- **GLB export options:** Single Material is the default and gives one material slot/one Painter Texture Set, treating optical transmission as opaque for export. Preserve Transmission retains supported transmission with only the required render-class/IOR splits. Both share the existing atlas, need no rebake, and leave the Blender asset and textures unchanged. Alpha opacity is not derived from transmission.
- **Decal receivers:** validate disconnected/mirrored decal pieces against selected host geometry, correct stale parent/Data Transfer hints automatically when a host is clear, and preserve isolation. No parenting requirement. Missing/ambiguous hosts or zero retained coverage stop with an explanation; optional `bakeworks_receiver` provides explicit assignment.
- **Clearer errors:** short sidebar summaries, expandable Error Details below Advanced, and Open Full Log. Detailed counts and file paths stay out of the main status; old error state clears when a new bake starts.
- **Preserved workflow:** one Blender output mesh/material/atlas, native Cycles normals, alpha-aware decals, both normal conventions, Bake to Target cages/projection, cancellation and source preservation. Proven small-gap recovery and constant/unused-channel handling remain in place.

## Install or update

Download **bakeworks-0.4.6.zip**, keep it zipped, and use **Edit > Preferences > Add-ons > Install from Disk**. Enable BakeWorks and fully restart Blender after updating. Press **N** in the 3D Viewport and open BakeWorks.

Requires Blender **5.0+**, with primary testing in **5.2**. Blender displays version **0.4.6**; this release is **Beta**. GitHub's source archive is not the installable extension ZIP. Existing baked outputs can switch GLB material modes without rebaking.

## Compatibility and known limits

- Baking uses CPU Cycles. Complex assets can take minutes and substantial memory. This release does not enable the experimental direct-normal shortcut or claim a general normal-pass speedup.
- Source materials must meet the documented evaluated Principled-graph requirements. Active subsurface, anisotropy, sheen, thin film, volume/displacement shaders and shader mixtures remain unsupported. Mixed thin-wall/solid settings and spatially varying IOR within a face have export restrictions.
- Single Material intentionally removes optical transmission/refraction in the GLB, retaining coverage alpha. A nonuniform/unproved map-driven IOR uses a reported IOR 1.5 approximation. Preserve Transmission retains its scalar-IOR regions and transmission-aware AO.
- Painter 12.2.1 imports standard PBR fill layers, but advanced coat/transmission/IOR channels need explicit shader/channel setup. Unreal 5.7.4's stock Interchange glass parent prioritizes transmission over coating and does not automatically bind glass emission. Equivalent combined-lobe rendering can require a custom layered/Substrate material.
- glTF cannot reproduce Blender Diffuse Roughness, Coat IOR or Coat Tint exactly. Specular intensity may clamp and glass thickness is estimated. Export reports list approximations; original Blender values/maps remain available.
- Native normal projection can retain local outliers on tightly packed cable/tie regions. Finite resolution filters procedural detail; alpha mixtures use channel/vector compositing. Neither successful baking nor GLB import certifies lossless visual equivalence. Tiny tangent-rounding differences can occur at exported material boundaries.
- UV repair and improved errors do not fix every warped face or intersecting bevel. Projection can still fail; inspect the named object and prepare/triangulate a duplicate when appropriate. Geometry failure thresholds and the high-to-low pipeline are unchanged by the error/UI work.
- Decal contact sampling is bounded. Tiny contacts, ambiguous overlapping hosts or a connected decal spanning multiple hosts may need preparation or explicit assignment. Previously baked outputs cannot yet be used as Bake sources to add another decal.

## Validation and package integrity

This ZIP is the exact manually tested v0.4.6 build. Earlier development checks covered Blender 5.0/5.2, acceptance bakes in both workflows, custom/weighted normals and hard edges, rotated UVs, procedural detail, materials/decals, cancellation and GLB modes. Native Painter and Unreal checks were performed during v0.4.4/v0.4.5 development; v0.4.6 used new-asset export smoke checks rather than repeating those imports. Later error/UI refinements were verified separately, including the actual geometry failure and log retention. Full acceptance bakes were not repeated solely for publication preparation.

Publication preparation verifies ZIP/source identity, numeric version, reproducible rebuilding, clean commit contents and privacy exclusions. No functional changes were introduced, and no private scenes, commercial asset files, credentials or development logs are included. Earlier releases remain unchanged.

SHA-256 of `bakeworks-0.4.6.zip`:

```text
7976ebef9a843a3ff5f3a5fcb9d97952093abc9d54cfdb57927ab478d7020bc9
```

See [installation](INSTALL.md), [README](README.md), [changelog](CHANGELOG.md) and [distribution checksums](dist/SHA256SUMS.txt). Licensed under **GPL-3.0-or-later**, with the full license included.
