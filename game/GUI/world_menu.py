"""Minecraft-style and animated modern world selection menus."""

import time

from game.GUI.animation import ScreenTransition
from game.GUI.modern import ModernCanvas, ModernTheme


class WorldMenu:
    """Scrollable world list with independent classic and modern presentation."""

    CLASSIC_BACKGROUND = (38, 38, 38, 255)
    CLASSIC_PANEL = (22, 22, 22, 255)
    CLASSIC_BUTTON = (112, 112, 112, 255)
    CLASSIC_HOVER = (145, 145, 145, 255)
    CLASSIC_SELECTED = (62, 86, 145, 255)
    WHITE = (245, 245, 245, 255)
    MUTED = (174, 174, 174, 255)

    def __init__(self, scene, library, on_play=None, on_create=None,
                 on_back=None, style_provider=None):
        self.scene = scene
        self.library = library
        self.on_play = on_play
        self.on_create = on_create
        self.on_back = on_back
        self.style_provider = style_provider or (lambda: "minecraft")
        self.renderer = scene.gui.renderer
        self.canvas = ModernCanvas(scene, self.renderer)
        self.transition = ScreenTransition()
        self.worlds = []
        self.selected = None
        self.scroll = 0
        self.mouse_position = (0, 0)
        self.error = ""

    @property
    def width(self):
        return max(320, int(self.scene.WIDTH))

    @property
    def height(self):
        return max(240, int(self.scene.HEIGHT))

    @property
    def style(self):
        return "modern" if self.style_provider() == "modern" else "minecraft"

    @property
    def visible_rows(self):
        return max(1, (self.height - 180) // 58)

    def show(self):
        self.error = ""
        self.refresh()
        self.transition.enter()

    def refresh(self):
        self.worlds = self.library.list_worlds()
        if self.selected not in self.worlds:
            self.selected = self.worlds[0] if self.worlds else None
        self.scroll = max(0, min(self.scroll, max(0, len(self.worlds) - self.visible_rows)))

    def _margins(self):
        return max(18, min(64, self.width // 12))

    def _row_box(self, visible_index):
        margin = self._margins()
        return margin, 70 + visible_index * 58, self.width - margin * 2, 52

    def _button_boxes(self):
        margin = self._margins()
        gap = 10
        width = (self.width - margin * 2 - gap * 2) / 3
        y = self.height - 52
        return {
            "play": (margin, y, width, 34),
            "create": (margin + width + gap, y, width, 34),
            "back": (margin + (width + gap) * 2, y, width, 34),
        }

    @staticmethod
    def _inside(point, box):
        x, y, width, height = box
        return x <= point[0] <= x + width and y <= point[1] <= y + height

    def update(self, dt, mouse_position, mouse_click):
        self.mouse_position = mouse_position
        self.transition.update(dt)
        if mouse_click == 4:
            self.scroll = max(0, self.scroll - 1)
        elif mouse_click == 5:
            self.scroll = min(max(0, len(self.worlds) - self.visible_rows), self.scroll + 1)
        if mouse_click != 1:
            return None
        boxes = self._button_boxes()
        if self._inside(mouse_position, boxes["back"]):
            if self.on_back is not None:
                self.on_back()
            return "back"
        if self._inside(mouse_position, boxes["create"]):
            if self.on_create is not None:
                self.on_create()
            return "create"
        if self._inside(mouse_position, boxes["play"]):
            if self.selected is not None and self.on_play is not None:
                self.on_play(self.selected)
                return "play"
            return None
        for index in range(self.visible_rows):
            world_index = self.scroll + index
            if world_index >= len(self.worlds):
                break
            if self._inside(mouse_position, self._row_box(index)):
                self.selected = self.worlds[world_index]
                return "select"
        return None

    def _rect(self, box, color, layer=10):
        x, y, width, height = box
        self.canvas.rect(x, y + self.transition.offset, width, height,
                         color, layer=layer, alpha=self.transition.alpha)

    def _text(self, text, x, y, size=12, color=None, anchor_x="left", layer=30):
        self.canvas.text(str(text), x, y + self.transition.offset, size=size,
                         color=tuple(color or self.WHITE), anchor_x=anchor_x,
                         layer=layer, alpha=self.transition.alpha)

    def _draw_button(self, label, box, enabled=True):
        modern = self.style == "modern"
        hovered = enabled and self._inside(self.mouse_position, box)
        if modern:
            border = ModernTheme.ACCENT if hovered else ModernTheme.SECONDARY
            fill = ModernTheme.BUTTON_HOVER if hovered else ModernTheme.BUTTON
            text_color = ModernTheme.TEXT if enabled else ModernTheme.DISABLED
        else:
            border = self.WHITE if hovered else (15, 15, 15, 255)
            fill = self.CLASSIC_HOVER if hovered else self.CLASSIC_BUTTON
            text_color = self.WHITE if enabled else self.MUTED
        x, y, width, height = box
        self._rect((x - 2, y - 2, width + 4, height + 4), border, layer=20)
        self._rect(box, fill if enabled else self.CLASSIC_PANEL, layer=21)
        self._text(label, x + width / 2, y + 10, size=11,
                   color=text_color, anchor_x="center", layer=30)

    def draw(self):
        modern = self.style == "modern"
        self._rect((0, 0, self.width, self.height),
                   ModernTheme.BACKGROUND if modern else self.CLASSIC_BACKGROUND, layer=0)
        margin = self._margins()
        self._text("Select World", self.width / 2, 17, size=22,
                   color=ModernTheme.ACCENT if modern else self.WHITE, anchor_x="center")
        subtitle = "Modern interface" if modern else "Minecraft interface"
        self._text(subtitle, self.width / 2, 46, size=9,
                   color=ModernTheme.MUTED if modern else self.MUTED, anchor_x="center")
        list_height = self.visible_rows * 58 + 4
        self._rect((margin - 4, 66, self.width - margin * 2 + 8, list_height),
                   ModernTheme.PANEL if modern else self.CLASSIC_PANEL, layer=2)

        if not self.worlds:
            self._text("No worlds yet", self.width / 2, 100,
                       size=12, color=ModernTheme.MUTED if modern else self.MUTED,
                       anchor_x="center")
            self._text("Create New World to begin.", self.width / 2, 122,
                       size=10, color=ModernTheme.MUTED if modern else self.MUTED,
                       anchor_x="center")
        for index in range(self.visible_rows):
            world_index = self.scroll + index
            if world_index >= len(self.worlds):
                break
            entry = self.worlds[world_index]
            box = self._row_box(index)
            selected = entry == self.selected
            hovered = self._inside(self.mouse_position, box)
            if modern:
                color = (31, 65, 91, 255) if selected else (
                    ModernTheme.BUTTON_HOVER if hovered else ModernTheme.BUTTON)
            else:
                color = self.CLASSIC_SELECTED if selected else (
                    self.CLASSIC_HOVER if hovered else self.CLASSIC_BUTTON)
            self._rect(box, color, layer=10)
            self._text(entry.name, box[0] + 12, box[1] + 6, size=13,
                       color=ModernTheme.TEXT if modern else self.WHITE)
            status = "Saved world" if entry.has_save else f"New world | Seed {entry.seed}"
            if self.width < 560:
                status = "Saved" if entry.has_save else "New"
            elif entry.last_played and entry.has_save:
                status += " | " + time.strftime("%Y-%m-%d", time.localtime(entry.last_played))
            self._text(status, box[0] + 12, box[1] + 28, size=9,
                       color=ModernTheme.MUTED if modern else self.MUTED)
            if self.width >= 560:
                self._text(entry.folder, box[0] + box[2] - 12, box[1] + 28, size=9,
                           color=ModernTheme.MUTED if modern else self.MUTED, anchor_x="right")

        if self.error:
            self._text(self.error, self.width / 2, self.height - 76, size=10,
                       color=(255, 105, 112, 255), anchor_x="center")
        boxes = self._button_boxes()
        compact = self.width < 560
        self._draw_button("Play" if compact else "Play Selected World",
                          boxes["play"], self.selected is not None)
        self._draw_button("New World" if compact else "Create New World", boxes["create"])
        self._draw_button("Back", boxes["back"])


__all__ = ["WorldMenu"]
