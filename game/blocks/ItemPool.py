"""Fixed item-entity slots with monotonic IDs and safe reuse."""

from copy import deepcopy
from dataclasses import dataclass
from random import randint


@dataclass
class DroppedItemSlot:
    index: int
    active: bool = False
    entity_id: int = -1
    position: list = None
    name: str = ""
    spread: float = 0.0
    bob: list = None
    rotation: float = 0.0
    render_all: bool = True
    velocity: list = None
    pickup_delay: float = 0.0
    count: int = 1
    metadata: object = None

    def __post_init__(self):
        if self.position is None:
            self.position = [0.0, 0.0, 0.0]
        if self.velocity is None:
            self.velocity = [0.0, 0.0, 0.0]
        if self.bob is None:
            self.bob = [0.0, "-"]

    def reset(self, entity_id, coords, name, render_all, velocity, pickup_delay, count,
              metadata=None):
        self.active = True
        self.entity_id = entity_id
        self.position[:] = coords
        self.name = str(name)
        self.spread = randint(0, 2) / 10
        self.bob[:] = (0.0, "-")
        self.rotation = 0.0
        self.render_all = bool(render_all)
        self.velocity[:] = velocity
        self.pickup_delay = float(pickup_delay)
        self.count = max(1, int(count))
        self.metadata = deepcopy(metadata)

    def clear(self):
        self.active = False
        self.entity_id = -1
        self.name = ""
        self.position[:] = (0.0, 0.0, 0.0)
        self.velocity[:] = (0.0, 0.0, 0.0)
        self.bob[:] = (0.0, "-")
        self.spread = self.rotation = 0.0
        self.render_all = True
        self.pickup_delay = 0.0
        self.count = 1
        self.metadata = None


class ItemEntityPool:
    def __init__(self, capacity=512):
        self.capacity = max(1, int(capacity))
        self.slots = [DroppedItemSlot(index) for index in range(self.capacity)]
        self.free = list(range(self.capacity - 1, -1, -1))
        self.blocks = {}
        self.next_id = 0
        self.spawns = 0
        self.releases = 0

    def add(self, coords, name, render_all=True, velocity=None, pickup_delay=0.0, count=1,
            metadata=None):
        if not self.free:
            return None
        index = self.free.pop()
        entity_id = self.next_id
        self.next_id += 1
        slot = self.slots[index]
        slot.reset(entity_id, coords, name, render_all,
                   velocity or (0.0, 0.0, 0.0), pickup_delay, count, metadata)
        self.blocks[entity_id] = slot
        self.spawns += 1
        return entity_id

    def release(self, entity_id):
        slot = self.blocks.pop(entity_id, None)
        if slot is None:
            return False
        slot.clear()
        self.free.append(slot.index)
        self.releases += 1
        return True

    def active(self):
        # A pickup can release/reuse a slot during iteration. Visit only the
        # live IDs present at the start rather than scanning all 512 slots.
        for entity_id,slot in tuple(self.blocks.items()):
            if slot.entity_id==entity_id:
                yield slot

    def clear(self):
        for entity_id in list(self.blocks):
            self.release(entity_id)

    def __len__(self):
        return len(self.blocks)


__all__ = ["DroppedItemSlot", "ItemEntityPool"]
