"""Visual Workbench — native adaptation of Fuzs's Visual Workbench mod.

The original replaces the vanilla crafting table with a block that keeps its
3x3 grid (and result) in a block entity: close the menu and the ingredients
stay on the table, and the items are rendered on top of it in the world.

How it works
------------
* ``visual_workbench`` is registered as a normal block (vanilla crafting-table
  textures, bundled in the mod) and as a container block through the engine's
  ``register_container_block`` API, so right-clicking opens this mod's window.
* The window reuses the engine's crafting-table layout, but its grid is the
  block's persistent storage (``block_states[pos]["workbench_items"]``) — the
  same mechanism chests use.  Items survive closing the window, world
  reloads, and are dropped back on the ground when the block is broken.
* A ``client_tick`` renderer draws every nearby workbench's contents as small
  textured quads on top of the table: floating (camera-facing billboards) or
  lying flat, with the crafting result optional — mirroring the original's
  client config.
* Leftover vanilla crafting tables convert on use (``item_used``), like the
  original's ``convertVanillaWorkbenchWhenInteracting`` server config.

Scope note
----------
The original is a block-entity + 3D-model mod built on Puzzles Lib.  This
native adaptation recreates its identity on this engine: the persistent grid
contents, the world-space item visuals and the vanilla-table conversion.  The
slide-in animation controller, comparator output and JEI integration are out
of scope (this engine has no comparable systems); "rotate items" billboards
toward the camera instead of rotating 3D models, and in single player
CLOSEST_PLAYER and CRAFTING_PLAYER behave identically.

Configuration (persisted, shown in the mod menu)
------------------------------------------------
``ingredient_rendering`` (none/floating/flat), ``result_rendering`` (bool),
``rotate_ingredients`` (closest_player/crafting_player/never),
``convert_vanilla_tables`` (bool).
"""

# Must run before pyglet.text/pyglet.gl are imported (directly or via the
# modules below): pyglet 2.x otherwise creates a hidden 1x1 shadow window and
# a second GL context, and the game must own exactly one window/context.
import pyglet
pyglet.options['shadow_window'] = False

import math

from OpenGL.GL import GL_QUADS

from game.GUI.ModalWindow import ModalWindow
from game.SlotMechanics import is_empty, normalize, same_item
from game.crafting import getCraftingItem, recipe_enabled

MOD_ID = "visualworkbench"
BLOCK_NAME = "visual_workbench"
VANILLA_TABLE = "crafting_table"
ITEMS_KEY = "workbench_items"

GRID_SLOTS = range(9)
RESULT_SLOT = 9
HOTBAR_OFFSET = 100      # grid ids must not collide with inventory ids

RENDER_MODES = ("none", "floating", "flat")
ROTATE_MODES = ("closest_player", "crafting_player", "never")

# Visual tuning: quad size in blocks, grid spacing on the table top, hover
# height and how far the renderer scans for workbenches around the player.
ITEM_SIZE = 0.28
RESULT_SIZE = 0.30
GRID_SPACING = 0.30
FLOAT_HEIGHT = 0.18
FLAT_HEIGHT = 0.02
RESULT_OFFSET = 0.62
SCAN_RADIUS = 8
SCAN_HEIGHT = 4

_setting_keys = (
    "ingredient_rendering",
    "result_rendering",
    "rotate_ingredients",
    "convert_vanilla_tables",
)
_config = {
    "ingredient_rendering": "floating",
    "result_rendering": True,
    "rotate_ingredients": "closest_player",
    "convert_vanilla_tables": True,
}


def _register_settings(api):
    api.register_setting("ingredient_rendering", "Item rendering", "choice",
                         "floating", choices=list(RENDER_MODES))
    api.register_setting("result_rendering", "Render result", "bool", True)
    api.register_setting("rotate_ingredients", "Rotate items", "choice",
                         "closest_player", choices=list(ROTATE_MODES))
    api.register_setting("convert_vanilla_tables", "Convert vanilla tables",
                         "bool", True)


def _load_config(api):
    for key in _setting_keys:
        _config[key] = api.get_setting(key)


def on_setting_changed(mod_id, key, value):
    if mod_id == MOD_ID and key in _config:
        _config[key] = value


class VisualWorkbenchWindow:
    """A 3x3 crafting window whose grid is stored in the block itself.

    Unlike the engine's temporary crafting table, nothing is handed back when
    the window closes: the grid *is* the block's persistent ``block_states``
    storage, so ingredients stay on the table until they are crafted or the
    block is broken.  Only the stack on the cursor is returned.
    """

    can_craft = True
    # No ``temporary_inputs``: the save system must not treat this grid as
    # temporary — it is persisted through ``block_states`` like a chest.

    def __init__(self, player, block, scene):
        self.pc = player
        self.bc = block
        self.gl = scene
        self.position = tuple(block.p)
        self.playerInventory = player.inventory
        state = scene.cubes.block_states.setdefault(self.position, {})
        self.grid = state.setdefault(ITEMS_KEY, {})
        for slot in list(GRID_SLOTS) + [RESULT_SLOT]:
            self.grid.setdefault(slot, ["", 0])

        self.window = win = ModalWindow(scene)
        win.slot_owner = self
        win.setWindow(scene.gui.GUI_TEXTURES["crafting_table"])
        win.clickEvent = self.windowClickEvent
        win.closeEvent = self.returnDraggedItem
        win.updateFunctions.append(self.update)

        # Same layout as the engine's crafting table: 3x3 grid, result to the
        # right, player hotbar and storage below.
        win.cellPositions = {
            0: [(60, 34), None],
            1: [(96, 34), None],
            2: [(132, 34), None],
            3: [(60, 70), None],
            4: [(96, 70), None],
            5: [(132, 70), None],
            6: [(60, 106), None],
            7: [(96, 106), None],
            8: [(132, 106), None],
            RESULT_SLOT: [(240, 62, 48, 48), None],
        }

        x = 16
        for slot in self.playerInventory.HOTBAR_SLOTS:
            win.cellPositions[HOTBAR_OFFSET + slot] = [(x, 284), None]
            x += 36

        x, y = 16, 168
        for slot in self.playerInventory.STORAGE_SLOTS:
            win.cellPositions[HOTBAR_OFFSET + slot] = [(x, y), None]
            x += 36
            if x > 304:
                x = 16
                y += 36

        win.show()

    @property
    def draggingItem(self):
        return self.playerInventory.draggingItem

    @draggingItem.setter
    def draggingItem(self, value):
        self.playerInventory.draggingItem = value

    def _resolve(self, cell):
        """Map a cell id to its backing store and slot index."""
        if cell >= HOTBAR_OFFSET:
            return self.playerInventory.inventory, cell - HOTBAR_OFFSET
        return self.grid, cell

    def windowClickEvent(self, button, cell):
        if cell not in self.window.cellPositions:
            return

        if cell == RESULT_SLOT:
            self.takeResult()
            return

        store, index = self._resolve(cell)
        if index not in store:
            return

        self.playerInventory.click_slot(store, index, button)

    def consumeIngredients(self):
        for slot in GRID_SLOTS:
            stack = self.grid.get(slot, ["", 0])
            if stack[1] > 0:
                remaining = stack[1] - 1
                self.grid[slot] = [stack[0], remaining, *stack[2:]] if remaining > 0 else ["", 0]
        self.grid[RESULT_SLOT] = ["", 0]

    def returnDraggedItem(self):
        """Give only the cursor stack back; the grid stays in the block."""
        held = self.draggingItem
        if is_empty(held):
            self.draggingItem = []
            return
        data = held[2] if len(held) > 2 else None
        left = self.playerInventory.giveItem(held[0], held[1], metadata=data)
        if left:
            self.playerInventory.drop_or_recover([held[0], left, *held[2:]],
                                                 tuple(self.pc.position))
        self.draggingItem = []

    def takeResult(self):
        from game.Items import max_stack_size
        self.refreshResult()
        result = self.grid.get(RESULT_SLOT, ["", 0])
        if is_empty(result):
            return

        held = self.draggingItem
        if is_empty(held):
            self.draggingItem = normalize(result)
            self.consumeIngredients()
            return

        if not same_item(held, result) or held[1] + result[1] > max_stack_size(result[0]):
            return

        self.draggingItem = [held[0], held[1] + result[1], *held[2:]]
        self.consumeIngredients()

    def refreshResult(self):
        names = [self.grid[slot][0] if self.grid[slot][1] else "" for slot in GRID_SLOTS]
        counts = [self.grid[slot][1] for slot in GRID_SLOTS]
        result = getCraftingItem(names, tableType=False, numbers=counts)
        self.grid[RESULT_SLOT] = result if result and recipe_enabled(self.gl, result[0]) else ["", 0]

    def update(self, win, mousePos):
        if not hasattr(self.gl, 'player') or not hasattr(self.gl.player, 'inventory'):
            return

        self.refreshResult()

        for slot, position in self.window.cellPositions.items():
            if slot == RESULT_SLOT:
                inv = self.grid[RESULT_SLOT]
            else:
                store, index = self._resolve(slot)
                if index not in store:
                    continue
                inv = store[index]

            position[1] = inv
            if is_empty(inv):
                continue
            if inv[0] not in self.gl.inventory_textures:
                continue

            xx, yy = position[0][0], position[0][1]
            self.gl.gui.renderer.image(
                self.gl.inventory_textures[inv[0]],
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

        held = self.draggingItem
        if not is_empty(held) and held[0] in self.gl.inventory_textures:
            mp = list(mousePos)
            mp[0] -= 11
            mp[1] += 11
            self.gl.gui.renderer.image(
                self.gl.inventory_textures[held[0]], mp[0],
                self.gl.HEIGHT - mp[1], layer=70,
            )
            self.gl.gui.renderer.text(
                str(held[1]), mp[0] + 11, self.gl.HEIGHT - mp[1] - 5,
                size=10, layer=71, shadow=False,
            )


def _open_workbench(player, block, scene):
    """Container-block factory: open this block's persistent workbench."""
    VisualWorkbenchWindow(player, block, scene)


# ---------------------------------------------------------------------------
# World-space item visuals
# ---------------------------------------------------------------------------

def _sight(player):
    """The player's look direction as a float triple, or a safe default."""
    sight = getattr(player, "get_sight_vector", None)
    if callable(sight):
        try:
            vector = sight()
            if vector and len(vector) == 3:
                return tuple(float(value) for value in vector)
        except Exception:
            pass
    return (0.0, 0.0, -1.0)


def _billboard_basis(forward, rotate):
    """Right/up vectors for an item quad.

    ``closest_player``/``crafting_player`` face the camera (identical in
    single player); ``never`` keeps a fixed south-facing orientation.
    """
    if rotate == "never":
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    fx, _fy, fz = forward
    length = math.hypot(fx, fz)
    if length < 1e-6:
        fx, fz = 0.0, -1.0
    else:
        fx, fz = fx / length, fz / length
    return (-fz, 0.0, fx), (0.0, 1.0, 0.0)


def _add_billboard(batch, texture, center, right, up, size):
    """One camera-facing textured quad (dropped-item winding and UVs)."""
    cx, cy, cz = center
    hx, hy, hz = right[0] * size / 2, right[1] * size / 2, right[2] * size / 2
    ux, uy, uz = up[0] * size / 2, up[1] * size / 2, up[2] * size / 2
    vertices = (
        cx - hx - ux, cy - hy - uy, cz - hz - uz,
        cx + hx - ux, cy + hy - uy, cz + hz - uz,
        cx + hx + ux, cy + hy + uy, cz + hz + uz,
        cx - hx + ux, cy - hy + uy, cz - hz + uz,
    )
    batch.add(4, GL_QUADS, texture, ('v3f', vertices),
              ('t2f', (0, 0, 1, 0, 1, 1, 0, 1)))


def _add_flat_quad(batch, texture, center, size):
    """One horizontal textured quad lying on the table top."""
    cx, cy, cz = center
    half = size / 2
    vertices = (
        cx - half, cy, cz + half,
        cx + half, cy, cz + half,
        cx + half, cy, cz - half,
        cx - half, cy, cz - half,
    )
    batch.add(4, GL_QUADS, texture, ('v3f', vertices),
              ('t2f', (0, 0, 1, 0, 1, 1, 0, 1)))


def _render_workbench_items(batch, textures, position, items, mode,
                            show_result, rotate, forward):
    """Queue the visual quads for one workbench block's stored items."""
    cx = position[0] + 0.5
    cy = position[1] + 1.0
    cz = position[2] + 0.5
    right, up = _billboard_basis(forward, rotate)
    for slot in GRID_SLOTS:
        stack = items.get(slot)
        if not stack or not stack[0] or not stack[1]:
            continue
        texture = textures.get(stack[0])
        if texture is None:
            continue
        ox = (slot % 3 - 1) * GRID_SPACING
        oz = (slot // 3 - 1) * GRID_SPACING
        if mode == "flat":
            _add_flat_quad(batch, texture, (cx + ox, cy + FLAT_HEIGHT, cz + oz),
                           ITEM_SIZE)
        else:
            _add_billboard(batch, texture,
                           (cx + ox, cy + FLOAT_HEIGHT, cz + oz),
                           right, up, ITEM_SIZE)
    if not show_result:
        return
    stack = items.get(RESULT_SLOT)
    if not stack or not stack[0] or not stack[1]:
        return
    texture = textures.get(stack[0])
    if texture is None:
        return
    if mode == "flat":
        _add_flat_quad(batch, texture, (cx + RESULT_OFFSET, cy + FLAT_HEIGHT, cz),
                       RESULT_SIZE)
    else:
        _add_billboard(batch, texture,
                       (cx + RESULT_OFFSET, cy + FLOAT_HEIGHT + 0.12, cz),
                       right, up, RESULT_SIZE)


def on_client_tick(scene=None, dt=0.0):
    """Draw nearby workbench contents on top of their tables, every frame."""
    del dt
    mode = _config.get("ingredient_rendering", "floating")
    if mode not in ("floating", "flat"):
        return None
    show_result = bool(_config.get("result_rendering", True))
    rotate = _config.get("rotate_ingredients", "closest_player")
    if rotate not in ROTATE_MODES:
        rotate = "closest_player"
    player = getattr(scene, "player", None)
    position = getattr(player, "position", None)
    cubes = getattr(scene, "cubes", None)
    block_states = getattr(cubes, "block_states", None)
    batch = getattr(scene, "stuffBatch", None)
    textures = getattr(scene, "texture", None)
    if position is None or not block_states or batch is None or not textures:
        return None

    px, py, pz = (int(round(value)) for value in position)
    forward = _sight(player)
    for dx in range(-SCAN_RADIUS, SCAN_RADIUS + 1):
        for dy in range(-SCAN_HEIGHT, SCAN_HEIGHT + 1):
            for dz in range(-SCAN_RADIUS, SCAN_RADIUS + 1):
                state = block_states.get((px + dx, py + dy, pz + dz))
                if not state:
                    continue
                items = state.get(ITEMS_KEY)
                if not items:
                    continue
                _render_workbench_items(batch, textures,
                                        (px + dx, py + dy, pz + dz), items,
                                        mode, show_result, rotate, forward)
    return None


# ---------------------------------------------------------------------------
# Vanilla-table conversion and break cleanup
# ---------------------------------------------------------------------------

def on_item_used(scene=None, player=None, stack=None, slot=None, block=None,
                 placement=None, entity=None):
    """Convert a vanilla crafting table when the player tries to use it.

    Mirrors the original's ``convertVanillaWorkbenchWhenInteracting`` server
    config.  Right-clicks that would place a block are left alone, and so are
    sneaking clicks (the player intends to break, not convert).
    """
    del slot, placement, entity
    if not _config.get("convert_vanilla_tables", True):
        return None
    if scene is None or player is None or block is None:
        return None
    held = (stack or ["", 0])
    held_name = held[0] if held[1] else ""
    if held_name and held_name in getattr(scene, "block", {}):
        return None                      # a placeable block: place it instead
    if getattr(player, "shift", 0) > 0:
        return None
    cubes = getattr(scene, "cubes", None)
    if cubes is None:
        return None
    cube = cubes.cubes.get(tuple(block))
    if cube is None or cube.name != VANILLA_TABLE:
        return None
    cubes.remove(tuple(block))
    if not cubes.add(tuple(block), BLOCK_NAME):
        return None
    return True


def on_block_state_removed(scene=None, position=None, block=None, state=None):
    """Drop a broken workbench's stored items, closing its window first."""
    if block is None or getattr(block, "name", "") != BLOCK_NAME:
        return None
    if not state or ITEMS_KEY not in state:
        return None
    position = tuple(position)
    modal = getattr(scene, "active_modal", None)
    owner = getattr(modal, "slot_owner", None)
    if getattr(owner, "position", None) == position:
        modal.destroyWindow()
    dropped = False
    for stack in state[ITEMS_KEY].values():
        if stack and stack[0] and stack[1]:
            scene.player.inventory.drop_or_recover(list(stack), position)
            dropped = True
    return True if dropped else None


def pre_init(api):
    _register_settings(api)
    _load_config(api)
    top = api.get_asset_path(f"assets/textures/block/{BLOCK_NAME}_t.png")
    side = api.get_asset_path(f"assets/textures/block/{BLOCK_NAME}_s.png")
    bottom = api.get_asset_path(f"assets/textures/block/{BLOCK_NAME}_b.png")
    # Engine face order: left, right, bottom, top, back, front.  The top
    # (workbench surface) doubles as the inventory icon.
    api.register_block(BLOCK_NAME, (side, side, bottom, top, side, side))
    api.register_container_block(BLOCK_NAME, _open_workbench)
    api.subscribe("client_tick", on_client_tick)
    api.subscribe("item_used", on_item_used)
    api.subscribe("block_state_removed", on_block_state_removed)
    api.subscribe("mod_setting_changed", on_setting_changed)