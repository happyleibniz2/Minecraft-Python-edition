"""Interactive pigeon model; imported lazily only when an entity is spawned."""

import math
import os

import pyglet
pyglet.options["shadow_window"] = False

from game.entity.Sparrow import Sparrow


class Pigeon(Sparrow):
    """A small courier bird using Envelope's original pigeon texture.

    The host already supplies animated bird geometry and wandering behavior.
    Active courier birds are positioned by the pure mail runtime and skip the
    ground-wandering update, so no custom renderer, window, or audio is needed.
    """

    TEXTURE_PATH = os.path.join(
        os.path.dirname(__file__), "assets", "textures", "entity", "pigeon",
        "pigeon_gray.png",
    )
    TEXTURE_SIZE = (64, 64)
    WANDER_SPEED = 1.1
    WANDER_RANGE = 9

    def __init__(self, gl):
        super().__init__(gl)
        self.hp = 6
        self.envelope_delivery_id = None
        self.envelope_courier = False
        self.envelope_phase = "idle"
        self.envelope_has_mail = False

    def _load_textures(self):
        if (pyglet.options["headless"]
                or os.environ.get("MINECRAFT_STRICT_HEADLESS", "").lower()
                in ("1", "true", "yes")):
            return
        super()._load_textures()

    def update(self, dt):
        if self.envelope_courier:
            if self.is_dead or dt <= 0:
                return
            # Runtime owns route position.  Animate wings without invoking the
            # ground physics/step-sound path used by wandering mobs.
            self.tick_combat(dt)
            self.flap_time += min(0.25, float(dt)) * 16.0
            self.head_pitch = math.sin(self.flap_time * 0.35) * 4.0
            return
        super().update(dt)


__all__ = ["Pigeon"]
