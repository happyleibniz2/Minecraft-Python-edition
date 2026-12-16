"""Shared, data-driven grounded, flying and aquatic wildlife entities."""

import itertools
import math
import random

from game.entity.PassiveMob import PassiveMob

from mods.naturalist.models import draw_model
from mods.naturalist.runtime import strict_headless
from mods.naturalist.species import AQUATIC, FLYING, GROUNDED


_SERIALS = itertools.count()


def _distance(a, b):
    return math.sqrt(sum((a[index] - b[index]) ** 2 for index in range(3)))


def _horizontal(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def _valid_position(position):
    return (isinstance(position, (tuple, list)) and len(position) == 3
            and all(isinstance(value, (int, float)) and math.isfinite(value)
                    for value in position))


class NaturalistEntity(PassiveMob):
    """Common metadata, combat, signature traits, persistence and rendering."""

    _uses_staggered_ai = True

    def __init__(self, scene, species, texture_path=""):
        self.species = species
        self.entity_id = species.entity_id
        self.TEXTURE_PATH = texture_path if species.texture else ""
        self.variant = random.choice(species.variants)
        self.max_hp = float(species.hp)
        self.natural_spawned = False
        self.target_y = None
        self.home_position = None
        self.velocity = [0.0, 0.0, 0.0]
        self.animation_time = random.random() * math.tau
        self.age = 0.0
        self.sleeping = False
        self.hidden = False
        self.glowing = False
        self.out_of_water = False
        self.school_size = 1
        self.hide_timer = 0.0
        self.flee_timer = 0.0
        self.retaliation_timer = 0.0
        self.retaliation_target = None
        self.attack_timer = 0.0
        self.egg_timer = random.uniform(species.egg_interval * 0.65, species.egg_interval)
        self.pollination_cooldown = random.uniform(2.0, 8.0)
        self.pollination_target = None
        self.pollination_count = 0
        self._school_separation = (0.0, 0.0, 0.0)
        self._loot_dropped = False
        self._suppress_drops = False
        self._local_serial = next(_SERIALS)
        self._local_decision_remaining = ((self._local_serial * 0.61803398875) % 1.0) * 0.2
        self._local_decision_accumulator = 0.0
        # Tiny synthetic scenes used by server/headless tooling need not mimic
        # every Scene attribute.  Real scenes already own this mapping.
        if not hasattr(scene, "allowEvents"):
            scene.allowEvents = {}
        super().__init__(scene)
        self.hp = self.max_hp
        self.speed = float(species.speed)
        self.width = float(species.width)
        self.height = float(species.height)
        self.pick_radius = max(0.08, min(0.35, self.width * 0.15))
        self.WANDER_RANGE = 7 if self.width < 1.0 else 10
        self.IDLE_TIME = (1.0, 4.0)
        self.idle_timer = random.uniform(*self.IDLE_TIME)

    def _load_textures(self):
        # This guard must precede PassiveMob's pyglet.image.load call.  Strict
        # headless factories remain fully functional with procedural metadata.
        if strict_headless() or not self.TEXTURE_PATH:
            return
        super()._load_textures()

    def render(self, dt):
        draw_model(self)

    # ------------------------------------------------------------------ tick
    def update(self, dt):
        if self.is_dead or dt <= 0:
            return
        dt = min(0.1, float(dt))
        self.tick_combat(dt)
        self.age += dt
        self.animation_time += dt
        self.attack_timer = max(0.0, self.attack_timer - dt)
        self.flee_timer = max(0.0, self.flee_timer - dt)
        self.hide_timer = max(0.0, self.hide_timer - dt)
        self.retaliation_timer = max(0.0, self.retaliation_timer - dt)
        self.pollination_cooldown = max(0.0, self.pollination_cooldown - dt)
        if self.retaliation_timer <= 0:
            self.retaliation_target = None
        if self.home_position is None:
            self.home_position = list(self.position)

        if getattr(self, "_ai_sleep", False):
            return
        ready, decision_dt = self._decision_ready(dt)
        if ready:
            self._think(max(dt, decision_dt))
        self._tick_signature(dt)
        if self.species.movement == GROUNDED:
            self._ground_motion(dt)
        elif self.species.movement == FLYING:
            self._flying_motion(dt)
        else:
            self._aquatic_motion(dt)

    def _decision_ready(self, dt):
        if getattr(self.gl, "ai_scheduler", None) is not None:
            return (getattr(self, "_ai_decision_ready", True),
                    getattr(self, "_ai_decision_dt", dt) or dt)
        self._local_decision_remaining -= dt
        self._local_decision_accumulator += dt
        if self._local_decision_remaining > 0:
            return False, 0.0
        elapsed = self._local_decision_accumulator
        self._local_decision_accumulator = 0.0
        self._local_decision_remaining = 0.20 if self._player_distance() < 32 else 0.8
        return True, elapsed

    def _player_distance(self):
        cached = getattr(self, "_vector_player_distance", float("nan"))
        if math.isfinite(cached):
            return cached
        player = getattr(self.gl, "player", None)
        return _horizontal(self.position, player.position) if player is not None else float("inf")

    def _is_night(self):
        cycle = getattr(self.gl, "dayNight", None)
        if cycle is not None:
            if hasattr(cycle, "sky_brightness"):
                return cycle.sky_brightness < 0.35
            if hasattr(cycle, "time_ticks"):
                return cycle.time_ticks >= 13000
        return bool(getattr(self.gl, "is_night", False))

    def _tick_signature(self, dt):
        if "glow" in self.species.traits:
            if self.entity_id == "firefly":
                self.glowing = self._is_night() and not self.hidden
            else:
                self.glowing = math.sin(self.age * 2.4) > -0.35
        if self.species.egg_item and not self.sleeping and not self.hidden:
            self.egg_timer -= dt
            if self.egg_timer <= 0:
                if self._drop_stack(self.species.egg_item, 1):
                    self.egg_timer = self.species.egg_interval * random.uniform(0.85, 1.2)
                else:
                    self.egg_timer = 5.0

    def _think(self, dt):
        if self.species.movement == GROUNDED:
            self._think_grounded(dt)
        elif self.species.movement == FLYING:
            self._think_flying(dt)
        else:
            self._think_aquatic(dt)

    # -------------------------------------------------------------- grounded
    def _think_grounded(self, dt):
        player_distance = self._player_distance()
        attacker = self.retaliation_target
        if attacker is not None and not getattr(attacker, "is_dead", False):
            self.sleeping = self.hidden = False
            self.target = (attacker.position[0], attacker.position[2])
            if _distance(self.position, attacker.position) <= 1.25 + self.width:
                self._attack(attacker)
            return

        if "sleep" in self.species.traits:
            self.sleeping = self._is_night()
            if self.sleeping:
                self.target = None
                return
        else:
            self.sleeping = False

        if "hide" in self.species.traits:
            if self.hidden:
                if player_distance > 4.5 and self.hide_timer <= 0:
                    self.hidden = False
                else:
                    self.target = None
                    return
            elif player_distance < 2.4 or self.hide_timer > 0:
                self.hidden = True
                self.target = None
                return

        should_flee = (self.species.temperament == "flee"
                       and (player_distance < 5.0 or self.flee_timer > 0))
        if should_flee:
            player = getattr(self.gl, "player", None)
            if player is not None:
                dx = self.position[0] - player.position[0]
                dz = self.position[2] - player.position[2]
                length = math.hypot(dx, dz)
                if length < 1e-5:
                    angle = random.random() * math.tau
                    dx, dz, length = math.sin(angle), math.cos(angle), 1.0
                distance = 8.0
                candidate = (self.position[0] + dx / length * distance,
                             self.position[2] + dz / length * distance)
                if self._is_walkable(*candidate):
                    self.target = candidate
                    self.pollination_target = None
                    return

        if "pollinate" in self.species.traits:
            if self.pollination_target is not None:
                if _horizontal(self.position, self.pollination_target) < 0.8:
                    self._pollinate()
                else:
                    self.target = (self.pollination_target[0], self.pollination_target[2])
                    return
            elif self.pollination_cooldown <= 0 and self.target is None:
                self._choose_pollination_target()
                if self.pollination_target is not None:
                    self.target = (self.pollination_target[0], self.pollination_target[2])
                    return

        self._ai_speed_scale = 1.0
        PassiveMob._update_ai(self, dt)

    def _ground_motion(self, dt):
        if self.sleeping or self.hidden or "stationary" in self.species.traits:
            self.target = None
        self._ai_speed_scale = (1.55 if self.flee_timer > 0 else
                                1.30 if self.retaliation_target is not None else 1.0)
        move_x, move_z = self._desired_movement(dt)
        cubes = getattr(self.gl, "cubes", None)
        if cubes is None or not hasattr(cubes, "collidable"):
            self.position[0] += move_x
            self.position[2] += move_z
        else:
            self._apply_movement(dt, move_x, move_z)
        self._update_animation(dt, move_x, move_z)

    def _choose_pollination_target(self):
        cubes = getattr(self.gl, "cubes", None)
        block_map = getattr(cubes, "cubes", None)
        if not block_map:
            return
        origin = tuple(round(value) for value in self.position)
        # Bounded local search; flying butterflies can look farther below for a
        # flower.  Neither path ever scans the world's block dictionary.
        y_offsets = range(-6, 2) if self.species.movement == FLYING else range(-1, 2)
        for dy in y_offsets:
            for dx in range(-2, 3):
                for dz in range(-2, 3):
                    position = (origin[0] + dx, origin[1] + dy, origin[2] + dz)
                    block = block_map.get(position)
                    name = getattr(block, "name", "")
                    if "flower" in name or name == "tall_grass":
                        self.pollination_target = position
                        return

    def _pollinate(self):
        position = self.pollination_target
        self.pollination_target = None
        self.target = None
        self.target_y = None
        self.pollination_cooldown = 12.0
        self.pollination_count += 1
        states = getattr(getattr(self.gl, "cubes", None), "block_states", None)
        if states is not None and position is not None:
            states.setdefault(position, {})["naturalist_pollinated"] = True

    # ---------------------------------------------------------------- flying
    def _think_flying(self, dt):
        self.sleeping = self.hidden = False
        attacker = self.retaliation_target
        if attacker is not None and not getattr(attacker, "is_dead", False):
            self.target = (attacker.position[0], attacker.position[2])
            self.target_y = attacker.position[1]
            if _distance(self.position, attacker.position) <= 1.2 + self.width:
                self._attack(attacker)
            return
        player = getattr(self.gl, "player", None)
        if self.species.temperament == "flee" and self._player_distance() < 5.0 and player is not None:
            dx = self.position[0] - player.position[0]
            dz = self.position[2] - player.position[2]
            length = max(0.01, math.hypot(dx, dz))
            self.target = (self.position[0] + dx / length * 9.0,
                           self.position[2] + dz / length * 9.0)
            self.target_y = self.position[1] + 3.0
            return
        if "pollinate" in self.species.traits:
            if self.pollination_target is not None:
                flower = self.pollination_target
                if _distance(self.position, flower) <= 1.0:
                    self._pollinate()
                else:
                    self.target = (flower[0], flower[2])
                    self.target_y = flower[1] + 0.8
                    return
            elif self.pollination_cooldown <= 0 and self.target is None:
                self._choose_pollination_target()
                if self.pollination_target is not None:
                    flower = self.pollination_target
                    self.target = (flower[0], flower[2])
                    self.target_y = flower[1] + 0.8
                    return
        if self.target is not None:
            target = (self.target[0],
                      self.target_y if self.target_y is not None else self.position[1],
                      self.target[1])
            if _distance(self.position, target) > 0.65:
                return
            self.target = self.target_y = None
            self.idle_timer = random.uniform(0.5, 2.5)
        self.idle_timer -= dt
        if self.idle_timer > 0:
            return
        self.target = (self.home_position[0] + random.uniform(-8, 8),
                       self.home_position[2] + random.uniform(-8, 8))
        self.target_y = self.home_position[1] + random.uniform(-1.0, 4.0)
        self.idle_timer = random.uniform(1.0, 3.0)

    def _flying_motion(self, dt):
        desired = [math.sin(self.age * 0.8) * 0.08,
                   math.sin(self.age * 1.7) * 0.10,
                   math.cos(self.age * 0.7) * 0.08]
        if self.target is not None:
            target = (self.target[0], self.target_y if self.target_y is not None else self.position[1],
                      self.target[1])
            delta = [target[index] - self.position[index] for index in range(3)]
            length = math.sqrt(sum(component * component for component in delta))
            if length > 1e-5:
                desired = [component / length * self.speed for component in delta]
        blend = min(1.0, dt * 4.0)
        for index in range(3):
            self.velocity[index] += (desired[index] - self.velocity[index]) * blend
        self._move_steered(dt)

    # ---------------------------------------------------------------- aquatic
    def _think_aquatic(self, dt):
        self.sleeping = False
        if "hide" in self.species.traits:
            player_distance = self._player_distance()
            self.hidden = player_distance < 2.5 or (self.hidden and player_distance < 4.5)
        else:
            self.hidden = False
        attacker = self.retaliation_target
        if attacker is not None and not getattr(attacker, "is_dead", False):
            self.target = (attacker.position[0], attacker.position[2])
            self.target_y = attacker.position[1]
            if _distance(self.position, attacker.position) <= 1.2 + self.width:
                self._attack(attacker)
            return
        if "school" in self.species.traits:
            center = self._school_guidance()
            if center is not None:
                self.target = (center[0], center[2])
                self.target_y = center[1]
                return
        if self.target is not None:
            target = (self.target[0],
                      self.target_y if self.target_y is not None else self.position[1],
                      self.target[1])
            if _distance(self.position, target) > 0.7:
                return
            self.target = self.target_y = None
            self.idle_timer = random.uniform(0.4, 1.8)
        self.idle_timer -= dt
        if self.idle_timer > 0 or "stationary" in self.species.traits:
            return
        self.target = (self.home_position[0] + random.uniform(-7, 7),
                       self.home_position[2] + random.uniform(-7, 7))
        self.target_y = self.home_position[1] + random.uniform(-2.0, 2.0)
        self.idle_timer = random.uniform(0.7, 2.0)

    def _school_guidance(self):
        grid = getattr(self.gl, "entity_grid", None)
        if grid is None:
            self.school_size = 1
            return None
        candidates = grid.query_radius(self.position, 6.0)[:16]
        neighbors = []
        for other in candidates:
            if (other is self or getattr(other, "entity_id", None) != self.entity_id
                    or getattr(other, "is_dead", False)):
                continue
            if _distance(self.position, other.position) <= 6.0:
                neighbors.append(other)
                if len(neighbors) >= 8:
                    break
        self.school_size = len(neighbors) + 1
        if not neighbors:
            self._school_separation = (0.0, 0.0, 0.0)
            return None
        count = len(neighbors) + 1
        center = [(self.position[axis] + sum(other.position[axis] for other in neighbors)) / count
                  for axis in range(3)]
        separation = [0.0, 0.0, 0.0]
        for other in neighbors:
            distance = max(0.1, _distance(self.position, other.position))
            if distance < 1.5:
                for axis in range(3):
                    separation[axis] += (self.position[axis] - other.position[axis]) / distance
        self._school_separation = tuple(separation)
        # Offset the centre instead of collapsing every fish into one point.
        return [center[axis] + separation[axis] * 0.35 for axis in range(3)]

    def _in_water(self, position):
        fluids = getattr(getattr(self.gl, "cubes", None), "fluids", None)
        if fluids is None:
            return True
        return tuple(round(value) for value in position) in fluids

    def _aquatic_motion(self, dt):
        self.out_of_water = not self._in_water(self.position)
        if self.out_of_water:
            self.dy -= 5.8 * dt
            self.dy = max(-12.0, self.dy)
            # A small deterministic-looking flop, without world scans or audio.
            target = [self.position[0] + math.sin(self.age * 5) * dt * 0.35,
                      self.position[1] + self.dy * dt,
                      self.position[2] + math.cos(self.age * 4) * dt * 0.35]
            self._resolve_position(target)
            return
        self.dy = 0.0
        desired = [math.sin(self.age * 0.6) * 0.04,
                   math.sin(self.age * 1.3) * 0.06,
                   math.cos(self.age * 0.5) * 0.04]
        if self.target is not None and not self.hidden:
            target = (self.target[0], self.target_y if self.target_y is not None else self.position[1],
                      self.target[1])
            delta = [target[index] - self.position[index] + self._school_separation[index] * 0.2
                     for index in range(3)]
            length = math.sqrt(sum(component * component for component in delta))
            if length > 1e-5:
                desired = [component / length * self.speed for component in delta]
        if self.hidden:
            desired = [0.0, 0.0, 0.0]
        blend = min(1.0, dt * 3.0)
        for index in range(3):
            self.velocity[index] += (desired[index] - self.velocity[index]) * blend
        self._move_steered(dt, aquatic=True)

    def _move_steered(self, dt, aquatic=False):
        target = [self.position[index] + self.velocity[index] * dt for index in range(3)]
        if aquatic and not self._in_water(target):
            self.target = (self.home_position[0], self.home_position[2])
            self.target_y = self.home_position[1]
            for index in range(3):
                self.velocity[index] *= -0.25
            return
        previous = list(self.position)
        self._resolve_position(target)
        moved = [self.position[index] - previous[index] for index in range(3)]
        horizontal = math.hypot(moved[0], moved[2])
        if horizontal > 1e-5:
            self.rotation[1] = math.degrees(math.atan2(moved[0], moved[2])) % 360
        if horizontal < abs(self.velocity[0] * dt) * 0.2:
            self.velocity[0] *= 0.5
            self.velocity[2] *= 0.5

    def _resolve_position(self, target):
        cubes = getattr(self.gl, "cubes", None)
        if cubes is None or not hasattr(cubes, "collidable"):
            self.position = list(target)
        else:
            self.position = list(self.collide(target))

    # ----------------------------------------------------------- combat/loot
    def _attack(self, attacker):
        if self.attack_timer > 0 or not hasattr(attacker, "hurt"):
            return
        self.attack_timer = 1.0
        try:
            # Player.hurt separates the damage source and attacking entity;
            # ordinary mobs use the shorter (damage, attacker) signature.
            attacker.hurt(self.species.attack_damage, "naturalist", self)
        except TypeError:
            try:
                attacker.hurt(self.species.attack_damage, self)
            except (AttributeError, TypeError):
                pass
        except AttributeError:
            # Minimal headless player doubles may omit the game's sound bridge.
            pass

    def hurt(self, damage, attacker=None):
        multiplier = 0.25 if self.hidden and "hide" in self.species.traits else 1.0
        damaged = super().hurt(float(damage) * multiplier, attacker)
        if damaged and not self.is_dead:
            self.sleeping = False
            self.hide_timer = 3.0
            if self.species.temperament == "neutral" and attacker is not None:
                self.retaliation_target = attacker
                self.retaliation_timer = 8.0
                self.hidden = False
            elif attacker is not None:
                self.flee_timer = 6.0
        return damaged

    def _drop_stack(self, name, count):
        dropped = getattr(self.gl, "droppedBlock", None)
        if dropped is None or not hasattr(dropped, "addBlock"):
            return False
        dropped.addBlock(tuple(self.position), name, count=max(1, int(count)))
        return True

    def die(self):
        if self.is_dead:
            return
        if not self._suppress_drops and not self._loot_dropped:
            self._loot_dropped = True
            for name, minimum, maximum, chance in self.species.loot:
                if random.random() <= chance:
                    count = random.randint(minimum, maximum)
                    if count > 0:
                        self._drop_stack(name, count)
        super().die()

    # ------------------------------------------------------------ persistence
    def to_record(self):
        return {
            "species": self.entity_id,
            "position": [float(value) for value in self.position],
            "rotation": [float(value) for value in self.rotation],
            "hp": float(self.hp),
            "variant": self.variant,
            "age": float(self.age),
            "natural_spawned": bool(self.natural_spawned),
            "sleeping": self.sleeping,
            "hidden": self.hidden,
            "glowing": self.glowing,
            "home": list(self.home_position or self.position),
            "egg_timer": float(self.egg_timer),
            "pollination_count": int(self.pollination_count),
        }

    def restore_record(self, record):
        variant = record.get("variant")
        if variant in self.species.variants:
            self.variant = variant
        self.hp = max(0.1, min(self.max_hp, float(record.get("hp", self.max_hp))))
        self.age = max(0.0, float(record.get("age", 0.0)))
        self.natural_spawned = bool(record.get("natural_spawned", False))
        self.sleeping = bool(record.get("sleeping", False))
        self.hidden = bool(record.get("hidden", False))
        self.glowing = bool(record.get("glowing", False))
        self.egg_timer = max(0.0, float(record.get("egg_timer", self.egg_timer)))
        self.pollination_count = max(0, int(record.get("pollination_count", 0)))
        home = record.get("home")
        self.home_position = list(home) if _valid_position(home) else list(self.position)


class GroundedEntity(NaturalistEntity):
    """Wandering, player-fleeing and neutral-retaliation terrestrial wildlife."""


class FlyingEntity(NaturalistEntity):
    """Three-dimensional velocity steering for birds, insects and vultures."""


class AquaticEntity(NaturalistEntity):
    """Water-bound steering with bounded, spatial-grid schooling queries."""


_CLASSES = {GROUNDED: GroundedEntity, FLYING: FlyingEntity, AQUATIC: AquaticEntity}


def entity_factory(species, texture_path=""):
    """Build the exact ``factory(scene)`` callable required by the mod API."""
    entity_class = _CLASSES[species.movement]

    def factory(scene):
        return entity_class(scene, species, texture_path)

    factory.__name__ = "create_" + species.entity_id
    factory.species = species
    return factory


__all__ = [
    "AquaticEntity", "FlyingEntity", "GroundedEntity", "NaturalistEntity",
    "entity_factory",
]
