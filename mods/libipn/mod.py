"""Location of a hovered player slot is independent of the container's slot IDs."""


class InventoryBindings:
    @staticmethod
    def player_slot(modal):
        cell=modal.cell_at(modal.gl.host.mouse_pos)
        if cell is None: return None
        owner=modal.slot_owner; inv=modal.gl.player.inventory
        if hasattr(owner,'_resolve'):
            store,cell=owner._resolve(cell)
            if store is not inv.inventory: return None
        elif owner is not inv: return None
        return cell if cell in inv.HOTBAR_SLOTS or cell in inv.STORAGE_SLOTS else None

    @staticmethod
    def chord(symbol,modifiers):
        return symbol,bool(modifiers & 1),bool(modifiers & 2)  # pyglet Shift, Ctrl


def pre_init(api):
    bindings=api.get_service('fabric-language-kotlin')({'LibIPN':InventoryBindings},'LibIPN')
    api.provide_service(lambda:bindings)
