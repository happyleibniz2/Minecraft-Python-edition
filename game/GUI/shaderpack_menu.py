"""Procedural, headless-testable shaderpack selection screen.

The engine's answer to Iris's shader menu: it lists every shaderpack found in
the (freeze-aware) ``shaderpacks`` folder, labels each with its detected
format — ``native`` (a ``shaderpack.json`` manifest) or ``OptiFine / Iris``
(the Modrinth ``shaders/`` layout) — and lets the player activate one. The
choice is persisted through ``settings.SHADERPACK`` and consumed by the iris
terrain-pass integration on the next frame.

Coordinates use the game's top-left mouse convention; :class:`ModernCanvas`
translates to the renderer's bottom-left origin. Rendering uses only
rectangles and text, so it is safe under the strict zero-window suite.
"""

import settings

from game import runtime_paths, shaderpacks
from game.GUI.modern import ModernCanvas, ModernTheme


class ShaderpackMenu:
    """Scrollable list of shaderpacks with click-to-activate selection."""

    ROW_HEIGHT = 58

    def __init__(self, scene, on_back=None):
        self.scene = scene
        self.on_back = on_back
        self.renderer = scene.gui.renderer
        self.canvas = ModernCanvas(scene, self.renderer)
        self.scroll = 0
        self.selected = settings.SHADERPACK
        self.refresh()

    @property
    def width(self):
        return max(320, int(self.scene.WIDTH))

    @property
    def height(self):
        return max(240, int(self.scene.HEIGHT))

    def refresh(self):
        """Re-scan the shaderpacks folder and keep the selection valid."""
        self.packs = shaderpacks.discover(runtime_paths.shaderpacks_dir())
        names = {pack.name for pack in self.packs}
        if self.selected not in names:
            self.selected = None
        self.scroll = max(0, min(self.scroll,
                                 max(0, len(self.packs) - self.visible_rows)))

    @property
    def visible_rows(self):
        return max(1, (self.height - 150) // self.ROW_HEIGHT)

    def _margin(self):
        return max(16, min(40, self.width // 24))

    def _row_box(self, index):
        margin = self._margin()
        return (margin, 92 + index * self.ROW_HEIGHT,
                self.width - 2 * margin, self.ROW_HEIGHT - 8)

    def back_box(self):
        return (self.width // 2 - 60, self.height - 54, 120, 34)

    @staticmethod
    def _inside(point, box):
        if box is None:
            return False
        x, y, width, height = box
        return x <= point[0] <= x + width and y <= point[1] <= y + height

    def update(self, dt, mouse_position, mouse_click):
        """Apply one frame of normalized mouse input; returns an event name."""
        if mouse_click == 4:
            self.scroll = max(0, self.scroll - 1)
        elif mouse_click == 5:
            self.scroll = min(max(0, len(self.packs) - self.visible_rows),
                              self.scroll + 1)
        if mouse_click != 1:
            return None
        if self._inside(mouse_position, self.back_box()):
            if self.on_back is not None:
                self.on_back()
            return "back"
        for index in range(self.visible_rows):
            position = self.scroll + index
            if position >= len(self.packs):
                break
            pack = self.packs[position]
            if self._inside(mouse_position, self._row_box(index)):
                # Clicking the active pack clears it (back to the default
                # terrain shader); clicking any other activates it.
                settings.set_shaderpack(
                    None if pack.name == self.selected else pack.name)
                self.selected = settings.SHADERPACK
                return "select"
        return None

    def draw(self):
        self.canvas.rect(0, 0, self.width, self.height,
                         color=ModernTheme.BACKGROUND, layer=0)
        margin = self._margin()
        self.canvas.text("Shader Packs", margin, 22, size=22,
                         color=ModernTheme.ACCENT, layer=10)
        self.canvas.text(
            f"{len(self.packs)} pack(s) — click to activate, click the active "
            f"pack to disable, wheel to scroll",
            margin, 54, size=11, color=ModernTheme.MUTED, layer=10)
        for index in range(self.visible_rows):
            position = self.scroll + index
            if position >= len(self.packs):
                break
            self._draw_pack(self.packs[position], index)
        if not self.packs:
            self.canvas.text(
                "No shaderpacks found. Drop a pack folder or .zip (the"
                " Modrinth format) into the 'shaderpacks' folder beside the"
                " game.",
                margin, 110, size=12, color=ModernTheme.MUTED, layer=10)
        back = self.back_box()
        self.canvas.rect(*back, color=ModernTheme.BUTTON, layer=20)
        self.canvas.text("Back", back[0] + back[2] / 2, back[1] + 9, size=12,
                         color=ModernTheme.TEXT, anchor_x="center", layer=21)

    def _draw_pack(self, pack, index):
        box = self._row_box(index)
        active = pack.name == self.selected
        self.canvas.rect(*box, color=ModernTheme.BUTTON_HOVER if active
                         else ModernTheme.PANEL, layer=10)
        self.canvas.rect(box[0], box[1], 4, box[3],
                         color=ModernTheme.ACCENT if active else ModernTheme.DISABLED,
                         layer=11)
        self.canvas.text(pack.name, box[0] + 16, box[1] + 9, size=13,
                         color=ModernTheme.TEXT, layer=12)
        kind = "native" if pack.is_native else "OptiFine / Iris"
        detail = kind + (f"  ·  {pack.description}" if pack.description else "")
        self.canvas.text(detail, box[0] + 16, box[1] + 30, size=10,
                         color=ModernTheme.MUTED, layer=12)
        if active:
            self.canvas.text("ACTIVE", box[0] + box[2] - 64, box[1] + 9, size=11,
                             color=ModernTheme.ACCENT, layer=12)


__all__ = ["ShaderpackMenu"]