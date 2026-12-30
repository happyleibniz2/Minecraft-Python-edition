"""TaCZ — native adaptation of the Time And Cataz gun mod.

Recreates TaCZ's gunplay identity on the voxel engine: hold a weapon and
right-click to fire.  Each shot is a hitscan raycast aligned with the
crosshair, complete with a tracer, muzzle flash, impact/blood particles,
recoil, a per-weapon magazine and ``R`` to reload.  Twelve iconic weapons
cover pistols, SMGs, assault rifles, shotguns, snipers, an LMG and an RPG
(the RPG detonates with splash damage).

Everything runs off the engine's existing ``item_used`` event (right-click),
so no player-input plumbing was added: when the held item is one of this
mod's guns the handler fires and returns ``True`` to cancel the vanilla
right-click (block place / UI open).

Out of scope for this engine, by design: the original's 3D weapon models,
attachments, ballistics-drop and HUD.  The gunplay — the thing TaCZ is known
for — is what is recreated.  Weapon icons are extracted from the original
mod's asset pack (GPL3 / CC BY-NC-ND, Serene Wave Studio / Timeless Squad).
"""

import math
import time
from random import uniform

#: gun id -> stats.  ``damage`` is per projectile, ``fire_delay`` seconds
#: between shots at fire-rate 1.0, ``mag`` magazine size, ``pellets``
#: projectiles per shot (shotguns), ``range`` blocks, ``recoil`` kick strength.
GUNS = {
    "deagle":   {"damage": 8.0,  "fire_delay": 0.30, "mag": 8,  "pellets": 1, "range": 45, "recoil": 0.55, "kind": "pistol"},
    "glock_17": {"damage": 5.0,  "fire_delay": 0.16, "mag": 18, "pellets": 1, "range": 38, "recoil": 0.30, "kind": "pistol"},
    "hk_mp5a5": {"damage": 4.5,  "fire_delay": 0.08, "mag": 25, "pellets": 1, "range": 32, "recoil": 0.22, "kind": "smg"},
    "ump45":    {"damage": 5.0,  "fire_delay": 0.10, "mag": 25, "pellets": 1, "range": 32, "recoil": 0.28, "kind": "smg"},
    "ak47":     {"damage": 7.0,  "fire_delay": 0.12, "mag": 30, "pellets": 1, "range": 55, "recoil": 0.50, "kind": "rifle"},
    "m4a1":     {"damage": 6.0,  "fire_delay": 0.10, "mag": 30, "pellets": 1, "range": 55, "recoil": 0.40, "kind": "rifle"},
    "m870":     {"damage": 3.0,  "fire_delay": 0.90, "mag": 6,  "pellets": 8, "range": 22, "recoil": 0.85, "kind": "shotgun"},
    "m1014":    {"damage": 3.0,  "fire_delay": 0.40, "mag": 5,  "pellets": 7, "range": 22, "recoil": 0.70, "kind": "shotgun"},
    "ai_awp":   {"damage": 22.0, "fire_delay": 1.30, "mag": 5,  "pellets": 1, "range": 90, "recoil": 1.00, "kind": "sniper"},
    "kar98":    {"damage": 18.0, "fire_delay": 1.00, "mag": 5,  "pellets": 1, "range": 90, "recoil": 0.90, "kind": "sniper"},
    "m249":     {"damage": 5.5,  "fire_delay": 0.09, "mag": 60, "pellets": 1, "range": 55, "recoil": 0.38, "kind": "lmg"},
    "rpg7":     {"damage": 40.0, "fire_delay": 2.20, "mag": 1,  "pellets": 1, "range": 70, "recoil": 1.20, "kind": "explosive"},
}

MUZZLE_COLOR = (1.00, 0.95, 0.70)
TRACER_COLOR = (1.00, 0.85, 0.45)
IMPACT_COLOR = (0.78, 0.74, 0.68)
BLOOD_COLOR = (0.72, 0.12, 0.12)
EXPLOSION_COLOR = (1.00, 0.55, 0.20)
EXPLOSION_CORE = (1.00, 0.85, 0.40)

RELOAD_KEY = ord("r")

_SETTING_KEYS = (
    "damage", "fire_rate", "recoil", "tracers", "muzzle_flash",
    "gun_sounds", "infinite_ammo", "explosive_rounds",
)


class TacZ:
    """Weapon registry, ammo state and the fire/reload event handlers."""

    def __init__(self, api, mod_id="tacz"):
        self.api = api
        self.mod_id = mod_id
        self.config = {}
        self.mags = {}        # gun id -> rounds remaining in the magazine
        self.last_shot = {}   # gun id -> monotonic timestamp of the last shot
        self._register_settings()
        self._load_config()

    # -- configuration ----------------------------------------------------
    def _register_settings(self):
        api = self.api
        api.register_setting("damage", "Damage", "float", 1.0,
                             minimum=0.1, maximum=5.0)
        api.register_setting("fire_rate", "Fire rate", "float", 1.0,
                             minimum=0.25, maximum=4.0)
        api.register_setting("recoil", "Recoil", "bool", True)
        api.register_setting("tracers", "Tracers", "bool", True)
        api.register_setting("muzzle_flash", "Muzzle flash", "bool", True)
        api.register_setting("gun_sounds", "Gun sounds", "bool", True)
        api.register_setting("infinite_ammo", "Infinite ammo", "bool", False)
        api.register_setting("explosive_rounds", "Explosive RPG rounds", "bool", True)

    def _load_config(self):
        for key in _SETTING_KEYS:
            self.config[key] = self.api.get_setting(key)

    def on_setting_changed(self, mod_id, key, value):
        if mod_id == self.mod_id and key in self.config:
            self.config[key] = value

    # -- ammo -------------------------------------------------------------
    def _mag_size(self, gun):
        return GUNS[gun]["mag"]

    def _ammo_left(self, gun):
        if gun not in self.mags:
            self.mags[gun] = self._mag_size(gun)
        return self.mags[gun]

    def _consume_ammo(self, gun):
        if self.config.get("infinite_ammo", False):
            return
        self.mags[gun] = max(0, self._ammo_left(gun) - 1)

    def reload(self, gun):
        self.mags[gun] = self._mag_size(gun)

    # -- helpers ----------------------------------------------------------
    @staticmethod
    def _held_item(scene):
        player = getattr(scene, "player", None)
        inventory = getattr(player, "inventory", None)
        if inventory is None:
            return None
        try:
            stack = inventory.inventory[inventory.activeInventory]
        except (KeyError, IndexError, TypeError):
            return None
        if not stack or not stack[0]:
            return None
        return stack[0]

    @staticmethod
    def _normalize(vector):
        length = math.sqrt(sum(component * component for component in vector))
        if length <= 1e-9:
            return (0.0, 0.0, 1.0)
        return tuple(component / length for component in vector)

    @staticmethod
    def _spread(direction, amount):
        if amount <= 0:
            return direction
        return tuple(component + uniform(-amount, amount) for component in direction)

    @staticmethod
    def _muzzle_point(position, direction):
        return (
            position[0] + direction[0] * 0.6,
            position[1] + 1.25 + direction[1] * 0.6,
            position[2] + direction[2] * 0.6,
        )

    @staticmethod
    def _distance(first, second):
        return math.sqrt(sum((first[index] - second[index]) ** 2
                             for index in range(3)))

    def _raycast(self, scene, origin, direction, range_):
        """Return ``{entity, block, point}`` for one hitscan ray."""
        entity = None
        hit_entity = getattr(scene, "hitTestEntity", None)
        if hit_entity is not None:
            try:
                entity = hit_entity(origin, direction, range_)
            except Exception:
                entity = None
        block = None
        cubes = getattr(getattr(scene, "cubes", None), "hitTest", None)
        if cubes is not None:
            try:
                block, _previous = cubes(origin, direction, int(math.ceil(range_)))
            except Exception:
                block = None
        if entity is not None:
            point = tuple(getattr(entity, "position", origin))
        elif block is not None:
            point = (block[0] + 0.5, block[1] + 0.5, block[2] + 0.5)
        else:
            point = tuple(origin[index] + direction[index] * range_
                          for index in range(3))
        return {"entity": entity, "block": block, "point": point}

    @staticmethod
    def _tracer(particles, muzzle, impact):
        delta = tuple(impact[index] - muzzle[index] for index in range(3))
        distance = math.sqrt(sum(component * component for component in delta))
        steps = max(2, min(8, int(distance / 3.0)))
        for index in range(steps + 1):
            ratio = index / steps
            point = tuple(muzzle[axis] + delta[axis] * ratio for axis in range(3))
            particles.add_spark(point, TRACER_COLOR, count=1, spread=0.02,
                                life=0.12, drift=0.0)

    @staticmethod
    def _hurt(entity, damage, attacker):
        hurt = getattr(entity, "hurt", None)
        if hurt is None:
            return
        try:
            hurt(damage, attacker)
        except TypeError:
            try:
                hurt(damage)
            except Exception:
                pass
        except Exception:
            pass

    def _play_sound(self, scene, position):
        block_sound = getattr(scene, "blockSound", None)
        if block_sound is None:
            return
        boom = getattr(block_sound, "playBoomSound", None)
        if boom is None:
            return
        try:
            boom(position)
        except Exception:
            pass

    def _recoil(self, player, amount):
        shake = getattr(player, "cameraShake", None)
        if isinstance(shake, (list, tuple)) and len(shake) >= 1:
            try:
                shake[0] = max(-0.1, min(0.1, -0.05 * amount))
            except (TypeError, IndexError):
                pass

    # -- events -----------------------------------------------------------
    def on_item_used(self, scene, player, stack, slot, block, placement, entity):
        """Fire when the held item is one of our guns; cancel the vanilla use."""
        if not stack or not stack[0] or stack[0] not in GUNS:
            return None
        self._fire(scene, player, stack[0])
        return True

    def on_key(self, scene, symbol):
        if symbol != RELOAD_KEY:
            return None
        gun = self._held_item(scene)
        if gun not in GUNS:
            return None
        self.reload(gun)
        return True

    # -- firing -----------------------------------------------------------
    def _fire(self, scene, player, gun):
        stats = GUNS[gun]
        now = time.monotonic()
        rate = max(0.05, float(self.config.get("fire_rate", 1.0)))
        if now - self.last_shot.get(gun, -1e9) < stats["fire_delay"] / rate:
            return
        infinite = bool(self.config.get("infinite_ammo", False))
        if not infinite and self._ammo_left(gun) <= 0:
            return
        self.last_shot[gun] = now
        if not infinite:
            self._consume_ammo(gun)

        particles = getattr(scene, "particles", None)
        position = getattr(player, "position", None)
        sight = getattr(player, "get_sight_vector", None)
        if position is None or sight is None:
            return
        direction = self._normalize(sight())
        muzzle = self._muzzle_point(position, direction)
        if particles is not None and self.config.get("muzzle_flash", True):
            particles.add_spark(muzzle, MUZZLE_COLOR, count=4, spread=0.08,
                                life=0.12, drift=0.12)

        pellets = max(1, int(stats["pellets"]))
        spread = 0.015 if pellets == 1 else 0.06
        damage = float(stats["damage"]) * float(self.config.get("damage", 1.0))
        explosive = (stats["kind"] == "explosive"
                     and self.config.get("explosive_rounds", True))
        hits = {}
        for _ in range(pellets):
            ray = self._spread(direction, spread)
            impact = self._raycast(scene, position, ray, float(stats["range"]))
            point = impact["point"]
            if particles is not None and self.config.get("tracers", True):
                self._tracer(particles, muzzle, point)
            if explosive:
                self._explode(scene, player, point, damage, particles)
                break
            target = impact["entity"]
            if target is not None:
                hits[target] = hits.get(target, 0.0) + damage
                if particles is not None:
                    particles.add_spark(point, BLOOD_COLOR, count=5, spread=0.2,
                                        life=0.4, rise=0.05, drift=0.2)
            elif impact["block"] is not None and particles is not None:
                particles.add_spark(point, IMPACT_COLOR, count=5, spread=0.15,
                                    life=0.35, drift=0.2)

        for target, total in hits.items():
            self._hurt(target, total, player)
        if self.config.get("gun_sounds", True):
            self._play_sound(scene, position)
        if self.config.get("recoil", True):
            self._recoil(player, float(stats["recoil"]))

    def _explode(self, scene, player, point, damage, particles):
        if particles is not None:
            particles.add_spark(point, EXPLOSION_CORE, count=14, spread=0.55,
                                life=0.45, drift=0.5)
            particles.add_spark(point, EXPLOSION_COLOR, count=22, spread=0.95,
                                life=0.6, drift=0.6)
        radius = 3.5
        entities = getattr(scene, "entity", None)
        if entities:
            for target in list(entities):
                if target is player or getattr(target, "is_dead", False):
                    continue
                target_pos = getattr(target, "position", None)
                if target_pos is None:
                    continue
                distance = self._distance(point, target_pos)
                if distance <= radius:
                    falloff = 1.0 - distance / radius
                    self._hurt(target, damage * (0.4 + 0.6 * falloff), player)
        self._play_sound(scene, point)


def pre_init(api):
    tacz = TacZ(api)
    for gun in GUNS:
        api.register_item(
            gun, api.get_asset_path(f"assets/textures/item/{gun}.png"), 1)
    api.register_item(
        "ammo_box", api.get_asset_path("assets/textures/item/ammo_box.png"), 16)
    api.subscribe("item_used", tacz.on_item_used)
    api.subscribe("game_key", tacz.on_key)
    api.subscribe("mod_setting_changed", tacz.on_setting_changed)