from game.world.Explosion import Explosion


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


def canOpenBlock(playerClass, blockClass, gl):
    if blockClass.name in ("chest", "crafting_table", "lever", "button", "door"):
        return True

    if blockClass.name == "tnt" and \
            playerClass.inventory.inventory[playerClass.inventory.activeInventory][0] == "log_oak":
        return True

    return False
