"""Forge-inspired startup and mod-loading progress screen.

State and draw-queueing are independent of windows, images and audio, making the
screen usable by both the real launcher and the strict headless tests.
"""

from collections import deque

from game.GUI.modern import ModernCanvas, ModernTheme


class StartupProgress:
    """Monotonic startup progress with a short mod-loading activity log."""

    def __init__(self):
        self.fraction = 0.0
        self.stage = "Starting"
        self.detail = "Preparing the game..."
        self.activity = deque(maxlen=5)

    def update(self, fraction, stage=None, detail=None, activity=None):
        self.fraction = max(self.fraction, min(1.0, max(0.0, float(fraction))))
        if stage is not None:
            self.stage = str(stage)
        if detail is not None:
            self.detail = str(detail)
        if activity:
            self.activity.append(str(activity))
        return self.fraction

    def complete(self, detail="Loading complete"):
        self.update(1.0, "Ready", detail)


class StartupScreen:
    """Draw the logo, overall progress bar and current mod lifecycle phase."""

    BACKGROUND = (8, 12, 20, 255)
    BAR_BACKGROUND = (24, 29, 38, 255)
    BAR_BORDER = (105, 112, 124, 255)

    def __init__(self, scene, progress=None):
        self.scene = scene
        self.progress = progress or StartupProgress()
        self.renderer = scene.gui.renderer
        self.canvas = ModernCanvas(scene, self.renderer)

    def draw(self, logo=None):
        width = max(320, int(self.scene.WIDTH))
        height = max(240, int(self.scene.HEIGHT))
        progress = self.progress
        self.canvas.rect(0, 0, width, height, self.BACKGROUND, layer=0)

        center_x = width / 2
        content_width = min(560, width - 64)
        content_x = center_x - content_width / 2
        logo_bottom = 94.0
        if logo is not None:
            logo_top = 30.0
            max_logo_height = max(36, height - logo_top - 146)
            height_ratio = max_logo_height / max(1, logo.height)
            logo_width = min(360, content_width, logo.width * height_ratio)
            ratio = logo_width / max(1, logo.width)
            logo_height = max(1, round(logo.height * ratio))
            self.renderer.image(
                logo, center_x - logo_width / 2,
                height - logo_top - logo_height,
                width=logo_width, height=logo_height, layer=10,
            )
            logo_bottom = logo_top + logo_height
        else:
            self.canvas.text(
                "Minecraft Python Edition", center_x, 48, size=24,
                color=ModernTheme.TEXT, anchor_x="center", layer=10,
            )

        bar_y = min(height - 104, logo_bottom + 42)
        self.canvas.text(
            progress.stage, center_x, bar_y - 27, size=15,
            color=ModernTheme.TEXT, anchor_x="center", layer=20,
        )
        self.canvas.rect(
            content_x - 2, bar_y - 2, content_width + 4, 20,
            self.BAR_BORDER, layer=10,
        )
        self.canvas.rect(
            content_x, bar_y, content_width, 16, self.BAR_BACKGROUND, layer=11,
        )
        self.canvas.rect(
            content_x, bar_y, content_width * progress.fraction, 16,
            ModernTheme.ACCENT, layer=12,
        )
        self.canvas.text(
            f"{round(progress.fraction * 100):d}%", content_x + content_width,
            bar_y + 23, size=10, color=ModernTheme.MUTED,
            anchor_x="right", layer=20,
        )
        self.canvas.text(
            progress.detail, content_x, bar_y + 23, size=10,
            color=ModernTheme.MUTED, layer=20,
        )
        for index, activity in enumerate(reversed(progress.activity)):
            self.canvas.text(
                activity, content_x, bar_y + 48 + index * 16, size=9,
                color=ModernTheme.MUTED, layer=20,
            )


__all__ = ["StartupProgress", "StartupScreen"]
