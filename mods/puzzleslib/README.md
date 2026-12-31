# Puzzles Lib (native adaptation)

Native adaptation of [Puzzles Lib](https://modrinth.com/mod/puzzleslib)
(`puzzleslib-v26.4.6-mc26.4.x+fabric`), the API foundation under Fuzs's mods
(Visual Workbench, Supplementaries-adjacent tooling, ...). Puzzles Lib is a
library, not a content mod: its "features" are the API families below. This
engine already owns equivalents for all of them; this mod exposes the two
pieces dependent mods call through most, as a service, and documents the
rest.

## What this adaptation provides

- **`container(scene, position, key="items", slots=range(27))`** — a
  persistent `[name, count]` slot dict stored in the block's `block_states`
  entry. The native counterpart of Puzzles Lib's
  `ContainerSerializationHelper.saveAllItems/loadAllItems`: the dict persists
  with the world (like chest contents) and mods drop the stacks back when the
  block breaks (`block_state_removed`). The Visual Workbench adaptation
  stores its crafting grid exactly this way.
- **`EVENTS` / `listen(api, name, callback)`** — Puzzles-Lib/Fabric-style
  callback names mapped to this engine's mod events (`client_tick`,
  `hud_render`→`render_hud`, `key_pressed`→`game_key`, `living_hurt`→
  `entity_hurt`, `save`/`load`/`reset`→`world_save`/`world_load`/
  `world_reset`, ...). Unmapped names pass through, so the engine's own event
  names work directly.
- **Service** — dependents declare `"dependencies": ["puzzleslib"]` and call
  `api.get_service('puzzleslib')()`.

## API family mapping (Puzzles Lib → this engine)

| Puzzles Lib family | Native equivalent |
| --- | --- |
| `config/v3` (`Config`, `ConfigCore`, `@Config`) | Engine settings (`register_setting`/`get_setting`/`set_setting` + the mod menu). Puzzles Lib's config v3 is built on Forge's `ModConfigSpec.Builder`, so the **`forgeconfigapiport`** adaptation provides that exact foundation. |
| `container/v1` (`ContainerSerializationHelper`, `ContainerMenuHelper`) | `container()` helper above (block_states persistence) + the engine's `ModalWindow` slot system (`SlotMechanics`, `Inventory.click_slot`). |
| `block/v1` (`BlockConversionHelper`, `TickingEntityBlock`, `TickingBlockEntity`) | `register_block` + `register_container_block` (engine APIs); per-tick behaviour via `client_tick` subscriptions. The Visual Workbench adaptation is a working example of all three. |
| `block/v1/entity` (`BlockEntityHelper`) | `block_states` entries + `block_added`/`block_removed`/`block_state_removed` events. |
| `client/core/v1+v2` contexts (Hud layers, particle groups, render pipelines, key mappings, block colors, atlas...) | `render_hud`/`render_world`/`render_container`/`terrain_pass`/`distant_terrain` events, `game_key`/`container_key`, `register_face_tiles` for texture work. |
| `client/data/v3` providers (models, language, loot, atlases, equipment) | Not applicable — the engine has no data generation. Authoring path: `register_block`/`register_item`/`register_element` (declarative content registry). |
| `client/event/v1` (input, lifecycle, tick, entity, gui callbacks) | `game_key`, `container_key`, `client_tick`, `entity_hurt`, `render_hud`/`render_container`, `slot_drag`, `container_click`. |
| `event/v1` common callbacks (registry, living/entity/level events) | The engine's event set is smaller: `block_added`/`block_removed`, `item_registered`/`block_registered`/`container_block_registered`, `entity_hurt`, `client_tick`, `world_save`/`world_load`/`world_reset`, `item_used`. Most deep living-entity callbacks (tame, breeding, effects, XP drops, ...) have **no native counterpart** — this engine's entity simulation is shallower than Minecraft's. |
| `attachment/v4` (`DataAttachmentRegistry`) | `block_states` entries for per-block data; `world_save`/`world_load` with owner-scoped `data` for per-world data. |
| `biome/v2` (biome transformers, spawners, climate) | Not applicable — world generation is engine-internal; no mod biome API. |
| `core` (mod construction, services) | `pre_init(api)` + `provide_service`/`get_service` (this mod uses them). |
| `data` (loot tables, tags) | `register_element(kind="loot_table"/...)` declarative records; tags have no native counterpart. |
| `init` (block/entity/menu type registration) | `register_block`, `register_container_block`, `register_entity`. |
| `item` | `register_item`. |
| `network` (packets, config sync) | Not applicable — single-player local saves. |
| `resources` (language files) | Not applicable — the engine renders its own text; manifests carry `name`/`description`. |
| `util` | Standard library + engine helpers. |

## Scope notes (honest differences)

- This is a **library shim**, not a port of every class: the engine's
  equivalents live in the engine (and the `forgeconfigapiport` shim for
  config), and this mod adds only the two helpers Fuzs-style mods call
  through most.
- The event map covers the callbacks with real native counterparts; the
  engine's entity/event depth does not reach Minecraft's, so many
  Puzzles-Lib entity callbacks are documented as not applicable rather than
  faked.

## Files

- `mod.py` — `container`, `listen`, `EVENTS`, the `PuzzlesLib` service.
- `mod.json` — manifest.

## Tests

`tests/test_puzzleslib.py` — container persistence/reuse/validation, event
mapping + pass-through, service provisioning, ModManager integration and the
restart prompt on disable.