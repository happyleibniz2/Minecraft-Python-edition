# Content API Example

Demonstrates the declarative content/element API added to the mod loader.

## What it shows

- `api.register_element(kind, id, **fields)` for seven generic kinds:
  `enchantment`, `biome`, `recipe`, `tool`, `advancement`, `villager_trade`
  and `game_rule`. Each kind is schema-validated, so a typo or wrong type is
  reported immediately at registration time.
- `api.register_element("block"/"item"/"living_entity", ...)` — these delegate
  to the existing texture/entity pipeline, so the content actually appears in
  the world.
- `api.register_command("ruby", handler, aliases=("rb",))` — a working
  `/ruby [count]` command (and `/rb`) that drops items for the player.
- `api.subscribe("element_registered", ...)` — react to content declared by
  *any* mod, which is how mods stay interoperable without hard dependencies.

## Installing

Copy this directory into `mods/` and restart the game. In a world, press **T**
and type `/ruby 5`. Every registration is rolled back automatically when the
mod is disabled, fails to load, or the game exits.

See [../../docs/API.md](../../docs/API.md) for the full list of element kinds
and their fields.