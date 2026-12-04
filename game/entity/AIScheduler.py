"""Staggered AI decisions with persistent NumPy navigation scratch arrays."""

import math
from dataclasses import dataclass

import numpy as np


@dataclass
class AIState:
    serial: int
    remaining: float
    accumulator: float = 0.0


class EntityAIScheduler:
    NEAR_INTERVAL = 0.05
    MID_INTERVAL = 0.25
    FAR_INTERVAL = 1.0
    SLEEP_DISTANCE = 96.0

    def __init__(self, vector_threshold=8):
        self.vector_threshold = max(0, int(vector_threshold))
        self.states = {}
        self.next_serial = 0
        self.capacity = 0
        self.vector_runs = 0
        self.scheduled_decisions = 0
        self.slept = 0
        self._allocate(0)

    def _allocate(self, capacity):
        capacity = max(16, int(capacity))
        if capacity <= self.capacity:
            return
        self.capacity = capacity
        self.positions = np.zeros((capacity, 3), dtype=np.float64)
        self.targets = np.full((capacity, 2), np.nan, dtype=np.float64)
        self.speeds = np.zeros(capacity, dtype=np.float64)
        self.player_distance = np.zeros(capacity, dtype=np.float64)
        self.player_3d_distance = np.zeros(capacity, dtype=np.float64)
        self.target_distance = np.zeros(capacity, dtype=np.float64)
        self.player_yaw = np.zeros(capacity, dtype=np.float64)
        self.target_yaw = np.zeros(capacity, dtype=np.float64)
        self.steps = np.zeros(capacity, dtype=np.float64)

    def clear(self):
        self.states.clear()
        self.next_serial = 0
        self.slept = 0

    def _state(self, entity):
        identity = id(entity)
        state = self.states.get(identity)
        if state is None:
            serial = self.next_serial
            self.next_serial += 1
            # Low-discrepancy deterministic offsets avoid synchronized AI bursts.
            offset = ((serial * 0.6180339887498949) % 1.0) * self.NEAR_INTERVAL
            state = self.states[identity] = AIState(serial, offset)
        return state

    def update(self, entities, player_position, dt):
        dt = max(0.0, float(dt))
        active = [entity for entity in entities
                  if getattr(entity, "_uses_staggered_ai", False)
                  and not getattr(entity, "is_dead", False)]
        live = {id(entity) for entity in active}
        for identity in list(self.states):
            if identity not in live:
                self.states.pop(identity, None)
        if not active:
            return 0
        self._navigation(active, player_position, dt)
        decisions = 0
        self.slept = 0
        for entity in active:
            state = self._state(entity)
            distance = entity._vector_player_distance
            sleeping = distance > self.SLEEP_DISTANCE
            entity._ai_sleep = sleeping
            entity._ai_decision_ready = False
            entity._ai_decision_dt = 0.0
            if sleeping:
                state.accumulator = 0.0
                state.remaining = 0.0
                self.slept += 1
                continue
            if distance <= 32.0:
                interval = self.NEAR_INTERVAL
            elif distance <= 64.0:
                interval = self.MID_INTERVAL
            else:
                interval = self.FAR_INTERVAL
            state.remaining -= dt
            state.accumulator += dt
            if state.remaining > 0.0:
                continue
            entity._ai_decision_ready = True
            entity._ai_decision_dt = state.accumulator
            state.accumulator = 0.0
            state.remaining = max(interval * 0.25, interval + state.remaining)
            decisions += 1
        self.scheduled_decisions += decisions
        return decisions

    def _navigation(self, entities, player_position, dt):
        count = len(entities)
        self._allocate(max(16, 1 << (count - 1).bit_length()))
        positions = self.positions[:count]
        targets = self.targets[:count]
        for index, entity in enumerate(entities):
            positions[index] = entity.position
            target = getattr(entity, "target", None)
            targets[index] = (np.nan, np.nan) if target is None else target
            self.speeds[index] = float(getattr(entity, "speed", 0.0))

        if count >= self.vector_threshold:
            self._navigation_vectorized(entities, player_position, dt, positions, targets)
        else:
            self._navigation_scalar(entities, player_position, dt)

    def _navigation_scalar(self, entities, player_position, dt):
        for index, entity in enumerate(entities):
            dx = player_position[0] - entity.position[0]
            dy = player_position[1] - entity.position[1]
            dz = player_position[2] - entity.position[2]
            self.player_distance[index] = math.hypot(dx, dz)
            self.player_3d_distance[index] = math.sqrt(dx * dx + dy * dy + dz * dz)
            self.player_yaw[index] = math.degrees(math.atan2(dx, dz))
            target = getattr(entity, "target", None)
            if target is None:
                self.target_distance[index] = np.nan
                self.target_yaw[index] = np.nan
            else:
                tx = target[0] - entity.position[0]
                tz = target[1] - entity.position[2]
                self.target_distance[index] = math.hypot(tx, tz)
                self.target_yaw[index] = math.degrees(math.atan2(tx, tz))
            self.steps[index] = (entity.speed * dt
                                 * float(getattr(entity, "_ai_speed_scale", 1.0)))
            self._store_navigation(entity, index)

    def _store_navigation(self, entity, index):
        entity._vector_player_distance = float(self.player_distance[index])
        entity._vector_player_3d_distance = float(self.player_3d_distance[index])
        entity._vector_player_yaw = float(self.player_yaw[index])
        entity._vector_target_distance = float(self.target_distance[index])
        entity._vector_target_yaw = float(self.target_yaw[index])
        entity._vector_step = float(self.steps[index])

    def _navigation_vectorized(self, entities, player_position, dt, positions, targets):
        # Kept as a separate method for profilers and deterministic parity tests.
        count = len(entities)
        player_delta = np.asarray(player_position, dtype=np.float64) - positions
        horizontal = player_delta[:, (0, 2)]
        self.player_distance[:count] = np.sqrt(np.sum(horizontal * horizontal, axis=1))
        self.player_3d_distance[:count] = np.sqrt(np.sum(player_delta * player_delta, axis=1))
        self.player_yaw[:count] = np.degrees(np.arctan2(player_delta[:, 0], player_delta[:, 2]))
        target_delta = targets - positions[:, (0, 2)]
        self.target_distance[:count] = np.sqrt(np.sum(target_delta * target_delta, axis=1))
        self.target_yaw[:count] = np.degrees(np.arctan2(target_delta[:, 0], target_delta[:, 1]))
        scales = np.fromiter(
            (float(getattr(entity, "_ai_speed_scale", 1.0)) for entity in entities),
            dtype=np.float64, count=count,
        )
        self.steps[:count] = self.speeds[:count] * dt * scales
        self.vector_runs += 1
        for index, entity in enumerate(entities):
            self._store_navigation(entity, index)


__all__ = ["AIState", "EntityAIScheduler"]
