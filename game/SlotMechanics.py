"""Minecraft-accurate container slot mechanics.

Slots are stored as ``[name, count]`` pairs with an optional third dictionary
for mod metadata (letters, packages, captured wildlife, and similar items).
An empty slot is ``["", 0]``. The held stack uses the same representation, or
``[]`` when empty. Legacy two-element stacks retain their original behavior.
"""

from copy import deepcopy


MAX_STACK = 64


def is_empty(stack):
    return not stack or not stack[0] or stack[1] <= 0


def _metadata(stack):
    return stack[2] if len(stack) > 2 else None


def _stack(name, count, metadata=None):
    result = [name, count]
    if metadata is not None:
        result.append(deepcopy(metadata))
    return result


def normalize(stack):
    if is_empty(stack):
        return ["", 0]
    return _stack(stack[0], stack[1], _metadata(stack))


def same_item(a, b):
    return (not is_empty(a) and not is_empty(b) and a[0] == b[0]
            and _metadata(a) == _metadata(b))


def max_stack_size(name):
    """Per-item stack limit; tools are unstackable like in Minecraft."""
    from game.Items import max_stack_size as item_stack_size

    return item_stack_size(name)


def left_click(slot, held, take_only=False, place_only=False):
    """Resolve a left click. Returns ``(slot, held)`` without losing metadata."""
    slot = normalize(slot)
    held = normalize(held) if held else ["", 0]

    if is_empty(held):
        if is_empty(slot):
            return ["", 0], []
        return ["", 0], slot

    if take_only:
        return slot, held if not is_empty(held) else []

    if is_empty(slot):
        return held, []

    if same_item(slot, held):
        limit = max_stack_size(slot[0])
        space = limit - slot[1]
        if space <= 0:
            if place_only:
                return slot, held
            return held, slot
        moved = min(space, held[1])
        slot[1] += moved
        held[1] -= moved
        return slot, (held if held[1] > 0 else [])

    if place_only:
        return slot, held

    return held, slot


def right_click(slot, held):
    """Resolve a right click, preserving metadata on split and merged stacks."""
    slot = normalize(slot)
    held = normalize(held) if held else ["", 0]

    if is_empty(held):
        if is_empty(slot):
            return ["", 0], []
        taken = (slot[1] + 1) // 2
        slot[1] -= taken
        taken_stack = _stack(slot[0], taken, _metadata(slot))
        return (slot if slot[1] > 0 else ["", 0]), taken_stack

    if is_empty(slot):
        held[1] -= 1
        placed = _stack(held[0], 1, _metadata(held))
        return placed, (held if held[1] > 0 else [])

    if same_item(slot, held) and slot[1] < max_stack_size(slot[0]):
        slot[1] += 1
        held[1] -= 1
        return slot, (held if held[1] > 0 else [])

    return slot, held


def insert_stack(slots, order, name, count=1, limit=None, metadata=None):
    """Insert items using merge-then-fill priority and preserve mod metadata.

    Only stacks with equal names *and* equal metadata merge. Metadata is copied
    at container boundaries so a letter or captured animal cannot be mutated
    through an inventory, cursor, and dropped-item alias simultaneously.
    Returns the number of items that could not be inserted.
    """
    if not name or count <= 0:
        return 0

    stack_limit = limit or max_stack_size(name)

    for index in order:
        slot = slots.get(index)
        if slot is None or is_empty(slot):
            continue
        if slot[0] != name or _metadata(slot) != metadata or slot[1] >= stack_limit:
            continue
        moved = min(stack_limit - slot[1], count)
        slots[index] = _stack(name, slot[1] + moved, _metadata(slot))
        count -= moved
        if count <= 0:
            return 0

    for index in order:
        slot = slots.get(index)
        if slot is not None and not is_empty(slot):
            continue
        moved = min(stack_limit, count)
        slots[index] = _stack(name, moved, metadata)
        count -= moved
        if count <= 0:
            return 0

    return count
