# BakeWorks v0.4.2 Beta

An update to the existing Bake and Bake to Target workflows, with corrected output normals and source sampling, plus GLB export of completed baked assets.

## Highlights

- Fixed the disabled Bake button.
- Bake now samples each output component from its corresponding evaluated source, preventing detail from bleeding between nearby objects.
- Preserved evaluated corner normals through transforms and merging. Bake to Target shares the normal checks while retaining multi-source projection, the target atlas and cage correspondence.
- Improved UV-edge recovery using actual source samples and compatible tangent frames.
- Added Export GLB for an existing baked output: one self-contained file with PBR textures, normals and tangents. DirectX maps are converted temporarily for glTF's OpenGL convention; originals remain unchanged.

## Install or update

Download **bakeworks-0.4.2.zip**, keep it zipped, and use **Edit > Preferences > Add-ons > Install from Disk**. Enable BakeWorks and fully restart Blender after upgrading. Open the BakeWorks tab in the 3D Viewport sidebar with **N**.

Blender displays version **0.4.2**. This release is a **Beta** for Blender 5.0+, with primary testing in Blender 5.2. Do not install GitHub's source archive in place of the extension ZIP.

## GLB transmission limitation

Export includes Base Color, Roughness, Metallic, Normal, Emission and AO. Glass-like transmission/translucency is currently omitted, so transmissive parts may import opaque. Emission is supported. Transmission and alpha opacity are different properties; BakeWorks does not convert transmission into an opacity mask. Export preserves the existing Blender asset and textures.

## Testing and limitations

The working build was exercised in Blender 5.0.1 and 5.2.0 LTS with actual bakes, masked decals, mixed custom normals, transformed components, cages, both normal conventions, cancellation, cleanup and native GLB export. Full asset and simplified-target tests completed in Blender 5.2 with no unresolved projection texels. Fine shader detail can still look grainier than the original at low atlas resolutions; complete material visual parity is not claimed.

Complex CPU bakes and edge recovery can take several minutes and require substantial memory. This release does not add a performance optimization pass or other new features beyond the tested build. Previous baked outputs still cannot be used as Bake sources for adding another decal.

The installable ZIP is preserved byte-for-byte from the tested build. Its SHA-256 is:

```text
1874b14172f6c668bd57ca047d57fd8b0a8d7e1f70dfbd20590e3b79cca2583c
```

Licensed under **GPL-3.0-or-later**, with the full license included. Private test scenes, commercial assets and development artifacts are excluded.
