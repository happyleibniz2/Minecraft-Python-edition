"""Headless, no-GL tests for the ambient biome-particle system."""

import unittest
from types import SimpleNamespace

import settings
from game.world.Ambient import AmbientParticles


def make_scene(biome="forest", brightness=1.0, player_y=64):
    player = SimpleNamespace(position=[0.0, float(player_y), 0.0],
                             rotation=[0.0, 0.0])
    world = SimpleNamespace(sample_biome=lambda x, z: biome)
    day = SimpleNamespace(sky_brightness=brightness)
    return SimpleNamespace(player=player, worldGen=world, dayNight=day,
                           stuffBatch=None, particles=None)


class AmbientTests(unittest.TestCase):
    def setUp(self):
        self._saved = settings.FX_AMBIENT_PARTICLES
        settings.FX_AMBIENT_PARTICLES = "HIGH"

    def tearDown(self):
        settings.FX_AMBIENT_PARTICLES = self._saved

    def test_spawns_particles_when_enabled(self):
        ambient = AmbientParticles()
        ambient.update(0.5, make_scene())
        self.assertGreater(len(ambient.particles), 0)

    def test_no_particles_when_off(self):
        settings.FX_AMBIENT_PARTICLES = "OFF"
        ambient = AmbientParticles()
        ambient.update(0.5, make_scene())
        self.assertEqual(ambient.particles, [])

    def test_fireflies_at_night(self):
        ambient = AmbientParticles()
        ambient.update(0.5, make_scene(biome="forest", brightness=0.1))
        self.assertEqual({p[8] for p in ambient.particles}, {"firefly"})

    def test_leaves_in_forest_by_day(self):
        ambient = AmbientParticles()
        ambient.update(0.5, make_scene(biome="forest", brightness=1.0))
        self.assertEqual({p[8] for p in ambient.particles}, {"leaf"})

    def test_dust_in_desert(self):
        ambient = AmbientParticles()
        ambient.update(0.5, make_scene(biome="desert", brightness=1.0))
        self.assertEqual({p[8] for p in ambient.particles}, {"dust"})

    def test_particles_cycling_keeps_population(self):
        ambient = AmbientParticles()
        scene = make_scene(biome="forest", brightness=1.0)
        for _ in range(40):  # ~20s: enough for many life cycles
            ambient.update(0.5, scene)
        self.assertEqual(len(ambient.particles), ambient._target_count())

    def test_clear_empties(self):
        ambient = AmbientParticles()
        ambient.update(0.5, make_scene())
        ambient.clear()
        self.assertEqual(ambient.particles, [])

    def test_update_safe_with_minimal_scene(self):
        ambient = AmbientParticles()
        ambient.update(0.5, None)  # no player -> no spawn, no crash
        ambient.render(SimpleNamespace(
            stuffBatch=None,
            player=SimpleNamespace(position=[0, 64, 0], rotation=[0, 0])))

    def test_choose_kind(self):
        ambient = AmbientParticles()
        self.assertEqual(ambient._choose_kind("forest", True), "firefly")
        self.assertEqual(ambient._choose_kind("forest", False), "leaf")
        self.assertEqual(ambient._choose_kind("desert", False), "dust")
        self.assertEqual(ambient._choose_kind("plains", False), "dust")
        self.assertEqual(ambient._choose_kind(None, True), "firefly")


if __name__ == "__main__":
    unittest.main()