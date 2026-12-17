# Client mods

These are native adaptations of the second `mods_origin` snapshot. The nine
entries below can be enabled and disabled separately in **Mods**, subject to
the animation dependency. No Fabric runtime, source directory or network
download is needed to play. The [YSM and JEI guide](ysm-jei.md) covers the player wardrobe and recipe browser added after this snapshot. With YSM enabled, choose **Use base skin** in its wardrobe to use the 3D Skin Layers avatar.

| Mod (reference version) | How to use it | Scope in this engine |
| --- | --- | --- |
| AppleSkin 3.0.10 | The orange bar is food; the thin yellow bar is saturation. Hold food to preview the gain, then right-click to eat. | The original overlays vanilla hunger. This engine supplies a small saved food/saturation model with walking/sprinting exhaustion and fed health regeneration. Naturalist raw meat and fish work as food. No starvation damage. |
| Jade 26.4.2 | Aim at a block or nearby mob. | Top-center tooltip shows its name, coordinates/tool/mining progress or mob HP. Uses the same wall-obstructed entity pick as combat; skips ray sampling while the HUD is hidden. |
| Zoomify 2.17.2 | Hold **X**. Scroll to adjust; release to ease back. | Starts at 4×; each wheel event changes one 1.5× tier. Releasing resets the tier. Divides the sprint-adjusted FOV; the easing and mouse sensitivity are native. |
| Mouse Tweaks 2.32 | Drag with **right** to distribute one per slot or **left** to collect whole matching stacks that fit. Wheel **down** pushes out of the hovered stack; wheel **up** pulls matching items in. | Player inventory ↔ crafting inputs (2×2 or table). An empty hovered slot or a matching held stack does nothing. Pull searches from the end; push fills matches before empty slots. Craft results are excluded. |
| Continuity 3.0.1 | Place clear glass blocks next to each other. | The default clear-glass `method=ctm`, `connect=block`, 0–46 tile pack; all six face orientations and inner corners, including section boundaries. Not a general OptiFine parser or an emissive pass. Tiles/rule from PepperCode1's Continuity, LGPL-3.0-only; license in `mods/continuity/ASSET_LICENSE.txt`. |
| Iris 1.12.4 | In the **Original** visual style with shaders enabled, press **I** to cycle packs and return to the original lighting. `Amber` is included. | Local **directory** packs: `shaderpacks/NAME/shaders/gbuffers_terrain.{vsh,fsh}`. GLSL compatibility vertex/color/UV inputs and `texture`/`gtexture`, `worldTime`, `frameTimeCounter`, `rainStrength`, `skyLight`, `cameraPosition`, `viewWidth`, `viewHeight` uniforms. Local quoted includes are expanded. Single terrain pass, not general Iris deferred/composite/compute compatibility. A failed pack falls back to original lighting. |
| GeckoLib 5.6 alpha 1 | Library used by 3D Skin Layers. Declare `geckolib` as a dependency, then call `api.get_service('geckolib')(document, clip_name)`. | `clip.pose(seconds)` returns per-bone numeric XYZ rotation, scale and position. Supports linear, step and Catmull–Rom keys, pre/post values, looping, hold and one-shot playback. Does not evaluate Molang or audio keyframes. |
| 3D Skin Layers 1.12.0 | Press **F5** for third person. To use your own 64×64 RGBA skin, put it at `skins/player.png` or `skins/player_slim.png` and re-enable the mod. | Base player plus pixel-thick outer hat, jacket, sleeves and trousers; transparent pixels and internal walls are omitted. Shares baked geometry across frames. Uses bundled Steve by default and a numeric GeckoLib walk clip. Local player only. No upstream Java implementation or protective-licensed assets were copied. |
| Sound Physics Remastered 1.5.4 | Walk, place, or break a block. Look for directional captions at the lower right. | Silent model of distance falloff, intervening material transmission and short enclosure probes. Produces clear/muffled/echo captions; it never creates an audio device or decodes samples. |

## Optimization review and decisions

See the [bytecode-backed method audit](upstream-audit.md) for source references and remaining differences.

* **EntityCulling 1.12.3 — retain the current visibility path.** The source
  contains `CullTask`, `OcclusionCullingInstance`, section providers, ray caches
  and render/tick mixins. The Python engine already uses a spatial broadphase,
  frustum checks, then up to four scheduled occlusion proofs per pass. It hides
  an entity only behind a committed opaque voxel after confirmation and
  revalidates the blocker when the camera or bounds move. A second asynchronous
  tracer would need synchronized voxel snapshots. Visibility also isn't proof
  that an entity can skip a gameplay tick (e.g. a courier behind a wall).
  Decision: no additional tracer, tick suppression, or loadable optimization mod.
* **FerriteCore 9.0.0 — share immutable fluid values.** Its state-holder maps,
  voxel-shape equality/deduplication and palette mixins target Java data
  structures. Here `Cube` already uses slots and interactive block dictionaries
  are sparse. A concrete duplication remained: every natural water voxel
  allocated a separate frozen `FluidState`, though only 32 values exist. A
  `tracemalloc` comparison for a list of 65,536 source-water entries on the
  test machine used 6,332,648 bytes unshared vs. 562,520 shared (list included;
  not whole-world memory). The engine now shares the bounded state table;
  flowing water replaces individual entries. Mutable per-block state, mod
  metadata and inventories are never interned. No Fabric mixins are installed.

## Windowless verification

`python tests/strict_headless.py` runs the client integration tests and gameplay
replay with display/image/audio imports blocked. It checks CTM tile selection,
animation poses, skin geometry, shader source selection and render commands on
the CPU; it does not claim GPU driver or screenshot coverage.
