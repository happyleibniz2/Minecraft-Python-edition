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
    elif buttons[0] and same_item(slot, held) and slot[1]+held[1] <= max_stack_size(held[0]):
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
    if cell == owner.RESULT_SLOT: return True
    table = hasattr(owner, '_resolve')
    grid = owner.grid if table else inv.inventory
    store, idx = owner._resolve(cell) if table else (inv.inventory, cell)
    slot = store[idx]
    if is_empty(slot) or (not is_empty(owner.draggingItem) and same_item(slot, owner.draggingItem)):
        return True
    if cell in owner.GRID_SLOTS:
        other_store = inv.inventory
        other = [*inv.STORAGE_SLOTS, *inv.HOTBAR_SLOTS]
    elif idx in inv.HOTBAR_SLOTS or idx in inv.STORAGE_SLOTS:
        other_store, other = grid, list(owner.GRID_SLOTS)
    else: return True
    push = steps < 0
    order = sorted(other,key=lambda i:is_empty(other_store[i])) if push else reversed(other)
    left = abs(steps)
    for i in order:
        src, dst = ((store,idx),(other_store,i)) if push else ((other_store,i),(store,idx))
        source, dest = src[0][src[1]], dst[0][dst[1]]
        # Wear is slot-local in this engine. Don't strip it in a detached table grid.
        if table and src[0] is inv.inventory and src[1] in inv.durability: continue
        count = source[1]
        if move(source,dest,left):
            left -= count - source[1]
            if not table and src[1] in inv.durability and is_empty(source):
                inv.durability[dst[1]] = inv.durability.pop(src[1])
            if not left or (push and is_empty(slot)): break
    return True


def pre_init(api):
    api.subscribe('game_scroll', scroll)
    api.subscribe('slot_drag', slot_drag)
