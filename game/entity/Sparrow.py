"""A small original sparrow model with wandering AI and animated wings."""

import math
import os

from game.entity.PassiveMob import PassiveMob


class Sparrow(PassiveMob):
    SAVE_KIND = 'sparrow'
    TEXTURE_PATH = os.path.join("textures", "mobs", "sparrow", "sparrow.png")
    TEXTURE_SIZE = (64, 32)
    WANDER_SPEED = 0.9
    WANDER_RANGE = 7
    JUMP_VELOCITY = 3.4
    LIMB_SWING_SPEED = 10.0

    BODY = (-3, 12, -4, 6, 6, 7, 0, 0, 0, 0, 0)
    HEAD = (-2.5, 8, -6, 5, 5, 5, 0, 0, 0, 28, 0)
    BEAK = (-1, 10, -8, 2, 2, 3, 0, 0, 0, 50, 0)
    WING_LEFT = (-5, 12, -3, 2, 6, 7, 0, 0, 0, 0, 16)
    WING_RIGHT = (3, 12, -3, 2, 6, 7, 0, 0, 0, 0, 16)
    TAIL = (-2, 14, 3, 4, 2, 5, 0, 0, 0, 20, 16)
    LEG_LEFT = (-2, 18, -1, 1, 6, 1, 0, 0, 0, 36, 16)
    LEG_RIGHT = (1, 18, -1, 1, 6, 1, 0, 0, 0, 36, 16)

    def __init__(self, gl):
        super().__init__(gl)
        self.hp = 4
        self.width = 0.65
        self.height = 0.95
        self.flap_time = 0.0

    def _update_animation(self, dt, move_x, move_z):
        super()._update_animation(dt, move_x, move_z)
        self.flap_time += max(0.0, dt) * (14.0 if self.target is not None else 7.0)

    def _draw_parts(self):
        head_pitch = self.head_pitch / 57.295776
        head_yaw = self.head_yaw / 57.295776
        self._draw_cube(self.BODY)
        self._draw_cube(self.HEAD, head_pitch, head_yaw, 0)
        self._draw_cube(self.BEAK, head_pitch, head_yaw, 0)
        self._draw_cube(self.TAIL, -0.18, 0, 0)

        flap = math.sin(self.flap_time) * 0.65
        self._draw_cube(self.WING_LEFT, 0, 0, 0.25 + flap)
        self._draw_cube(self.WING_RIGHT, 0, 0, -0.25 - flap)

        stride = self._limb_angle() * 0.45
        self._draw_cube(self.LEG_LEFT, stride, 0, 0)
        self._draw_cube(self.LEG_RIGHT, -stride, 0, 0)


__all__ = ["Sparrow"]
