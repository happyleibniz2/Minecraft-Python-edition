"""GL-free Phase 3 mesh, culling, visibility, and batching tests."""

import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.blocks.ChunkVisibility import ChunkVisibilityGraph
from game.blocks.Cube import Cube
from game.blocks.MeshCompiler import compile_chunk_builders
from game.blocks.RenderChunk import RenderChunk
from game.Frustum import Frustum
from game.graphics import InterleavedVertexList, draw_batches_by_texture


def builder(batch, texture, offset=0, tex_format="t2f", color_format="c3f", sway=None):
    vertices = []
    for _index in range(4):
        vertices.extend((offset, offset + 1, offset + 2))
        offset += 1
    tex_count = int(tex_format[1])
    color_count = int(color_format[1])
    return {
        "batch": batch,
        "texture": texture,
        "vertices": vertices,
        "tex_format": tex_format,
        "tex_coords": tuple(float(index) for index in range(4 * tex_count)),
        "color_format": color_format,
        "colors": tuple(0.5 for _index in range(4 * color_count)),
        "sway_format": "1g1f" if sway else None,
        "sway": tuple(sway or ()), 
    }


class SodiumRendererTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def test_numpy_compiler_normalizes_layout_and_coalesces_texture_ranges(self):
        opaque, water = object(), object()
        texture, water_texture = object(), object()
        first = builder(opaque, texture)
        second = builder(opaque, texture, offset=4, tex_format="t3f", color_format="c4f")
        third = builder(water, water_texture, offset=8)
        compiled = compile_chunk_builders({
            "first": first, "second": second, "third": third,
        })
        mesh = compiled[opaque]
        self.assertEqual(mesh.vertices.shape, (8, 12))
        self.assertEqual(mesh.vertices.dtype, np.float32)
        self.assertEqual(len(mesh.ranges), 1)
        self.assertEqual(mesh.ranges[0].count, 8)
        np.testing.assert_array_equal(
            mesh.vertices[:, 6], np.array((1, 1, 1, 1, 0.5, 0.5, 0.5, 0.5)),
        )
        np.testing.assert_array_equal(mesh.vertices[4:, 9], np.array((2, 5, 8, 11)))
        np.testing.assert_array_equal(mesh.vertices[:, 10], np.ones(8))
        self.assertEqual(compiled[water].vertex_count, 4)

    def test_compiled_pass_owns_one_vbo_shared_by_all_ranges(self):
        vertices = np.zeros((8, 12), dtype=np.float32)
        with mock.patch("game.graphics._upload", return_value=42) as upload:
            owner = InterleavedVertexList(vertices)
        upload.assert_called_once()
        first = owner.view(0, 4)
        second = owner.view(4, 4, sway_location=1)
        self.assertEqual(first._position_vbo, 42)
        self.assertEqual(second._color_vbo, 42)
        self.assertEqual(second._texcoord_vbo, 42)
        self.assertEqual(second._base_offset, 4 * owner.STRIDE)
        with mock.patch("game.graphics.glDeleteBuffers"):
            owner.delete()
        self.assertEqual(owner.buffer_id, 0)

    def test_texture_batching_reuses_state_across_chunks(self):
        class Group:
            texture = None
            def __init__(self):
                self.sets = 0
                self.unsets = 0
            def set_state(self):
                self.sets += 1
            def unset_state(self):
                self.unsets += 1
        group = Group()
        calls = []

        class List:
            def __init__(self, name):
                self.name = name
            def draw(self, mode):
                calls.append((self.name, mode))

        batches = [
            SimpleNamespace(_entries=[(7, group, List("near"))]),
            SimpleNamespace(_entries=[(7, group, List("far"))]),
        ]
        self.assertEqual(draw_batches_by_texture(batches), 2)
        self.assertEqual(calls, [("near", 7), ("far", 7)])
        self.assertEqual((group.sets, group.unsets), (1, 1))

    def test_frustum_plane_extraction_accepts_supplied_matrices(self):
        frustum = Frustum()
        planes = frustum.extract_from_matrices(np.eye(4), np.eye(4))
        self.assertEqual(planes.shape, (6, 4))
        self.assertTrue(frustum.cube_in_frustum(-0.5, -0.5, -0.5, 0.5, 0.5, 0.5))
        self.assertFalse(frustum.cube_in_frustum(2, -0.5, -0.5, 3, 0.5, 0.5))

    def test_streamed_mesh_face_mask_tracks_all_six_section_boundaries(self):
        handler = SimpleNamespace(render_chunks={}, mesh_buffers=None)
        scene = SimpleNamespace(cubes=handler)
        center = RenderChunk(-1, -1, -1, (1, 1, 1), scene)
        p = (-1, -1, -1)
        center.set_cube(p, Cube('stone', p, (), 'solid'), mark=False)
        handler.render_chunks[p] = center
        for dx, dy, dz, _ in center.FACE_DIRECTIONS:
            q = (p[0] + dx, p[1] + dy, p[2] + dz)
            neighbor = RenderChunk(*q, (1, 1, 1), scene)
            neighbor.set_cube(q, Cube('stone', q, (), 'solid'), mark=False)
            handler.render_chunks[q] = neighbor
        center._start_rebuild()
        self.assertEqual(center._rebuild_items, [])
        for dx, dy, dz, face in center.FACE_DIRECTIONS:
            q = (p[0] + dx, p[1] + dy, p[2] + dz)
            neighbor = handler.render_chunks[q]
            neighbor.set_cube(q, Cube('glass', q, (), 'alpha'), mark=False)
            center._start_rebuild()
            self.assertEqual(center._rebuild_items, [(center.cubes[p], 1 << face)])
            neighbor.set_cube(q, Cube('stone', q, (), 'solid'), mark=False)

    def test_incremental_portals_reveal_dirty_section_then_close_on_commit(self):
        size = (1, 1, 1)
        chunks = {(x, 0, 0): SimpleNamespace(cx=x, cy=0, cz=0, dirty=False, revision=1,
                                              opaque=np.zeros(size, dtype=bool)) for x in range(3)}
        wall = chunks[1, 0, 0]
        wall.opaque.fill(True)
        graph = ChunkVisibilityGraph()
        def visible(revision, changed):
            return graph.visible_keys((0, 0, 0), chunks.values(), chunks, size, revision, changed)
        self.assertNotIn((2, 0, 0), visible(1, set(chunks)))
        wall.dirty = True
        self.assertIn((2, 0, 0), visible(2, {(1, 0, 0)}))
        wall.dirty = False
        self.assertNotIn((2, 0, 0), visible(3, {(1, 0, 0)}))

    def test_visibility_graph_culls_behind_solid_section_and_invalidates(self):
        size = (2, 2, 2)

        def chunk(cx, solid=False):
            cubes = {}
            if solid:
                for x in range(cx * 2, cx * 2 + 2):
                    for y in range(2):
                        for z in range(2):
                            cubes[(x, y, z)] = Cube("stone", (x, y, z), None, "solid")
            return SimpleNamespace(
                cx=cx, cy=0, cz=0, cubes=cubes, dirty=False, revision=1,
            )

        chunks = [chunk(0), chunk(1, solid=True), chunk(2)]
        graph = ChunkVisibilityGraph()
        visible = graph.visible_keys((0, 0, 0), chunks, chunks, size)
        self.assertEqual(visible, {(0, 0, 0), (1, 0, 0)})

        chunks[1].cubes = {}
        chunks[1].revision += 1
        visible = graph.visible_keys((0, 0, 0), chunks, chunks, size)
        self.assertEqual(visible, {(0, 0, 0), (1, 0, 0), (2, 0, 0)})
        self.assertGreaterEqual(graph.portal_builds, 6)
        self.assertIsNone(graph.visible_keys((20, 0, 0), chunks, chunks, size))

    def test_visibility_bfs_is_reused_until_camera_section_or_revision_changes(self):
        size = (2, 2, 2)
        chunks = [
            SimpleNamespace(cx=cx, cy=0, cz=0, cubes={}, dirty=False, revision=1)
            for cx in range(4)
        ]
        graph = ChunkVisibilityGraph()
        first = graph.visible_keys((0, 0, 0), chunks, chunks, size)
        self.assertEqual(graph.traversals, 1)
        self.assertEqual(
            graph.visible_keys((0.1, 0.1, 0.1), list(reversed(chunks)), chunks, size),
            first,
        )
        self.assertEqual(graph.traversals, 1)
        graph.visible_keys((4, 0, 0), chunks, chunks, size)
        self.assertEqual(graph.traversals, 2)
        chunks[1].revision += 1
        graph.visible_keys((4, 0, 0), chunks, chunks, size)
        self.assertEqual(graph.traversals, 3)

    def test_visibility_graph_closes_reverse_portals_and_syncs_locally(self):
        size = (2, 2, 2)

        def chunk(cx):
            return SimpleNamespace(
                cx=cx, cy=0, cz=0, cubes={}, dirty=False, revision=1,
            )

        chunks = [chunk(cx) for cx in range(10)]
        graph = ChunkVisibilityGraph()
        graph.sync(chunks, size)
        initial_builds = graph.portal_builds

        chunks[5].revision += 1
        graph.sync(chunks, size)
        self.assertEqual(graph.portal_builds - initial_builds, 3)
        graph.sync(chunks, size)
        self.assertEqual(graph.portal_builds - initial_builds, 3)

        # An open boundary that becomes solid must close the portal stored on
        # both sections, not just the section whose revision changed.
        chunks[5].cubes = {
            (x, y, z): Cube("stone", (x, y, z), None, "solid")
            for x in range(10, 12) for y in range(2) for z in range(2)
        }
        chunks[5].revision += 1
        visible = graph.visible_keys((0, 0, 0), chunks, chunks, size)
        self.assertNotIn((6, 0, 0), visible)


if __name__ == "__main__":
    unittest.main()
