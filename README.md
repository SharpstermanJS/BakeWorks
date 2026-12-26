# BakeWorks v0.4.6 Beta

BakeWorks is an independent Blender add-on for turning game assets into a mesh with one UV atlas, one material, and a unified set of PBR textures.

Bake procedural materials, triplanar textures, UV-mapped trims, floating masked decals, and evaluated modifier geometry together. Use **Bake** to create an atlas for the selected asset, or **Bake to Target** to project its detail onto a separate mesh.

**[Download the installable ZIP](dist/bakeworks-0.4.6.zip)** · [Installation](INSTALL.md) · [Changelog](CHANGELOG.md) · [Release notes](RELEASE_NOTES.md)

This Beta combines the changes made since v0.4.2. Blender displays the numeric add-on version **0.4.6**; the Beta label belongs to the release documentation. Requires Blender 5.0 or newer, with primary development and testing in Blender 5.2.

Since v0.4.2: regular-Bake UV overlap separation, broader Principled material support, configurable GLB transmission handling, geometrically validated decal receivers, and compact errors with expandable details and a full-log button.

Baking uses CPU Cycles. Complex assets can take several minutes and require substantial memory. This Beta is not a guarantee of lossless material reproduction or identical rendering in every importer.

## Features

- Automatic UV generation and packing for selected assets.
- Projection onto an existing target UV atlas, with optional custom cage support.
- Base color, roughness, metallic, normal, emission, and ambient occlusion maps.
- Feature-aware coat weight/roughness, transmission, IOR, specular tint and independent coat normals. Unused optional maps and passes are skipped; uniform optional values remain material constants.
- Masked decals composited into the underlying material and base normal map, with a separate coat-normal atlas only when required.
- Evaluated geometry captured at the current frame, including modifiers and generated cable geometry.
- Separate baked outputs, progress reporting, and cancellation. Original geometry and materials are preserved.
- Self-contained GLB export using Blender's native glTF exporter, with explicit material-handling modes and compatibility reports.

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

Bake separates self-overlapping projected UV triangles before packing, preserving the evaluated geometry and corner normals. This can add UV seams around tightly intersecting bevels; it does not repair intersecting source geometry. Evaluated normals are copied exactly into component receivers where supported to retain the final tangent basis.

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
2. Optionally choose **Advanced > Export Options > Material Handling**. The default is **Single Material**.
3. Click **Export GLB** in the BakeWorks panel.
4. Choose a destination and save the `.glb` file.

The file contains the evaluated mesh, existing atlas, normals, tangents, and embedded PBR textures. Export does not bake again or change the original mesh, material, or images. Other selected objects are excluded. Cancellation or failure preserves the existing asset and any previous destination file.

The export uses glTF metal/rough PBR with optional `KHR_materials_clearcoat`, `KHR_materials_transmission`, `KHR_materials_ior`, `KHR_materials_specular`, volume thickness and emissive-strength extensions. Transmission is independent of alpha/opacity. AO remains separate from albedo; compatible maps are packed into occlusion/roughness/metallic channels.

The Blender output retains one combined mesh, one material and one UV atlas. **Material Handling** changes only the temporary GLB export material. Switching modes does not rebake or change geometry, UVs, the baked material or texture files.

- **Single Material** (default): exactly one material slot and one Painter Texture Set. Optical transmission is disabled for this export, so glass becomes an opaque PBR surface while retaining base color, roughness, normals, emission, coat and other supported properties. Coverage alpha remains independent and unchanged; genuine cutout/alpha transparency is retained. Geometric AO is used for the opaque export. A map-driven IOR that cannot be proved uniform uses IOR 1.5, with an explicit report note, because glTF has one scalar IOR per material.
- **Preserve Transmission**: the v0.4.4 behavior. Retain optical transmission, splitting slots only for opaque/transmissive render classes or distinct scalar IOR regions, with shared atlas images and UVs. A mixed opaque/Frosted Glass asset normally has two slots; ordinary opaque assets keep one. This retains the existing Unreal Interchange workflow and its documented coated-glass limitations.

Both modes keep the same geometry, UV layout and normals. Native glTF packing can produce tiny tangent rounding differences at merged material boundaries. A separate coat-normal image is generated only when coat and base shading need different normals; otherwise the existing normal image is shared.

Export writes a neighboring `.bakeworks.json` report and embeds the same report in the GLB. It explicitly lists format and importer differences. Blender Diffuse Roughness, Coat Tint and Coat IOR have no exact glTF equivalent. In Preserve Transmission mode, spatially varying IOR inside a face cannot be exported faithfully and produces an actionable error; its Blender map is retained. Single Material reports its scalar-IOR approximation instead of adding slots. In Preserve Transmission mode, solid glass thickness is estimated by normal-direction rays on connected shells for glTF refraction and is an approximation, especially on open or intersecting shells. Single Material skips transmission and volume export. glTF specular intensity has a physical upper limit; higher Blender values may be clamped during export. Original Blender maps and material values remain available.

DirectX normal maps are converted to OpenGL on a temporary copy using the baked normal-convention metadata. Missing maps or metadata produce an error. HDR emission is encoded as an sRGB PNG with a glTF emissive-strength factor, preserving intensities above 1 without embedding an EXR.

Import the GLB into Unreal's Content Browser with its glTF/Interchange importer. Mesh, material and texture assets are created and connected automatically. Unreal 5.7's stock legacy importer chooses Transmission over ClearCoat when both are present; that glass coating requires a layered/Substrate material for equivalent rendering. Its transmission material also does not automatically bind emissive input. The GLB retains both features, and the export report calls out the combined-lobe limitation. Different renderers may display frosting/refraction differently.

Substance 3D Painter accepts GLB as a project mesh and creates a texture set per exported material slot. Use Single Material for exactly one Texture Set, including mixed opaque/glass assets. The tested Painter 12.2.1 importer automatically creates fill layers for standard PBR maps, but omits coat, transmission and IOR channels. Configure those shader channels explicitly using the retained maps and constants; do not replace transmission with opacity. Importer acceptance does not establish equivalent glass rendering. The UV atlas and image data stay shared in the GLB. Keep the baked output's geometry and UVs unchanged after baking for matching normal-map detail. Large exports can take several seconds while Blender's native exporter runs.

## Settings and texture output

The defaults are **2048 x 2048**, **automatic padding**, and **OpenGL (+Y)** tangent-space normals.

Start with automatic padding. **Override padding** enables an exact pixel value for manual control. Automatic padding adapts to resolution and packing density; a manual value is never reduced automatically. Existing target UVs need adequate island gutters because they are not repacked unless **Generate target UVs** is enabled.

Advanced settings also provide sample count, AO application strength, normal orientation, and decal projection distance. Choose **DirectX (-Y)** if required by your engine; the Blender material decodes that convention automatically.

| Map | Format | Color space |
| --- | --- | --- |
| Base color | 16-bit PNG | sRGB |
| Roughness, metallic, AO, normal; optional coat/transmission/tint channels | 16-bit PNG | Non-Color |
| Optional IOR, coat IOR | EXR | Linear / Non-Color |
| Emission | EXR | Linear / Non-Color |

Base color is saved without lighting or AO. **Apply AO** controls AO multiplication in the Blender material. Its contribution fades out with transmission so geometric occlusion does not become glass absorption; the original geometric AO image is retained. Preserve Transmission uses the same transmission-aware AO contribution in GLB; Single Material uses geometric AO for its opaque surface. Emission uses EXR to preserve values above 1; convert it to your engine's supported texture format during import or asset preparation. Additional supported material inputs are retained as maps or constants when needed.

Each bake saves its textures, an `asset.blend` asset library, and a `bake_report.json` in a new output subfolder. Existing results are not overwritten. The default location is `BakeWorks` beside the saved scene, or `Documents/BakeWorks` for an unsaved scene. Generated textures are also packed into the baked asset.

OneDrive destinations are supported: baking happens in a local workspace before completed files are copied and verified in the output folder. If publication fails, the error identifies the retained local recovery folder.

## Working with decals

Include floating decals and their host surfaces in the source selection. Parenting is optional. BakeWorks detects planar materials with transparency and validates the underlying selected geometry for every disconnected decal piece. Stale parent or Data Transfer hints are corrected automatically when a single host is clear, with an informational message in Blender and the bake report. Transparent decal pixels preserve the material and normal detail underneath.

Receiver geometry is checked before atlas creation, and native alpha coverage is verified before the expensive normal/material passes. Missing or ambiguous receivers and zero retained coverage stop with an actionable error. Per-object isolation remains enabled. Decal alpha is cached temporarily for compositing, so validation does not add a second alpha pass. Assets without decals do not add receiver trees, alpha passes or cache files.

For explicit control, add these object custom properties:

- `bakeworks_role`: `AUTO`, `BASE`, or `DECAL`. Use `BASE` for a transparent plane that is itself the asset surface.
- `bakeworks_priority`: an integer controlling decal order. Decals are applied in ascending priority, then name; later decals cover earlier ones.
- `bakeworks_receiver`: optional exact name of a selected base object, for an explicit receiver when surfaces overlap or the geometric choice is ambiguous. The named host must still have geometric contact and retained projection coverage. Clear the property to return to automatic selection.

For a decal array that wraps around multiple sides, set `bakeworks_role` to `DECAL` on the array object. AUTO detection requires the evaluated object to be planar as a whole. Keep its receivers selected. Disconnected pieces can resolve to different hosts while retaining the same final atlas. If one connected decal spans several hosts, split it into separately assigned objects or explicitly choose the intended host. Hierarchy and Data Transfer targets are hints; they do not override geometric validation. Receiver sampling is bounded, so tiny contact areas may require explicit placement or preparation.

## Limitations

- This is a static-asset workflow. Arbitrary skin weights, vertex groups, and custom geometry attributes are not preserved on rebuilt triangulated outputs.
- Automatic UV overlap separation does not repair intersecting geometry or every non-planar face. Some beveled/twisted faces can still fail projection; try preparing or triangulating a duplicate. Errors identify the affected object under Error Details.
- Native normal projection can retain local normal outliers on some tightly packed cable or tie geometry. Inspect critical regions; a direct-normal shortcut was not proved equivalent and is not enabled.
- Materials must end in one directly connected Principled BSDF. Active subsurface, anisotropy, sheen, thin film, volumes, material-output displacement, and shader mixtures are unsupported. A uniform thin-wall setting is supported; mixed thin-wall/solid or spatially varying thin-wall settings require separate bakes and are rejected explicitly.
- Negative or zero source/target scale is unsupported. Repair scale on a duplicate before baking.
- Generated coordinates on modified source objects require stable explicit coordinates. From Instancer coordinates and Object Info Random also require preparation, as described by the error message.
- Base normal detail uses Cycles normal baking. Normal Map and Bump nodes are supported; arbitrary vector-only BSDF normal graphs are not verified.
- Very fine procedural and normal detail can change or become grainy at finite texture resolutions. Partial transparency is approximated through channel and normal-vector compositing. Material reproduction is not lossless.
- Bake to Target may require a custom cage or adjusted ray distances for closely spaced surfaces and deep undercuts. Thin or intersecting surfaces within one Bake source component may need preparation on a duplicate. Very small UV islands may require higher resolution.
- Previous BakeWorks outputs cannot currently be used as sources for another bake. To add a decal, return to the original asset and bake it with the new decal selected.

For blurry results, increase resolution or bake fewer components together. If an error names a material, UV problem, or missed projection, address that item before retrying. Failures show a short sidebar summary. Expand **Error Details** below **Advanced** for the affected object, explanation and suggested next steps. **Open Full Log** opens the saved technical log in its default application. Details start collapsed and clear when a new bake starts; texture-pixel counts and log paths stay out of the main status. Errors before a worker starts may have no full log, and a deleted log is reported without losing the explanation.

## Build from source

Use Python 3.11 or newer from the repository root:

```sh
python build.py
```

The standard-library build creates `dist/bakeworks-0.4.6.zip` from an explicit file list. Every file in `src/bakeworks` is preserved byte-for-byte from the manually tested ZIP. Repository-level documentation describes this Beta; the packaged README and runtime files remain exactly as tested. The source rebuild was verified against the tested ZIP. [Distribution checksums](dist/SHA256SUMS.txt) include the unchanged previous archives.

## Support

Report problems through [GitHub Issues](https://github.com/SharpstermanJS/BakeWorks/issues), including the Blender version, bake mode, resolution and steps to reproduce. Expand Error Details and use Open Full Log for diagnostics. Remove personal information from logs and share only assets you have permission to redistribute. No test scenes or commercial materials are bundled with this add-on.

## License

BakeWorks is licensed under [GPL-3.0-or-later](LICENSE).
