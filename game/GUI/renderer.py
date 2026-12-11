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
    """Own one GUI batch and reuse unchanged drawables between frames."""

    def __init__(self, scene):
        self.scene = scene
        self.style = get_style(DEFAULT_STYLE)
        self.batch = Batch()
        self._groups = {}
        self._drawables = []
        self._cache = {}
        self._used_keys = set()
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
        """Release every queued/cached drawable for an explicit full reset."""
        for drawable in self._cache.values():
            drawable.delete()
        self._cache.clear()
        self._used_keys.clear()
        self._drawables = []
        self._groups = {}

    def reset_batch(self):
        """Rebuild GPU batches after a fixed-function pipeline mode change."""
        self.begin_frame()
        self.batch = Batch()

    def _prune_stale(self):
        """Remove objects that are not part of the frame about to be drawn."""
        for key in self._cache.keys() - self._used_keys:
            self._cache.pop(key).delete()

    def _finish_frame(self):
        self._used_keys.clear()
        self._drawables = []

    def _group(self, layer):
        layer = int(layer)
        group = self._groups.get(layer)
        if group is None:
            group = Group(order=layer)
            self._groups[layer] = group
        return group

    def _cached(self, key):
        drawable = self._cache.get(key)
        if drawable is not None:
            self._used_keys.add(key)
            self._drawables.append(drawable)
        return drawable

    def _keep(self, drawable, key):
        self._cache[key] = drawable
        self._used_keys.add(key)
        self._drawables.append(drawable)
        return drawable

    def image(self, image, x, y, width=None, height=None, layer=10,
              tint=None, opacity=255, rotation=0):
        if image is None:
            return None
        tint = tuple(tint or self.style.image_tint)
        opacity = max(0, min(255, int(opacity)))
        key = (
            "image", id(image), float(x), float(y), width, height, int(layer),
            tint, opacity, float(rotation),
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        sprite = Sprite(image, x=float(x), y=float(y),
                        batch=self.batch, group=self._group(layer))
        if width is not None and sprite.width:
            sprite.scale_x = float(width) / sprite.width
        if height is not None and sprite.height:
            sprite.scale_y = float(height) / sprite.height
        sprite.color = tint
        sprite.opacity = opacity
        sprite.rotation = float(rotation)
        return self._keep(sprite, key)

    @staticmethod
    def _scale_label(label, scale):
        """Scale existing vertices instead of rebuilding glyphs every frame."""
        scale = float(scale)
        if getattr(label, "_ui_scale", None) == scale:
            return
        base_positions = getattr(label, "_ui_base_positions", None)
        if base_positions is None:
            base_positions = [
                (vertex_list, vertex_list.position[:])
                for vertex_list in label._vertex_lists
            ]
            label._ui_base_positions = base_positions
        if scale != 1.0:
            for vertex_list, positions in base_positions:
                scaled = list(positions)
                for index in range(0, len(scaled), 3):
                    scaled[index] *= scale
                    scaled[index + 1] *= scale
                vertex_list.position[:] = scaled
        else:
            for vertex_list, positions in base_positions:
                vertex_list.position[:] = positions
        label._ui_scale = scale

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
        font_size = max(1.0, float(size))
        scale = float(scale) if scale else 1.0
        key = (
            "text", text, float(x), float(y), font_size, color, shadow_color,
            anchor_x, anchor_y, int(layer), bool(shadow),
        )
        shadow_key = (*key, "shadow")
        label_key = (*key, "label")
        cached_shadow = self._cached(shadow_key) if shadow else None
        cached_label = self._cached(label_key)
        if cached_shadow is not None:
            self._scale_label(cached_shadow, scale)
        if cached_label is not None:
            self._scale_label(cached_label, scale)
        if cached_label is not None and (not shadow or cached_shadow is not None):
            return cached_label
        if shadow and cached_shadow is None:
            self._keep(Label(
                text, font_name="Minecraft Rus", font_size=font_size,
                x=float(x) + 2, y=float(y) - 2,
                anchor_x=anchor_x, anchor_y=anchor_y,
                color=shadow_color, batch=self.batch,
                group=self._group(layer),
            ), shadow_key)
            self._scale_label(self._cache[shadow_key], scale)
        if cached_label is None:
            cached_label = Label(
                text, font_name="Minecraft Rus", font_size=font_size,
                x=float(x), y=float(y), anchor_x=anchor_x, anchor_y=anchor_y,
                color=color, batch=self.batch, group=self._group(layer + 1),
            )
            self._keep(cached_label, label_key)
            self._scale_label(cached_label, scale)
        return cached_label

    def rect(self, x, y, width, height, color=None, layer=10):
        color = tuple(color or self.style.panel_color)
        key = (
            "rect", float(x), float(y), float(width), float(height),
            int(layer), color,
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        rectangle = shapes.Rectangle(
            float(x), float(y), float(width), float(height), color=color[:3],
            batch=self.batch, group=self._group(layer),
        )
        rectangle.opacity = color[3] if len(color) > 3 else 255
        return self._keep(rectangle, key)

    @staticmethod
    def _shape_rgb(color):
        return tuple(
            max(0, min(255, round(component * 255 if 0 <= component <= 1 else component)))
            for component in color[:3]
        )

    def circle(self, x, y, radius, color, layer=70, segments=40):
        color = tuple(color)
        key = (
            "circle", float(x), float(y), float(radius), int(layer),
            int(segments), color,
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        circle = shapes.Circle(
            float(x), float(y), float(radius), segments=segments,
            color=self._shape_rgb(color), batch=self.batch, group=self._group(layer),
        )
        circle.opacity = max(0, min(255, round(color[3] * 255)))
        return self._keep(circle, key)

    def ring(self, x, y, radius, color, layer=71, thickness=2):
        color = tuple(color)
        key = (
            "ring", float(x), float(y), float(radius), int(layer),
            float(thickness), color,
        )
        cached = self._cached(key)
        if cached is not None:
            return cached
        points = [
            (
                float(x + radius * math.cos(index * math.tau / 40)),
                float(y + radius * math.sin(index * math.tau / 40)),
            )
            for index in range(40)
        ]
        ring = shapes.MultiLine(
            *points, closed=True, thickness=max(1.0, float(thickness)),
            color=self._shape_rgb(color), batch=self.batch,
            group=self._group(layer),
        )
        ring.opacity = max(0, min(255, round(color[3] * 255)))
        return self._keep(ring, key)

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
            self._prune_stale()
            self.batch.draw()
            self.frames_drawn += 1
        finally:
            window.projection = old_projection
            window.view = old_view
            self._finish_frame()
        return True
