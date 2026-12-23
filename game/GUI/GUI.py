"""Native pyglet 2.x GUI owner and texture registry."""

import time

import pyglet
pyglet.options["shadow_window"] = False

import settings  # Registers the configured Minecraft font with pyglet.
from game.GUI.renderer import UIRenderer
from game.GUI.styles import STYLES
from game.GUI.animation import ScreenTransition, UIParticlePool
from game.GUI.modern import ModernCanvas, ModernTheme


class GUI:
    def __init__(self, gl):
        self.GUI_TEXTURES = {}
        self.shows = {}
        self.gl = gl
        self.renderer = UIRenderer(gl)
        self.lopacity = 0
        self.tooltip_until = 0.0
        self.tooltip_text = ""
        # Opt-in modern layer. Legacy GUI tests and embedders retain the exact
        # original renderer unless the main game explicitly enables this mode.
        self.modern = False
        self.frame_dt = 1.0 / 60.0
        self.transition = ScreenTransition()
        self.particles = UIParticlePool(capacity=192)
        self.modern_canvas = ModernCanvas(gl, self.renderer)
        self._modern_screen = None

    def enable_modern(self, enabled=True):
        self.modern = bool(enabled)
        if self.modern:
            self.transition.enter()
        return self.modern

    def update_animations(self, dt, screen="gameplay"):
        self.frame_dt = min(0.1, max(0.0, float(dt)))
        if not self.modern:
            return
        if screen != self._modern_screen:
            self._modern_screen = screen
            self.transition.enter()
        self.transition.update(self.frame_dt)
        self.particles.update(self.frame_dt)

    def draw_modern_effects(self):
        if not self.modern:
            return
        self.particles.draw(self.renderer, self.gl.HEIGHT)
        if self.transition.alpha < 0.999:
            self.modern_canvas.rect(
                0, 0, self.gl.WIDTH, self.gl.HEIGHT, ModernTheme.BACKGROUND,
                layer=100, alpha=(1.0 - self.transition.alpha) * 0.72,
            )

    def loadTextures(self):
        """Load GUI assets once; widgets only reference these shared images."""
        names = {
            "crafting_table": "gui/crafting_table.png",
            "inventory_window": "gui/inventory_window.png",
            "crosshair": "gui/crosshair.png",
            "inventory": "gui/inventory.png",
            "sel_inventory": "gui/sel_inventory.png",
            "fullheart": "gui/fullheart.png",
            "halfheart": "gui/halfheart.png",
            "heartbg": "gui/heartbg.png",
            "game_logo": "gui/game_logo.png",
            "button_bg": "gui/gui_elements/button_bg.png",
            "button_bg_half": "gui/gui_elements/button_bg_half.png",
            "button_bg_hover": "gui/gui_elements/button_bg_hover.png",
            "button_bg_hover_half": "gui/gui_elements/button_bg_hover_half.png",
            "edit_bg": "gui/gui_elements/edit_bg.png",
            "options_background": "gui/gui_elements/options_background.png",
            "black": "gui/gui_elements/black.png",
            "red": "gui/gui_elements/red.png",
            "selected": "gui/gui_elements/selected.png",
            "slider": "gui/gui_elements/slider.png",
            "language": "gui/language_h.png",
            "language_hover": "gui/language_nh.png",
            "zentra": "gui/Zentra.png",
        }
        self.GUI_TEXTURES = {
            name: pyglet.resource.image(path) for name, path in names.items()
        }
        # The three creative inventory tabs are full-window backgrounds stored
        # in the top-left 195x136 of 256x256 atlases. Crop that panel before
        # the generic source-size capture so the same 2x GUI scale applies.
        creative_assets = {
            "creative_items": "gui/container/creative_inventory/tab_items.png",
            "creative_inventory": "gui/container/creative_inventory/tab_inventory.png",
            "creative_search": "gui/container/creative_inventory/tab_item_search.png",
        }
        for name, path in creative_assets.items():
            raw = pyglet.resource.image(path)
            region = raw.get_region(0, raw.height - 136, 195, 136)
            region._gui_source_size = (region.width, region.height)
            self.GUI_TEXTURES[name] = region
        doubled = (
            "crafting_table", "inventory_window", "inventory", "sel_inventory",
            "fullheart", "halfheart", "heartbg", "button_bg", "button_bg_hover",
            "edit_bg", "selected", "slider", "language", "language_hover",
            "button_bg_half", "button_bg_hover_half", "creative_items",
            "creative_inventory", "creative_search",
        )
        for image in self.GUI_TEXTURES.values():
            if not hasattr(image, "_gui_source_size"):
                image._gui_source_size = (image.width, image.height)
        for name in doubled:
            image = self.GUI_TEXTURES[name]
            source_width, source_height = image._gui_source_size
            image.width = source_width * 2
            image.height = source_height * 2
        for name in ("options_background", "black", "red"):
            image = self.GUI_TEXTURES[name]
            source_width, source_height = image._gui_source_size
            image.width = source_width * 6
            image.height = source_height * 6
        logo = self.GUI_TEXTURES["game_logo"]
        logo.width = logo._gui_source_size[0] / 2
        logo.height = logo._gui_source_size[1] / 2
        self.GUI_TEXTURES["zentra"].width = 96
        self.GUI_TEXTURES["zentra"].height = 96
        self.addGuiElement("crosshair", (self.gl.WIDTH // 2 - 9, self.gl.HEIGHT // 2 - 9))
        return self.GUI_TEXTURES

    def set_style(self, style):
        return self.renderer.set_style(style)

    def cycle_style(self):
        names = tuple(STYLES)
        return self.set_style(names[(names.index(self.renderer.style.name) + 1) % len(names)])

    def drawImage(self, image, x, y, width=None, height=None, layer=10, **kwargs):
        return self.renderer.image(image, x, y, width, height, layer, **kwargs)

    def showText(self, text):
        self.tooltip_text = str(text)
        self.lopacity = 255
        self.tooltip_until = time.monotonic() + 2.0

    def hideText(self):
        self.tooltip_until = 0.0
        self.lopacity = 0
        self.tooltip_text = ""

    def update(self):
        remaining = self.tooltip_until - time.monotonic()
        if remaining > 0 and self.tooltip_text:
            self.lopacity = min(255, round(remaining / 0.5 * 255))
            self.renderer.text(
                self.tooltip_text, self.gl.WIDTH // 2, 92, size=12,
                anchor_x="center", opacity=self.lopacity / 255, layer=60,
            )
        elif self.lopacity:
            self.hideText()

        for texture, position in self.shows.values():
            x, y = position
            if (x + texture.width <= 0 or y + texture.height <= 0
                    or x >= self.gl.WIDTH or y >= self.gl.HEIGHT):
                continue
            self.renderer.image(texture, x, y, layer=30)

    def addGuiElement(self, image, pos):
        self.shows[image] = [self.GUI_TEXTURES[image], pos]
