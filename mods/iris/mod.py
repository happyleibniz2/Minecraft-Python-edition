"""Directory-based single terrain pass. No GL imports during discovery/load."""

import logging
from pathlib import Path

import settings
from game import runtime_paths
from game.shader_utils import resolve_shader_includes

STAGES = ('gbuffers_terrain.vsh', 'gbuffers_terrain.fsh')


def discover(root):
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and
                  all((p/'shaders'/stage).is_file() for stage in STAGES))


def sources(pack):
    root = pack/'shaders'
    return tuple(resolve_shader_includes((root/stage).read_text(encoding='utf-8'), root)
                 for stage in STAGES)


class TerrainPacks:
    def __init__(self, root):
        self.root = root
        self.selected = None
        self.program = 0
        self.uniforms = {}

    def close(self):
        if self.program:
            from OpenGL.GL import glDeleteProgram
            glDeleteProgram(self.program)
        self.program = 0
        self.selected = None
        self.uniforms.clear()

    def key(self, scene, symbol):
        if symbol != ord('i'):
            return False
        packs = [None, *discover(self.root)]
        old = packs.index(self.selected) if self.selected in packs else 0
        self.close()
        self.selected = packs[(old+1) % len(packs)]
        scene.gui.showText('Terrain shader: ' + (self.selected.name if self.selected else 'original'))
        return True

    def _selected_target(self):
        """Pack to apply: the persisted ``settings.SHADERPACK`` choice when it
        names a discovered pack, else the in-memory ``i``-key selection."""
        name = getattr(settings, "SHADERPACK", None)
        if name:
            for pack in discover(self.root):
                if pack.name == name:
                    return pack
        return self.selected

    def bind(self, scene):
        target = self._selected_target()
        if target is None:
            return
        from OpenGL import GL
        from game.shader_utils import compile_shader_program
        try:
            if not self.program:
                self.program = compile_shader_program(*sources(target))
                self.uniforms = {k: GL.glGetUniformLocation(self.program, k) for k in (
                    'texture', 'gtexture', 'worldTime', 'frameTimeCounter', 'rainStrength',
                    'skyLight', 'cameraPosition', 'viewWidth', 'viewHeight')}
            GL.glUseProgram(self.program)
            u = self.uniforms
            GL.glUniform1i(u['texture'], 0)
            GL.glUniform1i(u['gtexture'], 0)
            GL.glUniform1i(u['worldTime'], int(scene.dayNight.time_ticks))
            GL.glUniform1f(u['frameTimeCounter'], scene.light.elapsed)
            GL.glUniform1f(u['skyLight'], scene.dayNight.sky_brightness)
            GL.glUniform1f(u['rainStrength'], scene.dayNight.weather_strength)
            GL.glUniform3f(u['cameraPosition'], *scene.player.position)
            GL.glUniform1f(u['viewWidth'], scene.WIDTH)
            GL.glUniform1f(u['viewHeight'], scene.HEIGHT)
            return True
        except Exception:
            logging.exception('Unable to use terrain pack %s', target)
            self.close()
            GL.glUseProgram(scene.light.shader or 0)
            scene.gui.showText('Terrain shader failed; restored original')


def pre_init(api):
    packs = TerrainPacks(runtime_paths.shaderpacks_dir())
    api.subscribe('terrain_pass', packs.bind)
    api.subscribe('game_key', packs.key)
    api.on_unload(packs.close)
