"""Zero-window/no-audio gameplay tests for Naturalist and Envelope."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.entity.SpatialGrid import SpatialGrid
from mods.envelope import runtime as mail
from mods.naturalist import items as wildlife_items
from mods.naturalist import persistence as wildlife_persistence
from mods.naturalist.entities import entity_factory
from mods.naturalist.species import DEFINITIONS, SPECIES


class NaturalistTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def make_scene(self):
        scene = SimpleNamespace(
            allowEvents={}, entity=[], entity_grid=SpatialGrid(),
            ai_scheduler=None, player=None,
            cubes=SimpleNamespace(
                collidable=set(), fluids={}, cubes={}, block_states={},
            ),
            droppedBlock=SimpleNamespace(addBlock=lambda *args, **kwargs: None),
        )

        def spawn(entity_id, position):
            definition = SPECIES[entity_id]
            entity = entity_factory(definition)(scene)
            entity.position = list(position)
            scene.entity.append(entity)
            scene.entity_grid.add(entity)
            return entity

        scene.spawn_entity_by_id = spawn
        return scene

    def test_every_species_has_a_live_factory_and_safe_update(self):
        self.assertEqual(len(DEFINITIONS), 47)
        scene = self.make_scene()
        for index, definition in enumerate(DEFINITIONS):
            entity = scene.spawn_entity_by_id(
                definition.entity_id, [index * 2.0, 70.0, 0.0],
            )
            self.assertEqual(entity.entity_id, definition.entity_id)
            self.assertEqual(entity.hp, definition.hp)
            entity.update(1 / 60)
            scene.entity_grid.sync(scene.entity)
        self.assertEqual(len(scene.entity), 47)

    def test_capture_release_and_persistence_preserve_metadata(self):
        scene = self.make_scene()
        duck = scene.spawn_entity_by_id("duck", [0.0, 66.0, 0.0])
        duck.variant = "default"
        duck.hp = 3.5
        stack = [wildlife_items.CAPTURE_NET, 1]
        self.assertTrue(wildlife_items.capture_entity(scene, None, stack, duck))
        self.assertTrue(duck.is_dead)
        self.assertEqual(stack[0], wildlife_items.CAUGHT_ENTITY)
        self.assertEqual(stack[2]["species"], "duck")
        self.assertEqual(stack[2]["hp"], 3.5)

        released = wildlife_items.release_entity(
            scene, None, stack, placement=[2, 64, 0],
        )
        self.assertTrue(released)
        self.assertEqual(stack, [wildlife_items.CAPTURE_NET, 1])
        restored = next(entity for entity in scene.entity if not entity.is_dead)
        self.assertEqual(restored.position, [2, 65.75, 0])
        self.assertEqual(restored.hp, 3.5)
        self.assertEqual(restored.variant, "default")

        saved = wildlife_persistence.world_save(scene)
        self.assertEqual(len(saved["entities"]), 1)
        loaded = wildlife_persistence.world_load(scene, saved)
        self.assertEqual(loaded, 1)
        self.assertEqual(len([entity for entity in scene.entity if not entity.is_dead]), 1)


class NaturalistModelOptimizationTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def test_grounded_box_compiles_once_but_animated_box_does_not_cache(self):
        from mods.naturalist import models

        models._DISPLAY_LISTS.clear()
        args = ((0, 0, 0), (1, 1, 1), (0.5, 0.4, 0.3), False)
        with patch("mods.naturalist.models._box_geometry") as geometry, \
                patch("mods.naturalist.models.glGenLists", return_value=9) as generate, \
                patch("mods.naturalist.models.glNewList"), \
                patch("mods.naturalist.models.glEndList"), \
                patch("mods.naturalist.models.glCallList") as call:
            models._box(*args, cache=True)
            models._box(*args, cache=True)
            models._box(*args, cache=False)
        self.assertEqual(geometry.call_count, 2)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(call.call_count, 2)


class EnvelopeTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def make_player(self):
        inventory = SimpleNamespace(
            activeInventory=0, HOTBAR_SLOTS=range(9), STORAGE_SLOTS=range(9, 36),
            inventory={slot: ["", 0] for slot in range(36)},
        )
        return SimpleNamespace(name="alice", inventory=inventory, position=[0, 70, 0])

    def make_scene(self):
        return SimpleNamespace(
            cubes=SimpleNamespace(block_states={}, cubes=None), gui=None,
        )

    def test_letter_delivery_retrieval_and_unknown_return(self):
        scene = self.make_scene()
        player = self.make_player()
        runtime = mail.MailRuntime()
        runtime.bind_mailbox(scene, (0, 64, 0), player, "alice", make_default=True)
        runtime.bind_mailbox(scene, (24, 64, 0), "bob", "bob")
        quill = [mail.LETTER_AND_QUILL, 1]
        sealed = runtime.compose(
            scene, player, quill, 0, text="hello bob", recipient="bob",
        )
        delivery = runtime.send_mail(scene, player, sealed, (0, 64, 0))
        runtime.tick(scene, delivery.duration * 2 + 0.1)
        recipient = runtime.mailbox_state(scene, (24, 64, 0))
        self.assertEqual(len(recipient["inbox"]), 1)
        self.assertEqual(mail.mail_field(recipient["inbox"][0], "text"), "hello bob")
        self.assertTrue(mail.mail_field(recipient["inbox"][0], "delivered"))

        retrieved = runtime.retrieve_inbox(scene, player, (24, 64, 0))
        self.assertEqual(len(retrieved), 1)
        self.assertEqual(mail.mail_field(retrieved[0], "text"), "hello bob")

        returned = mail.compose_letter(
            [mail.LETTER_AND_QUILL, 1], "return this", "missing", "alice",
        )
        delivery = runtime.send_mail(scene, player, returned, (0, 64, 0))
        runtime.tick(scene, 2.1)
        inbox = runtime.mailbox_state(scene, (0, 64, 0))["inbox"]
        self.assertEqual(len(inbox), 1)
        self.assertTrue(mail.mail_field(inbox[0], "returned"))
        self.assertIn("unknown", mail.mail_field(inbox[0], "return_reason"))

    def test_package_roundtrip_and_broken_mailbox_drop_keep_exact_stacks(self):
        package = mail.pack_package(
            [mail.PACKAGE, 1],
            ["caught_entity", 2, {"species": "duck", "variant": "default"}],
            "bob", "alice",
        )
        payload = mail.unpack_package(package)
        self.assertEqual(
            payload,
            ["caught_entity", 2, {"species": "duck", "variant": "default"}],
        )

        scene = self.make_scene()
        calls = []
        scene.droppedBlock = SimpleNamespace(
            addBlock=lambda *args, **kwargs: calls.append((args, kwargs)),
        )
        runtime = mail.MailRuntime()
        runtime.bind_mailbox(scene, (0, 64, 0), "alice", "alice")
        state = scene.cubes.block_states[(0, 64, 0)]
        state[mail.MAILBOX_STATE_KEY]["inbox"].append(package)
        released = runtime.on_block_removed(
            scene, (0, 64, 0), state=state,
        )
        self.assertEqual(released[0], package)
        self.assertEqual(calls[0][1]["metadata"]["contents"], payload)
        self.assertEqual(state[mail.MAILBOX_STATE_KEY]["inbox"], [])

    def test_active_delivery_save_load(self):
        scene = self.make_scene()
        player = self.make_player()
        runtime = mail.MailRuntime()
        runtime.bind_mailbox(scene, (0, 64, 0), player, "alice", make_default=True)
        runtime.bind_mailbox(scene, (48, 64, 0), "bob", "bob")
        sealed = mail.compose_letter(
            [mail.LETTER_AND_QUILL, 1], "persist me", "bob", "alice",
        )
        runtime.send_mail(scene, player, sealed, (0, 64, 0))
        saved = runtime.to_dict()
        restored = mail.MailRuntime()
        restored.load(scene, saved)
        self.assertEqual(len(restored.deliveries), 1)
        restored.tick(scene, 20.0)
        inbox = runtime.mailbox_state(scene, (48, 64, 0))["inbox"]
        self.assertEqual(mail.mail_field(inbox[0], "text"), "persist me")


if __name__ == "__main__":
    unittest.main()
