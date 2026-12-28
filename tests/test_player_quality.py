"""Game-feel and control contracts for the player controller.

These lock in the improvements that make the game feel like Minecraft rather
than a tech demo: slow health regeneration out of combat, creative flight via
double-tap Space, and the idle pick-block raycast skip.  The module avoids
``pyglet.window`` so it also runs inside the strict zero-window suite; jump and
sneak are driven through the analog ``touch_input`` hook instead of keys.
"""

import unittest
from types import SimpleNamespace

from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.blocks.Cube import Cube


class FakeCubes:
    def __init__(self):
        self.cubes = {}
        self.collidable = {}
        self.fluids = {}
        self.hit = (None, None)
        self.hit_calls = 0

    def hitTest(self, *_args, **_kwargs):
        self.hit_calls += 1
        return self.hit

    def get_water_current(self, _position):
        return 0.0, 0.0


def make_inventory():
    inventory = Inventory.__new__(Inventory)
    inventory.inventory = {slot: ["", 0] for slot in range(42)}
    inventory.activeInventory = 0
    inventory.durability = {}
    inventory.draggingItem = []
    inventory.pending_returns = []
    return inventory


def make_player(**flags):
    scene = SimpleNamespace()
    scene.allowEvents = {"movePlayer": True, "collisions": True,
                         "showCrosshair": True, "grabMouse": True,
                         "keyboardAndMouse": True}
    # An empty polled-key set keeps Player from importing pyglet.window.
    scene.host = SimpleNamespace(keys_down=set())
    scene.cubes = FakeCubes()
    scene.fov = 100
    scene.gui = SimpleNamespace(showText=lambda _text: None,
                                hideText=lambda: None)
    scene.blockSound = SimpleNamespace(
        playStepSound=lambda *a, **k: None,
        playBlockSound=lambda *a, **k: None,
        damageByBlock=lambda *a, **k: None,
    )
    scene.particles = SimpleNamespace(addParticle=lambda *a, **k: None)
    scene.droppedBlock = SimpleNamespace(addBlock=lambda *a, **k: None)
    scene.destroy = SimpleNamespace(destroyStage=-1, destroy=lambda *a: None)
    scene.deathScreen = lambda: None
    scene.block = {}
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
    # Analog input hook: TouchControls drives the player through this, so the
    # tests can hold jump/sneak without a keyboard or pyglet.window.
    player.touch_input = SimpleNamespace(forward=0.0, strafe=0.0,
                                         jump=False, sneak=False, sprint=False)
    for key, value in flags.items():
        setattr(player, key, value)
    return player


def tap_space(player, frames=1, dt=1 / 60):
    """Hold Space for ``frames`` ticks (a rising edge on the first tick)."""
    player.touch_input.jump = True
    for _ in range(frames):
        player.updatePosition(dt)


def release_space(player, frames=1, dt=1 / 60):
    player.touch_input.jump = False
    for _ in range(frames):
        player.updatePosition(dt)


class HealthRegenerationTests(unittest.TestCase):
    def test_heals_one_point_after_four_combat_free_seconds(self):
        player = make_player(hp=10)
        player.hurt_cooldown = 0.0
        for _ in range(246):  # 4.1 s at 60 Hz
            player.updatePosition(1 / 60)
        self.assertEqual(player.hp, 11)

    def test_peaceful_regenerates_four_times_faster(self):
        import settings
        previous = settings.DIFFICULTY
        settings.DIFFICULTY = "PEACEFUL"
        try:
            player = make_player(hp=10)
            player.hurt_cooldown = 0.0
            for _ in range(66):  # 1.1 s at 60 Hz
                player.updatePosition(1 / 60)
            self.assertEqual(player.hp, 11)
        finally:
            settings.DIFFICULTY = previous

    def test_no_regen_at_full_health_or_while_dead(self):
        full = make_player(hp=20)
        for _ in range(300):
            full.updatePosition(1 / 60)
        self.assertEqual(full.hp, 20)

        dead = make_player(hp=10, playerDead=True)
        for _ in range(300):
            dead.updatePosition(1 / 60)
        self.assertEqual(dead.hp, 10)

    def test_regen_is_gated_by_hurt_immunity(self):
        player = make_player(hp=10)
        player.hurt_cooldown = 0.5
        for _ in range(60):  # 1 s: immunity expires, but < 4 s of regen accrues
            player.updatePosition(1 / 60)
        self.assertEqual(player.hp, 10)


class CreativeFlightTests(unittest.TestCase):
    def test_double_tap_space_enables_flight(self):
        player = make_player(is_creative=True)
        tap_space(player)          # first tap: jump + arm the tap window
        release_space(player)
        tap_space(player)          # second tap inside the window: toggle
        self.assertTrue(player.is_flying)

    def test_flight_is_creative_only(self):
        survival = make_player(is_creative=False)
        tap_space(survival)
        release_space(survival)
        tap_space(survival)
        self.assertFalse(survival.is_flying)

    def test_leaving_creative_cancels_flight(self):
        player = make_player(is_creative=True)
        tap_space(player)
        release_space(player)
        tap_space(player)
        self.assertTrue(player.is_flying)
        player.is_creative = False
        player.updatePosition(1 / 60)
        self.assertFalse(player.is_flying)

    def test_holding_space_climbs_and_sneak_descends(self):
        player = make_player(is_creative=True)
        tap_space(player)
        release_space(player)
        tap_space(player)
        self.assertTrue(player.is_flying)

        climb_start = player.position[1]
        tap_space(player, frames=30)
        self.assertGreater(player.position[1], climb_start + 0.4)

        player.touch_input.jump = False
        player.touch_input.sneak = True
        dive_start = player.position[1]
        for _ in range(30):
            player.updatePosition(1 / 60)
        self.assertLess(player.position[1], dive_start - 0.4)

    def test_flying_landing_deals_no_fall_damage(self):
        player = make_player(is_creative=True)
        tap_space(player)
        release_space(player)
        tap_space(player)
        # Climb, then descend all the way back onto the ground.
        tap_space(player, frames=40)
        player.touch_input.jump = False
        for _ in range(120):
            player.updatePosition(1 / 60)
        self.assertEqual(player.hp, 20)
        self.assertFalse(player.is_spectator)

    def test_flight_toggle_off_requires_a_second_double_tap(self):
        player = make_player(is_creative=True)
        tap_space(player)
        release_space(player)
        tap_space(player)
        self.assertTrue(player.is_flying)
        # One more tap only re-arms the window; the toggle lands on the tap
        # after that, exactly like the double-tap contract.
        release_space(player)
        tap_space(player)
        self.assertTrue(player.is_flying)
        release_space(player)
        tap_space(player)
        self.assertFalse(player.is_flying)


class IdleRaycastSkipTests(unittest.TestCase):
    def test_idle_mouse_event_does_not_raycast(self):
        player = make_player()
        player.gl.cubes.hit = ((0, 64, -1), None)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("hitTest must not run while no button is held")

        player.gl.cubes.hitTest = forbidden
        player.gl.destroy.destroyStage = 5
        player.mouseEvent(-1, 1 / 60)
        self.assertEqual(player.gl.destroy.destroyStage, -1)

    def test_pressed_mouse_event_still_raycast(self):
        player = make_player()
        target = (0, 64, -1)
        player.gl.cubes.cubes[target] = Cube("stone", target, (), "solid")
        player.gl.cubes.hit = (target, None)
        player.mouseEvent(1, 1 / 60)
        self.assertEqual(player.gl.cubes.hit_calls, 1)


if __name__ == "__main__":
    unittest.main()