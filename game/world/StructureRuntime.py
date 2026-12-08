"""Headless persistent runtime for generated mob-spawner descriptors.

The host injects ``mob_factory(entity, position)`` and optional world queries.
No concrete mob, pyglet, audio, or settings module is imported here.  Time is
an explicit integer tick, making cooldown behavior reproducible in tests and
independent of frame rate.
"""

from __future__ import annotations

import copy
import hashlib
import math
from dataclasses import dataclass, field
from numbers import Integral, Real


def _integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise TypeError(f"{name} must be an integer")
    value = int(value)
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _descriptor(metadata):
    if not isinstance(metadata, dict):
        raise TypeError("A spawner descriptor must be a dictionary")
    result = copy.deepcopy(metadata)
    spawner_id = result.get("id")
    if not isinstance(spawner_id, str) or not spawner_id:
        raise ValueError("A spawner requires a stable non-empty string ID")
    position = result.get("position")
    if not isinstance(position, (list, tuple)) or len(position) != 3:
        raise ValueError("A spawner position must be [x, y, z]")
    result["position"] = [
        _integer(value, "spawner position", -(1 << 63)) for value in position
    ]
    entity = result.get("entity", "zombie")
    if not isinstance(entity, str) or not entity:
        raise ValueError("A spawner entity must be a non-empty string")
    result["entity"] = entity
    result["cooldown"] = _integer(
        result.get("cooldown", result.get("spawn_delay", 20)), "cooldown"
    )
    result["cap"] = _integer(result.get("cap", result.get("max_nearby", 4)), "cap")
    result["max_nearby"] = result["cap"]
    result["spawn_radius"] = _integer(result.get("spawn_radius", 3), "spawn_radius")
    result["spawn_attempts"] = _integer(
        result.get("spawn_attempts", 4), "spawn_attempts", 1
    )
    activation_range = result.get("activation_range", 24)
    if isinstance(activation_range, bool) or not isinstance(activation_range, Real):
        raise TypeError("activation_range must be numeric")
    activation_range = float(activation_range)
    if not math.isfinite(activation_range) or activation_range < 0:
        raise ValueError("activation_range must be finite and non-negative")
    result["activation_range"] = activation_range
    return result


def _block_name(value):
    if value is None:
        return "air"
    if isinstance(value, str):
        return value
    if isinstance(value, Integral):
        return "air" if int(value) == 0 else "solid"
    return str(getattr(value, "name", "solid"))


@dataclass
class _SpawnerState:
    descriptor: dict
    next_spawn_tick: int = 0
    sequence: int = 0
    mobs: list = field(default_factory=list)


class SpawnerRuntime:
    """Track unique spawners, cooldowns, and live spawned mobs.

    ``block_at(position)`` should return a block name, block object, ID, or
    ``None``.  When supplied, candidates need a safe solid floor and two air
    blocks.  ``safe_spawn(position, entity)`` can add custom validation.
    ``player_positions=None`` disables proximity gating; passing an iterable
    activates only spawners within their descriptor's ``activation_range``.
    """

    def __init__(
        self,
        mob_factory,
        block_at=None,
        global_cap=32,
        safe_spawn=None,
        is_alive=None,
    ):
        if not callable(mob_factory):
            raise TypeError("mob_factory must be callable")
        self.mob_factory = mob_factory
        self.block_at = block_at
        self.safe_spawn = safe_spawn
        self.is_alive = is_alive
        self.global_cap = _integer(global_cap, "global_cap")
        self._states = {}

    def register(self, descriptor):
        """Register once; rediscovery never resets cooldown or live caps."""
        normalized = _descriptor(descriptor)
        spawner_id = normalized["id"]
        if spawner_id in self._states:
            return False
        self._states[spawner_id] = _SpawnerState(normalized)
        return True

    def register_many(self, descriptors):
        if isinstance(descriptors, dict):
            descriptors = descriptors.get("spawners", [])
        return sum(self.register(descriptor) for descriptor in descriptors)

    def descriptors(self):
        return [
            copy.deepcopy(self._states[key].descriptor)
            for key in sorted(self._states)
        ]

    def _alive(self, mob):
        if mob is None:
            return False
        if self.is_alive is not None:
            return bool(self.is_alive(mob))
        if callable(getattr(mob, "alive", None)):
            return bool(mob.alive())
        if not bool(getattr(mob, "alive", True)):
            return False
        return not bool(
            getattr(mob, "dead", False) or getattr(mob, "removed", False)
        )

    def _prune(self, state=None):
        states = [state] if state is not None else list(self._states.values())
        for current in states:
            current.mobs = [mob for mob in current.mobs if self._alive(mob)]

    def attach_mob(self, spawner_id, mob):
        """Account for a host-restored mob without constructing a new one."""
        state = self._states[spawner_id]
        self._prune(state)
        if self._alive(mob) and all(mob is not current for current in state.mobs):
            state.mobs.append(mob)

    def detach_mob(self, mob):
        for state in self._states.values():
            state.mobs = [current for current in state.mobs if current is not mob]

    notify_removed = detach_mob

    def active_count(self, spawner_id=None):
        if spawner_id is not None:
            state = self._states[spawner_id]
            self._prune(state)
            return len(state.mobs)
        self._prune()
        return sum(len(state.mobs) for state in self._states.values())

    @staticmethod
    def _players(player_positions):
        if player_positions is None:
            return None
        if (
            isinstance(player_positions, (list, tuple))
            and len(player_positions) == 3
            and all(isinstance(value, Real) for value in player_positions)
        ):
            player_positions = [player_positions]
        players = []
        for position in player_positions:
            if len(position) != 3:
                raise ValueError("Player positions must contain x, y, z")
            players.append(tuple(float(value) for value in position))
        return players

    @staticmethod
    def _near_player(position, players, activation_range):
        if players is None:
            return True
        return any(
            sum((position[index] - player[index]) ** 2 for index in range(3))
            <= activation_range**2
            for player in players
        )

    @staticmethod
    def _offsets(descriptor, sequence):
        radius = descriptor["spawn_radius"]
        offsets = [
            (dx, dy, dz)
            for dx in range(-radius, radius + 1)
            for dy in (0, 1, -1)
            for dz in range(-radius, radius + 1)
            if dx or dy or dz
        ]
        offsets.sort(
            key=lambda offset: (
                abs(offset[0]) + abs(offset[1]) + abs(offset[2]),
                offset[1],
                offset[0],
                offset[2],
            )
        )
        digest = hashlib.sha256(
            f"{descriptor['id']}\0{sequence}".encode("utf-8")
        ).digest()
        start = int.from_bytes(digest[:8], "big") % len(offsets)
        return offsets[start:] + offsets[:start]

    def _safe(self, position, entity, block_at, safe_spawn):
        if safe_spawn is not None and not safe_spawn(position, entity):
            return False
        if block_at is None:
            return True
        current = _block_name(block_at(position))
        above = _block_name(block_at((position[0], position[1] + 1, position[2])))
        below = _block_name(block_at((position[0], position[1] - 1, position[2])))
        if current not in ("air", "") or above not in ("air", ""):
            return False
        return below not in ("air", "", "water", "lava", "cactus")

    def tick(
        self,
        now,
        player_positions=None,
        peaceful=False,
        *,
        block_at=None,
        safe_spawn=None,
        is_loaded=None,
    ):
        """Spawn at most one mob per ready spawner and return new mob objects."""
        now = _integer(now, "now")
        players = self._players(player_positions)
        block_at = self.block_at if block_at is None else block_at
        safe_spawn = self.safe_spawn if safe_spawn is None else safe_spawn
        self._prune()
        if peaceful:
            return []

        spawned = []
        active_global = self.active_count()
        for spawner_id in sorted(self._states):
            if active_global >= self.global_cap:
                break
            state = self._states[spawner_id]
            descriptor = state.descriptor
            if now < state.next_spawn_tick or len(state.mobs) >= descriptor["cap"]:
                continue
            position = descriptor["position"]
            if is_loaded is not None and not is_loaded(position):
                continue
            if not self._near_player(position, players, descriptor["activation_range"]):
                continue

            offsets = self._offsets(descriptor, state.sequence)
            state.sequence += 1
            state.next_spawn_tick = now + descriptor["cooldown"]
            made_spawn = False
            for attempt in range(min(descriptor["spawn_attempts"], len(offsets))):
                dx, dy, dz = offsets[attempt]
                candidate = (position[0] + dx, position[1] + dy, position[2] + dz)
                if not self._safe(candidate, descriptor["entity"], block_at, safe_spawn):
                    continue
                mob = self.mob_factory(descriptor["entity"], candidate)
                if mob is None:
                    continue
                state.mobs.append(mob)
                spawned.append(mob)
                active_global += 1
                made_spawn = True
                break
            if not made_spawn:
                # The deterministic next sequence chooses a new rotation on
                # the next ready tick rather than retrying one blocked point.
                continue
        return spawned

    update = tick

    def to_dict(self):
        """Persist descriptors/cooldowns; live mob entities remain host-owned."""
        return {
            "version": 1,
            "global_cap": self.global_cap,
            "spawners": [
                {
                    "descriptor": copy.deepcopy(state.descriptor),
                    "next_spawn_tick": state.next_spawn_tick,
                    "sequence": state.sequence,
                }
                for _, state in sorted(self._states.items())
            ],
        }

    def restore(self, metadata):
        if metadata.get("version") != 1:
            raise ValueError("Unsupported spawner-runtime version")
        self.global_cap = _integer(metadata.get("global_cap", 32), "global_cap")
        for saved in metadata.get("spawners", []):
            descriptor = saved["descriptor"]
            self.register(descriptor)
            state = self._states[descriptor["id"]]
            state.next_spawn_tick = _integer(
                saved.get("next_spawn_tick", 0), "next_spawn_tick"
            )
            state.sequence = _integer(saved.get("sequence", 0), "sequence")
        return self

    @classmethod
    def from_dict(cls, metadata, mob_factory, **kwargs):
        kwargs.setdefault("global_cap", metadata.get("global_cap", 32))
        return cls(mob_factory, **kwargs).restore(metadata)


__all__ = ["SpawnerRuntime"]
