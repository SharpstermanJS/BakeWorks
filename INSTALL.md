# Installing BakeWorks v0.4.2 Beta

Requires Blender 5.0 or newer. Blender 5.2 is the primary development and testing version. Baking uses CPU Cycles and can take several minutes on complex assets.

1. Download `bakeworks-0.4.2.zip` from the release assets or the repository's `dist` folder. Keep it zipped.
2. In Blender, open **Edit > Preferences > Add-ons**.
3. Open the menu and choose **Install from Disk**. Select `bakeworks-0.4.2.zip` and enable BakeWorks.
4. When upgrading, fully close and restart Blender after installation to reload the registered operators and modules.
5. In the 3D Viewport, press **N** and open the **BakeWorks** tab.

Blender displays version **0.4.2**; the GitHub release is labeled **Beta**. GitHub's **Code > Download ZIP** is a source repository archive, not the installable extension ZIP.

## First bake

In Object Mode, select the asset geometry and floating decals, choose a writable output folder and resolution, then click **Bake**. Leave unrelated objects, cutters, lights, cameras and helpers unselected. BakeWorks creates a separate output asset with one atlas and material. Originals are hidden after success by default; Advanced provides a setting to keep them visible.

For **Bake to Target**, select the source geometry first, then select a separate target mesh last so it is active. The target needs a valid active UV atlas, or you can enable Generate target UVs. Review cage settings for closely spaced surfaces and deep undercuts.

For **Export GLB**, select an existing BakeWorks output mesh and choose a destination. Export does not rebake. GLB export currently omits glass-like transmission/translucency, so transmissive parts can import opaque. Emission is included. Alpha opacity and transmission are different; no automatic conversion is performed.

See the [README](README.md) for supported materials, normal conventions and limitations, and the [changelog](CHANGELOG.md) for this release's changes.

## Source installation

With Python 3.11 or newer, run `python build.py` from the repository root and install the ZIP generated in `dist`. The add-on's full GPL-3.0-or-later license is included in both the source tree and the installable ZIP.
