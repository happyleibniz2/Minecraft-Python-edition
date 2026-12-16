import json
import os
import time
from game.blocks.FluidState import FluidState, water_face_vertices

# Must run before pyglet.gl is imported: pyglet 2.x otherwise creates a hidden
# 1x1 shadow window and a second GL context, and the game must own exactly one
# window/context.
import pyglet
pyglet.options['shadow_window'] = False
from OpenGL.GL import *


class AnimatedTextureGroup(pyglet.graphics.TextureGroup):
    # Tests replace this with a frozen clock so rendered frames are repeatable.
    clock = staticmethod(time.perf_counter)

    def __init__(self, frames, frame_times):
        super().__init__(frames[0])
        self.frames = tuple(frames)
        self.frame_times = tuple(frame_times)
        self.total_time = sum(frame_times)
        self.started_at = self.clock()

    def set_state(self):
        elapsed = (self.clock() - self.started_at) % self.total_time
        frame = self.frames[-1]
        for texture, duration in zip(self.frames, self.frame_times):
            if elapsed < duration:
                frame = texture
                break
            elapsed -= duration
        # Match pyglet 2.x TextureGroup.set_state, which selects unit 0 before
        # binding.  The animated group overrides set_state and must do it too.
        glActiveTexture(GL_TEXTURE0)
        glEnable(frame.target)
        glBindTexture(frame.target, frame.id)


def load_animated_texture(path):
    image = pyglet.image.load(path)
    frame_size = image.width
    if image.height % frame_size:
        raise ValueError(f"Animated texture is not a vertical frame strip: {path}")

    frame_count = image.height // frame_size
    textures = []
    for index in range(frame_count):
        y = image.height - (index + 1) * frame_size
        texture = image.get_region(0, y, frame_size, frame_size).get_texture()
        glBindTexture(texture.target, texture.id)
        glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
        glTexParameteri(texture.target, GL_TEXTURE_WRAP_S, GL_REPEAT)
        glTexParameteri(texture.target, GL_TEXTURE_WRAP_T, GL_REPEAT)
        textures.append(texture)

    animation = _load_animation_metadata(path)
    default_ticks = max(1, int(animation.get("frametime", 1)))
    configured_frames = animation.get("frames")
    if configured_frames:
        sequence = []
        durations = []
        for entry in configured_frames:
            if isinstance(entry, dict):
                index = int(entry["index"])
                ticks = max(1, int(entry.get("time", default_ticks)))
            else:
                index = int(entry)
                ticks = default_ticks
            if 0 <= index < frame_count:
                sequence.append(textures[index])
                durations.append(ticks / 20)
    else:
        sequence = textures
        durations = [default_ticks / 20] * frame_count

    if not sequence:
        sequence = textures
        durations = [default_ticks / 20] * frame_count

    return AnimatedTextureGroup(sequence, durations)


def configure_water_textures(scene):
    still = load_animated_texture(os.path.join("textures", "water_still.png"))
    flow = load_animated_texture(os.path.join("textures", "water_flow.png"))
    scene.texture["water_still"] = still
    scene.texture["water_flow"] = flow
    scene.block["water"] = (flow, flow, still, still, flow, flow)
    scene.water_overlay = scene.texture.get("water_overlay")


def _load_animation_metadata(path):
    for metadata_path in (path + ".mcmeta", path + ".mmcmeta"):
        if os.path.isfile(metadata_path):
            with open(metadata_path, "r", encoding="utf-8") as metadata_file:
                return json.load(metadata_file).get("animation", {})
    return {}
