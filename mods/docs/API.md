# Mod API

## Installation layouts

The manager discovers only immediate children of `mods/`:

- `mods/my_mod/mod.py` with recommended `mods/my_mod/mod.json`
- `mods/my_mod.py` with a literal `MOD_INFO` dictionary (legacy)
- `mods/my_mod.mcpymod` with root `mod.json` and `mod.py` or `__init__.py`

The `sdk/`, `docs/`, and `data/` directories are not mods. Discovery parses
metadata without executing Python. Archives retain the loader's containment,
size, duplicate-path, compression, encryption, link, and ZIP64 checks.

## Manifest

| Field | Type | Default | Purpose |
| --- | --- | --- | --- |
| `id` | string | directory name | Unique lowercase registry identity |
| `name` | string | prettified id | Display name |
| `version` | string | `0.0.0` | Display version |
| `author` | string | `Unknown` | Display author |
| `description` | string | placeholder | List/detail description |
| `dependencies` | string array | `[]` | Required mod ids, loaded first |
| `conflicts` | string array | `[]` | Enabled ids that cannot coexist |
| `permissions` | string array | `[]` | Sensitive capabilities requested |
| `documentation` | string | empty | Local path or URL shown in details |
| `entry` | string | `mod.py` | Archive entry; loose directories use `mod.py` |
| `sandbox` | boolean | `false` | Enable static source/capability guardrails |
| `lazy` | boolean | `false` | Skip at startup until requested in the Mods screen |
| `auto_unload` | boolean | `false` | Unload an inactive lazy mod after its idle timeout |
| `enabled_by_default` | boolean | `true` | Initial persisted enabled state |

Only use `auto_unload` when all listeners/registrations can be rolled back and
existing world objects no longer need the module. Factories for entities that
remain in a world generally mean a mod should stay loaded.

## Lifecycle

```python
def pre_init(api): ...   # registrations and listeners
def init(api): ...       # core/GUI resources now exist
def post_init(api): ...  # all eager mods initialized
```

Hooks are optional and run in dependency order. A hook exception rolls back that
mod's registrations/listeners and marks only the mod and its dependents failed.
Dynamically loaded mods immediately run every lifecycle phase already completed
by the core loader.

## Safe capabilities

These capabilities are available without a sensitive permission prompt:

- `api.subscribe(event, callback)` (`events`)
- For a consumable input event, `capture=True` puts a UI handler before ordinary shortcuts. Return `True` only for input it handles.
- `api.get_asset_path(relative_path)` (`assets`), contained to the mod root
- `api.register_entity(id, factory)` (`registry`)
- `api.register_item(name, texture_path, stack_size=64)` (`registry`)
- `api.register_block(name, texture_paths, block_type="solid")` (`registry`)
- `api.register_spawn_egg(entity_id, primary, secondary)` (`registry`)
- `api.register_face_tiles(block_id, paths)` registers 47 mod-relative CTM tiles and invalidates affected mesh caches on enable/disable.
- `api.register_world_component(kind, component)` registers one owner-tracked provider for `terrain_regions`, `biome_surface_pack`, `chunk_scheduler`, `moving_lights`, or `distant_terrain`. Other scene attributes are not accepted.
- `api.provide_service(factory)` publishes one callable under this mod's ID. A dependent calls `api.get_service(mod_id)` during initialization.
- `api.on_unload(callback)` releases mod-owned resources on disable, failure, or shutdown.

Registry ids accept letters, numbers, underscores, and hyphens. Registrations
are tracked and rolled back on failure or unload. Item/block registrations accept
local files or a `game.resourcepacks.Asset`. In headless mode they register the
logical content with null image/texture handles; spawn eggs likewise retain
the logical item/entity mapping without decoding images or creating GL textures.

Sensitive helpers:

```python
api.require("filesystem.read")
text = api.read_asset("data/defaults.json")
api.require("filesystem.write")
api.write_data("state/note.txt", "saved\n")
```

Both permission declaration in `mod.json` and an explicit user grant are
required. Data writes are contained under `mods/data/<mod_id>/`. Paths that
escape the mod asset/data root are rejected.

## Events

Current core payloads include:

| Event | Payload |
| --- | --- |
| `client_tick` | `scene`, `dt` |
| `player_movement` | `scene`, `player`, `dt`; return `True` to replace vanilla movement for this tick |
| `item_used` | `scene`, `player`, `stack`, `slot`, `block`, `placement`, `entity`; return `True` to consume right-click |
| `render_world` | `scene`, `dt` |
| `render_player` | `scene`, `dt` in third person; return `True` after drawing a replacement local player. A replacement can subscribe with `capture=True` ahead of a fallback skin renderer. |
| `render_hud` | `scene`, `dt` while the 2D renderer is active |
| `camera_zoom` | `scene`, `dt`; return a FOV divisor (1–500) |
| `game_key` / `game_scroll` | `scene` and `symbol` / `steps`; `True` consumes the action |
| `container_key` / `container_click` | `modal`, `symbol`, `modifiers` / `modal`, `pos`, `buttons`; return `True` to consume input before inventory handling. Pointer coordinates are top-left origin. |
| `render_container` | `modal`, after its slot draw callbacks; use `modal.gl.gui.renderer` for overlays. |
| `slot_drag` | `modal`, `cell`, `buttons`; `True` consumes dragging into this cell |
| `sound_cue` | `scene`, `position`; silent spatial cue, no audio channel |
| `terrain_pass` | `scene`; Original renderer only. Return `True` after binding a terrain program; core restores lighting after the draw. |
| `entity_spawned` | `scene`, `entity` |
| `world_save` | `scene`; return a data-only state dictionary (built-in strings, numbers, bytes and containers). No classes or live engine objects. |
| `world_load` | `scene`, `data` containing only this mod's saved state |
| `world_reset` | `scene` after a fresh world scene is initialized |
| `block_added` / `block_removed` | `scene`, `position`, `block` |
| `block_added:<block_id>` | Same payload, just for that block type (including bulk load); prefer this when watching a specific block. |
| `block_removed:<block_id>` | `scene`, `position`, `block` after removing that block type |
| `block_state_removed` | `scene`, `position`, `block`, detached `state` |
| `mod_pre_init` / `mod_init` / `mod_post_init` | `mod_id`, `module` |
| registration events | registration-specific values |

World-save results are stored under the owning mod id in save version 5. The loader also reads legacy block dictionaries and older versioned saves. Save and load hooks run on the game thread; an exception aborts the checkpoint or restore and is reported to the player. A top-level save/load hook can be retried without exhausting the input-event budget.
Inventory and dropped-item stacks may have an optional third metadata
dictionary: `[name, count, metadata]`. Slot movement, stacking, drops, pickup,
and saves preserve it; stacks merge only when both name and metadata match.
Disabled mods' previously saved payloads are preserved when re-saving. Keep metadata bounded and pickle-safe. Payload objects are otherwise borrowed
and may be expensive to retain. Callbacks execute synchronously on the core thread. Keep them short, do not sleep, and do not
start rendering/audio contexts. Each mod has a non-blocking event token budget;
excess calls are rejected. Callback CPU time is measured with moving average,
maximum, total, slow-call, and denied-call counters. Three callback failures
quarantine that mod's listeners without terminating the core game.
One outer engine tick/movement/world/HUD/projection/terrain callback per mod
per frame is budgeted by the frame clock; duplicate, nested and input events
still use the rate limiter, and all callbacks retain crash isolation.

## SDK and examples

- `mods/sdk/api.py`: typing-only `ModAPIProtocol`
- `mods/sdk/template/`: copyable eager mod
- `mods/sdk/examples/event_counter/`: safe event listeners
- `mods/sdk/examples/lazy_notes/`: lazy activation and contained data

Copy an example directory directly into `mods/` to install it. See
[SECURITY.md](SECURITY.md) before using sensitive permissions and
[MOD_MANAGER.md](MOD_MANAGER.md) for UI behavior.
