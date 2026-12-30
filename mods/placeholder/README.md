# Placeholder API — single-player Python adaptation

A native adaptation of `mods_origin/placeholder-api-3.3.0+26.4.jar` (the Placeholder API by **Patbox**) for this Python edition. The original is a large text-formatting library: a registry of named providers resolved against `%name%` tags, wrapped in a rich text-node/styling parser (legacy colour codes, markdown, hover/click nodes, gradients, …). That parsing-and-styling machinery has no counterpart in this engine's rectangle-and-text renderer, so this adaptation recreates the part every other mod actually builds on — **the provider registry and `%name%` resolution** — as first-class engine infrastructure.

## The mod API

Any mod can now use three new `ForgeAPI`/`ModAPI` methods (auto-granted `registry` permission):

- `api.register_placeholder(name, handler)` — publish a `%name%` provider. `handler(context, argument)` returns the replacement text, or `None`/raises for "no value". It is removed automatically when the mod unloads (owner-tracked, like block/item registration).
- `api.resolve_placeholders(template, context)` — substitute every `%name%` tag in a string. `context` is usually the game scene.
- `api.list_placeholders()` — every registered name.

The registry lives on the loader (`scene.mod_loader.placeholders`) and fires a `placeholder_registered` event per registration.

## Built-in placeholders

Resolved against the scene passed as `context`:

| Placeholder | Example | Source |
| --- | --- | --- |
| `world_time` | `06:30` | `dayNight.time_ticks` (24h, sunrise = 06:00) |
| `world_time_alt` | `06:30 AM` | 12-hour form |
| `world_day` | `3` | `total_ticks // TICKS_PER_DAY` |
| `is_day` | `day` / `night` | sun angle above/below horizon |
| `world_weather` | `clear` / `rain` / `thunderstorm` | `weather_strength` thresholds |
| `player_name` | `Steve` | player name attribute (falls back to `Player`) |
| `player_x` / `player_y` / `player_z` | `12` | player position |
| `mod_count` | `12` | loaded mods |

Example: `resolve_placeholders("Day %world_day% — %world_time%, %world_weather%", scene)`.

## Configuration

Persisted options in the mod menu's **Configuration** section:

- `enabled` — master toggle; when off, `resolve_placeholders` returns the template untouched.
- `on_unknown` — `keep` (leave unresolved/invalid tags verbatim) or `empty` (blank them).
- `log_errors` — log a placeholder handler that raises.

Disabling the mod prompts a game restart.

## Headless and testing

The registry (`game/Mod/forge/placeholders.py`) and the built-in handlers are pure Python with no Pyglet/OpenGL imports, so the strict zero-window suite exercises them directly (`tests/test_placeholder_mod.py`: registry behaviour, every built-in, and a ModManager integration test covering load → built-ins published through the sandbox → resolution → config → unload cleanup).

## Attribution and license

Original library: **Placeholder API 3.3.0+26.4**, by **Patbox**, for Minecraft/Fabric. Original licensed under the **GNU Lesser General Public License v3 (LGPLv3)**. This is an unofficial re-implementation of the library's core resolution model, not a port of its Java source; attribution does not imply endorsement.

## Limitations

The original's text-node tree, legacy/ANSI colour parsing, markdown, gradient/hover/click styling and argument parsers (`%name:arg%`) are **not** reproduced — this engine renders plain text and rectangles, so there is nothing to style. Placeholders resolve to plain strings; unknown or failing handlers are handled per the `on_unknown`/`log_errors` config. Argument-aware placeholders and a `namespace:name` form are reserved in the handler signature but not yet surfaced.