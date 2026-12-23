import unittest
from types import SimpleNamespace

from game.entity.CreativeInventory import CreativeInventory


def make_creative(items=("stone", "torch", "wooden_pickaxe")):
    inventory = SimpleNamespace(
        inventory={0: ["", 0]}, activeInventory=0, draggingItem=[],
        windowClickEvent=lambda button, cell: None,
        giveItem=lambda name, count: None,
    )
    gl = SimpleNamespace(
        player=SimpleNamespace(inventory=inventory),
        inventory_textures={name: None for name in items},
        WIDTH=854, HEIGHT=480,
    )
    window = CreativeInventory(gl)
    window.items = list(items)
    return window


LEFT = (1, 0, 0)
RIGHT = (0, 0, 1)


class CreativeInventoryTests(unittest.TestCase):
    def test_left_click_takes_a_full_stack(self):
        window = make_creative()
        window.windowClickEvent(LEFT, CreativeInventory.PALETTE_BASE + 0)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["stone", 64])

    def test_left_click_tops_up_the_same_item(self):
        window = make_creative()
        window.gl.player.inventory.draggingItem = ["torch", 5]
        window.windowClickEvent(LEFT, CreativeInventory.PALETTE_BASE + 1)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["torch", 64])

    def test_left_click_replaces_a_different_stack(self):
        window = make_creative()
        window.gl.player.inventory.draggingItem = ["stone", 12]
        window.windowClickEvent(LEFT, CreativeInventory.PALETTE_BASE + 1)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["torch", 64])

    def test_right_click_picks_one(self):
        window = make_creative()
        window.windowClickEvent(RIGHT, CreativeInventory.PALETTE_BASE + 2)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["wooden_pickaxe", 1])
        # tools do not stack: a second right click stays at one
        window.windowClickEvent(RIGHT, CreativeInventory.PALETTE_BASE + 2)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["wooden_pickaxe", 1])
        # stackable items accumulate one by one
        window.windowClickEvent(RIGHT, CreativeInventory.PALETTE_BASE + 0)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["stone", 1])
        window.windowClickEvent(RIGHT, CreativeInventory.PALETTE_BASE + 0)
        self.assertEqual(window.gl.player.inventory.draggingItem,
                         ["stone", 2])

    def test_hotbar_cells_delegate_to_the_survival_inventory(self):
        window = make_creative()
        calls = []
        window.gl.player.inventory.windowClickEvent = (
            lambda button, cell: calls.append((tuple(button), cell)))
        window.windowClickEvent(LEFT, 3)
        self.assertEqual(calls, [((1, 0, 0), 3)])

    def test_pages_wrap_around(self):
        window = make_creative([f"item{i}" for i in range(100)])
        self.assertEqual(len(window.page_items()), CreativeInventory.PAGE_SIZE)
        self.assertEqual(window.page, 0)
        window.cycle_page(1)
        self.assertEqual(window.page, 1)
        window.cycle_page(1)
        self.assertEqual(window.page, 2)
        window.cycle_page(1)  # wraps to 0 (ceil(100/45) = 3 pages)
        self.assertEqual(window.page, 0)
        window.cycle_page(-1)  # wraps backwards
        self.assertEqual(window.page, 2)

    def test_release_cursor_returns_the_dragged_stack(self):
        window = make_creative()
        inventory = window.gl.player.inventory
        inventory.draggingItem = ["stone", 7]
        given = []
        inventory.giveItem = lambda name, count: given.append((name, count))
        window.release_cursor()
        self.assertEqual(given, [("stone", 7)])
        self.assertEqual(inventory.draggingItem, [])

    def test_window_metrics_match_the_vanilla_atlas_layout(self):
        """Probed from tab_items.png: slot borders at logical y=18/36/54/72/90
        (five grid rows) and the hotbar row at logical y=112."""
        self.assertEqual(CreativeInventory.GRID_X, 16)     # 8 logical * 2
        self.assertEqual(CreativeInventory.GRID_Y, 36)     # 18 logical * 2
        self.assertEqual(CreativeInventory.SLOT_PITCH, 36)
        self.assertEqual(CreativeInventory.SLOT_SIZE, 32)
        self.assertEqual(CreativeInventory.HOTBAR_Y, 224)  # 112 logical * 2


def make_full_creative():
    """A scene-shaped fixture carrying the real registry attributes."""
    inventory = SimpleNamespace(
        inventory={slot: ["", 0] for slot in range(42)}, activeInventory=0,
        draggingItem=[], windowClickEvent=lambda button, cell: None,
        giveItem=lambda name, count: None,
    )
    gl = SimpleNamespace(
        player=SimpleNamespace(inventory=inventory, position=[0, 0, 0]),
        block={"stone": None, "dirt": None, "debug": None,
               "piston_head": None, "air": None},
        inventory_textures={"stone": None, "torch": None,
                            "water_bucket": None, "cow_spawn_egg": None,
                            "debug": None, "spawn_egg": None,
                            "spawn_egg_overlay": None},
        spawn_egg_items={"cow_spawn_egg": "cow"},
        WIDTH=640, HEIGHT=480,
    )
    return CreativeInventory(gl)


class CreativeItemListTests(unittest.TestCase):
    def test_lists_every_block_item_tool_and_egg(self):
        window = make_full_creative()
        items = window._build_item_list()
        for name in ("stone", "dirt", "torch", "water_bucket",
                     "cow_spawn_egg", "wooden_pickaxe"):
            self.assertIn(name, items)
        self.assertEqual(items, sorted(items))

    def test_excludes_engine_internals(self):
        window = make_full_creative()
        items = set(window._build_item_list())
        for internal in ("air", "debug", "piston_head",
                         "spawn_egg", "spawn_egg_overlay"):
            self.assertNotIn(internal, items)


class CreativeTabTests(unittest.TestCase):
    def test_set_tab_normalises_names_aliases_and_ints(self):
        window = make_creative()
        self.assertEqual(window.set_tab("inventory"), "inventory")
        self.assertEqual(window.set_tab("tab_item_search"), "search")
        self.assertEqual(window.set_tab(2), "search")       # positional alias
        self.assertEqual(window.set_tab("creative_items"), "items")
        self.assertEqual(window.tab, "items")

    def test_cycle_tab_wraps(self):
        window = make_creative()
        self.assertEqual(window.cycle_tab(1), "inventory")
        self.assertEqual(window.cycle_tab(1), "search")
        self.assertEqual(window.cycle_tab(1), "items")      # wraps
        self.assertEqual(window.cycle_tab(-1), "search")    # backwards

    def test_tab_buttons_switch_tabs(self):
        window = make_creative()
        window.windowClickEvent(LEFT, CreativeInventory.TAB_INVENTORY)
        self.assertEqual(window.tab, "inventory")
        window.windowClickEvent(LEFT, CreativeInventory.TAB_SEARCH)
        self.assertEqual(window.tab, "search")

    def test_inventory_tab_builds_storage_hotbar_and_destroy_cells(self):
        window = make_creative()
        window.set_tab("inventory")
        cells = window.window.cellPositions
        self.assertIn(CreativeInventory.STORAGE_BASE, cells)
        self.assertIn(CreativeInventory.STORAGE_BASE + 26, cells)
        self.assertIn(CreativeInventory.DESTROY_SLOT, cells)
        for slot in range(9):
            self.assertIn(slot, cells)


class CreativeSearchTests(unittest.TestCase):
    def test_search_filters_case_insensitively(self):
        window = make_creative(("stone", "stone_bricks", "torch", "dirt"))
        window.set_tab("search")
        for character in "stone":
            self.assertTrue(window.keyEvent(ord(character), 0))
        self.assertEqual(window.query, "stone")
        self.assertEqual(window.page_items(), ["stone", "stone_bricks"])

    def test_backspace_edits_and_esc_is_not_consumed(self):
        window = make_creative(("stone", "torch"))
        window.set_tab("search")
        window.keyEvent(ord('s'), 0)
        window.keyEvent(ord('x'), 0)
        self.assertEqual(window.query, "sx")
        window.keyEvent(65288, 0)  # Backspace
        self.assertEqual(window.query, "s")
        # ESC closes the window, so the search field must not swallow it.
        self.assertFalse(window.keyEvent(65307, 0))

    def test_non_search_tab_does_not_consume_keys(self):
        window = make_creative()
        self.assertFalse(window.keyEvent(ord('a'), 0))
        self.assertFalse(window.keyEvent(65288, 0))


class CreativeInventoryTabClickTests(unittest.TestCase):
    def test_storage_cells_delegate_to_survival_slots(self):
        window = make_creative()
        window.set_tab("inventory")
        calls = []
        window.gl.player.inventory.windowClickEvent = (
            lambda button, cell: calls.append((tuple(button), cell)))
        window.windowClickEvent(LEFT, CreativeInventory.STORAGE_BASE + 0)
        window.windowClickEvent(LEFT, CreativeInventory.STORAGE_BASE + 26)
        self.assertEqual(calls, [((1, 0, 0), 9), ((1, 0, 0), 35)])

    def test_destroy_slot_clears_the_cursor(self):
        window = make_creative()
        window.set_tab("inventory")
        window.gl.player.inventory.draggingItem = ["stone", 5]
        window.windowClickEvent(LEFT, CreativeInventory.DESTROY_SLOT)
        self.assertEqual(window.gl.player.inventory.draggingItem, [])


class CreativeModCompatibilityTests(unittest.TestCase):
    def test_dragging_item_delegates_to_the_player_inventory(self):
        window = make_creative()
        window.draggingItem = ["stone", 3]
        self.assertEqual(window.gl.player.inventory.draggingItem, ["stone", 3])
        self.assertEqual(window.draggingItem, ["stone", 3])

    def test_resolve_returns_indexable_mapping_stores(self):
        window = make_creative()
        window.set_tab("inventory")
        store, index = window._resolve(CreativeInventory.PALETTE_BASE + 3)
        self.assertTrue(hasattr(store, "get"))
        self.assertIn(index, store)          # mousetweaks indexes store[idx]
        store, index = window._resolve(0)
        self.assertIs(store, window.gl.player.inventory.inventory)
        self.assertEqual(index, 0)
        store, index = window._resolve(CreativeInventory.STORAGE_BASE + 0)
        self.assertEqual(index, 9)

    def test_result_slot_and_grid_are_creative_safe(self):
        window = make_creative()
        self.assertIsNone(window.RESULT_SLOT)
        self.assertEqual(tuple(window.GRID_SLOTS), ())
        self.assertEqual(window.grid, {})


if __name__ == "__main__":
    unittest.main()