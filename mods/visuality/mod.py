"""Visuality — native adaptation of PinkGoosik's client visual-effects mod.

Adds the particle life Minecraft lacks: hit particles when entities take
damage, glinting sparkles on gold/diamond/emerald ore, ripples on water
surfaces, and ambient sparkle / soul-fire / charge / slime wisps.  Every
effect is toggleable and tunable from the mod's configuration menu, and the
chosen values persist across restarts.

This is a behavioural re-implementation on the engine's own particle system
(``scene.particles``), not a literal Java port.  The original hooks Fabric
mixin points that have no counterpart here, so each effect is driven by the
closest available game event instead:

* hit particles      <- the ``entity_hurt`` event fired by ``Entity.hurt``
* water ripples      <- ``client_tick`` surface scans near the player
* shiny ores         <- ``client_tick`` block scans near the player
* ambient wisps      <- ``client_tick`` random spawns around the player

The mod is deliberately defensive: every scene object it touches is fetched
with ``getattr`` so a missing renderer component degrades to "no effect"
rather than raising (which would quarantine the mod after repeated failures).
"""

from random import random, uniform

# Hit-particle tint by entity class name (lowercased substring match).  The
# original maps specific mobs to specific particles (skeleton -> bone, chicken
# -> feather, ...); here each family gets a representative colour.
_HIT_COLORS = (
    ("zombie", (0.36, 0.72, 0.30)),
    ("husk", (0.75, 0.65, 0.35)),
    ("drowned", (0.30, 0.60, 0.55)),
    ("skeleton", (0.86, 0.83, 0.72)),
    ("stray", (0.75, 0.85, 0.90)),
    ("wither", (0.20, 0.20, 0.22)),
    ("sheep", (0.95, 0.95, 0.96)),
    ("cow", (0.55, 0.36, 0.22)),
    ("pig", (0.95, 0.62, 0.62)),
    ("chicken", (0.98, 0.97, 0.90)),
    ("villager", (0.32, 0.78, 0.46)),
    ("iron_golem", (0.80, 0.78, 0.72)),
)
_DEFAULT_HIT_COLOR = (0.82, 0.22, 0.22)

# Shiny ore blocks (name -> glint tint), matching the engine's ore ids.
_SHINY_BLOCKS = {
    "gold_ore": (1.00, 0.84, 0.34),
    "diamond_ore": (0.42, 0.92, 0.96),
    "emerald_ore": (0.24, 0.92, 0.48),
}

# Ambient particle tints.
_SPARKLE_COLOR = (1.00, 0.96, 0.70)
_SOUL_COLOR = (0.30, 0.75, 0.95)
_CHARGE_COLOR = (0.55, 0.45, 0.95)
_SLIME_COLOR = (0.45, 0.85, 0.35)
_WATER_COLOR = (0.55, 0.75, 1.00)
_ARMOR_COLOR = (1.00, 0.95, 0.75)

# Config keys this mod owns, in declaration order.
_SETTING_KEYS = (
    "hit_particles", "shiny_blocks", "shiny_armor", "water_circles",
    "water_density", "water_radius", "sparkle", "soul_fire", "charge",
    "slime", "intensity",
)


class Visuality:
    """Drives every Visuality effect from game events + a persisted config."""

    def __init__(self, api, mod_id="visuality"):
        self.api = api
        self.mod_id = mod_id
        self.tick = 0
        self.config = {}
        self._register_settings()
        self._load_config()

    # -- configuration ----------------------------------------------------
    def _register_settings(self):
        api = self.api
        api.register_setting("hit_particles", "Hit particles", "bool", True)
        api.register_setting("shiny_blocks", "Shiny ores", "bool", True)
        api.register_setting("shiny_armor", "Shiny armor glint", "bool", True)
        api.register_setting("water_circles", "Water ripples", "bool", True)
        api.register_setting("water_density", "Ripple density", "int", 10,
                             minimum=1, maximum=30)
        api.register_setting("water_radius", "Ripple radius", "int", 16,
                             minimum=4, maximum=32)
        api.register_setting("sparkle", "Ambient sparkles", "bool", True)
        api.register_setting("soul_fire", "Soul-fire wisps", "bool", True)
        api.register_setting("charge", "Charge wisps", "bool", True)
        api.register_setting("slime", "Slime motes", "bool", True)
        api.register_setting("intensity", "Intensity", "choice", "medium",
                             choices=["low", "medium", "high"])

    def _load_config(self):
        for key in _SETTING_KEYS:
            self.config[key] = self.api.get_setting(key)

    def on_setting_changed(self, mod_id, key, value):
        """Keep the cached config in sync when the menu changes a value."""
        if mod_id == self.mod_id and key in self.config:
            self.config[key] = value

    @property
    def intensity(self):
        return {"low": 0.5, "medium": 1.0, "high": 1.75}.get(
            self.config.get("intensity", "medium"), 1.0)

    # -- event handlers ---------------------------------------------------
    def on_hurt(self, scene, entity, damage, attacker):
        """Spawn a coloured spark burst where an entity was hit."""
        if not self.config.get("hit_particles", True):
            return
        particles = getattr(scene, "particles", None)
        position = getattr(entity, "position", None)
        if particles is None or position is None:
            return
        count = max(3, int(round(7 * self.intensity)))
        particles.add_spark(position, self._hit_color(entity),
                            count=count, spread=0.35, life=0.8,
                            rise=0.10, drift=0.12)

    @staticmethod
    def _hit_color(entity):
        name = type(entity).__name__.lower()
        for token, color in _HIT_COLORS:
            if token in name:
                return color
        return _DEFAULT_HIT_COLOR

    def on_tick(self, scene, dt):
        self.tick += 1
        particles = getattr(scene, "particles", None)
        player = getattr(scene, "player", None)
        position = getattr(player, "position", None) if player is not None else None
        if particles is None or position is None:
            return
        if self.tick % 4 == 0:
            self._ambient(particles, position)
        if self.tick % 12 == 0:
            self._shiny_blocks(scene, particles, position)
            self._water_circles(scene, particles, position)
        if self.tick % 24 == 0 and self.config.get("shiny_armor", True):
            self._shiny_armor(particles, position)

    # -- effects ----------------------------------------------------------
    def _ambient(self, particles, position):
        scale = self.intensity
        spot = self._random_near(position, 6.0)
        if self.config.get("sparkle", True):
            particles.add_spark(spot, _SPARKLE_COLOR, count=1, spread=0.25,
                                life=1.2, rise=0.06 * scale, drift=0.05)
        if self.config.get("soul_fire", True):
            particles.add_spark(spot, _SOUL_COLOR, count=1, spread=0.25,
                                life=1.5, rise=0.22 * scale, drift=0.04)
        if self.config.get("charge", True):
            particles.add_spark(spot, _CHARGE_COLOR, count=1, spread=0.20,
                                life=0.9, rise=0.14 * scale, drift=0.08)
        if self.config.get("slime", True):
            particles.add_spark(spot, _SLIME_COLOR, count=1, spread=0.25,
                                life=1.0, rise=0.02, drift=0.03)

    def _shiny_blocks(self, scene, particles, position):
        if not self.config.get("shiny_blocks", True):
            return
        cubes = self._cubes(scene)
        if not cubes:
            return
        px, py, pz = (int(round(value)) for value in position)
        scale = self.intensity
        spawned = 0
        # Ores sit at any depth, so scan the full neighbourhood rather than
        # requiring a block at the player's own level.
        for dx in range(-6, 7):
            for dy in range(-4, 5):
                for dz in range(-6, 7):
                    cube = cubes.get((px + dx, py + dy, pz + dz))
                    if cube is None:
                        continue
                    color = _SHINY_BLOCKS.get(cube.name)
                    if color is not None and random() < 0.05 * scale:
                        top = (cube.p[0] + 0.5, cube.p[1] + 1.05, cube.p[2] + 0.5)
                        particles.add_spark(top, color, count=1, spread=0.30,
                                            life=1.0, rise=0.08, drift=0.03)
                        spawned += 1
                        if spawned >= 5:
                            return

    def _water_circles(self, scene, particles, position):
        if not self.config.get("water_circles", True):
            return
        cubes = self._cubes(scene)
        if not cubes:
            return
        density = int(self.config.get("water_density", 10))
        radius = float(self.config.get("water_radius", 16)) / 8.0
        chance = 0.015 * density / 10.0
        px, py, pz = (int(round(value)) for value in position)
        made = 0
        for dy in (-1, 0, 1):
            for dx in range(-8, 9):
                for dz in range(-8, 9):
                    cube = cubes.get((px + dx, py + dy, pz + dz))
                    if cube is None or cube.name != "water":
                        continue
                    above = cubes.get((cube.p[0], cube.p[1] + 1, cube.p[2]))
                    if above is not None and above.name == "water":
                        continue  # not a surface block
                    if random() < chance:
                        center = (cube.p[0] + 0.5, cube.p[1] + 1.02, cube.p[2] + 0.5)
                        particles.add_ring(center, _WATER_COLOR, radius=radius,
                                           count=14, life=1.1, expand=0.6)
                        made += 1
                        if made >= 2:
                            return

    def _shiny_armor(self, particles, position):
        """Native approximation of glinting armour: a faint glint at the player."""
        particles.add_spark((position[0], position[1] + 0.4, position[2]),
                            _ARMOR_COLOR, count=2, spread=0.5, life=0.9,
                            rise=0.05, drift=0.05)

    # -- helpers ----------------------------------------------------------
    @staticmethod
    def _cubes(scene):
        cubes = getattr(getattr(scene, "cubes", None), "cubes", None)
        return cubes if isinstance(cubes, dict) else None

    @staticmethod
    def _random_near(position, radius):
        return (
            position[0] + uniform(-radius, radius),
            position[1] + uniform(-0.5, 1.5),
            position[2] + uniform(-radius, radius),
        )


def pre_init(api):
    visuality = Visuality(api)
    api.subscribe("entity_hurt", visuality.on_hurt)
    api.subscribe("client_tick", visuality.on_tick)
    api.subscribe("mod_setting_changed", visuality.on_setting_changed)