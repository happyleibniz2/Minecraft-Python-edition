"""Batched, shader-based GUI drawing for pyglet 2.x.

The world renderer uses OpenGL's compatibility profile, but the GUI does not:
all widgets are queued into a pyglet ``Batch`` and rendered with pyglet's own
sprite, shape, and text shaders.  No texture or text methods are monkey-patched.
"""

import math

import pyglet
pyglet.options["shadow_window"] = False

from pyglet.graphics import Batch, Group
from pyglet.math import Mat4
from pyglet import shapes
from pyglet.sprite import Sprite
from pyglet.text import Label

from game.GUI.styles import DEFAULT_STYLE, get_style


class UIRenderer:
    """Own one frame's GUI batch and an explicit, leak-free style state."""

    def __init__(self, scene):
        self.scene = scene
        self.style = get_style(DEFAULT_STYLE)
        self.batch = Batch()
        self._groups = {}
        self._drawables = []
        self._measure_labels = {}
        self.frames_drawn = 0

    @property
    def window(self):
        host = getattr(self.scene, "host", None)
        return getattr(host, "window", None)

    def set_style(self, style):
        self.style = get_style(style)
        return self.style

    def begin_frame(self):
        """Drop queued drawables without retaining references across frames."""
        self.batch = Batch()
        self._groups = {}
        self._drawables = []

    def _group(self, layer):
        layer = int(layer)
        group = self._groups.get(layer)
        if group is None:
            group = Group(order=layer)
            self._groups[layer] = group
        return group

    def _keep(self, drawable):
        self._drawables.append(drawable)
        return drawable

    def image(self, image, x, y, width=None, height=None, layer=10,
              tint=None, opacity=255, rotation=0):
        if image is None:
            return None
        sprite = Sprite(image, x=float(x), y=float(y),
                        batch=self.batch, group=self._group(layer))
        if width is not None and sprite.width:
            sprite.scale_x = float(width) / sprite.width
        if height is not None and sprite.height:
            sprite.scale_y = float(height) / sprite.height
        sprite.color = tuple(tint or self.style.image_tint)
        sprite.opacity = max(0, min(255, int(opacity)))
        sprite.rotation = float(rotation)
        return self._keep(sprite)

    def text(self, text, x, y, size=15, color=None, shadow_color=None,
             anchor_x="left", anchor_y="baseline", opacity=1.0,
             layer=20, shadow=True, scale=1.0):
        """Queue a label pair, writing only values supplied for this frame."""
        text = str(text)
        alpha = max(0, min(255, round(float(opacity) * 255)))
        color = tuple(color or self.style.text_color[:3])
        if len(color) == 3:
            color += (alpha,)
        else:
            color = color[:3] + (alpha,)
        shadow_color = tuple(shadow_color or self.style.shadow_color[:3])
        if len(shadow_color) == 3:
            shadow_color += (alpha,)
        else:
            shadow_color = shadow_color[:3] + (alpha,)
        font_size = max(1.0, float(size) * (float(scale) if scale else 1.0))
        if shadow:
            self._keep(Label(
                text, font_name="Minecraft Rus", font_size=font_size,
                x=float(x) + 2, y=float(y) - 2,
                anchor_x=anchor_x, anchor_y=anchor_y,
                color=shadow_color, batch=self.batch,
                group=self._group(layer),
            ))
        label = Label(
            text, font_name="Minecraft Rus", font_size=font_size,
            x=float(x), y=float(y), anchor_x=anchor_x, anchor_y=anchor_y,
            color=color, batch=self.batch, group=self._group(layer + 1),
        )
        return self._keep(label)

    def rect(self, x, y, width, height, color=None, layer=10):
        color = tuple(color or self.style.panel_color)
        rectangle = shapes.Rectangle(
            float(x), float(y), float(width), float(height), color=color[:3],
            batch=self.batch, group=self._group(layer),
        )
        rectangle.opacity = color[3] if len(color) > 3 else 255
        return self._keep(rectangle)

    @staticmethod
    def _shape_rgb(color):
        return tuple(
            max(0, min(255, round(component * 255 if 0 <= component <= 1 else component)))
            for component in color[:3]
        )

    def circle(self, x, y, radius, color, layer=70, segments=40):
        circle = shapes.Circle(
            float(x), float(y), float(radius), segments=segments,
            color=self._shape_rgb(color), batch=self.batch, group=self._group(layer),
        )
        circle.opacity = max(0, min(255, round(color[3] * 255)))
        return self._keep(circle)

    def ring(self, x, y, radius, color, layer=71, thickness=2):
        arc = shapes.Arc(
            float(x), float(y), float(radius), segments=40,
            angle=math.tau, closed=True, color=self._shape_rgb(color),
            batch=self.batch, group=self._group(layer),
        )
        arc.opacity = max(0, min(255, round(color[3] * 255)))
        arc.line_width = max(1.0, float(thickness))
        return self._keep(arc)

    def measure_text(self, text, size=12):
        key = (str(text), float(size))
        label = self._measure_labels.get(key)
        if label is None:
            label = Label(str(text), font_name="Minecraft Rus", font_size=size)
            self._measure_labels[key] = label
            if len(self._measure_labels) > 64:
                self._measure_labels.pop(next(iter(self._measure_labels)))
        return label.content_width

    def render(self):
        """Draw the queued UI and restore the host's world matrices."""
        window = self.window
        if window is None:
            self.begin_frame()
            return False
        old_projection = window.projection
        old_view = window.view
        try:
            window.projection = Mat4.orthogonal_projection(
                0, max(1, self.scene.WIDTH),
                0, max(1, self.scene.HEIGHT), -1024, 1024,
            )
            window.view = Mat4()
            self.batch.draw()
            self.frames_drawn += 1
        finally:
            window.projection = old_projection
            window.view = old_view
            self.begin_frame()
        return True
