# Keep pyglet 2.x from creating its hidden shadow window when pyglet.gl is
# imported before pyglet.window: the game owns exactly one window/context.
import pyglet
pyglet.options['shadow_window'] = False

import math
from random import randint

from game.crafting import getCraftingItem, recipe_enabled
from game.SlotMechanics import (
    MAX_STACK,
    insert_stack,
    is_empty,
    left_click,
    right_click,
)
from settings import *


class Inventory:
    HOTBAR_SLOTS = range(0, 9)
    STORAGE_SLOTS = range(9, 36)
    GRID_SLOTS = range(37, 41)
    RESULT_SLOT = 41

    def __init__(self, glClass):
        self.gl = glClass
        self.inventory = {}
        self.blocksLabel = {}
        self.activeInventory = 0
        self.heartAnimation = []
        self.draggingItem = []
        self.window = None
        self.durability = {}
        self.pending_returns = []

        old = False
        for i in range(10):
            old = not old
            self.heartAnimation.append([0, '-' if old else '+', randint(3, 8) / 10])
        for i in range(42):
            self.inventory[i] = ["", 0]

    @property
    def insert_order(self):
        """Minecraft fills the hotbar first, then main storage."""
        return list(self.HOTBAR_SLOTS) + list(self.STORAGE_SLOTS)

    def clearCraftingSlots(self, drop_all=False):
        """Return grid/cursor items, dropping overflow or everything on death."""
        stacks = [self.inventory.get(slot, ["", 0]) for slot in self.GRID_SLOTS]
        stacks.append(self.draggingItem)
        for stack in stacks:
            if is_empty(stack):
                continue
            metadata = stack[2] if len(stack) > 2 else None
            count = stack[1] if drop_all else self.giveItem(
                stack[0], stack[1], metadata=metadata,
            )
            if count > 0:
                self.drop_or_recover([stack[0],count,*stack[2:]],tuple(self.gl.player.position))
        for slot in self.GRID_SLOTS:
            self.inventory[slot] = ["", 0]
        self.inventory[self.RESULT_SLOT] = ["", 0]
        self.draggingItem = []

    def consumeCraftingIngredients(self):
        for slot in self.GRID_SLOTS:
            stack = self.inventory.get(slot, ["", 0])
            if stack[1] > 0:
                remaining = stack[1] - 1
                if remaining > 0:
                    replacement = [stack[0], remaining]
                    if len(stack) > 2:
                        replacement.append(stack[2])
                    self.inventory[slot] = replacement
                else:
                    self.inventory[slot] = ["", 0]
        self.inventory[self.RESULT_SLOT] = ["", 0]

    def giveItem(self, name, count=1, metadata=None):
        """Insert items using Minecraft's merge-then-fill order."""
        from game.Items import max_stack_size

        return insert_stack(self.inventory, self.insert_order, name, count,
                            max_stack_size(name), metadata=metadata)

    def reclaim_items(self):
        """Return saved table inputs. Retain any overflow until space is available."""
        left=[]
        for stack in self.pending_returns:
            rest=self.giveItem(stack[0],stack[1],metadata=stack[2] if len(stack)>2 else None)
            if rest: left.append([stack[0],rest,*stack[2:]])
        self.pending_returns=left

    def drop_or_recover(self,stack,position):
        """The drop pool has a hard capacity. Keep overflow instead of deleting it."""
        from copy import deepcopy
        drops=self.gl.droppedBlock
        result=drops.addBlock(position,stack[0],count=stack[1],metadata=stack[2] if len(stack)>2 else None)
        if result is None and hasattr(drops,'pool'):
            self.pending_returns.append(deepcopy(stack))

    def portable_stack(self,index):
        """Attach slot-local wear when a tool leaves its player-inventory slot."""
        from game.Items import is_tool
        stack=self.inventory[index]
        if index in self.durability and is_tool(stack[0]):
            return [stack[0],stack[1],dict(stack[2] if len(stack)>2 else {},**{'minecraft:wear_left':self.durability[index]})]
        return stack

    def _unpack_wear(self,index):
        from game.Items import is_tool
        stack=self.inventory[index]
        if len(stack)>2 and is_tool(stack[0]) and 'minecraft:wear_left' in stack[2]:
            meta=dict(stack[2]); self.durability[index]=int(meta.pop('minecraft:wear_left'))
            self.inventory[index]=[stack[0],stack[1],meta] if meta else stack[:2]

    def click_slot(self,store,index,buttons):
        click=left_click if buttons[0] else right_click if buttons[2] else None
        if click is None: return
        slot=self.portable_stack(index) if store is self.inventory else store[index]
        store[index],self.draggingItem=click(slot,self.draggingItem)
        if store is self.inventory:
            self.durability.pop(index,None); self._unpack_wear(index)

    def tool_durability(self, slot):
        """Remaining durability of the tool in ``slot``."""
        from game.Items import max_durability

        stack = self.inventory.get(slot, ["", 0])
        if is_empty(stack):
            return 0
        self._unpack_wear(slot)
        if slot not in self.durability:
            self.durability[slot] = max_durability(stack[0])
        return self.durability[slot]

    def damage_tool(self, slot, amount=1):
        """Spend durability; the tool breaks and vanishes when it runs out."""
        from game.Items import is_tool, max_durability

        stack = self.inventory.get(slot, ["", 0])
        if is_empty(stack) or not is_tool(stack[0]):
            return False
        self._unpack_wear(slot)

        remaining = self.durability.get(slot)
        if remaining is None:
            remaining = max_durability(stack[0])
        remaining -= amount

        if remaining <= 0:
            self.inventory[slot] = ["", 0]
            self.durability.pop(slot, None)
            return True

        self.durability[slot] = remaining
        return False

    def get_inventory_blocks(self):
        return self.inventory

    def initWindow(self):
        from game.GUI.ModalWindow import ModalWindow
        self.window = ModalWindow(self.gl)
        self.window.slot_owner = self
        self.window.setWindow(self.gl.gui.GUI_TEXTURES["inventory_window"])
        self.window.clickEvent = self.windowClickEvent
        self.window.closeEvent = self.clearCraftingSlots
        self.window.updateFunctions.append(self.updateWindow)

        x = 16
        for i in self.HOTBAR_SLOTS:
            self.window.cellPositions[i] = [(x, 284), None]
            x += 36

        x, y = 196, 36
        self.window.cellPositions[37] = [(x, y), None]
        x += 36
        self.window.cellPositions[38] = [(x, y), None]
        x = 196
        y += 36
        self.window.cellPositions[39] = [(x, y), None]
        x += 36
        self.window.cellPositions[40] = [(x, y), None]

        self.window.cellPositions[self.RESULT_SLOT] = [(308, 56), None]

        x, y = 16, 168
        for slot in self.STORAGE_SLOTS:
            self.window.cellPositions[slot] = [(x, y), None]
            x += 36
            if x > 304:
                x = 16
                y += 36

    def showWindow(self):
        self.window.show()

    def windowClickEvent(self, button, cell):
        if cell not in self.inventory:
            return

        if cell == self.RESULT_SLOT:
            self.takeCraftingResult(button)
            return

        self.click_slot(self.inventory,cell,button)

    def takeCraftingResult(self, button):
        """Craft one batch, merging into the held stack like Minecraft."""
        from game.Items import max_stack_size
        self.refreshCraftingResult()
        result = self.inventory.get(self.RESULT_SLOT, ["", 0])
        if is_empty(result):
            return

        if is_empty(self.draggingItem):
            self.draggingItem = list(result)
            self.consumeCraftingIngredients()
            return

        if self.draggingItem[0] != result[0] or (
                self.draggingItem[2:] != result[2:]):
            return
        if self.draggingItem[1] + result[1] > max_stack_size(result[0]):
            return

        self.draggingItem = [self.draggingItem[0], self.draggingItem[1] + result[1]]
        self.consumeCraftingIngredients()

    def refreshCraftingResult(self):
        crafting_slots = [self.inventory[slot][0] if self.inventory[slot][1] else ""
                          for slot in self.GRID_SLOTS]
        crafting_counts = [self.inventory[slot][1] for slot in self.GRID_SLOTS]
        craftResult = getCraftingItem(crafting_slots, numbers=crafting_counts)

        if craftResult and craftResult[0]:
            # Mod recipes share the compact global table, but a disabled mod
            # must not yield an unregistered item with no usable icon/registry.
            if not recipe_enabled(self.gl,craftResult[0]):
                craftResult = ["", 0]
        self.inventory[self.RESULT_SLOT] = craftResult if craftResult else ["", 0]

    def updateWindow(self, win, mousePos):
        self.refreshCraftingResult()

        for cell, position in self.window.cellPositions.items():
            xx, yy = position[0][0], position[0][1]
            inv = self.inventory[cell]
            position[1] = inv

            if inv[1] == 0 or inv[0] == 0:
                continue
            self.gl.gui.renderer.image(
                self.gl.inventory_textures.get(inv[0], self.gl.inventory_textures.get('debug')),
                (self.gl.WIDTH // 2 - (win.width // 2)) + xx + 5,
                (self.gl.HEIGHT // 2 + (win.height // 2)) - yy - 27,
                layer=50,
            )
            if inv[1] > 1:
                self.gl.gui.renderer.text(
                    str(inv[1]),
                    (self.gl.WIDTH // 2 - (win.width // 2)) + xx + 15,
                    (self.gl.HEIGHT // 2 + (win.height // 2)) - yy - 32,
                    size=10, layer=51, shadow=False,
                )

        if self.draggingItem and self.draggingItem[1]:
            drg = self.draggingItem
            mp = list(mousePos)
            mp[0] -= 11
            mp[1] += 11

            self.gl.gui.renderer.image(
                self.gl.inventory_textures.get(drg[0], self.gl.inventory_textures.get('debug')), mp[0],
                self.gl.HEIGHT - mp[1], layer=70,
            )
            self.gl.gui.renderer.text(
                str(drg[1]), mp[0] + 11, self.gl.HEIGHT - mp[1] - 5,
                size=10, layer=71, shadow=False,
            )

    def addBlock(self, name, count=1, metadata=None):
        """Pick up items: top up the selected slot and matching stacks first."""
        from copy import deepcopy
        from game.Items import max_stack_size

        if not name or count <= 0:
            return 0

        limit = max_stack_size(name)
        selected = self.inventory.get(self.activeInventory, ["", 0])
        selected_metadata = selected[2] if len(selected) > 2 else None
        if (not is_empty(selected) and selected[0] == name
                and selected_metadata == metadata and selected[1] < limit):
            moved = min(limit - selected[1], count)
            stack = [name, selected[1] + moved]
            if metadata is not None:
                stack.append(deepcopy(metadata))
            self.inventory[self.activeInventory] = stack
            count -= moved
            if count <= 0:
                return 0
        elif is_empty(selected):
            moved = min(limit, count)
            stack = [name, moved]
            if metadata is not None:
                stack.append(deepcopy(metadata))
            self.inventory[self.activeInventory] = stack
            count -= moved
            if count <= 0:
                return 0

        return self.giveItem(name, count, metadata=metadata)

    def draw(self):
        # Modal inventory/crafting windows draw their own slots. Drawing the
        # HUD hotbar as well made every item appear twice in the same area.
        if not self.gl.allowEvents.get("showCrosshair", True):
            return
        inventory = self.gl.gui.GUI_TEXTURES["inventory"]
        sel_inventory = self.gl.gui.GUI_TEXTURES["sel_inventory"]

        fullheart = self.gl.gui.GUI_TEXTURES["fullheart"]
        halfheart = self.gl.gui.GUI_TEXTURES["halfheart"]
        heartbg = self.gl.gui.GUI_TEXTURES["heartbg"]

        self.gl.gui.renderer.image(
            inventory, self.gl.WIDTH // 2 - (inventory.width // 2), 0, layer=20,
        )
        self.gl.gui.renderer.image(
            sel_inventory,
            (self.gl.WIDTH // 2 - (inventory.width // 2)) + (40 * self.activeInventory),
            0, layer=21,
        )

        if self.gl.inventory_textures:
            for i in range(9):
                if self.inventory[i][1] == 0 or self.inventory[i][0] == 0:
                    continue
                self.gl.gui.renderer.image(
                    self.gl.inventory_textures.get(self.inventory[i][0], self.gl.inventory_textures.get('debug')),
                    (self.gl.WIDTH // 2 - (inventory.width // 2)) + (40 * i) + 11,
                    11, layer=22,
                )
                self.gl.gui.renderer.text(
                    str(self.inventory[i][1]),
                    (self.gl.WIDTH // 2 - (inventory.width // 2)) + (40 * i) + 22,
                    6, size=10, layer=23, shadow=False,
                )

        if self.gl.player.is_spectator:
            return

        for i in range(10):
            ay = 0
            if self.gl.player.hp <= 4:
                ay = self.heartAnimation[i][0]
                if self.heartAnimation[i][1] == "-":
                    self.heartAnimation[i][0] -= self.heartAnimation[i][2]
                else:
                    self.heartAnimation[i][0] += self.heartAnimation[i][2]

                if self.heartAnimation[i][0] > 1:
                    self.heartAnimation[i][1] = "-"
                elif self.heartAnimation[i][0] < -1:
                    self.heartAnimation[i][1] = "+"

            self.gl.gui.renderer.image(
                heartbg,
                (self.gl.WIDTH // 2 - (inventory.width // 2)) + ((heartbg.width - 2) * i),
                inventory.height + 10 + ay, layer=20,
            )

        cntr = 0
        ch = 0
        x = (self.gl.WIDTH // 2 - (inventory.width // 2)) + 2
        for i in range(math.ceil(max(0, self.gl.player.hp))):
            ay = 0
            if self.gl.player.hp <= 4:
                ay = self.heartAnimation[ch][0]

            if cntr == 0:
                hrt = halfheart
                cntr = 1
            else:
                cntr = 0
                hrt = fullheart

            self.gl.gui.renderer.image(
                hrt, x, inventory.height + 12 + ay, layer=21,
            )

            if hrt == fullheart:
                x += heartbg.width - 2
                ch += 1
