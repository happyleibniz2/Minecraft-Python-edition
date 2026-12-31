# Iris Terrain Packs (native adaptation)

Native adaptation of [Iris Shaders](https://irisshaders.net/)
(`iris-fabric-1.12.5+mc26.4.1`) for this engine: shaderpack **selection and
application** on top of the engine's own lighting/terrain renderer, in the
spirit of the original's "drop a Modrinth pack in and it works" experience.

## What this adaptation does

- **Pack discovery** (`game/shaderpacks.py`, shared by the menu and this mod):
  scans the freeze-aware `shaderpacks/` folder for
  - **OptiFine/Iris packs** — `shaders/gbuffers_terrain.vsh` + `.fsh`
    (the Modrinth/CurseForge layout: BSL, Complimentary, Sildur's, ...), and
  - **native packs** — a `shaderpack.json` manifest + `shaders/`.
- **Zip support** — Modrinth/CurseForge distribute packs as `.zip`; archives
  are extracted (once, refreshed automatically when the file changes) into the
  hidden `shaderpacks/.extracted/` folder, with zip-slip protection and
  single-nested-folder archives accepted. Drop a `BSL_v8.0.zip` straight in.
- **Selection** — the in-game **Shader Packs** menu (`ShaderpackMenu`, reached
  from the game's options/menu wiring) lists every pack with its detected
  format and activates one on click; the choice persists through
  `settings.SHADERPACK`. Pressing **I** in-game cycles packs as a quick
  alternative.
- **Application** — a `terrain_pass` event handler compiles the pack's
  `gbuffers_terrain` vertex/fragment pair (with `#include` resolution), feeds
  it the engine's uniforms (`texture`, `worldTime`, `frameTimeCounter`,
  `rainStrength`, `skyLight`, `cameraPosition`, `viewWidth/Height`, ...) and
  draws the terrain with it. A pack that fails to compile is reported and the
  original renderer is restored — the game never breaks because of a bad pack.

## Mapping: real Iris feature → native equivalent

| Iris (Java) | This engine |
| --- | --- |
| Shader pack menu / pack list | `ShaderpackMenu` (`game/GUI/shaderpack_menu.py`) |
| Pack activation + persistence (`IrisShaderPack` selection) | `settings.SHADERPACK` in `options.json` |
| `enableShaders` in `iris.properties` / shader toggle key | `settings.SHADERS`; the terrain pass only runs while lighting is enabled |
| OptiFine shader compatibility layer | `optifine` format detection + `gbuffers_terrain` pass |
| Modrinth/CurseForge `.zip` packs | zip extraction in `shaderpacks.discover` (new) |
| `shaders.properties` sliders/profiles | not ported — the native `shaderpack.json` manifest is the extension point; OptiFine packs run with engine defaults |
| Full multi-stage pipeline (shadow, deferred, composite, final, preprocessor) | future work — only the terrain stage is applied today (documented engine limitation) |
| Sodium/Embeddium & renderer-mod interop | not applicable (single fixed-function renderer) |
| Shader pack download integration | out of scope — drop files into `shaderpacks/` |

## Scope notes (honest differences)

- Iris is a full shader-pipeline replacement (dozens of stages, feature
  toggles, profile system). This adaptation applies **one terrain stage** to
  the engine's existing renderer: packs whose look depends mostly on
  `gbuffers_terrain` work; packs that require composite/final stages will run
  with the terrain stage only.
- Uniforms are a fixed engine set; pack-side `#define` profiles and option
  screens are not evaluated.
- The `i`-key cycle and the menu coexist: the menu's persisted choice wins
  when it names a discovered pack, otherwise the in-memory cycle selection is
  used.

## Files

- `mod.py` — `TerrainPacks`: discovery delegation, `i`-key cycling, uniform
  binding, compile-failure fallback.
- `mod.json` — manifest.
- Shared engine pieces: `game/shaderpacks.py` (discovery/formats/zips),
  `game/shader_utils.py` (includes + compilation), `game/GUI/shaderpack_menu.py`
  (selection UI).

## Tests

`tests/test_shaderpacks.py` — format detection, zip extraction (flat, nested,
native, corrupt, zip-slip, re-extraction), source loading, persistence and the
menu. `tests/test_client_ports.py` — cycling, binding and the compile-failure
fallback against the real `shaderpacks/Amber` pack.