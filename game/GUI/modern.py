"""Modern procedural widgets shared by legacy screens and the mod browser."""

from game.GUI.animation import AnimatedValue, clamp


class ModernTheme:
    BACKGROUND = (7, 11, 22, 244)
    PANEL = (18, 27, 45, 238)
    BUTTON = (28, 40, 62, 245)
    BUTTON_HOVER = (42, 68, 91, 255)
    ACCENT = (77, 211, 190, 255)
    SECONDARY = (111, 154, 255, 255)
    TEXT = (235, 242, 250, 255)
    MUTED = (147, 164, 185, 255)
    DISABLED = (93, 105, 122, 255)


class ModernCanvas:
    """Top-left coordinate adapter over the game's batched ``UIRenderer``."""

    def __init__(self, scene, renderer=None):
        self.scene = scene
        self.renderer = renderer or scene.gui.renderer

    @property
    def width(self):
        return max(1, int(self.scene.WIDTH))

    @property
    def height(self):
        return max(1, int(self.scene.HEIGHT))

    @staticmethod
    def _color(color, alpha=1.0):
        color = tuple(color)
        if len(color) == 3:
            color += (255,)
        return color[:3] + (round(clamp(alpha) * color[3]),)

    def rect(self, x, y, width, height, color=ModernTheme.PANEL,
             layer=10, alpha=1.0):
        return self.renderer.rect(
            float(x), self.height - float(y) - float(height),
            float(width), float(height), color=self._color(color, alpha), layer=layer,
        )

    def text(self, text, x, y, size=12, color=ModernTheme.TEXT,
             anchor_x="left", layer=30, alpha=1.0):
        return self.renderer.text(
            str(text), float(x), self.height - float(y) - float(size),
            size=size, color=tuple(color)[:3], anchor_x=anchor_x,
            opacity=clamp(alpha), layer=layer, shadow=False,
        )

    def circle(self, x, y, radius, color, layer=80):
        return self.renderer.circle(
            x, self.height - y, radius, color, layer=layer, segments=8,
        )


def mix_color(first, second, amount):
    amount = clamp(amount)
    return tuple(round(a + (b - a) * amount) for a, b in zip(first, second))


class ModernButton:
    """Eased hover/press feedback with hover sparkles and click bursts."""

    def __init__(self, text, x, y, width, height, callback=None, enabled=True):
        self.text = str(text)
        self.x = float(x)
        self.y = float(y)
        self.width = float(width)
        self.height = float(height)
        self.callback = callback
        self.enabled = enabled
        self.hovered = False
        self.hover = AnimatedValue(0.0, 0.14)
        self.press = AnimatedValue(0.0, 0.20)
        self.click_count = 0

    def contains(self, point):
        return (self.x <= point[0] <= self.x + self.width
                and self.y <= point[1] <= self.y + self.height)

    def update(self, dt, mouse_position, mouse_click, particles=None):
        hovered = self.enabled and self.contains(mouse_position)
        if hovered and not self.hovered and particles is not None:
            particles.spawn(mouse_position[0], mouse_position[1], count=5)
        self.hovered = hovered
        self.hover.set_target(1.0 if hovered else 0.0)
        self.hover.update(dt)
        self.press.update(dt)
        if not (hovered and mouse_click == 1):
            return False
        self.press.snap(1.0)
        self.press.set_target(0.0)
        self.click_count += 1
        if particles is not None:
            particles.spawn(mouse_position[0], mouse_position[1], count=14, burst=True)
        if self.callback is not None:
            self.callback()
        return True

    def draw(self, canvas, alpha=1.0, offset_y=0.0, layer=20):
        amount = self.hover.value
        base = ModernTheme.BUTTON if self.enabled else ModernTheme.DISABLED
        color = mix_color(base, ModernTheme.BUTTON_HOVER, amount)
        y = self.y + offset_y + self.press.value * 2.0
        canvas.rect(self.x - 2, y - 2, self.width + 4, self.height + 4,
                    ModernTheme.ACCENT, layer=layer, alpha=alpha * (0.25 + amount * 0.75))
        canvas.rect(self.x, y, self.width, self.height, color,
                    layer=layer + 1, alpha=alpha)
        canvas.rect(self.x, y, 3 + amount * 3, self.height,
                    ModernTheme.ACCENT, layer=layer + 2, alpha=alpha)
        canvas.text(self.text, self.x + self.width / 2, y + self.height / 2 - 7,
                    size=12, color=ModernTheme.TEXT if self.enabled else ModernTheme.MUTED,
                    anchor_x="center", layer=layer + 3, alpha=alpha)


class ToggleSwitch:
    """Animated enabled/disabled switch with no image dependencies."""

    def __init__(self, x, y, value=False, callback=None, width=42, height=22):
        self.x = float(x)
        self.y = float(y)
        self.width = float(width)
        self.height = float(height)
        self.value = bool(value)
        self.callback = callback
        self.animation = AnimatedValue(float(self.value), 0.16)

    def contains(self, point):
        return (self.x <= point[0] <= self.x + self.width
                and self.y <= point[1] <= self.y + self.height)

    def set_value(self, value, animate=True):
        value = bool(value)
        self.value = value
        self.animation.set_target(float(value))
        if not animate:
            self.animation.snap(float(value))

    def update(self, dt, mouse_position, mouse_click, particles=None):
        self.animation.update(dt)
        if mouse_click != 1 or not self.contains(mouse_position):
            return False
        self.set_value(not self.value)
        if particles is not None:
            particles.spawn(mouse_position[0], mouse_position[1], count=8, burst=True)
        if self.callback is not None:
            self.callback(self.value)
        return True

    def draw(self, canvas, alpha=1.0, offset_y=0.0, layer=20):
        amount = clamp(self.animation.value)
        color = mix_color(ModernTheme.DISABLED, ModernTheme.ACCENT, amount)
        y = self.y + offset_y
        canvas.rect(self.x, y, self.width, self.height, color, layer=layer, alpha=alpha)
        margin = 3.0
        knob_width = self.height - margin * 2
        knob_x = self.x + margin + (self.width - knob_width - margin * 2) * amount
        canvas.rect(knob_x, y + margin, knob_width, knob_width,
                    ModernTheme.TEXT, layer=layer + 1, alpha=alpha)


__all__ = ["ModernButton", "ModernCanvas", "ModernTheme", "ToggleSwitch", "mix_color"]
