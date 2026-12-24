"""Baked per-vertex ambient occlusion in the chunk mesher.

Pure Python (no GL): the AO opacity grid, per-face vertex weights, colour
modulation, the settings toggle and the remesh helper are all testable
without a window, so this module runs in the zero-window suite.
"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import settings
from functions import cube_vertices
from game.blocks.Cube import Cube
from game.blocks.CubeHandler import CubeHandler
from game.blocks.RenderChunk import RenderChunk, _FACE_AO_OFFSETS


def make_chunk(cx=0, cy=0, cz=0, size=(16, 8, 16)):
    """A RenderChunk whose gl only needs .cubes.render_chunks/.mesh_buffers."""
    gl = SimpleNamespace(cubes=SimpleNamespace(render_chunks={}, mesh_buffers=None))
    return RenderChunk(cx, cy, cz, size, gl)


class BakedAOGridTests(unittest.TestCase):
    def test_interior_maps_to_padded_grid(self):
        chunk = make_chunk()
        chunk.opaque[3, 4, 5] = True
        chunk._build_ao_grid()
        grid = chunk._ao_grid
        self.assertEqual(grid.shape, (12, 20, 20))
        self.assertTrue(grid[5, 6, 7])  # slot (y, z, x) shifted by the padding

    def test_outer_ring_stays_open(self):
        chunk = make_chunk()
        chunk.opaque[:] = True
        chunk._build_ao_grid()
        grid = chunk._ao_grid
        self.assertFalse(grid[0].any())
        self.assertFalse(grid[-1].any())
        self.assertFalse(grid[:, 0].any())
        self.assertFalse(grid[:, -1].any())
        self.assertFalse(grid[:, :, 0].any())
        self.assertFalse(grid[:, :, -1].any())

    def test_negative_face_neighbour_ring_copies_edge_column(self):
        chunk = make_chunk()
        neighbour = make_chunk(cx=-1)
        neighbour.opaque[0, 0, 15] = True  # world (-1, 0, 0)
        chunk.gl.cubes.render_chunks[(-1, 0, 0)] = neighbour
        chunk._build_ao_grid()
        # -x face (fi=0): low border along x, neighbour's last column.
        self.assertTrue(chunk._ao_grid[2, 2, 1])
        self.assertFalse(chunk._ao_grid[2, 2, 18])  # +x side untouched

    def test_positive_face_neighbour_ring_copies_edge_column(self):
        chunk = make_chunk()
        neighbour = make_chunk(cx=1)
        neighbour.opaque[0, 0, 0] = True  # world (16, 0, 0)
        chunk.gl.cubes.render_chunks[(1, 0, 0)] = neighbour
        chunk._build_ao_grid()
        # +x face (fi=1): high border along x, neighbour's first column.
        self.assertTrue(chunk._ao_grid[2, 2, 18])


class BakedAOWeightTests(unittest.TestCase):
    def _chunk(self):
        chunk = make_chunk()
        chunk._ao_grid = np.zeros((12, 20, 20), dtype=bool)
        return chunk

    def test_offset_table_matches_vertex_geometry(self):
        # +y face: vertex order (-x,+z), (+x,+z), (+x,-z), (-x,-z); each row
        # is (side0, side1, corner) as (y, z, x) grid deltas.
        self.assertEqual(
            _FACE_AO_OFFSETS[3].tolist(),
            [
                [0, 0, -1], [0, 1, 0], [0, 1, -1],
                [0, 0, 1], [0, 1, 0], [0, 1, 1],
                [0, 0, 1], [0, -1, 0], [0, -1, 1],
                [0, 0, -1], [0, -1, 0], [0, -1, -1],
            ],
        )

    def test_open_neighbourhood_is_fully_lit(self):
        chunk = self._chunk()
        for face in range(6):
            ao = chunk._face_ao((0, 0, 0), face)
            self.assertEqual(ao, [1.0] * 4, f"face {face}")

    def test_corner_occluder_lights_fall_off(self):
        chunk = self._chunk()
        # Top face of (0,0,0); block the corner occluder of vertex 0.
        chunk._ao_grid[3, 3, 1] = True
        ao = chunk._face_ao((0, 0, 0), 3)
        self.assertEqual(ao, [0.75, 1.0, 1.0, 1.0])

    def test_single_side_occluder_lights_fall_off(self):
        chunk = self._chunk()
        # v1's first side occluder (+1,1,0) -> grid (3,2,3); corner open.
        chunk._ao_grid[3, 2, 3] = True
        ao = chunk._face_ao((0, 0, 0), 3)
        self.assertEqual(ao[1], 0.75)

    def test_both_sides_block_fully_shadows(self):
        chunk = self._chunk()
        # v1's two side occluders: (+1,1,0) -> (3,2,3), (0,1,+1) -> (3,3,2).
        chunk._ao_grid[3, 2, 3] = True
        chunk._ao_grid[3, 3, 2] = True
        ao = chunk._face_ao((0, 0, 0), 3)
        self.assertEqual(ao[1], 0.25)

    def test_disabled_grid_returns_none(self):
        chunk = make_chunk()
        self.assertIsNone(chunk._face_ao((0, 0, 0), 3))


class BakedAOColorTests(unittest.TestCase):
    @staticmethod
    def _rounded(values):
        return tuple(round(value, 6) for value in values)

    def test_apply_ao_scales_each_vertex(self):
        ao = np.array([0.25, 0.5, 0.75, 1.0])
        fmt, data = RenderChunk._apply_ao(('c3f', (0.4,) * 12), ao)
        self.assertEqual(fmt, 'c3f')
        self.assertEqual(self._rounded(data[:3]), (0.1, 0.1, 0.1))
        self.assertEqual(self._rounded(data[3:6]), (0.2, 0.2, 0.2))
        self.assertEqual(self._rounded(data[6:9]), (0.3, 0.3, 0.3))
        self.assertEqual(self._rounded(data[9:12]), (0.4, 0.4, 0.4))

    def test_apply_ao_passes_through_other_formats(self):
        color = ('c4f', (0.5,) * 16)
        self.assertIs(RenderChunk._apply_ao(color, np.ones(4)), color)


class BakedAOMesherTests(unittest.TestCase):
    def setUp(self):
        scene = SimpleNamespace(light=None, mod_loader=None,
                                worldGen=SimpleNamespace(seed=1))
        blocks = {name: (None,) * 6 for name in ("stone", "grass", "water")}
        self.handler = CubeHandler(None, blocks, None, (), scene)
        scene.cubes = self.handler

    def _chunk_with_ao(self, enabled):
        with patch.object(settings, "FX_BAKED_AO", enabled):
            chunk = RenderChunk(0, 0, 0, (16, 8, 16),
                                SimpleNamespace(cubes=self.handler))
            chunk._start_rebuild()
        return chunk

    @staticmethod
    def _builder_colors(chunk, batch):
        matches = [b for b in chunk._builders.values() if b["batch"] is batch]
        assert len(matches) == 1
        return matches[0]["colors"]

    def _only_builder_colors(self, chunk):
        assert len(chunk._builders) == 1
        return next(iter(chunk._builders.values()))["colors"]

    def test_meshed_face_colors_carry_ao(self):
        chunk = self._chunk_with_ao(True)
        cube = Cube("stone", (0, 0, 0), (None,) * 6, "solid")
        # Corner occluder of the top face's first vertex: 1 - 1/4 = 0.75.
        chunk._ao_grid[3, 3, 1] = True
        chunk._add_face(cube, 3, self.handler, cube_vertices((0, 0, 0))[3])
        colors = self._only_builder_colors(chunk)
        self.assertEqual(tuple(round(v, 6) for v in colors[:3]),
                         (0.75, 0.75, 0.75))
        self.assertEqual(tuple(round(v, 6) for v in colors[3:12]),
                         (1.0,) * 9)

    def test_disabled_setting_leaves_flat_colors(self):
        chunk = self._chunk_with_ao(False)
        self.assertIsNone(chunk._ao_grid)
        cube = Cube("stone", (0, 0, 0), (None,) * 6, "solid")
        chunk._add_face(cube, 3, self.handler, cube_vertices((0, 0, 0))[3])
        self.assertEqual(tuple(self._only_builder_colors(chunk)), (1.0,) * 12)

    def test_grass_overlay_receives_the_same_ao(self):
        chunk = self._chunk_with_ao(True)
        self.handler.get_grass_overlay = lambda cube, fi, shade: (
            ("t2f", (0, 0, 1, 0, 1, 1, 0, 1)), ("c3f", (0.5,) * 12),
        )
        cube = Cube("grass", (0, 0, 0), (None,) * 6, "solid")
        # -x face (fi=0) of (0,0,0); block vertex 0's corner occluder.
        chunk._ao_grid[1, 1, 1] = True
        chunk._add_face(cube, 0, self.handler, cube_vertices((0, 0, 0))[0])
        main = self._builder_colors(chunk, chunk._build_batches[0])
        overlay = self._builder_colors(chunk, chunk._build_batches[3])
        # 0.8 * 0.75 and 0.5 * 0.75 for the shadowed vertex.
        self.assertEqual(tuple(round(v, 6) for v in main[:3]),
                         (0.6, 0.6, 0.6))
        self.assertEqual(tuple(round(v, 6) for v in overlay[:3]),
                         (0.375, 0.375, 0.375))


class BakedAOSettingsTests(unittest.TestCase):
    def test_set_baked_ao_persists(self):
        previous_file = settings.OPTIONS_FILE
        previous = settings.FX_BAKED_AO
        try:
            with tempfile.TemporaryDirectory(dir="test_output") as directory:
                settings.OPTIONS_FILE = str(Path(directory) / "options.json")
                settings.set_baked_ao(False)
                self.assertFalse(settings.FX_BAKED_AO)
                saved = json.loads(
                    Path(settings.OPTIONS_FILE).read_text(encoding="utf-8"))
                self.assertFalse(saved["fx_baked_ao"])
                settings.set_baked_ao(True)
                self.assertTrue(settings.FX_BAKED_AO)
                saved = json.loads(
                    Path(settings.OPTIONS_FILE).read_text(encoding="utf-8"))
                self.assertTrue(saved["fx_baked_ao"])
        finally:
            settings.OPTIONS_FILE = previous_file
            settings.FX_BAKED_AO = previous


class RemeshAllChunksTests(unittest.TestCase):
    def test_marks_every_loaded_section_dirty(self):
        scene = SimpleNamespace(light=None, mod_loader=None,
                                worldGen=SimpleNamespace(seed=1))
        handler = CubeHandler(None, {"stone": (None,) * 6}, None, (), scene)
        scene.cubes = handler
        handler.add((0, 63, 0), "stone")
        handler.add((20, 63, 0), "stone")  # a different section
        self.assertGreaterEqual(len(handler.render_chunks), 2)
        for chunk in handler.render_chunks.values():
            chunk.dirty = False
        handler.remesh_all_chunks()
        self.assertTrue(all(chunk.dirty for chunk in handler.render_chunks.values()))


if __name__ == "__main__":
    unittest.main()