"""Headless mechanics tests independent of rendering and audio."""

import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from pyglet.window import key

from game.entity.Inventory import Inventory
from game.entity.Player import Player
from game.blocks.Cube import Cube
from game.blocks.Water import FluidState
from game.Items import max_stack_size


class FakeCubes:
    def __init__(self):
        self.cubes = {}
        self.collidable = {}
        self.fluids = {}
        self.hit = (None, None)

    def hitTest(self, *_args, **_kwargs):
        return self.hit

    def get_water_current(self, _position):
        return 0.0, 0.0

    def add(self, position, name, now=False):
        if position in self.cubes:
            return False
        cube = Cube(name, position, (), "solid")
        self.cubes[position] = cube
        self.collidable[position] = cube
        return True

    def place_water_source(self, position):
        if position in self.cubes and position not in self.fluids:
            return False
        cube = self.cubes.get(position)
        if cube is None:
            cube = self.cubes[position] = Cube("water", position, (), "blend")
        self.fluids[position] = FluidState(0, True, False)
        return True

    def pickup_water_source(self, position):
        state = self.fluids.get(position)
        if state is None or not state.source:
            return False
        del self.fluids[position]
        del self.cubes[position]
        return True


def make_inventory():
    inventory = Inventory.__new__(Inventory)
    inventory.inventory = {slot: ["", 0] for slot in range(42)}
    inventory.activeInventory = 0
    inventory.durability = {}
    inventory.draggingItem = []
    return inventory


def make_player():
    scene = SimpleNamespace()
    scene.allowEvents = {"movePlayer": True, "collisions": True, "showCrosshair": True}
    scene.host = SimpleNamespace(keys_down=set())
    scene.cubes = FakeCubes()
    scene.fov = 100
    scene.gui = SimpleNamespace(showText=lambda _text: None, hideText=lambda: None)
    scene.blockSound = SimpleNamespace(
        playStepSound=lambda *args, **kwargs: None,
        playBlockSound=lambda *args, **kwargs: None,
        damageByBlock=lambda *args, **kwargs: None,
    )
    scene.particles = SimpleNamespace(addParticle=lambda *args, **kwargs: None)
    scene.droppedBlock = SimpleNamespace(addBlock=lambda *args, **kwargs: None)
    scene.destroy = SimpleNamespace(destroyStage=-1, destroy=lambda *args: None)
    scene.deathScreen = lambda: None
    scene.block = {"stone": ()}
    scene.spawn_egg_items = {}
    player = Player(gl=scene)
    player.position = [0, 65.12, 0]
    player.lastPlayerPosOnGround = list(player.position)
    player.hp = 20
    player.spawn_protection = 0
    player.inventory = make_inventory()
    player.inventory.gl = scene
    ground = Cube("stone", (0, 63, 0), (), "solid")
    scene.cubes.cubes[(0, 63, 0)] = ground
    scene.cubes.collidable[(0, 63, 0)] = ground
    scene.player = player
    return player


class GameplayMechanicsTests(unittest.TestCase):
    def test_keyboard_movement_jump_and_pitch_clamp(self):
        player = make_player()
        start_z = player.position[2]
        player.gl.host.keys_down.add(key.W)
        player.updatePosition(1 / 60)
        self.assertLess(player.position[2], start_z)
        player.gl.host.keys_down.clear()
        player.dy = 0
        player.bInAir = False
        player.jump()
        self.assertEqual(player.dy, player.JUMP_VELOCITY)
        player.look(10, 500)
        self.assertEqual(player.rotation[0], 90)
        player.look(0, -1000)
        self.assertEqual(player.rotation[0], -90)

    def test_f5_camera_modes_and_wall_collision(self):
        player = make_player()
        player.rotation = [0, 0]
        original = list(player.position)

        position, pitch, yaw = player.get_camera_transform()
        self.assertEqual(position, original)
        self.assertEqual((pitch, yaw), (0, 0))

        player.cameraType = 2
        position, pitch, yaw = player.get_camera_transform()
        self.assertAlmostEqual(position[2], original[2] + player.THIRD_PERSON_DISTANCE)
        self.assertEqual((pitch, yaw), (0, 0))

        player.cameraType = 3
        position, pitch, yaw = player.get_camera_transform()
        self.assertAlmostEqual(position[2], original[2] - player.THIRD_PERSON_DISTANCE)
        self.assertEqual((pitch, yaw), (0, 180))

        # A wall two blocks ahead shortens the front-facing camera boom.
        player.gl.cubes.hit = ((0, 65, -2), (0, 65, -1))
        position, _pitch, _yaw = player.get_camera_transform()
        self.assertGreater(position[2], original[2] - 2)
        self.assertLess(position[2], original[2])

    def test_solid_collision_and_fall_damage(self):
        player = make_player()
        player.position = [0, 70.12, 0]
        resolved = player.collide([0, 60.0, 0])
        self.assertEqual(resolved, (0, 65.12, 0))
        self.assertEqual(player.fall_damage(3), 0)
        self.assertEqual(player.fall_damage(4), 1)
        self.assertEqual(player.fall_damage(7.2), 5)

    def test_damage_cooldown_and_stack_crafting(self):
        player = make_player()
        self.assertTrue(player.hurt(4))
        self.assertEqual(player.hp, 16)
        self.assertFalse(player.hurt(4))
        self.assertTrue(player.hurt(5))
        self.assertEqual(player.hp, 15)

        inventory = player.inventory
        self.assertEqual(inventory.addBlock("log_oak", 65), 0)
        self.assertEqual(inventory.inventory[0], ["log_oak", 64])
        self.assertEqual(inventory.inventory[1], ["log_oak", 1])
        inventory.inventory[37] = ["log_oak", 1]
        inventory.refreshCraftingResult()
        self.assertEqual(inventory.inventory[41], ["planks_oak", 4])
        inventory.windowClickEvent((True, False, False), 41)
        self.assertEqual(inventory.draggingItem, ["planks_oak", 4])
        self.assertEqual(inventory.inventory[37], ["", 0])

    def test_lamp_bottle_and_book_interactions(self):
        player = make_player()
        placement = (0, 64, -2)
        player.gl.block["lamp"] = ()
        player.gl.cubes.hit = (None, placement)
        player.inventory.inventory[0] = ["lamp", 2]
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.gl.cubes.cubes[placement].name, "lamp")
        self.assertEqual(player.inventory.inventory[0], ["lamp", 1])

        water = (0, 63, -2)
        player.gl.cubes.cubes[water] = Cube("water", water, (), "fluid")
        player.gl.cubes.fluids[water] = FluidState(0, True, False)
        player.gl.cubes.hit = (water, None)
        player.inventory.inventory[0] = ["glass_bottle", 2]
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[0], ["glass_bottle", 1])
        self.assertEqual(player.inventory.inventory[1], ["water_bottle", 1])
        self.assertIn(water, player.gl.cubes.fluids)

        player.inventory.activeInventory = 1
        health = player.hp
        player.gl.cubes.hit = (None, None)
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[1], ["glass_bottle", 1])
        self.assertEqual(player.hp, health)

        player.inventory.activeInventory = 0
        player.gl.cubes.fluids[water] = FluidState(4, False, False)
        player.gl.cubes.hit = (water, None)
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[0], ["glass_bottle", 1])

        messages = []
        player.gl.gui.showText = messages.append
        player.inventory.inventory[0] = ["book_and_quill", 1]
        book_placement = (2, 64, -2)
        player.gl.cubes.hit = (None, book_placement)
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[0], ["book_and_quill", 1])
        self.assertNotIn(book_placement, player.gl.cubes.cubes)
        self.assertEqual(messages, ["A fresh page awaits your story"])

    def test_mining_placement_and_item_drop(self):
        player = make_player()
        target = (0, 64, -2)
        placement = (0, 64, -3)
        player.gl.cubes.cubes[target] = Cube("stone", target, (), "solid")
        player.gl.cubes.hit = (target, placement)
        player.mouseEvent(1, 0.1)
        self.assertEqual(player.hand_swing, 1.0)

        player.inventory.inventory[0] = ["stone", 2]
        player.mouseEvent(3, 0.1)
        self.assertIn(placement, player.gl.cubes.cubes)
        self.assertEqual(player.inventory.inventory[0], ["stone", 1])

        dropped = []
        player.gl.droppedBlock.addBlock = lambda *args, **kwargs: dropped.append((args, kwargs))
        self.assertTrue(player.dropSelectedItem(drop_stack=False))
        self.assertEqual(player.inventory.inventory[0], ["", 0])
        self.assertEqual(dropped[0][1]["count"], 1)

    def test_crafting_overflow_and_death_do_not_lose_items(self):
        player = make_player()
        inventory = player.inventory
        for slot in list(inventory.HOTBAR_SLOTS) + list(inventory.STORAGE_SLOTS):
            inventory.inventory[slot] = ["stone", 64]
        inventory.inventory[37] = ["log_oak", 2]
        inventory.draggingItem = ["dirt", 3]
        dropped = []
        player.gl.droppedBlock.addBlock = lambda *args, **kwargs: dropped.append((args, kwargs))

        inventory.clearCraftingSlots()
        self.assertEqual(inventory.inventory[37], ["", 0])
        self.assertEqual(inventory.draggingItem, [])
        self.assertEqual(
            sorted((call[0][1], call[1]["count"]) for call in dropped),
            [("dirt", 3), ("log_oak", 2)],
        )

        dying_player = make_player()
        dying_player.inventory.inventory[0] = ["stone", 1]
        dying_player.inventory.inventory[37] = ["log_oak", 2]
        death_drops = []
        dying_player.gl.droppedBlock.addBlock = (
            lambda *args, **kwargs: death_drops.append((args, kwargs))
        )
        dying_player.dead()
        self.assertEqual(dying_player.inventory.inventory[37], ["", 0])
        self.assertIn(
            ("log_oak", 2),
            [(call[0][1], call[1].get("count", 1)) for call in death_drops],
        )
        self.assertFalse(any(
            stack[0] == "log_oak"
            for stack in dying_player.inventory.inventory.values()
        ))

    def test_water_bucket_placement_and_source_pickup(self):
        player = make_player()
        target = (0, 64, -2)
        water_position = (0, 64, -3)
        player.gl.cubes.hit = (target, water_position)
        player.inventory.inventory[0] = ["water_bucket", 1]

        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[0], ["bucket", 1])
        self.assertTrue(player.gl.cubes.fluids[water_position].source)
        self.assertEqual(max_stack_size("bucket"), 1)
        self.assertEqual(max_stack_size("water_bucket"), 1)

        player.gl.cubes.hit = (water_position, None)
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[0], ["water_bucket", 1])
        self.assertNotIn(water_position, player.gl.cubes.fluids)

        player.inventory.inventory[0] = ["bucket", 1]
        player.gl.cubes.place_water_source(water_position)
        player.gl.cubes.fluids[water_position] = FluidState(1, False, False)
        player.mouseEvent(3, 0.1)
        self.assertEqual(player.inventory.inventory[0], ["bucket", 1])
        self.assertIn(water_position, player.gl.cubes.fluids)


if __name__ == "__main__":
    unittest.main()
