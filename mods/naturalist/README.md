# Naturalist — Python wildlife adaptation

An unofficial, data-driven adaptation of **Naturalist 2.0.7 (Fabric 26.3)** for
Minecraft Python Edition. The eager mod id is `naturalist`; it has no external
Python dependencies beyond the game.

## Included

- All **47 actual wildlife ids** from the original `entity.naturalist.*` lang
  entries: alligator, anglerfish, ant, bass, bear, bird, black_bear, blobfish,
  boar, butterfly, capybara, caterpillar, catfish, clam, crab, deer,
  desert_scorpion, dragonfly, duck, elephant, firefly, giant_isopod, giraffe,
  great_white_shark, hedgehog, hippo, jellyfish, jungle_scorpion,
  komodo_dragon, lion, lizard, mammoth, mole, ostrich, piranha, rat, ray, rhino,
  snail, snake, starfish, tiger, tortoise, turkey, vulture, whale, and zebra.
  The technical `carried_food`, `dirt_trail`, and `lizard_tail` entities are
  intentionally not registered.
- A working `factory(scene)` and a normal-mode spawn egg for every species.
  Strict headless mode registers the same logical egg mappings through the
  core's no-image registry path; interactive mode also generates their icons.
- Shared grounded, flying, and aquatic entity implementations. Grounded animals
  wander, flee, or retaliate when neutral; flyers use smoothed 3D steering;
  aquatic animals swim in water, flop outside it, and schooling species query
  only bounded spatial-grid neighborhoods.
- Lightweight signature traits: timed egg drops, hiding/shell defense, sleep,
  firefly/anglerfish/jellyfish glow state, and butterfly pollination metadata.
  These are intentionally small approximations, not Java goal-system ports.
- Bounded biome-aware natural spawning every five seconds, with per-species and
  local wildlife caps and at most two spawn attempts per interval.
- Species loot through the existing `droppedBlock.addBlock` path.
- `capture_net` (crafted with feather + iron ore + oak log) and unstackable
  `caught_entity` items. A net captures a supported
  small Naturalist entity into `[name, count, metadata]`, preserving species,
  hp, and variant. Using the caught stack releases it at `placement`, or at the
  player when no placement exists, and returns the net. Capture does not cause
  death loot.
- Versioned entity save/load/reset hooks, including position, rotation, hp,
  variant, home, trait state, and natural-spawn status.

## Event contract

`pre_init` subscribes to:

```text
client_tick(scene, dt)
item_used(scene, player, stack, slot, block, placement, entity)
world_save(scene) -> payload
world_load(scene, data) -> loaded_count
world_reset(scene)
```

`item_used` returns `True` only when it handles the stack. Capture targets the
provided `entity`; release uses `placement` or `player.position`. The host can
store the `world_save` result directly or under a `naturalist` key in combined
mod state; `world_load` accepts either form.

## Rendering and strict headless behavior

Fifteen original source entity textures are included for straightforward visual
variety. All models are procedural colored boxes, and a source image is mapped
over those simplified faces rather than claiming the original Java UV/model
layout. Other species use their data-defined palettes. No models, animations,
or textures are downloaded at runtime.

With `MINECRAFT_STRICT_HEADLESS=1` (or Pyglet headless mode), this mod opens no
windows, initializes no sound, decodes no external images, and performs no
render AI. Entity factories, AI, items, spawning, capture/release, and
persistence remain usable logically. Original entity textures load lazily only
when a textured factory is created in normal mode.

## Attribution and asset license

Original Naturalist mod: **crispytwig / Starfish Studios**, version 2.0.7,
<https://github.com/crispytwig/Naturalist>. This Python implementation is an
unofficial adaptation and is not endorsed by the original authors.

The copied files under `assets/entity/` and `assets/item/` are original
Naturalist resource assets, preserved byte-for-byte. They are **not** relicensed
by this adaptation. See `assets/ASSET_LICENSE.txt` for the original copyright,
resource "All Rights Reserved" notice, warranty disclaimer, and the separate
MIT terms applicable to original non-resource code. The Python adaptation code
was written for this project and does not copy decompiled Java implementation.

## Limitations

This is not full Java parity. It does not reproduce original entity geometry,
variant-specific textures, animations, pathfinding, breeding/taming, predator
goal selection, riding, advanced egg blocks/hatching, buckets, potions, sounds,
particles, recipes, advancements, structures, or every original loot condition.
Biomes and spawn weights are adapted to this engine's seven biome names.
Pollination is block metadata, not a crop-growth simulation; glow is visual/state
only rather than dynamic world lighting. Neutral combat is deliberately simple.
The hooks use the engine's item-use and persistence event payloads; older hosts
without those events must dispatch them for the corresponding functionality.
