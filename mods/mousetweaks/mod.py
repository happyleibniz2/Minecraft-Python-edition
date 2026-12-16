"""Container gestures. All transfers preserve metadata and vanilla stack limits."""

from game.Items import max_stack_size
from game.SlotMechanics import is_empty, normalize, same_item


def move(source, dest, amount):
    if is_empty(source) or (not is_empty(dest) and not same_item(source, dest)):
        return False
    held = 0 if is_empty(dest) else dest[1]
    n = min(amount, source[1], max_stack_size(source[0]) - held)
    if n <= 0:
        return False
    if not held:
        dest[:] = normalize(source)
    dest[1] = held + n
    source[1] -= n
    if not source[1]:
        source[:] = ['', 0]
    return True


def slot_drag(modal, cell, buttons):
    owner = getattr(modal, 'slot_owner', None)
    if owner is None:
        return False
    if cell == owner.RESULT_SLOT:
        return True  # never repeatedly craft with a drag gesture
    store, idx = owner._resolve(cell) if hasattr(owner, '_resolve') else (owner.inventory, cell)
    slot = store[idx]
    held = owner.draggingItem
    if is_empty(held):
        return True
    if buttons[2]:
        move(held, slot, 1)
    elif buttons[0] and same_item(slot, held):
        move(slot, held, slot[1])
    if is_empty(held):
        owner.draggingItem = []
    return True


def scroll(scene, steps):
    modal = getattr(scene, 'active_modal', None)
    if modal is None or not modal.visible or not steps:
        return False
    owner = getattr(modal, 'slot_owner', None)
    cell = modal.cell_at(scene.host.mouse_pos)
    if cell is None or owner is None:
        return False
    inv = scene.player.inventory
    if hasattr(owner, '_resolve'):
        store, cell = owner._resolve(cell)
        if store is not inv.inventory:
            return True
    other = inv.STORAGE_SLOTS if cell in inv.HOTBAR_SLOTS else inv.HOTBAR_SLOTS
    if cell not in inv.HOTBAR_SLOTS and cell not in inv.STORAGE_SLOTS:
        return True
    slots = inv.inventory
    for _ in range(min(64, abs(steps))):
        if steps < 0:  # pull one matching item into hovered slot
            indexes = ((i, cell) for i in other)
        else:  # push one, topping up matching stacks before empty slots
            indexes = ((cell, i) for i in sorted(other, key=lambda i: is_empty(slots[i])))
        for src, dst in indexes:
            if move(slots[src], slots[dst], 1):
                if src in inv.durability and is_empty(slots[src]):
                    inv.durability[dst] = inv.durability.pop(src)
                break
        else:
            break
    return True


def pre_init(api):
    api.subscribe('game_scroll', scroll)
    api.subscribe('slot_drag', slot_drag)
