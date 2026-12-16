"""Optical zoom composes with the game's projection and sprint FOV."""

import math


class Zoom:
    def __init__(self):
        self.level = 4.0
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
        self.level = max(1.5, min(32., self.level * 1.35 ** max(-8, min(8, steps))))
        return True

    def update(self, scene, dt):
        target = self.level if self.held(scene) else 1.
        self.factor += (target - self.factor) * -math.expm1(-16 * max(0., dt))
        if abs(self.factor - target) < .001:
            self.factor = target
        return self.factor

    def reset(self, scene):
        self.factor = 1.


def pre_init(api):
    zoom = Zoom()
    api.subscribe('camera_zoom', zoom.update)
    api.subscribe('game_scroll', zoom.scroll)
    api.subscribe('world_reset', zoom.reset)
