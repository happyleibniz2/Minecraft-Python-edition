# TaCZ — single-player Python adaptation

A native adaptation of `mods_origin/compiled/tacz-neoforge-1.21.1-1.2.0-hotfix2.jar` for this Python edition. TaCZ (Time And Cataz) is a gun mod; this adaptation recreates its **gunplay** — the part players notice most — on the voxel engine using the existing `item_used` (right-click) and `game_key` events. No player-input plumbing was added to the engine.

## How it works

Hold a gun and **right-click to fire**. Each shot is a hitscan raycast aligned with the crosshair, with a tracer, muzzle flash, impact/blood particles, camera-shake recoil and a per-weapon magazine. **R reloads.** When the held item is one of the mod's guns the handler returns `True`, cancelling the vanilla right-click (block place / UI open).

| Weapon | Class | Notes |
| --- | --- | --- |
| `deagle`, `glock_17` | Pistols | Balanced damage / rate |
| `hk_mp5a5`, `ump45` | SMGs | Fast, lighter hits |
| `ak47`, `m4a1` | Assault rifles | Strong all-rounders |
| `m870`, `m1014` | Shotguns | Spread pellets (8 / 7), strong up close |
| `ai_awp`, `kar98` | Snipers | Very high damage, slow, long range |
| `m249` | LMG | Large magazine, sustained fire |
| `rpg7` | Explosive | Detonates with splash damage |

An `ammo_box` item is also registered for flavour. Weapon icons are extracted from the original asset pack.

## Configuration

Persisted options in the mod menu's **Configuration** section:

- `damage` (0.1–5.0) and `fire_rate` (0.25–4.0) multipliers.
- `recoil`, `tracers`, `muzzle_flash`, `gun_sounds` — on/off.
- `infinite_ammo` — never consume magazines.
- `explosive_rounds` — enable the RPG's splash damage.

Disabling the mod prompts a game restart.

## Headless and testing

The firing/ammo/reload logic is pure Python around the supplied scene/player objects and is covered by `tests/test_tacz_mod.py` (zero-window). Registration is headless-safe (no image decoding when `pyglet.options['headless']`).

## Attribution and license

Original mod: **TaCZ 1.2.0-hotfix2**, by **Serene Wave Studio / Timeless Squad** (NeoForge port: MUKSC/TACZ-1.21.1), for Minecraft 1.21.1. Original licensed **GPL3 / CC BY-NC-ND 4.0**. The extracted weapon icons (`assets/textures/item/*.png`) are copied from the original asset pack and remain under that license; attribution does not imply endorsement.

## Limitations

The original's 3D weapon models, attachment/scope system, ballistic drop, HUD and animation are **out of scope** for a voxel engine with no counterpart for them. Weapons are semi-automatic per right-click (no hold-to-auto), ammo is a per-weapon magazine with an (effectively infinite) reserve refilled by reloading, and there is no self-damage from explosives. Damage, fire rates and recoil are adaptation-specific balances, not exact Java values.