"""Multi-cell spatial index for entity broadphase queries."""

import math


class SpatialGrid:
    def __init__(self, cell_size=(16, 8, 16)):
        self.cell_size = tuple(int(value) for value in cell_size)
        self.cells = {}
        self.memberships = {}
        self.serials = {}
        self.next_serial = 0
        self.queries = 0
        self.candidates_returned = 0

    def clear(self):
        self.cells.clear()
        self.memberships.clear()
        self.serials.clear()
        self.next_serial = 0

    def cell_key(self, position):
        return tuple(
            math.floor((float(position[index]) + 0.5) / self.cell_size[index])
            for index in range(3)
        )

    def _keys_for_bounds(self, bounds):
        low = self.cell_key(bounds[:3])
        high = self.cell_key(bounds[3:])
        keys = set()
        for x in range(low[0], high[0] + 1):
            for y in range(low[1], high[1] + 1):
                for z in range(low[2], high[2] + 1):
                    keys.add((x, y, z))
        return keys

    @staticmethod
    def _bounds(entity):
        getter = getattr(entity, "get_visibility_bounds", None)
        if getter is None:
            getter = getattr(entity, "get_hitbox", None)
        if getter is not None:
            return tuple(getter())
        position = entity.position
        return (position[0] - 0.5, position[1] - 0.5, position[2] - 0.5,
                position[0] + 0.5, position[1] + 0.5, position[2] + 0.5)

    def add(self, entity):
        identity = id(entity)
        if identity not in self.serials:
            self.serials[identity] = self.next_serial
            self.next_serial += 1
        keys = self._keys_for_bounds(self._bounds(entity))
        previous = self.memberships.get(identity)
        if previous is not None and previous[1] == keys:
            return False
        serial = self.serials[identity]
        self.remove(entity)
        self.serials[identity] = serial
        self.memberships[identity] = (entity, keys)
        for key in keys:
            self.cells.setdefault(key, set()).add(identity)
        return True

    update = add

    def remove(self, entity):
        identity = id(entity)
        previous = self.memberships.pop(identity, None)
        if previous is None:
            self.serials.pop(identity, None)
            return False
        for key in previous[1]:
            cell = self.cells.get(key)
            if cell is None:
                continue
            cell.discard(identity)
            if not cell:
                self.cells.pop(key, None)
        return True

    def sync(self, entities):
        live = {id(entity) for entity in entities}
        for identity in list(self.memberships):
            if identity not in live:
                entity = self.memberships[identity][0]
                self.remove(entity)
        for entity in entities:
            if not getattr(entity, "is_dead", False):
                self.add(entity)

    def query_aabb(self, bounds):
        self.queries += 1
        # Most frames have no entities at all. Avoid enumerating thousands of
        # cells for render-distance queries when the result is known already.
        if not self.memberships:
            return []
        low = self.cell_key(bounds[:3])
        high = self.cell_key(bounds[3:])
        spans = tuple(high[axis] - low[axis] + 1 for axis in range(3))
        if min(spans) <= 0:
            return []
        cell_count = spans[0] * spans[1] * spans[2]
        if cell_count > max(32, len(self.memberships) * 4):
            # Large render/flock queries over a sparse world are cheaper as an
            # exact membership scan than as thousands of empty dict lookups.
            # Both branches return the same broadphase candidates and ordering.
            result = [
                entry[0] for entry in self.memberships.values()
                if any(low[0] <= key[0] <= high[0]
                       and low[1] <= key[1] <= high[1]
                       and low[2] <= key[2] <= high[2]
                       for key in entry[1])
            ]
        else:
            identities = set()
            for key in self._keys_for_bounds(bounds):
                identities.update(self.cells.get(key, ()))
            result = [self.memberships[identity][0] for identity in identities
                      if identity in self.memberships]
        result.sort(key=lambda entity: self.serials.get(id(entity), -1))
        self.candidates_returned += len(result)
        return result

    def query_radius(self, center, radius):
        radius = float(radius)
        bounds = (center[0] - radius, center[1] - radius, center[2] - radius,
                  center[0] + radius, center[1] + radius, center[2] + radius)
        return self.query_aabb(bounds)

    def query_segment(self, start, end, margin=0.0):
        bounds = tuple(min(start[index], end[index]) - margin for index in range(3)) + tuple(
            max(start[index], end[index]) + margin for index in range(3)
        )
        return self.query_aabb(bounds)


__all__ = ["SpatialGrid"]
