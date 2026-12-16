# Birds Boids — Python adaptation

This is an independent, engine-native Python adaptation of **Birds Boids
1.3.1+26.1**, originally created by **Tomate0613**. The original Fabric/Java
mod is in `mods_origin/birds-boids-1.3.1+26.1`; its MIT license is preserved in
that directory as `LICENSE_birdsboids`. The original mod and this adaptation are
not affiliated with Mojang or Microsoft.

**This is adapted behavior, not byte-for-byte or feature-for-feature parity.**
No Java bytecode is executed. The flocking, voxel movement, spawning, box model,
and persistence were implemented against Minecraft Python Edition's APIs.
Differences include silent operation, simplified collision handling, a new
engine-specific box layout/animation, bounded spawn scheduling, and guaranteed
1–2 feathers on death (the original loot table permits 0–2).

## Registered content

The mod is eager (`lazy: false`) and its manifest/module ID is `birds_boids`.
It registers:

- entity `birdsboids_bird`, spawnable through `scene.spawn_entity_by_id`;
- `birdsboids_bird_spawn_egg` in interactive mode;
- the same logical spawn-egg mapping in strict headless mode, without creating
  its image or GL texture;
- `client_tick`, `world_save`, `world_load`, and `world_reset` event handlers.

## Adapted behavior

- **Actual 3-D Reynolds flocking:** separation uses inverse-square nearby
  repulsion, alignment follows mean neighbour velocity, and cohesion seeks the
  mean neighbour position. Y is never discarded. Additional small wander and
  terrain-altitude steering keep flight stable.
- **Efficient decisions:** each bird has a staggered 0.25-second decision timer.
  Only those decisions make one radius query against `scene.entity_grid`, with a
  24-neighbour bound. There is no all-pairs fallback and no render-time AI.
- **Flight:** speed is constrained to 1.6–5.0 blocks/second, steering force is
  bounded, yaw and pitch face velocity, and movement uses gravity-free,
  axis-separated voxel collision checks.
- **Terrain-relative altitude:** loaded sky heights or `worldGen.sample_height`
  provide ground height. Birds generally cruise 4.5–13 blocks above it, with one
  look-ahead sample per decision for approaching slopes.
- **Natural spawning:** forest and flower-forest columns only, 16–36 blocks from
  the player, at most six candidate attempts every six seconds and 1–3 birds per
  successful group. Caps are 32 birds globally and 12 within 48 blocks. Natural
  spawning never scans neighbours per frame.
- **Animated model:** six textured boxes form the body, head, beak, wings, and
  tail. Wing phase advances during entity updates. Interactive rendering uses
  the original source texture directly at
  `mods_origin/birds-boids-1.3.1+26.1/assets/birdsboids/textures/entity/bird/bird.png`.
- **Feathers:** death inserts a `feather` dropped-item stack through
  `scene.droppedBlock.addBlock`, with no custom item metadata, texture, item
  registration, sound, or other new asset required.
- **Persistence:** save records contain stable IDs, position, velocity,
  acceleration, rotation, health, animation/AI clocks, altitude preference, and
  natural-spawn origin. Load replaces old mod birds without producing loot or
  duplicates and restores the spawner clock. Reset clears mod-owned live state.

## Strict headless behavior

When `pyglet.options['headless']` is true, entity registration, simulation,
spawn mapping, natural spawning, feather logic, and save/load events remain
available. Texture loading, Pyglet image decoding, spawn-egg image generation,
and rendering are skipped. The mod has no sound calls and does not create a
window.
