"""Headless regressions for skylight leaking into enclosed caves."""

import unittest
from types import SimpleNamespace

import numpy as np

from game.Lighting.Light import Light
from game.Lighting.SectionLighting import VoxelLightingEngine


class _LightingSamples:
    def __init__(self):
        self.committed = {}
        self.defaults = []

    def sample(self, _position, default_sky=15):
        self.defaults.append(default_sky)
        return float(default_sky), 0.0


def make_light(highest):
    light = Light.__new__(Light)
    light.gl = SimpleNamespace(
        cubes=SimpleNamespace(sky_heights={
            column: highest
            for column in ((0, 0), (1, 0), (0, 1), (1, 1))
        }),
    )
    light.voxel_lighting = _LightingSamples()
    light.lightSources = set()
    light._vertex_light_cache = {}
    return light


class CaveLightingRegressionTests(unittest.TestCase):
    def test_bulk_mesh_channels_match_scalar_across_section_and_unloaded_edges(self):
        light = make_light(highest=70)
        engine = light.voxel_lighting = VoxelLightingEngine(asynchronous=False)
        self.addCleanup(engine.close)
        emission = np.zeros(4096, dtype=np.uint8)
        emission[0] = 15
        engine.submit_section((0, 4, 0), np.zeros(4096, dtype=bool), emission)
        self.assertTrue(engine.flush())
        vertices = np.zeros((8, 12), dtype=np.float32)
        vertices[:, :3] = ((-1.5, 65.5, 0), (0, 70.5, 16), (0, 80.5, 0),
                           (0.25, 68.5, 0), (1.5, 78.5, 1), (-0.5, 63.5, -0.5),
                           (0, 63.375, 0), (0.5, 63.5, 0))
        expected = [(light.get_vertex_light(p), light.get_sky_light(p))
                    for p in vertices[:, :3]]
        light.bake_chunk_lighting(vertices)
        np.testing.assert_array_equal(vertices[:, 9:11], np.float32(expected))

    def test_uncommitted_cave_is_not_open_sky(self):
        light = make_light(highest=70)
        self.assertEqual(light.get_sky_light((0.0, 60.0, 0.0)), 0.0)
        self.assertEqual(light.get_sky_light((0.0, 70.5, 0.0)), 1.0)
        self.assertEqual(light.get_sky_light((8.0, 100.0, 0.0)), 0.0)
        self.assertEqual(light.voxel_lighting.defaults, [0, 15, 0])

    def test_initial_cave_mesh_has_no_skylight(self):
        light = make_light(highest=70)
        vertices = (
            0.0, 60.5, 0.0,
            1.0, 60.5, 0.0,
            1.0, 61.5, 0.0,
            0.0, 61.5, 0.0,
        )
        fmt, coordinates = light.texture_coordinates(vertices)
        self.assertEqual(fmt, "t4f")
        self.assertEqual(coordinates[3::4], (0.0, 0.0, 0.0, 0.0))

    def test_initial_surface_mesh_keeps_skylight(self):
        light = make_light(highest=60)
        vertices = (
            0.0, 60.5, 0.0,
            1.0, 60.5, 0.0,
            1.0, 60.5, 1.0,
            0.0, 60.5, 1.0,
        )
        _fmt, coordinates = light.texture_coordinates(vertices)
        self.assertEqual(coordinates[3::4], (1.0, 1.0, 1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
