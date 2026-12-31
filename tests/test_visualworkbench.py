"""Headless tests for the native Visual Workbench adaptation.

Covers the persistent crafting window (grid storage, result crafting, close
behaviour), the world-space item visuals for every render/rotate mode, the
vanilla-table conversion rules, break cleanup, and a ModManager integration
test proving the mod loads, registers its block/container and settings.
"""

import importlib.util
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager


MOD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mods", "visualworkbench", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_workbench_module():
    spec = importlib.util.spec_from_file_location("visual_workbench_under_test",
                                                  MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecordingUIRenderer:
    def __init__(self):
        self.images = []
        self.texts = []

    def image(self, texture, x, y, **kwargs):
        self.images.append((texture, x, y))

    def text(self, text, x, y, **kwargs):
        self.texts.append(str(text))


class RecordingBatch:
    """Stands in for ``scene.stuffBatch``; records every queued quad."""

    def __init__(self):
        self.quads = []

    def add(self, count, mode, texture, vert_spec, uv_spec):
        self.quads.append({"count": count, "mode": mode, "texture": texture,
                           "vertices": vert_spec[1], "uv": uv_spec[1]})


class FakeInventory:
    HOTBAR_SLOTS = range(0, 9)
    STORAGE_SLOTS = range(9, 36)

    def __init__(self):
        self.inventory = {slot: ["", 0] for slot in range(36)}
        self.activeInventory = 0
        self.dragging = []
        self.given = []
        self.dropped = []
        self.clicks = []

    @property
    def draggingItem(self):
        return self.dragging

    @draggingItem.setter
    def draggingItem(self, value):
        self.dragging = value

    def click_slot(self, store, index, buttons):
        self.clicks.append((store, index, buttons))

    def giveItem(self, name, count=1, metadata=None):
        self.given.append((name, count, metadata))
        return 0

    def drop_or_recover(self, stack, position):
        self.dropped.append((list(stack), tuple(position)))


class FakePlayer:
    def __init__(self, inventory, position=(0.5, 64.0, 0.5),
                 facing=(0.0, 0.0, -1.0), shift=0):
        self.inventory = inventory
        self.position = list(position)
        self._facing = facing
        self.shift = shift

    def get_sight_vector(self):
        return self._facing


def make_window_scene(module, block_states=None, player=None):
    inventory = player.inventory if player is not None else FakeInventory()
    if player is None:
        player = FakePlayer(inventory)
    renderer = RecordingUIRenderer()
    scene = SimpleNamespace(
        WIDTH=800, HEIGHT=600,
        # The engine keeps block_states on the CubeHandler, not the scene.
        cubes=SimpleNamespace(
            block_states=block_states if block_states is not None else {}),
        gui=SimpleNamespace(
            GUI_TEXTURES={"crafting_table": SimpleNamespace(width=306,
                                                            height=222)},
            renderer=renderer),
        inventory_textures={"log_oak": object(), "planks_oak": object()},
        player=player,
        updateEvents=[],
    )
    return scene, player, renderer


def make_block(module, position=(0, 64, 0)):
    return SimpleNamespace(name=module.BLOCK_NAME, p=position)


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.module = load_workbench_module()

    def tearDown(self):
        assert_headless(self)

    def test_grid_is_persistent_block_state(self):
        scene, player, _renderer = make_window_scene(self.module)
        block = make_block(self.module)
        window = self.module.VisualWorkbenchWindow(player, block, scene)
        state = scene.cubes.block_states[(0, 64, 0)]
        self.assertIn(self.module.ITEMS_KEY, state)
        grid = state[self.module.ITEMS_KEY]
        self.assertIs(grid, window.grid)
        for slot in list(self.module.GRID_SLOTS) + [self.module.RESULT_SLOT]:
            self.assertEqual(grid[slot], ["", 0])
        # Full crafting-table layout: grid + result + hotbar + storage.
        cells = window.window.cellPositions
        self.assertEqual(len(cells), 10 + 9 + 27)
        self.assertIn(self.module.RESULT_SLOT, cells)
        self.assertIn(self.module.HOTBAR_OFFSET, cells)

    def test_items_survive_closing_and_reopening(self):
        scene, player, _renderer = make_window_scene(self.module)
        block = make_block(self.module)
        window = self.module.VisualWorkbenchWindow(player, block, scene)
        window.grid[0] = ["log_oak", 5]
        window.returnDraggedItem()          # nothing on the cursor
        grid = scene.cubes.block_states[(0, 64, 0)][self.module.ITEMS_KEY]
        self.assertEqual(grid[0], ["log_oak", 5])   # stays in the block

        scene2, player2, _r2 = make_window_scene(self.module,
                                                 block_states=scene.cubes.block_states)
        reopened = self.module.VisualWorkbenchWindow(player2, make_block(self.module), scene2)
        self.assertEqual(reopened.grid[0], ["log_oak", 5])

    def test_craft_result_and_take_consumes_ingredients(self):
        scene, player, _renderer = make_window_scene(self.module)
        window = self.module.VisualWorkbenchWindow(player, make_block(self.module), scene)
        window.grid[0] = ["log_oak", 5]
        window.refreshResult()
        self.assertEqual(window.grid[self.module.RESULT_SLOT], ["planks_oak", 4])
        window.takeResult()
        self.assertEqual(player.inventory.draggingItem, ["planks_oak", 4])
        self.assertEqual(window.grid[0], ["log_oak", 4])     # one log consumed
        self.assertEqual(window.grid[self.module.RESULT_SLOT], ["", 0])

    def test_close_returns_only_the_cursor_stack(self):
        scene, player, _renderer = make_window_scene(self.module)
        window = self.module.VisualWorkbenchWindow(player, make_block(self.module), scene)
        window.grid[0] = ["log_oak", 5]
        player.inventory.draggingItem = ["planks_oak", 2]
        window.returnDraggedItem()
        self.assertEqual(player.inventory.given, [("planks_oak", 2, None)])
        self.assertEqual(player.inventory.draggingItem, [])
        grid = scene.cubes.block_states[(0, 64, 0)][self.module.ITEMS_KEY]
        self.assertEqual(grid[0], ["log_oak", 5])   # grid untouched

    def test_clicks_route_to_grid_and_inventory(self):
        scene, player, _renderer = make_window_scene(self.module)
        window = self.module.VisualWorkbenchWindow(player, make_block(self.module), scene)
        window.windowClickEvent(1, self.module.HOTBAR_OFFSET + 3)
        self.assertEqual(player.inventory.clicks,
                         [(player.inventory.inventory, 3, 1)])
        # A grid cell click goes through the inventory's slot mechanics too.
        window.windowClickEvent(1, 4)
        self.assertEqual(player.inventory.clicks[-1], (window.grid, 4, 1))

    def test_update_draws_items_and_counts(self):
        scene, player, renderer = make_window_scene(self.module)
        window = self.module.VisualWorkbenchWindow(player, make_block(self.module), scene)
        window.grid[0] = ["log_oak", 5]
        # The engine calls update callbacks with the window texture object.
        texture = scene.gui.GUI_TEXTURES["crafting_table"]
        window.update(texture, (400, 300))
        self.assertTrue(renderer.images)          # at least the log icon
        self.assertTrue(any("5" == text for text in renderer.texts))


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.module = load_workbench_module()

    def tearDown(self):
        assert_headless(self)

    def _scene_with_workbench(self, items, player=None):
        batch = RecordingBatch()
        state = {self.module.ITEMS_KEY: dict(items)}
        scene = SimpleNamespace(
            player=player if player is not None else FakePlayer(FakeInventory()),
            cubes=SimpleNamespace(block_states={(0, 63, 0): state}),
            stuffBatch=batch,
            texture={"log_oak": object(), "planks_oak": object()},
        )
        return scene, batch

    def test_floating_renders_one_billboard_per_item_plus_result(self):
        scene, batch = self._scene_with_workbench(
            {0: ["log_oak", 1], 4: ["log_oak", 2],
             self.module.RESULT_SLOT: ["planks_oak", 4]})
        self.module._config["ingredient_rendering"] = "floating"
        self.module._config["result_rendering"] = True
        self.module.on_client_tick(scene=scene)
        self.assertEqual(len(batch.quads), 3)
        for quad in batch.quads:
            self.assertEqual(quad["count"], 4)
        # Grid slot 0 sits up-left of the table centre; the table top is y=64.
        # A billboard spans ITEM_SIZE vertically around the hover height.
        first = batch.quads[0]["vertices"]
        ys = first[1::3]
        self.assertAlmostEqual(sum(ys) / 4.0,
                               64.0 + self.module.FLOAT_HEIGHT, places=9)
        self.assertAlmostEqual(min(ys),
                               64.0 + self.module.FLOAT_HEIGHT
                               - self.module.ITEM_SIZE / 2, places=9)
        xs = first[0::3]
        self.assertAlmostEqual(min(xs), 0.5 - self.module.GRID_SPACING
                               - self.module.ITEM_SIZE / 2, places=9)

    def test_flat_lays_quads_on_the_table_top(self):
        scene, batch = self._scene_with_workbench({0: ["log_oak", 1]})
        self.module._config["ingredient_rendering"] = "flat"
        self.module._config["result_rendering"] = False
        self.module.on_client_tick(scene=scene)
        self.assertEqual(len(batch.quads), 1)
        ys = batch.quads[0]["vertices"][1::3]
        self.assertTrue(all(abs(y - (64.0 + self.module.FLAT_HEIGHT)) < 1e-9
                            for y in ys))

    def test_none_renders_nothing(self):
        scene, batch = self._scene_with_workbench({0: ["log_oak", 1]})
        self.module._config["ingredient_rendering"] = "none"
        self.module.on_client_tick(scene=scene)
        self.assertEqual(batch.quads, [])

    def test_result_toggle(self):
        items = {0: ["log_oak", 1], self.module.RESULT_SLOT: ["planks_oak", 4]}
        scene, batch = self._scene_with_workbench(items)
        self.module._config["result_rendering"] = False
        self.module.on_client_tick(scene=scene)
        self.assertEqual(len(batch.quads), 1)
        scene2, batch2 = self._scene_with_workbench(items)
        self.module._config["result_rendering"] = True
        self.module.on_client_tick(scene=scene2)
        self.assertEqual(len(batch2.quads), 2)

    def test_billboard_basis_for_rotate_modes(self):
        basis = self.module._billboard_basis
        # Facing east: closest_player turns the quad to face the camera.
        self.assertEqual(basis((1.0, 0.0, 0.0), "closest_player"),
                         ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)))
        self.assertEqual(basis((1.0, 0.0, 0.0), "crafting_player"),
                         ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)))
        # never keeps the fixed orientation regardless of facing.
        self.assertEqual(basis((1.0, 0.0, 0.0), "never"),
                         ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)))
        # Degenerate (straight-up) facing falls back to a safe basis.
        self.assertEqual(basis((0.0, 1.0, 0.0), "closest_player"),
                         ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)))

    def test_far_workbenches_are_skipped(self):
        scene, batch = self._scene_with_workbench({0: ["log_oak", 1]})
        scene.cubes.block_states = {(0, 63, 40): scene.cubes.block_states[(0, 63, 0)]}
        self.module.on_client_tick(scene=scene)
        self.assertEqual(batch.quads, [])

    def test_missing_inputs_are_safe(self):
        self.module.on_client_tick(scene=SimpleNamespace())
        self.module.on_client_tick(scene=None)


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.module = load_workbench_module()

    def tearDown(self):
        assert_headless(self)

    def _scene(self, cube_name, player=None, held=("", 0)):
        cubes_dict = {(0, 64, 0): SimpleNamespace(name=cube_name, p=(0, 64, 0))}
        removed, added = [], []

        def remove(p):
            removed.append(tuple(p))
            cubes_dict.pop(tuple(p), None)

        def add(p, t, **kwargs):
            added.append((tuple(p), t))
            cubes_dict[tuple(p)] = SimpleNamespace(name=t, p=tuple(p))
            return True

        scene = SimpleNamespace(
            block={"stone": object(), "crafting_table": object()},
            cubes=SimpleNamespace(
                cubes=cubes_dict, remove=remove, add=add))
        if player is None:
            player = FakePlayer(FakeInventory())
        return scene, player, removed, added, held

    def test_converts_vanilla_table_on_use(self):
        scene, player, removed, added, _held = self._scene("crafting_table")
        result = self.module.on_item_used(
            scene=scene, player=player, stack=["", 0], slot=0,
            block=(0, 64, 0), placement=None, entity=None)
        self.assertTrue(result)
        self.assertEqual(removed, [(0, 64, 0)])
        self.assertEqual(added, [((0, 64, 0), self.module.BLOCK_NAME)])

    def test_placeable_block_is_not_converted(self):
        scene, player, removed, added, _held = self._scene(
            "crafting_table", held=("stone", 5))
        result = self.module.on_item_used(
            scene=scene, player=player, stack=["stone", 5], slot=0,
            block=(0, 64, 0), placement=None, entity=None)
        self.assertIsNone(result)
        self.assertEqual(removed, [])
        self.assertEqual(added, [])

    def test_sneaking_click_is_not_converted(self):
        player = FakePlayer(FakeInventory(), shift=1)
        scene, _p, removed, added, _held = self._scene("crafting_table",
                                                       player=player)
        result = self.module.on_item_used(
            scene=scene, player=player, stack=["", 0], slot=0,
            block=(0, 64, 0), placement=None, entity=None)
        self.assertIsNone(result)
        self.assertEqual(removed, [])

    def test_disabled_setting_does_not_convert(self):
        self.module._config["convert_vanilla_tables"] = False
        scene, player, removed, added, _held = self._scene("crafting_table")
        result = self.module.on_item_used(
            scene=scene, player=player, stack=["", 0], slot=0,
            block=(0, 64, 0), placement=None, entity=None)
        self.assertIsNone(result)
        self.assertEqual(added, [])

    def test_other_blocks_are_not_converted(self):
        scene, player, removed, added, _held = self._scene("stone")
        result = self.module.on_item_used(
            scene=scene, player=player, stack=["", 0], slot=0,
            block=(0, 64, 0), placement=None, entity=None)
        self.assertIsNone(result)
        self.assertEqual(removed, [])

    def test_missing_position_is_safe(self):
        scene, player, _removed, _added, _held = self._scene("crafting_table")
        self.assertIsNone(self.module.on_item_used(
            scene=scene, player=player, stack=["", 0], slot=0,
            block=None, placement=None, entity=None))


class BreakCleanupTests(unittest.TestCase):
    def setUp(self):
        self.module = load_workbench_module()

    def tearDown(self):
        assert_headless(self)

    def test_break_drops_stored_items(self):
        inventory = FakeInventory()
        player = FakePlayer(inventory)
        scene = SimpleNamespace(player=player, active_modal=None)
        state = {self.module.ITEMS_KEY: {0: ["log_oak", 3], 1: ["", 0]}}
        block = SimpleNamespace(name=self.module.BLOCK_NAME)
        result = self.module.on_block_state_removed(
            scene=scene, position=(0, 64, 0), block=block, state=state)
        self.assertTrue(result)
        self.assertEqual(inventory.dropped, [(["log_oak", 3], (0, 64, 0))])

    def test_break_closes_the_open_window(self):
        destroyed = []

        class RecordingModal:
            slot_owner = SimpleNamespace(position=(0, 64, 0))

            def destroyWindow(self):
                destroyed.append(True)

        inventory = FakeInventory()
        scene = SimpleNamespace(player=FakePlayer(inventory),
                                active_modal=RecordingModal())
        state = {self.module.ITEMS_KEY: {0: ["log_oak", 1]}}
        block = SimpleNamespace(name=self.module.BLOCK_NAME)
        self.module.on_block_state_removed(
            scene=scene, position=(0, 64, 0), block=block, state=state)
        self.assertEqual(destroyed, [True])

    def test_ignores_other_blocks_and_empty_state(self):
        scene = SimpleNamespace(player=FakePlayer(FakeInventory()),
                                active_modal=None)
        chest = SimpleNamespace(name="chest")
        self.assertIsNone(self.module.on_block_state_removed(
            scene=scene, position=(0, 64, 0), block=chest,
            state={self.module.ITEMS_KEY: {0: ["log_oak", 1]}}))
        self.assertIsNone(self.module.on_block_state_removed(
            scene=scene, position=(0, 64, 0),
            block=SimpleNamespace(name=self.module.BLOCK_NAME), state=None))


class VisualWorkbenchModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "visualworkbench"))
        self.manager = None
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def _scene(self):
        scene = SimpleNamespace(block={}, texture={}, inventory_textures={},
                                mod_entity_types={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        return scene

    def test_mod_loads_and_registers_settings(self):
        scene = self._scene()
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        self.manager.load_all()
        self.assertIn("visualworkbench", self.manager.loader.loaded_mods)
        self.assertEqual(self.manager.error_for("visualworkbench"), "")
        keys = {spec["key"] for spec in
                self.manager.settings_for("visualworkbench")}
        self.assertEqual(keys, {"ingredient_rendering", "result_rendering",
                                "rotate_ingredients", "convert_vanilla_tables"})
        self.assertEqual(
            self.manager.get_setting("visualworkbench", "ingredient_rendering"),
            "floating")
        self.assertTrue(
            self.manager.get_setting("visualworkbench", "convert_vanilla_tables"))

    def test_registers_block_and_container(self):
        scene = self._scene()
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        self.manager.load_all()
        self.assertIn("visual_workbench", scene.block)
        self.assertIn("visual_workbench", scene.texture)
        self.assertIn("visual_workbench", scene.inventory_textures)
        self.assertIn("visual_workbench",
                      self.manager.loader.container_blocks)

    def test_disabling_arms_restart_prompt(self):
        scene = self._scene()
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        self.manager.load_all()
        self.manager.set_enabled("visualworkbench", False)
        self.assertTrue(self.manager.restart_pending())


if __name__ == "__main__":
    unittest.main()