"""Creative-mode inventory: every block and usable item, vanilla style.

The window is built from the three tab atlases in
``gui/container/creative_inventory`` (``tab_items.png``,
``tab_inventory.png`` and ``tab_item_search.png``).  Each atlas holds a
full 195x136 window panel in its top-left corner; ``GUI.loadTextures`` crops
and 2x-scales them to 390x272, so all cell metrics below live in that scaled
space (logical pixels doubled).

Three tabs are provided:

``items``    a 9x5 scrolling palette over the player hotbar (``tab_items``).
``search``   the same palette filtered by a text query (``tab_item_search``).
``inventory`` the 27-slot player storage, the hotbar and a destroy slot
             (``tab_inventory``).

Clicking a palette entry picks up a full stack (left) or a single item
(right); hotbar and storage cells delegate to the survival slot mechanics;
the destroy slot deletes whatever is on the cursor.  The mouse wheel pages
through the palette.  Only shown in creative mode -- ``Player.is_creative``
routes the E key here.

The class is deliberately defensive: click/paging logic never touches the
GUI, so unit tests can drive it with a bare ``SimpleNamespace`` scene that
has no renderer, mod loader or texture registry.
"""

import math

import pyglet
pyglet.options['shadow_window'] = False

from game.GUI.ModalWindow import ModalWindow


class CreativeInventory:
    # --- palette / window metrics (2x scaled texture space) ----------------
    COLUMNS = 9
    ROWS = 5
    PAGE_SIZE = COLUMNS * ROWS

    SLOT_SIZE = 32
    SLOT_PITCH = 36
    GRID_X = 16          # 8 logical * 2
    GRID_Y = 36          # 18 logical * 2 (first palette row)
    HOTBAR_Y = 224       # 112 logical * 2
    PALETTE_BASE = 1000  # palette cell ids; hotbar cells reuse 0..8

    # --- inventory-tab cell ids -------------------------------------------
    STORAGE_BASE = 100   # 27 player storage slots (inventory slots 9..35)
    STORAGE_ROWS = 3
    STORAGE_Y = 108      # 54 logical * 2 (first storage row)
    DESTROY_SLOT = 200   # delete-on-cursor slot beside the hotbar

    # --- tab buttons (clickable, top-left of the window) ------------------
    TAB_BASE = 900
    TAB_ITEMS, TAB_INVENTORY, TAB_SEARCH = 900, 901, 902
    TAB_TEXTURES = {
        "items": "creative_items",
        "inventory": "creative_inventory",
        "search": "creative_search",
    }
    TAB_ALIASES = {
        "items": "items", "item": "items", "creative_items": "items",
        "0": "items", "tab_items": "items",
        "inventory": "inventory", "inv": "inventory",
        "creative_inventory": "inventory", "1": "inventory",
        "tab_inventory": "inventory",
        "search": "search", "item_search": "search",
        "creative_search": "search", "2": "search",
        "tab_item_search": "search", "tab_search": "search",
    }

    # Blocks that are engine internals rather than usable items.
    INTERNAL_BLOCKS = frozenset({"air", "debug", "piston_head"})

    RESULT_SLOT = None   # no crafting result slot in creative mode
    GRID_SLOTS = ()      # no crafting grid (keeps mousetweaks happy)

    def __init__(self, gl):
        self.gl = gl
        self.window = ModalWindow(gl)
        self.window.slot_owner = self
        self.window.clickEvent = self.windowClickEvent
        self.window.closeEvent = self.release_cursor
        self.window.keyEvent = self.keyEvent
        self.window.updateFunctions.append(self.updateWindow)
        self.window.draw_background = self.draw_background

        self.page = 0
        self.items = []
        self.query = ""
        self.tab = "items"
        self._tooltip = ""
        # Backing store for palette / tab / destroy cells so mod hooks that
        # index ``store[idx]`` (mousetweaks, JEI) never raise KeyError.
        self.grid = {}
        self._dummy_store = {index: ["", 0] for index in range(self.PAGE_SIZE)}

    # ------------------------------------------------------------- item list
    def _build_item_list(self):
        """Every placeable block plus every usable item, deterministically."""
        from game.Items import INTERNAL_TEXTURES, NON_BLOCK_ITEMS, all_tools

        gl = self.gl
        names = set()
        for attribute in ("block", "inventory_textures"):
            registry = getattr(gl, attribute, None)
            if registry:
                names.update(
                    key for key in registry if isinstance(key, str) and key
                )
        eggs = getattr(gl, "spawn_egg_items", None)
        if eggs:
            names.update(key for key in eggs if isinstance(key, str) and key)
        names.update(NON_BLOCK_ITEMS)
        names.update(all_tools())

        excluded = self.INTERNAL_BLOCKS | INTERNAL_TEXTURES
        return sorted(name for name in names if name and name not in excluded)

    def _current_items(self):
        """The item list for the active tab, honouring the search query."""
        if self.tab == "search" and self.query:
            needle = self.query.lower()
            return [name for name in self.items if needle in name.lower()]
        return self.items

    # --------------------------------------------------------------- layout
    def _tab_textures(self):
        gui = getattr(self.gl, "gui", None)
        return getattr(gui, "GUI_TEXTURES", None) if gui is not None else None

    def _build_cells(self):
        """Populate ``cellPositions`` for the active tab."""
        cell = self.window.cellPositions
        cell.clear()

        # Tab buttons are present on every tab so the player can always switch.
        for tab_id, x in ((self.TAB_ITEMS, 10), (self.TAB_INVENTORY, 60),
                          (self.TAB_SEARCH, 110)):
            cell[tab_id] = [(x, 6, 46, 24), None]

        if self.tab == "inventory":
            # 27 player storage slots (3 rows of nine) + hotbar + destroy.
            index = 0
            for row in range(self.STORAGE_ROWS):
                for column in range(self.COLUMNS):
                    cell[self.STORAGE_BASE + index] = [
                        (self.GRID_X + column * self.SLOT_PITCH,
                         self.STORAGE_Y + row * self.SLOT_PITCH,
                         self.SLOT_SIZE, self.SLOT_SIZE),
                        None,
                    ]
                    index += 1
            self._add_hotbar(cell)
            cell[self.DESTROY_SLOT] = [(346, self.HOTBAR_Y,
                                        self.SLOT_SIZE, self.SLOT_SIZE), None]
            return

        # items / search tabs: 9x5 palette over the hotbar.
        for row in range(self.ROWS):
            for column in range(self.COLUMNS):
                index = row * self.COLUMNS + column
                cell[self.PALETTE_BASE + index] = [
                    (self.GRID_X + column * self.SLOT_PITCH,
                     self.GRID_Y + row * self.SLOT_PITCH,
                     self.SLOT_SIZE, self.SLOT_SIZE),
                    None,
                ]
        self._add_hotbar(cell)

    @staticmethod
    def _add_hotbar(cell):
        for slot in range(CreativeInventory.COLUMNS):
            cell[slot] = [
                (CreativeInventory.GRID_X + slot * CreativeInventory.SLOT_PITCH,
                 CreativeInventory.HOTBAR_Y,
                 CreativeInventory.SLOT_SIZE, CreativeInventory.SLOT_SIZE),
                None,
            ]

    def initWindow(self):
        """Attach the active tab texture and build its cells."""
        self._apply_tab(reset_page=False)

    # ----------------------------------------------------------------- tabs
    def _normalize_tab(self, tab):
        if isinstance(tab, int) and not isinstance(tab, bool):
            return ("items", "inventory", "search")[tab % 3]
        key = str(tab).strip().lower()
        return self.TAB_ALIASES.get(key, key if key in self.TAB_TEXTURES else "items")

    def set_tab(self, tab):
        """Switch to ``tab`` (normalises names, aliases and texture keys)."""
        self.tab = self._normalize_tab(tab)
        self._apply_tab()
        return self.tab

    # Backwards/forwards compatible aliases.
    switch_tab = set_tab

    def cycle_tab(self, direction=1):
        order = ("items", "inventory", "search")
        index = order.index(self.tab)
        return self.set_tab(order[(index + direction) % len(order)])

    def _apply_tab(self, reset_page=True):
        textures = self._tab_textures()
        key = self.TAB_TEXTURES.get(self.tab)
        if textures is not None and key is not None and key in textures:
            self.window.setWindow(textures[key])
        self._build_cells()
        if reset_page:
            self.page = 0

    # --------------------------------------------------------------- state
    @property
    def visible(self):
        return self.window.visible

    def show(self, tab=None):
        if tab is not None:
            self.set_tab(tab)
        if not self.items:
            self.items = self._build_item_list()
        self.page = 0
        self.window.show()

    def cycle_page(self, direction):
        """Mouse wheel: page through the palette like vanilla scrolling."""
        pages = max(1, math.ceil(len(self._current_items()) / self.PAGE_SIZE))
        self.page = (self.page + direction) % pages

    def page_items(self):
        items = self._current_items()
        start = self.page * self.PAGE_SIZE
        return items[start:start + self.PAGE_SIZE]

    # -------------------------------------------------------------- clicks
    def windowClickEvent(self, button, cell):
        inventory = self.gl.player.inventory

        if cell >= self.PALETTE_BASE:
            self._palette_click(button, cell - self.PALETTE_BASE)
            return
        if cell in (self.TAB_ITEMS, self.TAB_INVENTORY, self.TAB_SEARCH):
            self.set_tab({self.TAB_ITEMS: "items",
                          self.TAB_INVENTORY: "inventory",
                          self.TAB_SEARCH: "search"}[cell])
            return
        if cell == self.DESTROY_SLOT:
            self._destroy_cursor()
            return
        if self.tab == "inventory" and self.STORAGE_BASE <= cell < self.STORAGE_BASE + 27:
            # Storage cells map onto the player's survival storage slots.
            inventory.windowClickEvent(button, 9 + (cell - self.STORAGE_BASE))
            return
        if 0 <= cell < self.COLUMNS:
            inventory.windowClickEvent(button, cell)

    def _palette_click(self, button, index):
        items = self.page_items()
        if index >= len(items):
            return
        name = items[index]
        from game.Items import max_stack_size
        limit = max_stack_size(name)
        inventory = self.gl.player.inventory
        held = inventory.draggingItem
        if button[2]:  # right click picks one, like vanilla
            if held and held[0] == name:
                held[1] = min(limit, held[1] + 1)
            else:
                inventory.draggingItem = [name, 1]
            return
        if button[0]:  # left click takes a full stack
            if held and held[0] == name:
                held[1] = limit
            else:
                inventory.draggingItem = [name, limit]

    def _destroy_cursor(self):
        """The destroy slot deletes whatever stack is on the cursor."""
        inventory = self.gl.player.inventory
        inventory.draggingItem = []

    def release_cursor(self):
        """Return the dragged stack to the inventory when the window closes."""
        inventory = self.gl.player.inventory
        dragging = getattr(inventory, "draggingItem", [])
        if dragging and dragging[1] > 0:
            leftover = inventory.giveItem(dragging[0], dragging[1])
            if leftover:
                stack = [dragging[0], leftover, *dragging[2:]]
                drop = getattr(inventory, "drop_or_recover", None)
                position = getattr(getattr(self.gl, "player", None), "position", None)
                if drop is not None and position is not None:
                    drop(stack, tuple(position))
        inventory.draggingItem = []

    # ------------------------------------------------------ mod compatibility
    @property
    def draggingItem(self):
        return self.gl.player.inventory.draggingItem

    @draggingItem.setter
    def draggingItem(self, value):
        self.gl.player.inventory.draggingItem = value

    def _resolve(self, cell):
        """Map a cell id to its backing store and slot index.

        Palette, tab and destroy cells resolve to an inert empty store so the
        JEI/mousetweaks hooks that index ``store[idx]`` stay safe; real slots
        resolve into the player's survival inventory.
        """
        if cell >= self.PALETTE_BASE:
            return self._dummy_store, (cell - self.PALETTE_BASE) % self.PAGE_SIZE
        if cell == self.DESTROY_SLOT or cell >= self.TAB_BASE:
            return self._dummy_store, 0
        if self.tab == "inventory" and self.STORAGE_BASE <= cell < self.STORAGE_BASE + 27:
            return self.gl.player.inventory.inventory, 9 + (cell - self.STORAGE_BASE)
        return self.gl.player.inventory.inventory, cell

    # ---------------------------------------------------------------- input
    def keyEvent(self, symbol, modifiers):
        """Search-tab text editing. Returns True when the key was consumed."""
        if self.tab != "search":
            return False
        if symbol == 65288:  # Backspace
            self.query = self.query[:-1]
            self.page = 0
            return True
        if 32 <= symbol < 127:
            character = chr(symbol)
            if (modifiers & 1) and character.isalpha():
                character = character.upper()
            if len(self.query) < 64:
                self.query += character
            self.page = 0
            return True
        return False

    # ----------------------------------------------------------------- draw
    def draw_background(self, origin_x, origin_y):
        """Render the active tab atlas plus the tab strip and search field."""
        renderer = self.gl.gui.renderer
        win = self.window.window
        if win is not None:
            renderer.image(win, origin_x, origin_y, layer=40)
        top = origin_y + (win.height if win is not None else 0)

        labels = {self.TAB_ITEMS: "Items", self.TAB_INVENTORY: "Inv",
                  self.TAB_SEARCH: "Search"}
        active = {"items": self.TAB_ITEMS, "inventory": self.TAB_INVENTORY,
                  "search": self.TAB_SEARCH}[self.tab]
        for tab_id, x in ((self.TAB_ITEMS, 10), (self.TAB_INVENTORY, 60),
                          (self.TAB_SEARCH, 110)):
            on = tab_id == active
            renderer.rect(origin_x + x, top - 30, 46, 24,
                          color=(140, 140, 140, 255) if on else (96, 96, 96, 255),
                          layer=43)
            renderer.text(labels[tab_id], origin_x + x + 23, top - 22, size=9,
                          anchor_x="center", color=(255, 255, 255, 255),
                          layer=44, shadow=False)

        if self.tab == "search":
            renderer.text(self.query or "Search items...",
                          origin_x + 166, top - 22, size=10,
                          color=(20, 20, 20, 255) if self.query else (120, 120, 120, 255),
                          layer=44, shadow=False)

    def _icon(self, name):
        textures = getattr(self.gl, "inventory_textures", None) or {}
        icon = textures.get(name)
        if icon is None:
            icon = textures.get("debug")
        return icon

    def _draw_stack(self, stack, cx, cy, layer=50):
        from game.SlotMechanics import is_empty
        if is_empty(stack):
            return
        renderer = self.gl.gui.renderer
        win = self.window.window
        left = self.gl.WIDTH // 2 - win.width // 2
        top = self.gl.HEIGHT // 2 + win.height // 2
        renderer.image(self._icon(stack[0]), left + cx + 5, top - cy - 27,
                       layer=layer)
        if stack[1] > 1:
            renderer.text(str(stack[1]), left + cx + 15, top - cy - 32,
                          size=10, layer=layer + 1, shadow=False)

    def updateWindow(self, win, mouse):
        inventory = self.gl.player.inventory
        renderer = self.gl.gui.renderer
        left = self.gl.WIDTH // 2 - win.width // 2
        top = self.gl.HEIGHT // 2 + win.height // 2

        self._tooltip = ""
        if self.tab == "inventory":
            for index in range(27):
                cell = self.STORAGE_BASE + index
                position = self.window.cellPositions.get(cell)
                if position is None:
                    continue
                stack = inventory.inventory.get(9 + index, ["", 0])
                position[1] = stack
                self._draw_stack(stack, position[0][0], position[0][1])
        else:
            for index, name in enumerate(self.page_items()):
                position = self.window.cellPositions.get(self.PALETTE_BASE + index)
                if position is None:
                    continue
                position[1] = [name, 1]
                self._draw_stack([name, 1], position[0][0], position[0][1])
                if self._hovering(mouse, position[0]):
                    self._tooltip = name

        # Hotbar (all tabs) with the selected-slot marker.
        for slot in range(self.COLUMNS):
            position = self.window.cellPositions.get(slot)
            if position is None:
                continue
            stack = inventory.inventory.get(slot, ["", 0])
            position[1] = stack
            self._draw_stack(stack, position[0][0], position[0][1])
            if slot == inventory.activeInventory:
                renderer.rect(left + position[0][0] - 2,
                              top - position[0][1] - 34, 36, 36,
                              color=(255, 255, 255, 90), layer=46)

        # Dragged stack follows the cursor.
        dragging = inventory.draggingItem
        if dragging and dragging[1]:
            mp = list(mouse)
            mp[0] -= 11
            mp[1] += 11
            renderer.image(self._icon(dragging[0]), mp[0],
                           self.gl.HEIGHT - mp[1], layer=70)
            renderer.text(str(dragging[1]), mp[0] + 11,
                          self.gl.HEIGHT - mp[1] - 5, size=10, layer=71,
                          shadow=False)

        if self._tooltip:
            pages = max(1, math.ceil(len(self._current_items()) / self.PAGE_SIZE))
            renderer.text(
                f"{self._tooltip}  ({self.page + 1}/{pages})",
                mouse[0] + 12, self.gl.HEIGHT - mouse[1] - 4,
                size=11, color=(255, 255, 255, 255), layer=80, shadow=True,
            )

    def _hovering(self, mouse, position):
        x, y, w, h = position[0], position[1], position[2], position[3]
        win = self.window.window
        left = self.gl.WIDTH // 2 - win.width // 2
        top = self.gl.HEIGHT // 2 - win.height // 2
        return (left + x <= mouse[0] <= left + x + w
                and top + y <= mouse[1] <= top + y + h)