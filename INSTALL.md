# Installing BakeWorks v0.4.6 Beta

Requires Blender 5.0 or newer. Primary testing uses Blender 5.2. Baking runs on CPU Cycles and can take several minutes on complex assets.

1. Download **[bakeworks-0.4.6.zip](dist/bakeworks-0.4.6.zip)** and keep it zipped. Use the installable ZIP, not GitHub's Code > Download ZIP source archive.
2. In Blender, open **Edit > Preferences > Add-ons**, open the menu, and choose **Install from Disk**.
3. Select `bakeworks-0.4.6.zip` and enable BakeWorks.
4. Fully close and restart Blender after an update so its registered operators and Python modules reload.
5. In the 3D Viewport, press **N** and open the **BakeWorks** tab. Blender displays version **0.4.6**; this release is labeled **Beta**.

Previous distribution ZIPs remain available. Existing baked outputs do not need to be rebaked just to change GLB material handling.

## Bake and Bake to Target

In Object Mode, select the asset geometry and floating decals, choose a writable output folder and resolution, then click **Bake**. Leave unrelated helpers, cutters, lights and cameras unselected. The output keeps one combined mesh, one material and one UV atlas. Original objects are preserved and hidden after success by default; Advanced can keep them visible.

For **Bake to Target**, select sources first, then select a separate target mesh last so it is active. Supply a valid target atlas or enable **Generate target UVs**. Review cage extrusion, maximum ray distance and any custom cage for closely spaced surfaces. The existing high-to-low projection workflow is retained.

Decals do not need to be parented to their host. Keep the intended receivers selected. BakeWorks checks each disconnected decal piece against the selected geometry and corrects stale hierarchy/normal-transfer hints when one host is clear. Missing, ambiguous or zero-coverage receivers stop with an explanation. The optional object custom property `bakeworks_receiver` names an explicit selected host; it must still pass contact and coverage checks. Use `bakeworks_role=DECAL` for non-planar wrapping arrays, or `BASE` for standalone transparent surfaces.

## Export GLB

Select a completed BakeWorks output and click **Export GLB**. Under **Advanced > Export Options > Material Handling**:

- **Single Material** is the default: one material slot and one Painter Texture Set. Optical transmission exports as opaque, while supported PBR properties and independent coverage alpha are retained.
- **Preserve Transmission** keeps optical transmission and splits material slots only for render class or constant-IOR regions, sharing the atlas and images.

Both modes use the same geometry and UV layout, require no rebake, and leave the original Blender mesh, material and textures unchanged. A neighboring `.bakeworks.json` report and embedded GLB report explain approximations and importer limitations. Small native-export tangent rounding differences can occur at material boundaries.

Painter automatically imports standard PBR maps but advanced coat/transmission/IOR channels need explicit setup. Unreal's stock coated-glass importer has documented coating and emission limitations. See the [README](README.md) before relying on cross-renderer appearance equivalence.

## Errors and logs

The sidebar shows a short summary. Expand **Error Details** below **Advanced** for the affected object, full explanation and next steps. **Open Full Log** opens the saved log in its default application. The section starts collapsed and clears when a new bake starts. A failure before worker startup may not have a full log; missing or deleted logs are handled without losing the explanation.

Geometry failures still require inspection; this Beta does not automatically flatten twisted faces or guarantee that every bevel can project successfully. Work on a duplicate if applying or adding triangulation/modifiers.

## Verify the download

Compare the SHA-256 against [dist/SHA256SUMS.txt](dist/SHA256SUMS.txt). The v0.4.6 installable ZIP is preserved byte-for-byte from the manually tested build; the repository source reproduces it. No private scenes, commercial asset files or development logs are included.

See the [README](README.md), [changelog](CHANGELOG.md) and [release notes](RELEASE_NOTES.md) for material support, output formats and known limits. Licensed under [GPL-3.0-or-later](LICENSE).
