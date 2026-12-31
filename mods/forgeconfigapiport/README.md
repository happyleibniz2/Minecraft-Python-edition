# Forge Config API Port (native adaptation)

Native adaptation of [Forge Config API Port](https://modrinth.com/mod/forge-config-api-port)
(`forgeconfigapiport-v26.4.4-mc26.4.x+fabric`). The original gives Fabric mods
Forge's configuration ecosystem: the `ModConfigSpec` builder, typed config
values, config screens and change events.

## What this adaptation does

This engine already owns the *persistence* half — per-mod settings with typed
specs, ranges, choices, a config menu (`mod_manager.json` + the mod menu UI)
and `mod_setting_changed` events. This mod therefore provides the *authoring*
half: a faithful Forge-style `ModConfigSpec.Builder` on top of that system,
exposed as a service.

Dependent mods declare the dependency and build their spec in `pre_init`:

```python
# mod.json: "dependencies": ["forgeconfigapiport"]

def pre_init(api):
    port = api.get_service('forgeconfigapiport')()
    builder = port.builder(api)          # the calling mod's own ModAPI
    FLAG  = builder.comment('Master flag.').define('category.flag', True)
    SPEED = builder.defineInRange('category.speed', 1.0, 0.5, 4.0)
    MODE  = builder.defineEnum('category.mode', 'fast', 'fast', 'slow')
    NESTED = builder.push('section').defineInt('count', 3, 0, 10)
    SPEC  = builder.build()
    SPEC.on_change(lambda key, value: print(key, value))
```

`builder(api)` takes the calling mod's ModAPI: the engine scopes
`register_setting`/`get_setting`/`set_setting` to that mod and needs no
permission grant, so a spec's options are owned (and menued) by the mod that
declares them. Forge's `Builder()` needs no argument because its world has no
mod sandbox; passing the caller's API is the native equivalent.

- Every `define*` registers a **real engine setting**: it appears in the
  mod's config menu, persists across restarts, and is range-clamped /
  choice-validated by the engine (`ConfigValue.get/set`).
- `builder.comment(...)` becomes the config-menu label (Forge's comments are
  documentation; the engine menus show one label per option).
- `builder.push("section")/pop()` nests keys with Forge's dotted paths
  (`section.count`).
- `defineEnum` accepts either explicit names or a Python `Enum` class; the
  stored value is the member name and `get()` returns the enum member.
- `SPEC.on_change(cb)` is the native counterpart of `ModConfigEvents`
  (backed by `mod_setting_changed`, filtered to the spec's keys).
- `SPEC.save()/load()/isLoaded()` exist for API fidelity; the engine
  persists every set and reads values live, so they are safe no-ops.

## Mapping to the original

| Forge Config API Port (Java) | This engine |
| --- | --- |
| `ModConfigSpec` + `Builder` (define/defineInRange/defineEnum/push/pop/comment) | `ModConfigSpec.Builder` in this mod |
| `ConfigValue<T>.get/set` | `ConfigValue.get/set` (engine settings) |
| Config file on disk (`*.toml`) | `mod_manager.json` settings block (engine-owned) |
| `ConfigRegistry` + `ConfigWatcher` (hot reload) | settings load at startup; changes propagate live via `mod_setting_changed` |
| Config screens (`ConfigScreenFactoryRegistry`, ModMenu) | the engine's per-mod config menu |
| `ModConfigEvents` (load/save) | `SPEC.on_change` / `mod_setting_changed` |
| Network config sync (server→client) | not applicable (single-player local saves) |
| Value correction/logging of invalid entries | engine `_coerce_setting` clamps/validates and falls back to defaults |

## Scope notes

- The original writes human-edited TOML files with comments preserved; this
  engine's settings store typed values in `mod_manager.json` (the schema
  lives in code, like the engine's other mods). Comment *text* is kept as
  the menu label; round-tripping arbitrary TOML is not part of the engine's
  settings format.
- Range/choice enforcement is the engine's (`minimum`/`maximum`/`choices`),
  matching Forge's correction semantics: invalid values fall back to the
  default or clamp into range.

## Files

- `mod.py` — `ConfigPort` service, `ModConfigSpec.Builder`, `ConfigValue`.
- `mod.json` — manifest.

## Tests

`tests/test_forgeconfigapiport.py` — builder key nesting, labels, enum
handling (names and Python enums), registration into the engine settings,
range clamping, choice validation, change callbacks, and persistence across
manager restarts, through a real dependent mod loaded by `ModManager`.