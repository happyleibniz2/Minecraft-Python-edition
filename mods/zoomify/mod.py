"""Optical zoom composes with the game's projection and sprint FOV."""

import math


class Zoom:
    def __init__(self):
        self.tier = 0
        self.factor = 1.0

    @staticmethod
    def held(scene):
        host = getattr(scene, 'host', None)
        return (host is not None and host.focused and ord('x') in host.keys_down
                and scene.allowEvents.get('movePlayer', True)
                and not getattr(scene, 'active_modal', None))

    def scroll(self, scene, steps):
        if not self.held(scene):
            return False
        self.tier = max(-4, min(10, self.tier + (steps > 0) - (steps < 0)))
        return True

    def update(self, scene, dt):
        if self.held(scene):
            target = max(1., min(500., 4 * 1.5 ** self.tier))
        else:
            self.tier = 0
            target = 1.
        self.factor += (target - self.factor) * -math.expm1(-16 * max(0., dt))
        if abs(self.factor - target) < .001:
            self.factor = target
        return self.factor

    def reset(self, scene):
        self.tier = 0
        self.factor = 1.


def pre_init(api):
    zoom = Zoom()
    api.subscribe('camera_zoom', zoom.update)
    api.subscribe('game_scroll', zoom.scroll)
    api.subscribe('world_reset', zoom.reset)
