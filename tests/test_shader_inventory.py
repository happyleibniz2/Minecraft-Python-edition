"""Compile and link every game shader in invisible, silent mode."""

import unittest
from pathlib import Path

from OpenGL.GL import (
    GL_FRAGMENT_SHADER,
    GL_VERTEX_SHADER,
    glDeleteProgram,
    glDeleteShader,
    glIsProgram,
)
from OpenGL.GL.shaders import compileShader

from game.Lighting import Light
from game.renderer import fbx_renderer
from game.shader_utils import compile_shader_program, resolve_shader_includes
from game.world import Clouds
from tests.headless import create_host, log


ROOT = Path(__file__).resolve().parents[1]
SHADER_ROOT = ROOT / "shaders"
SHADER_FILES = tuple(sorted(
    path for path in SHADER_ROOT.rglob("*")
    if path.suffix.lower() in {".vsh", ".fsh", ".vert", ".frag"}
))

# composite.fsh intentionally shares the fullscreen final-pass vertex stage.
PROGRAMS = {
    "shadow": ("shaders/shadow/shadow.vsh", "shaders/shadow/shadow.fsh"),
    "gbuffers_terrain": ("shaders/gbuffers/gbuffers_terrain.vsh", "shaders/gbuffers/gbuffers_terrain.fsh"),
    "gbuffers_cloud": ("shaders/gbuffers/gbuffers_cloud.vsh", "shaders/gbuffers/gbuffers_cloud.fsh"),
    "deferred": ("shaders/deferred/deferred.vsh", "shaders/deferred/deferred.fsh"),
    "translucent_water": ("shaders/translucent/water.vsh", "shaders/translucent/water.fsh"),
    "composite": ("shaders/final/final.vsh", "shaders/composite/composite.fsh"),
    "final": ("shaders/final/final.vsh", "shaders/final/final.fsh"),
    "night_sky": ("shaders/night_sky/fullscreen.vert", "shaders/night_sky/night_sky.frag"),
    "anime_world": ("shaders/anime_illustration/world.vert", "shaders/anime_illustration/world.frag"),
    "anime_ui": ("shaders/anime_illustration/ui/panel.vert", "shaders/anime_illustration/ui/panel.frag"),
    "anime_bloom_extract": ("shaders/anime_illustration/post/fullscreen.vert", "shaders/anime_illustration/post/bloom_extract.frag"),
    "anime_bloom_blur": ("shaders/anime_illustration/post/fullscreen.vert", "shaders/anime_illustration/post/bloom_blur.frag"),
    "anime_composite": ("shaders/anime_illustration/post/fullscreen.vert", "shaders/anime_illustration/post/composite.frag"),
    # Stylized anime sky + clouds (rendering/visual_styles/anime_sky.py).
    "anime_sky": ("shaders/anime_illustration/sky.vert", "shaders/anime_illustration/sky.frag"),
    # Post-processing chain (rendering/postprocess.py): three fragment stages
    # share one full-screen-triangle vertex stage.
    "post_bloom_extract": ("shaders/postprocess/fullscreen.vert", "shaders/postprocess/bloom_extract.frag"),
    "post_blur": ("shaders/postprocess/fullscreen.vert", "shaders/postprocess/blur.frag"),
    "post_composite": ("shaders/postprocess/fullscreen.vert", "shaders/postprocess/composite.frag"),
}


class ShaderInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(64, 64)

    def test_external_stage_inventory_is_complete(self):
        paired = {
            (ROOT / name).resolve()
            for pair in PROGRAMS.values()
            for name in pair
        }
        self.assertEqual({path.resolve() for path in SHADER_FILES}, paired)
        self.assertEqual(len(SHADER_FILES), 29)

    def test_every_external_stage_compiles(self):
        for path in SHADER_FILES:
            name = path.relative_to(ROOT).as_posix()
            stage = (
                GL_VERTEX_SHADER
                if path.suffix.lower() in {".vsh", ".vert"}
                else GL_FRAGMENT_SHADER
            )
            with self.subTest(shader=name):
                source = resolve_shader_includes(
                    path.read_text(encoding="utf-8"), SHADER_ROOT
                )
                try:
                    shader = compileShader(source, stage)
                except Exception as error:
                    self.fail(f"{name} did not compile: {error}")
                glDeleteShader(shader)

    def test_every_program_compiles_and_links(self):
        programs = {
            name: (
                (ROOT / vertex).read_text(encoding="utf-8"),
                (ROOT / fragment).read_text(encoding="utf-8"),
                SHADER_ROOT,
            )
            for name, (vertex, fragment) in PROGRAMS.items()
        }
        programs.update({
            "inline_lighting": (Light.VERTEX_SHADER, Light.FRAGMENT_SHADER, None),
            "inline_clouds": (
                Clouds.CLOUD_VERTEX_SHADER, Clouds.CLOUD_FRAGMENT_SHADER, None,
            ),
            "inline_fbx": (
                fbx_renderer.VERTEX_SHADER, fbx_renderer.FRAGMENT_SHADER, None,
            ),
        })
        self.assertEqual(len(programs), 20)
        for name, (vertex, fragment, include_root) in programs.items():
            with self.subTest(program=name):
                try:
                    program = compile_shader_program(
                        vertex, fragment, include_root=include_root,
                    )
                except Exception as error:
                    self.fail(f"{name} did not compile/link: {error}")
                self.assertTrue(glIsProgram(program))
                glDeleteProgram(program)
        log("PASS: all 29 external stages and 20 shader programs compile/link")


if __name__ == "__main__":
    unittest.main()
