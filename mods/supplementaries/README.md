# Supplementaries — single-player Python adaptation

A native adaptation of `mods_origin/compiled/supplementaries-1.21.1-4.1.6-fabric.jar` for this Python edition. Supplementaries is famous for a huge shelf of small quality-of-life blocks, items and mechanisms. This adaptation registers a curated, iconic slice of that shelf using the engine's content APIs and gives the light sources **real** behaviour.

## Content

**Lit blocks** (registered as blocks *and* real block-light sources via the `register_light_source` API):

| Block | Light | Glow halo colour |
| --- | ---: | --- |
| `stone_lamp`, `blackstone_lamp` | 14 | warm white |
| `gold_lantern` | 15 | gold |
| `redstone_lantern` | 15 | red |
| `sconce_fire` | 14 | orange |
| `sconce_glow` | 15 | bright yellow |
| `fire_pit_top` | 10 | (rises with embers) |

Plus the `hourglass` decorative block, and twelve iconic items: `wrench`, `dagger_iron`, `dagger_gold`, `quiver_full`, `slingshot`, `bomb`, `party_hat`, `candy`, `globe`, `flute`, `soap`, `candle`. Block and item art is extracted from the original asset pack.

Lit blocks optionally halo with soft glow particles and fire pits rise with embers, driven by `client_tick` block scans near the player. Light emission is removed cleanly when the mod is disabled (the loader's undo stack restores the lighting map).

## Configuration

Persisted options in the mod menu's **Configuration** section:

- `lamp_glow` — glow halos on lit blocks.
- `fire_pit_embers` — rising embers from fire pits.
- `particle_intensity` — `low` / `medium` / `high`.

Disabling the mod prompts a game restart.

## Headless and testing

The effect logic and registration are covered by `tests/test_supplementaries_mod.py` (zero-window), including a check that unload removes the mod's light sources. Registration is headless-safe (no image decoding when `pyglet.options['headless']`).

## Attribution and license

Original mod: **Supplementaries 1.21.1-4.1.6**, by **MehVahdJukaar and Plantkillable**, for Minecraft 1.21.1/Fabric. Original licensed under the **Supplementaries Team License v.1.6**. The extracted block/item textures (`assets/textures/**/*.png`) are copied from the original asset pack and remain under that license; attribution does not imply endorsement.

## Limitations

The original carries hundreds of decorative blocks, redstone mechanisms (cranks, clocks, cannons, spring launchers), storage (sacks, jars, present/crate), signs, curtains, timbers and compat features — far beyond what a single native adaptation can carry. This is a faithful **greatest-hits slice**; the lighting identity (the part players notice most) is implemented for real, while the items are registered content whose original interactive behaviours (wrench rotation, throwable bombs, etc.) are not reproduced. Balance and particle effects are adaptation-specific.