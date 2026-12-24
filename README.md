# BakeWorks v0.4.2 Beta

BakeWorks is an independent Blender add-on for turning game assets into a mesh with one UV atlas, one material, and a unified set of PBR textures.

Bake procedural materials, triplanar textures, UV-mapped trims, floating masked decals, and evaluated modifier geometry together. Use **Bake** to create an atlas for the selected asset, or **Bake to Target** to project its detail onto a separate mesh.

**[Download the installable ZIP](dist/bakeworks-0.4.2.zip)** · [Installation](INSTALL.md) · [Changelog](CHANGELOG.md)

This is the v0.4.2 Beta release. Blender displays the numeric add-on version **0.4.2**. Development and primary testing use Blender 5.2; controlled workflow tests also passed in Blender 5.0.

Baking runs on CPU. Complex materials, multiple components and edge recovery can take several minutes and require substantial memory.

## Features

- Automatic UV generation and packing for selected assets.
- Projection onto an existing target UV atlas, with optional custom cage support.
- Base color, roughness, metallic, normal, emission, and ambient occlusion maps.
- Masked decals composited into the underlying material, including one final tangent-space normal map.
- Evaluated geometry captured at the current frame, including modifiers and generated cable geometry.
- Separate baked outputs, progress reporting, and cancellation. Original geometry and materials are preserved.
- Self-contained GLB export of an existing baked asset using Blender's native glTF exporter.

## Requirements

**Blender 5.0 or newer.** Development and primary testing use Blender 5.2. Baking currently runs on CPU through Cycles.

BakeWorks does not require commercial add-ons at runtime. Source assets must already evaluate correctly in Blender. Material support and coordinate restrictions are listed below.

## Installation

1. Download the installable BakeWorks ZIP linked above. Keep it zipped.
2. Open Blender's **Edit > Preferences > Add-ons**.
3. Open the menu, choose **Install from Disk**, and select the ZIP.
4. Enable BakeWorks.
5. In the 3D Viewport, press **N** and open the **BakeWorks** tab.

GitHub's **Code > Download ZIP** contains the repository source; use the installable add-on ZIP for installation. When updating an existing installation, fully restart Blender after installing the new version.

## Bake an asset

1. In **Object Mode**, select the asset's mesh components, cables, and floating decals.
2. Choose a resolution and output folder in the BakeWorks panel.
3. Click **Bake**.

Select only the geometry that belongs in the finished asset. Leave Boolean cutters, helper objects, cameras, lights, and unrelated objects unselected. Referenced dependencies are captured as needed.

BakeWorks creates a separate mesh in a **BakeWorks Output** collection, generates a shared UV atlas, and connects the completed maps to one Principled BSDF material. It preserves the evaluated shape without automatically decimating the asset. Originals are hidden after success by default; disable **Hide originals after success** under Advanced to keep them visible.

Bake preserves evaluated shading normals and samples each component from its corresponding source, keeping nearby parts from replacing its material detail. All components share the finished atlas and material.

The panel shows the current stage and progress. Use **Cancel** or **Escape** to stop a running job.

## Bake to a target

1. Prepare a separate target mesh with an active, non-overlapping UV atlas inside one 0-1 tile.
2. Select the detailed source objects, including relevant decals and cables.
3. Select the target last so it is the **active object**.
4. Click **Bake to Target**.

The result is a separate copy of the evaluated target with the baked material applied. Its positions and existing UV layout are preserved. Projection transfers surface detail; it does not change the target silhouette to match the source.

Under **Advanced > Bake to Target**:

| Setting | Use |
| --- | --- |
| **Triangulate Output** | Enabled by default. Triangulates the output copy before baking and retains those exact triangles in the finished mesh. Supports valid convex, concave, and non-planar n-gons. |
| **Generate target UVs** | Creates a new atlas on the output copy instead of using the target's active UVs. |
| **Cage extrusion** | Controls the projection offset. Zero chooses an automatic distance. |
| **Maximum ray distance** | Limits the projection search distance. Zero chooses an automatic distance. |
| **Custom cage** | Uses a separate cage mesh with matching evaluated vertex order and face topology. Its copy receives the target's exact triangle splits. |

Triangulation preserves UV corner coordinates, smooth shading, sharp/seam edges, and evaluated corner normals. With triangulation disabled, valid triangles and quads remain intact; n-gons require triangulation before tangent calculation. Malformed geometry, degenerate faces, zero-area UVs, and overlapping UVs are rejected with an error. Even subpixel UV overlaps can prevent baking.

Export the baked output to retain the triangulation used for its normal map. Target and cage originals remain unchanged.

## Export a baked asset to GLB

1. In Object Mode, select a completed BakeWorks output mesh and make it active.
2. Click **Export GLB** in the BakeWorks panel.
3. Choose a destination and save the `.glb` file.

The file contains the evaluated mesh, existing atlas, normals, tangents, and embedded PBR textures. Export does not bake again or change the original mesh, material, or images. Other selected objects are excluded. Cancellation or failure preserves the existing asset and any previous destination file.

The export material uses Base Color, Roughness, Metallic, Normal, Emission, and AO in the standard metal/rough PBR model. AO is exported separately from base color, and Blender's exporter packs compatible maps into occlusion/roughness/metallic channels. Blender's existing AO preview is unchanged. Separate specular, diffuse-roughness and IOR lobes are outside this six-map export model.

**GLB transmission limitation:** glass-like transmission/translucency is currently omitted. Parts that rely on transmission may import as opaque in Unreal Engine or other applications. Emission is exported. Alpha opacity and physical transmission are separate properties; BakeWorks does not convert transmission into an opacity mask. The Blender material and its existing transmission maps remain unchanged by export.

DirectX normal maps are converted to OpenGL on a temporary copy using the baked normal-convention metadata. Missing maps or metadata produce an error. HDR emission is encoded as an sRGB PNG with a glTF emissive-strength factor, preserving intensities above 1 without embedding an EXR.

Import the GLB into Unreal's Content Browser with its glTF/Interchange importer. Mesh, material and texture assets are created and connected automatically; Unreal 5.7 import was tested. Keep the baked output's geometry and UVs unchanged after baking for matching normal-map detail. Large exports can take several seconds while Blender's native exporter runs.

## Settings and texture output

The defaults are **2048 x 2048**, **automatic padding**, and **OpenGL (+Y)** tangent-space normals.

Start with automatic padding. **Override padding** enables an exact pixel value for manual control. Automatic padding adapts to resolution and packing density; a manual value is never reduced automatically. Existing target UVs need adequate island gutters because they are not repacked unless **Generate target UVs** is enabled.

Advanced settings also provide sample count, AO application strength, normal orientation, and decal projection distance. Choose **DirectX (-Y)** if required by your engine; the Blender material decodes that convention automatically.

| Map | Format | Color space |
| --- | --- | --- |
| Base color | 16-bit PNG | sRGB |
| Roughness, metallic, AO, normal | 16-bit PNG | Non-Color |
| Emission | EXR | Linear / Non-Color |

Base color is saved without lighting or AO. **Apply AO** controls AO multiplication in the Blender material. Emission uses EXR to preserve values above 1; convert it to your engine's supported texture format during import or asset preparation. Additional supported material inputs are retained as maps or constants when needed.

Each bake saves its textures, an `asset.blend` asset library, and a `bake_report.json` in a new output subfolder. Existing results are not overwritten. The default location is `BakeWorks` beside the saved scene, or `Documents/BakeWorks` for an unsaved scene. Generated textures are also packed into the baked asset.

OneDrive destinations are supported: baking happens in a local workspace before completed files are copied and verified in the output folder. If publication fails, the error identifies the retained local recovery folder.

## Working with decals

Include floating decals in the source selection. BakeWorks detects planar materials with transparency and associates them with a selected parent, a Data Transfer target, or a nearby selected surface. Transparent decal pixels preserve the material and normal detail underneath.

For explicit control, add these object custom properties:

- `bakeworks_role`: `AUTO`, `BASE`, or `DECAL`. Use `BASE` for a transparent plane that is itself the asset surface.
- `bakeworks_priority`: an integer controlling decal order. Decals are applied in ascending priority, then name; later decals cover earlier ones.

## Limitations

- This is a static-asset workflow. Arbitrary skin weights, vertex groups, and custom geometry attributes are not preserved on rebuilt triangulated outputs.
- Materials must end in one directly connected Principled BSDF. Active coat, subsurface, anisotropy, sheen, thin film, thin-wall transmission, colored specular tint, volumes, material-output displacement, and shader mixtures are unsupported.
- Negative or zero source/target scale is unsupported. Repair scale on a duplicate before baking.
- Generated coordinates on modified source objects require stable explicit coordinates. From Instancer coordinates and Object Info Random also require preparation, as described by the error message.
- Base normal detail uses Cycles normal baking. Normal Map and Bump nodes are supported; arbitrary vector-only BSDF normal graphs are not verified.
- Very fine procedural and normal detail can change or become grainy at finite texture resolutions. Partial transparency is approximated through channel and normal-vector compositing. Material reproduction is not lossless.
- Bake to Target may require a custom cage or adjusted ray distances for closely spaced surfaces and deep undercuts. Thin or intersecting surfaces within one Bake source component may need preparation on a duplicate. Very small UV islands may require higher resolution.
- Previous BakeWorks outputs cannot currently be used as sources for another bake. To add a decal, return to the original asset and bake it with the new decal selected.

For blurry results, increase resolution or bake fewer components together. If an error names a material, UV problem, or missed projection, address that item before retrying. Errors include a log location for troubleshooting.

## Build from source

Use Python 3.11 or newer from the repository root:

```sh
python build.py
```

The build uses Python's standard library and creates `dist/bakeworks-0.4.2.zip` from the explicit add-on file list. The committed package source reproduces the preserved tested ZIP byte-for-byte. Blender supplies the runtime dependencies. The repository-level documentation describes this Beta; the packaged files remain exactly as tested.

## Support

Report problems through [GitHub Issues](https://github.com/SharpstermanJS/BakeWorks/issues) with your Blender version, bake mode, resolution, current stage and steps to reproduce. Remove personal information from logs and share only assets you have permission to redistribute.

## License

BakeWorks is licensed under [GPL-3.0-or-later](LICENSE).
