# Visual Workbench (native adaptation)

Native Python adaptation of [Fuzs's Visual Workbench](https://modrinth.com/mod/visual-workbench)
(`visualworkbench-v26.4.1-mc26.4.x+fabric`). The original turns the vanilla
crafting table into a block that **keeps its crafting grid contents**: close
the menu and the ingredients stay on the table, rendered on top of it in the
world.

## What this adaptation does

- **New block `visual_workbench`** — registered through the engine's
  `register_block` API with the vanilla crafting-table textures (bundled in
  this mod's `assets/`, so it works frozen/compiled too). It looks and behaves
  like a solid crafting table.
- **Container block** — registered through the new engine API
  `register_container_block` (see `game/Mod/forge/mod_loader.py`), so
  right-clicking opens this mod's own window instead of the engine's
  temporary crafting table.
- **Persistent grid** — the window's 3x3 grid + result slot are stored in the
  block's `block_states` (`workbench_items`), the same mechanism chests use:
  - items survive closing the window (only the cursor stack is returned),
  - items survive world save/load (`SaveManager` persists `block_states`),
  - breaking the block drops its contents on the ground (via the
    `block_state_removed` event, closing an open window first — the same
    behaviour the engine has for chests).
- **World-space item visuals** — a `client_tick` renderer draws every nearby
  workbench's stored items as small textured quads on the table top, using the
  engine's `stuffBatch` (the same path dropped items use):
  - `floating` (default): camera-facing billboards hovering above the table,
  - `flat`: quads lying on the table surface,
  - `none`: no world rendering (the window still works),
  - `result_rendering`: also show the crafted result beside the grid.
- **Vanilla-table conversion** — leftover vanilla `crafting_table`s convert to
  a visual workbench when the player tries to use them (via the `item_used`
  event), mirroring the original's
  `convertVanillaWorkbenchWhenInteracting` server config. Right-clicks that
  would place a block, and sneaking clicks, are left untouched.

## Configuration (persisted, shown in the mod menu)

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `ingredient_rendering` | choice | `floating` | `none` / `floating` / `flat` world visuals |
| `result_rendering` | bool | `true` | render the crafting result too |
| `rotate_ingredients` | choice | `closest_player` | `closest_player` / `crafting_player` / `never` item orientation |
| `convert_vanilla_tables` | bool | `true` | convert vanilla tables on use |

Disabling the mod arms the restart prompt (its block and container registration
are removed on unload through the loader's undo tracking).

## Scope notes (honest differences from the original)

- The original is a block-entity + 3D-model mod on Puzzles Lib; this is a
  focused native adaptation. Recreated: persistent grid contents, world-space
  item visuals, vanilla-table conversion, the client/server config options.
- **Not ported** (no comparable engine systems): the slide-in animation
  controller (`CraftingTableAnimationController`), comparator/analog output
  (no comparators here), JEI integration (no JEI here).
- `rotate_ingredients`: items are billboards, so "rotate toward player" means
  facing the camera; `never` keeps a fixed orientation. In single player
  `closest_player` and `crafting_player` are identical.
- The result is drawn beside the grid (offset +X) rather than in a 3D arrow
  layout; quad orientation/UVs follow the engine's dropped-item convention.
- Multiplayer: this engine's mods are single-player local; the original's
  server-synced block entity has no counterpart.

## Files

- `mod.py` — window, visuals, conversion, cleanup, settings.
- `mod.json` — manifest.
- `assets/textures/block/visual_workbench_{t,s,b}.png` — block textures
  (copies of the engine's vanilla crafting-table textures).

## Tests

`tests/test_visualworkbench.py` — window layout/persistence, crafting +
result consumption, close behaviour, break cleanup, conversion rules, visual
quad generation for all render/rotate modes, and ModManager integration
(loads, registers block + container + settings, restart prompt on disable).