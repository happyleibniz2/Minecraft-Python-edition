# Visuality — single-player Python adaptation

A native adaptation of `mods_origin/compiled/visuality-0.7.15+26.3.jar` for this Python edition. Visuality adds the particle life vanilla Minecraft lacks. This adaptation recreates its effects on the engine's own particle system (`scene.particles`) and drives them from the closest available game events, because the original hooks Fabric mixin points that have no counterpart here.

## Effects

| Effect | Trigger | Notes |
| --- | --- | --- |
| **Hit particles** | `entity_hurt` event | A coloured spark burst where an entity is hit; the tint follows the entity family (zombie → green, skeleton → bone, chicken → feather-white, …). |
| **Shiny ores** | `client_tick` block scan | Gold, diamond and emerald ore near the player occasionally glints with a tinted sparkle. |
| **Water ripples** | `client_tick` block scan | Expanding rings of tinted particles on water-surface blocks near the player. |
| **Ambient wisps** | `client_tick` | Sparkle, soul-fire, charge and slime motes drift around the player. |
| **Shiny armour glint** | `client_tick` | A faint glint at the player standing in for polished gold/diamond armour. |

## Configuration

Every effect is a persisted option in the mod menu's **Configuration** section (opened from the Mods screen):

- `hit_particles`, `shiny_blocks`, `shiny_armor`, `water_circles`, `sparkle`, `soul_fire`, `charge`, `slime` — on/off toggles.
- `water_density` (1–30) and `water_radius` (4–32) — ripple frequency and size.
- `intensity` — `low` / `medium` / `high`, scales particle counts.

Choices persist across restarts in `mods/mod_manager.json`. Disabling the mod prompts a game restart, since registered content cannot always be torn down safely at runtime.

## Headless and testing

The effect logic is pure Python around the supplied scene/particle objects and is covered by `tests/test_visuality_mod.py` (zero-window). The mod never reads images or constructs a game object at import time.

## Attribution and license

Original mod: **Visuality 0.7.15+26.3**, by **PinkGoosik**, for Minecraft. Original licensed under the **MIT License**. This is an unofficial behavioural re-implementation, not a port of the original Java client code; attribution does not imply endorsement.

## Limitations

This is a compact reinterpretation, not a literal Java port. The original's specific per-mob particle models (bone, feather, emerald sprites), the cloth-config UI and its Fabric mixin hooks are not reproduced; each effect is approximated with the engine's tinted particle system. Particle fidelity is therefore adaptation-specific rather than pixel-identical to the original.