"""Deterministic, headless chest loot and persistent chest inventories.

The module deliberately has no rendering, audio, or game-singleton imports.
Slots are represented in metadata as either ``None`` or
``{"item": "stone", "count": 4}`` dictionaries.
"""

from __future__ import annotations

import hashlib
import random
from numbers import Integral


_TOOL_KINDS = ("pickaxe", "axe", "shovel", "hoe", "sword")
_TOOL_ITEMS = tuple(
    f"{tier}_{kind}"
    for tier in ("iron", "golden", "diamond")
    for kind in _TOOL_KINDS
)
_BASIC_ITEMS = (
    "stone",
    "dirt",
    "cobblestone",
    "torch",
    "water_bucket",
    "book_and_quill",
)

# Keep loot within item names implemented by game.Items.  In particular, the
# game calls the gold tier "golden" and has no standalone redstone dust item.
SUPPORTED_LOOT_ITEMS = frozenset(_BASIC_ITEMS + _TOOL_ITEMS)
UNSTACKABLE_ITEMS = frozenset(
    _TOOL_ITEMS + ("water_bucket", "book_and_quill")
)

# name, weight, minimum count, maximum count
LOOT_TABLES = {
    "dungeon": (
        ("stone", 24, 3, 10),
        ("dirt", 18, 3, 9),
        ("cobblestone", 20, 3, 10),
        ("torch", 20, 2, 6),
        ("water_bucket", 3, 1, 1),
        ("book_and_quill", 4, 1, 1),
        ("iron_pickaxe", 4, 1, 1),
        ("iron_sword", 3, 1, 1),
        ("golden_pickaxe", 2, 1, 1),
        ("golden_sword", 2, 1, 1),
        ("diamond_pickaxe", 1, 1, 1),
    ),
    "ruined_portal": (
        ("stone", 12, 2, 7),
        ("cobblestone", 12, 2, 7),
        ("torch", 14, 2, 5),
        ("water_bucket", 5, 1, 1),
        ("book_and_quill", 5, 1, 1),
        ("iron_pickaxe", 6, 1, 1),
        ("iron_axe", 5, 1, 1),
        ("golden_pickaxe", 8, 1, 1),
        ("golden_axe", 7, 1, 1),
        ("golden_sword", 7, 1, 1),
        ("diamond_pickaxe", 2, 1, 1),
        ("diamond_sword", 1, 1, 1),
    ),
}


def max_stack_size(item):
    """Return the supported stack limit without importing the game registry."""
    if item not in SUPPORTED_LOOT_ITEMS:
        raise ValueError(f"Unsupported loot item: {item!r}")
    return 1 if item in UNSTACKABLE_ITEMS else 64


def _stable_rng(seed, key, namespace):
    payload = f"{seed!s}\0{namespace!s}\0{key!s}".encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return random.Random(int.from_bytes(digest, "big"))


def _weighted_entry(rng, entries):
    total = sum(entry[1] for entry in entries)
    roll = rng.randrange(total)
    for entry in entries:
        roll -= entry[1]
        if roll < 0:
            return entry
    return entries[-1]  # pragma: no cover - all table weights are positive


def _stack(item, count):
    if not isinstance(item, str) or not item:
        raise ValueError("A slot item must be a non-empty string")
    if item not in SUPPORTED_LOOT_ITEMS:
        raise ValueError(f"Unsupported loot item: {item!r}")
    if isinstance(count, bool) or not isinstance(count, Integral):
        raise TypeError("A slot count must be an integer")
    count = int(count)
    if not 1 <= count <= max_stack_size(item):
        raise ValueError(
            f"Invalid count {count} for {item!r}; maximum is {max_stack_size(item)}"
        )
    return {"item": item, "count": count}


def _coerce_stack(value, count=None):
    if value is None or value == "":
        if count not in (None, 0):
            raise ValueError("An empty slot cannot have a positive count")
        return None
    if isinstance(value, dict):
        if count is not None:
            raise ValueError("Count must be inside a slot dictionary")
        unknown = set(value) - {"item", "count"}
        if unknown:
            raise ValueError(f"Unknown slot fields: {sorted(unknown)!r}")
        if set(value) != {"item", "count"}:
            raise ValueError("A slot dictionary requires item and count")
        return _stack(value["item"], value["count"])
    if isinstance(value, (list, tuple)):
        if count is not None or len(value) != 2:
            raise ValueError("A slot sequence must be [item, count]")
        if not value[0] and value[1] == 0:
            return None
        return _stack(value[0], value[1])
    if count is None:
        count = 1
    return _stack(value, count)


class ChestInventory:
    """A fixed 27-slot inventory whose mutations are always validated."""

    SIZE = 27

    def __init__(self, slots=None):
        if slots is None:
            self._slots = [None] * self.SIZE
            return
        if isinstance(slots, ChestInventory):
            slots = slots.to_metadata()
        elif isinstance(slots, dict) and "slots" in slots:
            slots = slots["slots"]
        if not isinstance(slots, (list, tuple)) or len(slots) != self.SIZE:
            raise ValueError("A chest requires exactly 27 slots")
        self._slots = [None] * self.SIZE
        for index, value in enumerate(slots):
            self._slots[index] = _coerce_stack(value)

    @classmethod
    def from_metadata(cls, metadata):
        return cls(metadata)

    @staticmethod
    def _index(index):
        if isinstance(index, bool) or not isinstance(index, Integral):
            raise TypeError("A chest slot index must be an integer")
        index = int(index)
        if not 0 <= index < ChestInventory.SIZE:
            raise IndexError("Chest slot index must be in range(27)")
        return index

    def __len__(self):
        return self.SIZE

    def __iter__(self):
        return iter(self.to_metadata())

    def __getitem__(self, index):
        value = self._slots[self._index(index)]
        return None if value is None else dict(value)

    def __setitem__(self, index, value):
        self._slots[self._index(index)] = _coerce_stack(value)

    def __eq__(self, other):
        return isinstance(other, ChestInventory) and self._slots == other._slots

    @property
    def slots(self):
        """A copy; use :meth:`set_slot` or item assignment to mutate."""
        return self.to_metadata()

    def get_slot(self, index):
        return self[index]

    def set_slot(self, index, item, count=None):
        self._slots[self._index(index)] = _coerce_stack(item, count)

    def clear_slot(self, index):
        self._slots[self._index(index)] = None

    def add(self, item, count=1):
        """Add items, returning the count that did not fit."""
        if isinstance(count, bool) or not isinstance(count, Integral):
            raise TypeError("An item count must be an integer")
        remaining = int(count)
        if remaining < 1:
            raise ValueError("An item count must be positive")
        limit = max_stack_size(item)
        for existing in self._slots:
            if remaining and existing is not None and existing["item"] == item:
                moved = min(limit - existing["count"], remaining)
                if moved > 0:
                    existing["count"] += moved
                    remaining -= moved
        for index in range(self.SIZE):
            if remaining and self._slots[index] is None:
                moved = min(limit, remaining)
                self._slots[index] = {"item": item, "count": moved}
                remaining -= moved
        return remaining

    def take_all(self):
        """Return and remove every stack, preserving empty chest state."""
        stacks = [dict(slot) for slot in self._slots if slot is not None]
        self._slots = [None] * self.SIZE
        return stacks

    def is_empty(self):
        return all(slot is None for slot in self._slots)

    def copy(self):
        return ChestInventory(self.to_metadata())

    def to_metadata(self):
        return [None if slot is None else dict(slot) for slot in self._slots]

    def to_game_slots(self):
        """Return the ``[name, count]`` convention used by game.Inventory."""
        return [
            ["", 0] if slot is None else [slot["item"], slot["count"]]
            for slot in self._slots
        ]


def generate_loot(seed, chest_id, table="dungeon"):
    """Roll a chest solely from its world seed, stable ID, and table name.

    Repeating this pure operation never advances global random state.  Use
    :class:`LootStore` when opened/mutated inventories must be retained.
    """
    if table not in LOOT_TABLES:
        raise ValueError(f"Unknown loot table: {table!r}")
    rng = _stable_rng(seed, chest_id, table)
    entries = LOOT_TABLES[table]
    roll_count = rng.randint(5, 8) if table == "dungeon" else rng.randint(4, 7)
    slot_indices = rng.sample(range(ChestInventory.SIZE), roll_count)
    inventory = ChestInventory()
    for index in slot_indices:
        item, _weight, minimum, maximum = _weighted_entry(rng, entries)
        inventory.set_slot(index, item, rng.randint(minimum, maximum))
    return inventory


def generate_loot_metadata(seed, chest_id, table="dungeon"):
    return generate_loot(seed, chest_id, table).to_metadata()


class LootStore:
    """Persistent one-time rolls keyed by chest ID.

    ``get`` returns the retained inventory, not a fresh roll.  Taking items or
    editing slots therefore survives subsequent opens and chunk rediscovery.
    """

    def __init__(self, seed):
        self.seed = int(seed) if isinstance(seed, Integral) else str(seed)
        self._chests = {}

    def get(self, chest_id, table="dungeon"):
        chest_id = str(chest_id)
        if chest_id not in self._chests:
            self._chests[chest_id] = (table, generate_loot(self.seed, chest_id, table))
        stored_table, inventory = self._chests[chest_id]
        if table != stored_table:
            raise ValueError(
                f"Chest {chest_id!r} already uses table {stored_table!r}, not {table!r}"
            )
        return inventory

    open = get

    def claim(self, chest_id, table="dungeon"):
        return self.get(chest_id, table).take_all()

    def __contains__(self, chest_id):
        return str(chest_id) in self._chests

    def to_dict(self):
        return {
            "version": 1,
            "seed": self.seed,
            "chests": {
                chest_id: {
                    "table": table,
                    "slots": inventory.to_metadata(),
                }
                for chest_id, (table, inventory) in sorted(self._chests.items())
            },
        }

    @classmethod
    def from_dict(cls, metadata):
        if metadata.get("version") != 1:
            raise ValueError("Unsupported loot-store version")
        store = cls(metadata["seed"])
        for chest_id, saved in metadata.get("chests", {}).items():
            table = saved["table"]
            if table not in LOOT_TABLES:
                raise ValueError(f"Unknown loot table: {table!r}")
            store._chests[str(chest_id)] = (
                table,
                ChestInventory(saved["slots"]),
            )
        return store
