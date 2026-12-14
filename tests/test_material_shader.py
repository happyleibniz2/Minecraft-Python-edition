"""Phase 3 real generated-world material shader verification."""

import gc
import unittest

from rendering.visual_styles.anime_world import (
    CRYSTAL,
    METAL,
    ORGANIC,
    STONE,
    WOOD,
    material_for_name,
)
from tests.headless import (
    assert_no_gl_error,
    capture_back,
    create_host,
    measure_frames,
)
from tests.test_utils import compare_screenshots, verify_shader_compiled
from tests.visual_style_harness import (
    close_style_world,
    create_style_world,
    draw_style_frame,
)
from tests.world_harness import create_world, draw_world


class AnimeMaterialShaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene = create_world(cls.host)
        # Match the established world regression harness: the first frame warms
        # original shader/texture state, the second is the stable reference.
        draw_world(cls.scene, 0.0, flip=False)
        gc.collect()
        draw_world(cls.scene, 0.0, flip=False)
        cls.original = capture_back(cls.host, "phase3_original.png")
        cls.scene, cls.manager = create_style_world(
            cls.host, scene=cls.scene, world=True,
        )
        draw_style_frame(cls.scene)
        cls.original_after_creation = capture_back(
            cls.host, "phase3_original_after.png"
        )

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    def setUp(self):
        self.manager.set_active("original", persist=False)

    def test_shader_compiles(self):
        self.manager.set_active("anime_illustration", persist=False)
        program = self.manager.get_shader("world")
        self.assertIsNotNone(program)
        self.assertTrue(verify_shader_compiled(program))
        assert_no_gl_error("anime world shader compile/link")

    def test_anime_screenshot_differs_from_original(self):
        self.manager.set_active("anime_illustration", persist=False)
        draw_style_frame(self.scene)
        anime = capture_back(self.host, "phase3_anime.png")
        self.assertFalse(
            compare_screenshots(str(self.original), str(anime)),
            "Anime material pass did not change the generated world",
        )
        assert_no_gl_error("anime material generated-world frame")

    def test_merged_visible_meshes_match_individual_ranges(self):
        self.manager.set_active("anime_illustration", persist=False)
        renderer = self.manager.world_renderer
        renderer.merge_visible_meshes = True
        for _ in range(4):
            draw_style_frame(self.scene)
        merged = capture_back(self.host, "phase3_anime_merged.png")
        renderer.merge_visible_meshes = False
        try:
            draw_style_frame(self.scene)
            individual = capture_back(self.host, "phase3_anime_individual.png")
        finally:
            renderer.merge_visible_meshes = True
        self.assertTrue(
            compare_screenshots(str(merged), str(individual)),
            "Merged VBOs changed the rendered world",
        )
        assert_no_gl_error("merged versus individual anime meshes")

    def test_original_unchanged(self):
        self.assertTrue(
            compare_screenshots(str(self.original), str(self.original_after_creation)),
            "Creating or dispatching the anime shader altered original output",
        )
        assert_no_gl_error("original regression after anime shader creation")

    def test_releasing_a_section_keeps_other_ranges_on_the_page_live(self):
        import numpy as np
        from OpenGL.GL import GL_QUADS, glIsBuffer
        from game.blocks.MeshCompiler import CompiledMesh, CompiledRange
        from game.graphics import ChunkBufferPool, DisposableBatch

        pool = ChunkBufferPool()
        mesh = CompiledMesh(np.zeros((4, 12), dtype=np.float32), (CompiledRange(GL_QUADS, None, 0, 4),))
        a, b = DisposableBatch(pool), DisposableBatch(pool)
        try:
            page = a.add_compiled(mesh)
            self.assertIs(page, b.add_compiled(mesh))
            self.assertNotEqual(a.vertex_lists[0].first, b.vertex_lists[0].first)
            buffer_id = page.buffer_id
            a.dispose()
            self.assertTrue(glIsBuffer(buffer_id))
            self.assertEqual(len(pool.pages), 1)
        finally:
            a.dispose()
            b.dispose()
        self.assertFalse(glIsBuffer(buffer_id))
        self.assertEqual(pool.pages, [])

    def test_frame_time_acceptable(self):
        self.manager.set_active("anime_illustration", persist=False)
        draw_style_frame(self.scene, flip=True)  # warm up VAOs and FBO-free path
        metrics = measure_frames(
            lambda: draw_style_frame(self.scene, 0.0, flip=True), frames=100,
        )
        self.assertLess(metrics["average_ms"], 33.0)
        assert_no_gl_error("100 anime material frames")

    def test_material_categories_are_real(self):
        self.assertEqual(material_for_name("stone"), STONE)
        self.assertEqual(material_for_name("leaves_oak"), ORGANIC)
        self.assertEqual(material_for_name("iron_ore"), METAL)
        self.assertEqual(material_for_name("diamond_ore"), CRYSTAL)
        self.assertEqual(material_for_name("log_oak"), WOOD)


if __name__ == "__main__":
    unittest.main()
