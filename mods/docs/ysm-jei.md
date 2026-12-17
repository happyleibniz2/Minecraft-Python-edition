# Yes Steve Model and Just Enough Items

Both are native client mods in the **Mods** menu. YSM requires the bundled GeckoLib animation sampler. JEI works independently and reads the running game's registries. No Java installation or network connection is needed to play.

## Wear a YSM model

1. In a world, press **Y** to open the wardrobe. Use **↑ / ↓** for the model and **T** for its texture.
2. Press **Enter** to wear it. Press **F5** for third person; press F5 again for the front view. **Esc** cancels an unconfirmed selection.
3. Choose **Use base skin** to release the player render pass to 3D Skin Layers, if enabled. The model and texture selection is saved per world.

The four bundled examples are **Default, Alex, Steve and Default Boy**, with six main textures between them. The ZIPs in `mods/yes_steve_model/models/` contain original player assets from the supplied YSM 2.6.5 JAR. Each original `ysm.json` names the contributing artists and declares `CC 0` for that example model. Use `python tools/import_ysm_models.py PATH_TO_YSM_JAR` to reproduce those four ZIPs.

### Install another pack

Put a folder or ZIP with **`ysm.json` at its root** in [`ysm_models/`](../../ysm_models/README.md), then restart or disable and re-enable Yes Steve Model. To browse all the built-in player models in the supplied upstream JAR, you can instead put a copy of **that JAR** in `ysm_models/`. Only its `assets/yes_steve_model/builtin/` pack data is read. No classes or native libraries are loaded.

The loader uses the manifest's `files.player.model.main`, `files.player.animation.main` (optional), and `files.player.texture`. A texture entry can be a PNG path or an object with a `uv` PNG path. Paths are relative to the pack; the first texture is used if `properties.default_texture` is absent or not found. The local renderer supports hierarchical Bedrock cubes, pivots, cube and bone rotation, inflation, mirrored box UVs, per-face UV rectangles, and numeric position/rotation/scale tracks. The current player state selects clips such as `idle`, `walk`, `run`, `sneak`, `sneaking`, `jump`, `attacked`, `swim` and `swim_stand` when present. Unsupported expression channels are omitted independently; the other tracks still animate.

**Format boundary:** this is the local third-person **spec-2 authoring format**. Compiled `.ysm` files, 7z archives, full Molang/controller evaluation, first-person arm replacements, special materials, and remote-player synchronization are not implemented. A `.ysm` file cannot be enabled by renaming it `.zip`. A model's visual size does not change player collision or reach.

## Look up and craft an item with JEI

Open your inventory (**E**) or a crafting table. The item list appears on the right. Try **/**, type `crafting_table`, press **Enter** to finish typing, then left-click the result. With four oak planks available, choose **Fill grid** and take the result from the actual crafting slot.

| Control | Action |
| --- | --- |
| **J** | Hide/show the panel; useful on narrow windows. |
| **/** or click search | Filter by item name/ID. Words combine; `log \| plank` searches alternatives. `@mtr` filters by registered mod ID. |
| **R** / **U** over an item | Show recipes that make it / recipes that use it. Works over either inventory slots or JEI ingredients. A crafting table also shows its crafting-station uses. |
| **Left / right click** on a JEI ingredient | Open recipes / uses. Click a recipe ingredient to follow it; **Backspace**, **Esc**, or the header goes back. |
| **Wheel** over the panel, **← / →**, or footer buttons | Page through the list or different matching recipes. Outside the panel the normal container wheel handling still applies. |
| **A** over an item / **B** | Toggle a bookmark / filter to bookmarks. Bookmarks persist per world. |
| **Enter** on a recipe or **Fill grid** | Transfer ingredients for one craft from the hotbar/backpack into the open grid. |

JEI uses the same shapeless recipe table as the actual 2×2 inventory and 3×3 crafting table. Transfer keeps matching inputs in place and preserves metadata. It refuses to modify the grid if materials are missing, the cursor is occupied, the recipe won't fit, or there are unrelated inputs. Taking the result is a separate normal crafting action. The index refreshes when registries change. Java plugins, other Minecraft recipe categories and cheat-item spawning aren't part of this adaptation.

## Source evidence and verification

* **YSM:** the recovered `com.elfmcys.yesstevemodel.o0oo0000oooOo0ooOOOo0OOo.serialize/deserialize` methods explicitly use `model_id`, `select_texture` and `disabled`. `ooOO00O00OOO0OO0O000O000` registers named movement states and their predicates. The pack layout, named clips, texture variants and cube data were checked against actual assets in the JAR. These findings do not establish parity with the obfuscated native core.
* **JEI:** the supplied `IngredientCommands.registerInputCommands` uses output focus for recipes and input/crafting-station focus for uses. `IngredientFilter.rebuildItemFilter` rebuilds its ingredient indices. The adaptation implements these interactions with game-owned items and recipes; the Java source tree was supplied without a matching JEI binary.
* Run `python tests/strict_headless.py` for the CPU, inventory, persistence and input tests. When the supplied YSM reference JAR is present, the tests load its built-in player rigs and main textures. `python -m tests.verify_added_content --stages models_recipes` additionally draws the bundled models and their walking poses in an invisible OpenGL window, and crafts through the JEI overlay. Images and the JSON report are saved in `test_output/`.
