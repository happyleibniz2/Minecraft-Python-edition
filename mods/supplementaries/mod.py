"""Supplementaries — native adaptation of MehVahdJukaar's content mod.

Supplementaries is famous for a huge shelf of small quality-of-life blocks,
items and mechanisms.  This adaptation registers a curated, iconic slice of
that shelf using the engine's own content APIs and gives the light sources
real behaviour:

* **Lit blocks** — ``stone_lamp``, ``blackstone_lamp``, ``gold_lantern``,
  ``redstone_lantern``, ``sconce_fire`` and ``sconce_glow`` are registered as
  blocks *and* as real block-light sources (via ``register_light_source``), so
  they illuminate the world like vanilla lamps.  Optionally they halo with
  soft glow particles.
* **Fire pit** — ``fire_pit_top`` emits light and optionally rises with ember
  particles.
* **Hourglass** plus a dozen iconic items — wrench, iron/gold daggers,
  quiver, slingshot, bomb, party hat, candy, globe, flute, soap, candle —
  registered with their original icons.

Block and item art is extracted from the original asset pack.  The original's
hundreds of decorative blocks, redstone mechanisms, storage and sign variants
are far beyond what a single native adaptation can carry; this is a faithful
greatest-hits slice, with the lighting identity (the part players notice most)
implemented for real.  Glow/ember particles are driven by ``client_tick``
block scans near the player and are toggleable from the config menu.
"""

from random import random

#: Lit blocks: light level + the colour of their optional glow halo.
LAMP_BLOCKS = {
    "stone_lamp":       {"light": 14, "glow": (1.00, 0.90, 0.70)},
    "blackstone_lamp":  {"light": 14, "glow": (1.00, 0.88, 0.66)},
    "gold_lantern":     {"light": 15, "glow": (1.00, 0.85, 0.40)},
    "redstone_lantern": {"light": 15, "glow": (1.00, 0.45, 0.45)},
    "sconce_fire":      {"light": 14, "glow": (1.00, 0.60, 0.20)},
    "sconce_glow":      {"light": 15, "glow": (1.00, 0.95, 0.60)},
}

#: The fire pit glows and (optionally) rises with embers.
FIRE_PIT = {"block": "fire_pit_top", "light": 10, "ember": (1.00, 0.50, 0.12)}

#: Non-emissive decorative blocks.
PLAIN_BLOCKS = ("hourglass",)

#: Iconic items.  Tools/weapons do not stack.
ITEMS = (
    "wrench", "dagger_iron", "dagger_gold", "quiver_full", "slingshot",
    "bomb", "party_hat", "candy", "globe", "flute", "soap", "candle",
)
NON_STACKING = {"wrench", "dagger_iron", "dagger_gold", "slingshot", "bomb"}

_SETTING_KEYS = ("lamp_glow", "fire_pit_embers", "particle_intensity")


class Supplementaries:
    """Drives the configurable glow/ember particle effects from client ticks."""

    def __init__(self, api, mod_id="supplementaries"):
        self.api = api
        self.mod_id = mod_id
        self.tick = 0
        self.config = {}
        self._register_settings()
        self._load_config()

    # -- configuration ----------------------------------------------------
    def _register_settings(self):
        api = self.api
        api.register_setting("lamp_glow", "Lamp glow halos", "bool", True)
        api.register_setting("fire_pit_embers", "Fire pit embers", "bool", True)
        api.register_setting("particle_intensity", "Particle intensity",
                             "choice", "medium",
                             choices=["low", "medium", "high"])

    def _load_config(self):
        for key in _SETTING_KEYS:
            self.config[key] = self.api.get_setting(key)

    def on_setting_changed(self, mod_id, key, value):
        if mod_id == self.mod_id and key in self.config:
            self.config[key] = value

    @property
    def intensity(self):
        return {"low": 0.5, "medium": 1.0, "high": 1.75}.get(
            self.config.get("particle_intensity", "medium"), 1.0)

    # -- events -----------------------------------------------------------
    def on_tick(self, scene, dt):
        self.tick += 1
        if self.tick % 10:
            return
        particles = getattr(scene, "particles", None)
        player = getattr(scene, "player", None)
        position = getattr(player, "position", None) if player is not None else None
        if particles is None or position is None:
            return
        cubes = self._cubes(scene)
        if not cubes:
            return
        self._scan(cubes, particles, position)

    # -- effects ----------------------------------------------------------
    def _scan(self, cubes, particles, position):
        px, py, pz = (int(round(value)) for value in position)
        scale = self.intensity
        lamp_glow = self.config.get("lamp_glow", True)
        embers = self.config.get("fire_pit_embers", True)
        if not lamp_glow and not embers:
            return
        for dx in range(-6, 7):
            for dy in range(-3, 4):
                for dz in range(-6, 7):
                    cube = cubes.get((px + dx, py + dy, pz + dz))
                    if cube is None:
                        continue
                    name = cube.name
                    if name == FIRE_PIT["block"]:
                        if embers and random() < 0.22 * scale:
                            particles.add_spark(
                                (cube.p[0] + 0.5, cube.p[1] + 1.0, cube.p[2] + 0.5),
                                FIRE_PIT["ember"], count=1, spread=0.25, life=0.9,
                                rise=0.25 * scale, drift=0.05)
                    elif lamp_glow and name in LAMP_BLOCKS:
                        if random() < 0.09 * scale:
                            glow = LAMP_BLOCKS[name]["glow"]
                            particles.add_spark(
                                (cube.p[0] + 0.5, cube.p[1] + 1.05, cube.p[2] + 0.5),
                                glow, count=1, spread=0.25, life=1.1,
                                rise=0.05, drift=0.03)

    @staticmethod
    def _cubes(scene):
        cubes = getattr(getattr(scene, "cubes", None), "cubes", None)
        return cubes if isinstance(cubes, dict) else None


def pre_init(api):
    supplementaries = Supplementaries(api)
    for name, info in LAMP_BLOCKS.items():
        api.register_block(
            name, api.get_asset_path(f"assets/textures/block/{name}.png"))
        api.register_light_source(name, info["light"])
    pit = FIRE_PIT["block"]
    api.register_block(pit, api.get_asset_path(f"assets/textures/block/{pit}.png"))
    api.register_light_source(pit, FIRE_PIT["light"])
    for name in PLAIN_BLOCKS:
        api.register_block(
            name, api.get_asset_path(f"assets/textures/block/{name}.png"))
    for name in ITEMS:
        api.register_item(
            name, api.get_asset_path(f"assets/textures/item/{name}.png"),
            1 if name in NON_STACKING else 16)
    api.subscribe("client_tick", supplementaries.on_tick)
    api.subscribe("mod_setting_changed", supplementaries.on_setting_changed)