"""Headless tests for the native TaCZ gun mod adaptation.

Covers the firing pipeline (hitscan damage, tracers, muzzle flash, recoil),
the magazine/reload cycle, fire-rate cooldown, shotgun pellets, the explosive
RPG, config scaling, and a ModManager integration test proving the mod loads,
registers its weapon items and arms the restart prompt when disabled.
"""

import importlib.util
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Items import is_item
from game.Mod.forge.mod_manager import ModManager


MOD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mods", "tacz", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_tacz_module():
    spec = importlib.util.spec_from_file_location("tacz_mod_under_test", MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAPI:
    def __init__(self):
        self.specs = {}
        self.values = {}

    def register_setting(self, key, label, kind, default, choices=None,
                         minimum=None, maximum=None):
        self.specs[key] = {"label": label, "kind": kind, "default": default,
                           "choices": choices, "minimum": minimum,
                           "maximum": maximum}
        self.values.setdefault(key, default)
        return dict(self.specs[key])

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value
        return value


class RecordingParticles:
    def __init__(self):
        self.sparks = []

    def add_spark(self, position, color, **kwargs):
        self.sparks.append((tuple(position), tuple(color), kwargs))
        return 1


class FakeEntity:
    def __init__(self, position=(0.0, 65.0, 5.0)):
        self.position = list(position)
        self.is_dead = False
        self.hurt_calls = []

    def hurt(self, damage, attacker=None):
        self.hurt_calls.append((damage, attacker))
        return True


class FakePlayer:
    def __init__(self, position=(0.0, 65.0, 0.0), held=("ak47", 1)):
        self.position = list(position)
        self.cameraShake = [0, False]
        self.rotation = [0.0, 0.0]
        self.inventory = SimpleNamespace(
            inventory={1: list(held)}, activeInventory=1)

    def get_sight_vector(self):
        return (0.0, 0.0, 1.0)


class FakeScene:
    def __init__(self, target=None, block_hit=None, player=None):
        self.particles = RecordingParticles()
        self.player = player if player is not None else FakePlayer()
        self._target = target
        self.entity = [target] if target is not None else []
        self._block_hit = block_hit
        self.cubes = SimpleNamespace(
            hitTest=lambda p, v, d, f=False: (self._block_hit, None)
            if self._block_hit is not None else (None, None))
        self.blockSound = None

    def hitTestEntity(self, origin, direction, max_distance):
        return self._target


class TacZEffectTests(unittest.TestCase):
    def setUp(self):
        self.module = load_tacz_module()
        self.api = FakeAPI()
        self.tacz = self.module.TacZ(self.api)

    def tearDown(self):
        assert_headless(self)

    def test_registers_all_guns_and_settings(self):
        self.assertEqual(len(self.module.GUNS), 12)
        self.assertIn("ak47", self.module.GUNS)
        self.assertIn("rpg7", self.module.GUNS)
        expected = {"damage", "fire_rate", "recoil", "tracers", "muzzle_flash",
                    "gun_sounds", "infinite_ammo", "explosive_rounds"}
        self.assertEqual(set(self.api.specs), expected)

    def test_firing_hits_entity_and_spawns_effects(self):
        target = FakeEntity((0.0, 65.0, 5.0))
        scene = FakeScene(target=target)
        result = self.tacz.on_item_used(
            scene, scene.player, ["ak47", 1], 1, None, None, None)
        self.assertTrue(result)  # consumed: cancels the vanilla right-click
        self.assertEqual(len(target.hurt_calls), 1)
        damage, attacker = target.hurt_calls[0]
        self.assertAlmostEqual(damage, self.module.GUNS["ak47"]["damage"])
        self.assertIs(attacker, scene.player)
        # Muzzle flash + tracer particles were produced.
        self.assertTrue(scene.particles.sparks)
        colors = {color for _position, color, _kwargs in scene.particles.sparks}
        self.assertIn(self.module.MUZZLE_COLOR, colors)
        self.assertIn(self.module.TRACER_COLOR, colors)

    def test_non_gun_item_is_not_consumed(self):
        scene = FakeScene()
        result = self.tacz.on_item_used(
            scene, scene.player, ["diamond_sword", 1], 1, None, None, None)
        self.assertIsNone(result)

    def test_ammo_decrements_and_empty_mag_does_not_fire(self):
        target = FakeEntity()
        scene = FakeScene(target=target)
        self.tacz.on_item_used(scene, scene.player, ["ak47", 1], 1, None, None, None)
        self.assertEqual(self.tacz._ammo_left("ak47"),
                         self.module.GUNS["ak47"]["mag"] - 1)
        # Drain the magazine; further shots must not damage anything.
        self.tacz.mags["ak47"] = 0
        before = len(target.hurt_calls)
        self.tacz.on_item_used(scene, scene.player, ["ak47", 1], 1, None, None, None)
        self.assertEqual(len(target.hurt_calls), before)

    def test_reload_refills_magazine(self):
        self.tacz.mags["ak47"] = 3
        self.tacz.reload("ak47")
        self.assertEqual(self.tacz._ammo_left("ak47"),
                         self.module.GUNS["ak47"]["mag"])

    def test_reload_key_requires_a_held_gun(self):
        player = FakePlayer(held=("ak47", 1))
        scene = FakeScene(player=player)
        self.tacz.mags["ak47"] = 0
        self.assertTrue(self.tacz.on_key(scene, ord("r")))
        self.assertEqual(self.tacz._ammo_left("ak47"),
                         self.module.GUNS["ak47"]["mag"])
        # A non-reload key is ignored, and so is reload without a gun.
        self.assertIsNone(self.tacz.on_key(scene, ord("t")))
        player.inventory.inventory[1] = ["stone", 1]
        self.assertIsNone(self.tacz.on_key(scene, ord("r")))

    def test_fire_rate_cooldown_blocks_rapid_second_shot(self):
        target = FakeEntity()
        scene = FakeScene(target=target)
        self.tacz.on_item_used(scene, scene.player, ["ak47", 1], 1, None, None, None)
        self.assertEqual(len(target.hurt_calls), 1)
        # Pretend the gun was fired a moment ago; the next click is on cooldown.
        self.tacz.last_shot["ak47"] = time.monotonic()
        self.tacz.on_item_used(scene, scene.player, ["ak47", 1], 1, None, None, None)
        self.assertEqual(len(target.hurt_calls), 1)

    def test_shotgun_fires_multiple_pellets(self):
        target = FakeEntity()
        scene = FakeScene(target=target)
        self.tacz.on_item_used(scene, scene.player, ["m870", 1], 1, None, None, None)
        pellets = self.module.GUNS["m870"]["pellets"]
        # All pellets strike the single target and aggregate into one hit.
        self.assertEqual(len(target.hurt_calls), 1)
        damage, _attacker = target.hurt_calls[0]
        self.assertAlmostEqual(damage,
                               self.module.GUNS["m870"]["damage"] * pellets)

    def test_explosive_rpg_splashes_nearby_entities(self):
        near = FakeEntity((0.0, 65.0, 5.0))
        far = FakeEntity((0.0, 65.0, 40.0))
        scene = FakeScene(target=near)
        scene.entity = [near, far]
        self.tacz.on_item_used(scene, scene.player, ["rpg7", 1], 1, None, None, None)
        # The nearby target takes the blast; the distant one is untouched.
        self.assertEqual(len(near.hurt_calls), 1)
        self.assertEqual(far.hurt_calls, [])
        self.assertGreater(near.hurt_calls[0][0], 0)
        explosion_colors = {color for _p, color, _k in scene.particles.sparks}
        self.assertIn(self.module.EXPLOSION_COLOR, explosion_colors)

    def test_block_impact_spawns_particles_no_entity_damage(self):
        scene = FakeScene(target=None, block_hit=(1, 65, 6))
        result = self.tacz.on_item_used(
            scene, scene.player, ["ak47", 1], 1, None, None, None)
        self.assertTrue(result)
        colors = {color for _p, color, _k in scene.particles.sparks}
        self.assertIn(self.module.IMPACT_COLOR, colors)

    def test_damage_multiplier_config_scales_damage(self):
        self.tacz.on_setting_changed("tacz", "damage", 2.0)
        target = FakeEntity()
        scene = FakeScene(target=target)
        self.tacz.on_item_used(scene, scene.player, ["ak47", 1], 1, None, None, None)
        damage, _attacker = target.hurt_calls[0]
        self.assertAlmostEqual(damage, self.module.GUNS["ak47"]["damage"] * 2.0)

    def test_infinite_ammo_never_decrements(self):
        self.tacz.on_setting_changed("tacz", "infinite_ammo", True)
        target = FakeEntity()
        scene = FakeScene(target=target)
        for _ in range(3):
            self.tacz.last_shot.clear()
            self.tacz.on_item_used(scene, scene.player, ["ak47", 1], 1,
                                   None, None, None)
        self.assertEqual(len(target.hurt_calls), 3)
        self.assertEqual(self.tacz._ammo_left("ak47"),
                         self.module.GUNS["ak47"]["mag"])

    def test_recoil_kicks_camera_shake(self):
        target = FakeEntity()
        scene = FakeScene(target=target)
        self.tacz.on_item_used(scene, scene.player, ["ai_awp", 1], 1,
                               None, None, None)
        self.assertLess(scene.player.cameraShake[0], 0)

    def test_setting_change_updates_cache(self):
        self.tacz.on_setting_changed("tacz", "fire_rate", 2.5)
        self.assertEqual(self.tacz.config["fire_rate"], 2.5)
        self.tacz.on_setting_changed("other_mod", "fire_rate", 9.0)
        self.assertEqual(self.tacz.config["fire_rate"], 2.5)


class TacZModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "tacz"))
        self.manager = None
        # register_item binds GL textures unless headless; force headless for
        # the load so the test works with or without a GL context, and restore
        # the previous value so sibling rendering tests are unaffected.
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def make_manager(self):
        scene = SimpleNamespace(mod_entity_types={}, texture={},
                                inventory_textures={}, block={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        return self.manager

    def test_mod_loads_and_registers_weapon_items(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertIn("tacz", manager.loader.loaded_mods)
        self.assertEqual(manager.error_for("tacz"), "")
        for gun in ("ak47", "m4a1", "deagle", "ai_awp", "rpg7", "ammo_box"):
            self.assertTrue(is_item(gun), f"{gun} should be a registered item")
        keys = {spec["key"] for spec in manager.settings_for("tacz")}
        self.assertIn("damage", keys)
        self.assertIn("infinite_ammo", keys)

    def test_disabling_arms_restart_prompt(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertFalse(manager.restart_pending())
        manager.set_enabled("tacz", False)
        self.assertTrue(manager.restart_pending())
        self.assertEqual(manager.restart_mods(), ("tacz",))


if __name__ == "__main__":
    unittest.main()