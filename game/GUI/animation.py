"""Renderer-independent UI easing, transitions, and pooled particles."""

import math
import random
from dataclasses import dataclass


def clamp(value, minimum=0.0, maximum=1.0):
    return max(minimum, min(maximum, value))


def ease_in_out_cubic(value):
    value = clamp(value)
    if value < 0.5:
        return 4.0 * value * value * value
    return 1.0 - ((-2.0 * value + 2.0) ** 3) / 2.0


def ease_out_cubic(value):
    return 1.0 - (1.0 - clamp(value)) ** 3


class AnimatedValue:
    """An interruptible eased transition from the current value to a target."""

    def __init__(self, value=0.0, duration=0.18, easing=ease_in_out_cubic):
        self.value = float(value)
        self.start = self.value
        self.target = self.value
        self.duration = max(0.0, float(duration))
        self.elapsed = self.duration
        self.easing = easing

    @property
    def settled(self):
        return self.value == self.target and self.elapsed >= self.duration

    def set_target(self, target, duration=None):
        target = float(target)
        if target == self.target and duration is None:
            return self.value
        self.start = self.value
        self.target = target
        self.elapsed = 0.0
        if duration is not None:
            self.duration = max(0.0, float(duration))
        if self.duration == 0.0:
            self.value = self.target
            self.start = self.target
            self.elapsed = 0.0
        return self.value

    def snap(self, value):
        self.value = self.start = self.target = float(value)
        self.elapsed = self.duration
        return self.value

    def update(self, dt):
        if self.elapsed < self.duration:
            self.elapsed = min(self.duration, self.elapsed + max(0.0, float(dt)))
        if self.duration == 0.0:
            self.value = self.target
        else:
            progress = clamp(self.elapsed / self.duration)
            self.value = self.start + (self.target - self.start) * self.easing(progress)
        if self.elapsed >= self.duration:
            self.value = self.target
        return self.value


class ScreenTransition:
    """Combined opacity and vertical slide for entering a menu screen."""

    def __init__(self, duration=0.24):
        self.progress = AnimatedValue(1.0, duration, ease_out_cubic)

    def enter(self):
        self.progress.snap(0.0)
        self.progress.set_target(1.0)

    def update(self, dt):
        return self.progress.update(dt)

    @property
    def alpha(self):
        return clamp(self.progress.value)

    @property
    def offset(self):
        return (1.0 - self.alpha) * 24.0


@dataclass
class UIParticle:
    active: bool = False
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    life: float = 0.0
    maximum_life: float = 1.0
    size: float = 2.0
    color: tuple = (0.3, 0.9, 0.8, 1.0)

    def reset(self, x, y, vx, vy, life, size, color):
        self.active = True
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = self.maximum_life = life
        self.size = size
        self.color = color


class UIParticlePool:
    """Fixed-size particle storage; spawn/update never creates particle objects."""

    SPARKLE = (0.35, 0.95, 0.83, 1.0)
    CLICK = (0.55, 0.75, 1.0, 1.0)

    def __init__(self, capacity=192, seed=0xC0FFEE):
        self.capacity = max(1, int(capacity))
        self.particles = [UIParticle() for _ in range(self.capacity)]
        self.cursor = 0
        self.random = random.Random(seed)

    @property
    def active_count(self):
        return sum(particle.active for particle in self.particles)

    def spawn(self, x, y, count=6, burst=False):
        spawned = 0
        for _ in range(min(int(count), self.capacity)):
            particle = None
            for _attempt in range(self.capacity):
                candidate = self.particles[self.cursor]
                self.cursor = (self.cursor + 1) % self.capacity
                if not candidate.active:
                    particle = candidate
                    break
            if particle is None:
                # Reuse the oldest-looking slot instead of growing the pool.
                particle = min(self.particles, key=lambda item: item.life)
            angle = self.random.random() * math.tau
            speed = self.random.uniform(32.0, 92.0 if burst else 56.0)
            life = self.random.uniform(0.28, 0.62 if burst else 0.46)
            size = self.random.uniform(1.2, 2.8 if burst else 2.1)
            particle.reset(
                float(x), float(y), math.cos(angle) * speed,
                math.sin(angle) * speed - (12.0 if not burst else 0.0),
                life, size, self.CLICK if burst else self.SPARKLE,
            )
            spawned += 1
        return spawned

    def update(self, dt):
        dt = min(0.1, max(0.0, float(dt)))
        for particle in self.particles:
            if not particle.active:
                continue
            particle.life -= dt
            if particle.life <= 0.0:
                particle.active = False
                particle.life = 0.0
                continue
            particle.vy += 72.0 * dt
            particle.x += particle.vx * dt
            particle.y += particle.vy * dt

    def draw(self, renderer, screen_height, layer=80):
        for particle in self.particles:
            if not particle.active:
                continue
            alpha = clamp(particle.life / particle.maximum_life)
            color = particle.color[:3] + (alpha,)
            renderer.circle(
                particle.x, screen_height - particle.y,
                particle.size * (0.5 + alpha * 0.5), color, layer=layer, segments=8,
            )


__all__ = [
    "AnimatedValue", "ScreenTransition", "UIParticle", "UIParticlePool",
    "clamp", "ease_in_out_cubic", "ease_out_cubic",
]
