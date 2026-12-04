"""Procedural, headless-testable mod browser and information panel."""

import textwrap

from game.GUI.animation import ScreenTransition, UIParticlePool
from game.GUI.modern import ModernCanvas, ToggleSwitch


class ModMenu:
    """Scrollable mod list with dependency, conflict, and permission details.

    Coordinates use the game's top-left mouse convention. Rendering is translated
    to the renderer's bottom-left origin and uses only rectangles and text.
    """

    BACKGROUND = (8, 12, 24, 255)
    PANEL = (18, 26, 43, 245)
    PANEL_HOVER = (30, 45, 70, 255)
    PANEL_SELECTED = (31, 65, 91, 255)
    ACCENT = (77, 211, 190, 255)
    TEXT = (232, 240, 248, 255)
    MUTED = (151, 166, 185, 255)
    WARNING = (255, 178, 92, 255)
    ERROR = (255, 105, 112, 255)
    DISABLED = (103, 113, 130, 255)

    def __init__(self, scene, manager, on_back=None):
        self.scene = scene
        self.manager = manager
        self.on_back = on_back
        self.renderer = scene.gui.renderer
        self.canvas = ModernCanvas(scene, self.renderer)
        self.transition = ScreenTransition()
        self.particles = UIParticlePool(capacity=96)
        self.selected_id = None
        self.scroll = 0
        self.mods = []
        self._toggle_switches = {}
        self._permission_hitboxes = {}
        self._lazy_hitbox = None
        self.refresh()

    def show(self):
        self.refresh()
        self.transition.enter()

    @property
    def width(self):
        return max(320, int(self.scene.WIDTH))

    @property
    def height(self):
        return max(240, int(self.scene.HEIGHT))

    def refresh(self):
        self.mods = list(self.manager.list_mods())
        ids = {record.info.mod_id for record in self.mods}
        for record in self.mods:
            mod_id = record.info.mod_id
            switch = self._toggle_switches.get(mod_id)
            if switch is None:
                switch = ToggleSwitch(0, 0, record.enabled)
                self._toggle_switches[mod_id] = switch
            elif switch.value != record.enabled:
                switch.set_value(record.enabled)
        for mod_id in list(self._toggle_switches):
            if mod_id not in ids:
                self._toggle_switches.pop(mod_id, None)
        if self.selected_id not in ids:
            self.selected_id = next(iter(sorted(ids)), None)
        maximum = max(0, len(self.mods) - self.visible_rows)
        self.scroll = max(0, min(maximum, int(self.scroll)))

    @property
    def visible_rows(self):
        return max(1, (self.height - 154) // 62)

    def _layout(self):
        margin = max(12, min(32, self.width // 32))
        list_width = max(180, min(410, int(self.width * 0.43)))
        return margin, list_width

    def _rect(self, x, y, width, height, color, layer=10):
        return self.canvas.rect(
            x, y + self.transition.offset, width, height,
            color=color, layer=layer, alpha=self.transition.alpha,
        )

    def _text(self, text, x, y, size=12, color=None, layer=30, anchor_x="left"):
        return self.canvas.text(
            str(text), x, y + self.transition.offset, size=size,
            color=tuple(color or self.TEXT), anchor_x=anchor_x,
            layer=layer, alpha=self.transition.alpha,
        )

    @staticmethod
    def _inside(point, box):
        if box is None:
            return False
        x, y, width, height = box
        return x <= point[0] <= x + width and y <= point[1] <= y + height

    @staticmethod
    def _shorten(value, length):
        value = " ".join(str(value).split())
        return value if len(value) <= length else value[:max(1, length - 3)] + "..."

    def _row_box(self, index):
        margin, _list_width = self._layout()
        return margin, 78 + index * 62, max(180, min(410, int(self.width * 0.43))), 56

    def _toggle_box(self, index):
        x, y, width, _height = self._row_box(index)
        return x + width - 52, y + 18, 38, 20

    def _back_box(self):
        margin, _list_width = self._layout()
        return margin, self.height - 51, 110, 34

    def update(self, dt, mouse_position, mouse_click):
        """Apply one frame of normalized mouse input; no event loop is created."""
        self.transition.update(dt)
        self.particles.update(dt)
        if mouse_click == 4:
            self.scroll = max(0, self.scroll - 1)
        elif mouse_click == 5:
            self.scroll = min(max(0, len(self.mods) - self.visible_rows), self.scroll + 1)
        if mouse_click != 1:
            return None
        if self._inside(mouse_position, self._back_box()):
            if self.on_back is not None:
                self.on_back()
            return "back"
        if self._lazy_hitbox and self._inside(mouse_position, self._lazy_hitbox):
            if self.selected_id:
                self.manager.request(self.selected_id)
                self.refresh()
            return "load"
        for permission, box in list(self._permission_hitboxes.items()):
            if self._inside(mouse_position, box):
                if self.selected_id:
                    granted = permission in self.manager.granted_permissions(self.selected_id)
                    self.manager.set_permission(self.selected_id, permission, not granted)
                    self.refresh()
                return "permission"
        for visible_index in range(self.visible_rows):
            mod_index = self.scroll + visible_index
            if mod_index >= len(self.mods):
                break
            record = self.mods[mod_index]
            mod_id = record.info.mod_id
            toggle_box = self._toggle_box(visible_index)
            switch = self._toggle_switches[mod_id]
            switch.x, switch.y, switch.width, switch.height = toggle_box
            if switch.update(dt, mouse_position, mouse_click, self.particles):
                self.selected_id = mod_id
                self.manager.set_enabled(mod_id, switch.value)
                self.refresh()
                return "toggle"
            if self._inside(mouse_position, self._row_box(visible_index)):
                self.selected_id = mod_id
                return "select"
        return None

    def draw(self):
        self._rect(0, 0, self.width, self.height, self.BACKGROUND, layer=0)
        margin, list_width = self._layout()
        details_x = margin * 2 + list_width
        details_width = max(120, self.width - details_x - margin)
        self._text("MODS", margin, 18, size=25, color=self.ACCENT)
        self._text(
            f"{len(self.mods)} installed | wheel to scroll", margin, 51,
            size=11, color=self.MUTED,
        )
        self._rect(margin, 72, list_width, self.height - 133, self.PANEL, layer=5)
        self._rect(details_x, 72, details_width, self.height - 133, self.PANEL, layer=5)
        self._permission_hitboxes = {}
        self._lazy_hitbox = None

        for visible_index in range(self.visible_rows):
            mod_index = self.scroll + visible_index
            if mod_index >= len(self.mods):
                break
            self._draw_entry(self.mods[mod_index], visible_index)
        self._draw_details(details_x, details_width)

        back = self._back_box()
        self._rect(*back, self.PANEL_HOVER, layer=20)
        self._text("Back", back[0] + back[2] / 2, back[1] + 10,
                   size=12, anchor_x="center")
        self.particles.draw(self.renderer, self.height)

    def _draw_entry(self, record, visible_index):
        info = record.info
        box = self._row_box(visible_index)
        selected = info.mod_id == self.selected_id
        self._rect(*box, self.PANEL_SELECTED if selected else self.PANEL_HOVER, layer=10)
        self._text(self._shorten(info.name, 28), box[0] + 10, box[1] + 3,
                   size=12, color=self.TEXT)
        self._text(
            self._shorten(f"v{info.version} | {info.author}", 34),
            box[0] + 10, box[1] + 17, size=9, color=self.MUTED,
        )
        self._text(self._shorten(info.description, 39), box[0] + 10, box[1] + 29,
                   size=8, color=self.MUTED)
        status = "Disabled" if not record.enabled else record.status.replace("_", " ").title()
        status_color = self.DISABLED if not record.enabled else (
            self.ERROR if record.status in ("failed", "invalid", "quarantined")
            else self.ACCENT
        )
        self._text(status, box[0] + 10, box[1] + 42, size=8, color=status_color)

        toggle = self._toggle_box(visible_index)
        switch = self._toggle_switches[info.mod_id]
        switch.x, switch.y, switch.width, switch.height = toggle
        switch.draw(self.canvas, alpha=self.transition.alpha,
                    offset_y=self.transition.offset)

    def _draw_details(self, x, width):
        if not self.selected_id:
            self._text("No mods installed", x + 16, 92, size=13, color=self.MUTED)
            return
        record = self.manager.get_record(self.selected_id)
        info = record.info
        left = x + 16
        usable = max(20, int(width / 7))
        y = 86
        self._text(self._shorten(info.name, usable), left, y, size=19, color=self.ACCENT)
        y += 29
        self._text(
            self._shorten(f"Version {info.version} | Author: {info.author}", usable + 8),
            left, y, size=10, color=self.MUTED,
        )
        y += 21
        self._text(f"Status: {record.status.replace('_', ' ').title()}", left, y,
                   size=11, color=self.TEXT)
        y += 23
        for line in textwrap.wrap(info.description, width=usable + 5)[:3]:
            self._text(line, left, y, size=10, color=self.MUTED)
            y += 15
        if record.error:
            y += 4
            for line in textwrap.wrap("Warning: " + record.error, width=usable + 5)[:2]:
                self._text(line, left, y, size=9, color=self.ERROR)
                y += 14

        y += 5
        documentation = info.documentation or "No documentation link supplied"
        self._text(self._shorten("Docs: " + documentation, usable + 8),
                   left, y, size=9, color=self.ACCENT if info.documentation else self.MUTED)
        y += 22
        self._text("Dependency tree", left, y, size=11, color=self.TEXT)
        y += 17
        for node in self.manager.dependency_tree(self.selected_id)[:5]:
            prefix = "  " * node.depth + ("+- " if node.depth else "")
            cycle = " (cycle)" if node.cycle else ""
            self._text(self._shorten(f"{prefix}{node.mod_id} [{node.status}]{cycle}", usable + 8),
                       left, y, size=9, color=self.MUTED)
            y += 14
        warnings = self.manager.conflict_warnings(self.selected_id)
        for warning in warnings[:2]:
            self._text(self._shorten("Conflict: " + warning, usable + 8),
                       left, y, size=9, color=self.WARNING)
            y += 14

        y += 4
        metrics = record.performance
        self._text(
            f"CPU avg {metrics['average_ms']:.2f} ms | max {metrics['maximum_ms']:.2f} ms | calls {metrics['calls']}",
            left, y, size=9, color=self.MUTED,
        )
        y += 20
        requested = [item for item in info.permissions if item not in ("registry", "events", "assets")]
        if requested:
            self._text("Permissions (click to grant/revoke)", left, y, size=10, color=self.TEXT)
            y += 16
            granted = self.manager.granted_permissions(self.selected_id)
            for permission in requested[:3]:
                box = (left - 4, y - 3, max(80, width - 28), 17)
                self._permission_hitboxes[permission] = box
                state = "granted" if permission in granted else "approval required"
                self._text(self._shorten(f"{permission}: {state}", usable + 5),
                           left, y, size=9,
                           color=self.ACCENT if permission in granted else self.WARNING)
                y += 17
        if info.lazy and self.selected_id not in self.manager.loader.loaded_mods:
            box = (left, min(self.height - 91, y + 3), 104, 27)
            self._lazy_hitbox = box
            self._rect(*box, self.PANEL_SELECTED, layer=20)
            self._text("Load now", left + 52, box[1] + 7, size=10, anchor_x="center")


__all__ = ["ModMenu"]
