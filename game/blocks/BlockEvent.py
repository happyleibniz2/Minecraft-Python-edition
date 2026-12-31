from game.world.Explosion import Explosion


def _mod_container(gl, name):
    """The mod-registered container entry for a block name, or ``None``."""
    loader = getattr(gl, "mod_loader", None)
    registry = (getattr(loader, "container_blocks", None)
                if loader is not None else None)
    if not registry:
        return None
    return registry.get(name)


def openBlockInventory(playerClass, blockClass, gl):
    if blockClass.name in ("lever", "button", "door"):
        gl.cubes.interact_redstone(blockClass.p)
        return

    if blockClass.name == "crafting_table":
        from game.blocks.CraftingTable import CraftingTable
        craftingtable = CraftingTable(playerClass, blockClass,gl)

    if blockClass.name == 'chest':
        from game.blocks.Chest import Chest
        Chest(playerClass,blockClass,gl)

    if blockClass.name == "tnt":
        gl.blockSound.playBoomSound(blockClass.p)
        exp = Explosion(gl, blockClass.p, 5, blockClass)
        exp.run()

    entry = _mod_container(gl, blockClass.name)
    if entry is not None:
        entry["factory"](playerClass, blockClass, gl)


def canOpenBlock(playerClass, blockClass, gl):
    if blockClass.name in ("chest", "crafting_table", "lever", "button", "door"):
        return True

    if blockClass.name == "tnt" and \
            playerClass.inventory.inventory[playerClass.inventory.activeInventory][0] == "log_oak":
        return True

    entry = _mod_container(gl, blockClass.name)
    if entry is not None:
        can_open = entry.get("can_open")
        if can_open is None:
            return True
        try:
            return bool(can_open(playerClass, blockClass, gl))
        except Exception:
            return False

    return False
