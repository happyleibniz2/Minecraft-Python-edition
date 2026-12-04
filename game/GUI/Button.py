"""Pyglet 2.x push button. Coordinates retain the game's top-left origin."""

from game.GUI.modern import ModernButton


class Button:
    def __init__(self, gl, text, x, y, text_x=None, button=None, button_hovered=None):
        self.text = text
        self.x = x
        self.y = y
        self.gl = gl
        self.event = None
        self.text_x = text_x
        self.button_hovered = button_hovered
        self.button_ = button
        self.button = button or gl.gui.GUI_TEXTURES["button_bg"]
        self.button_h = button_hovered or gl.gui.GUI_TEXTURES["button_bg_hover"]
        self._modern_button = ModernButton(
            text, self.x, self.y, self.button.width, self.button.height,
            callback=self._activate_modern,
        )

    def _activate_modern(self):
        # Modern UI feedback is visual only; it never touches an audio driver.
        if self.event:
            self.event()

    def setEvent(self, event):
        self.event = event

    def update(self, mp, mc):
        if getattr(self.gl.gui, "modern", False):
            button = self._modern_button
            button.text = self.text
            button.x = self.x
            button.y = self.y
            button.width = self.button.width
            button.height = self.button.height
            button.update(self.gl.gui.frame_dt, mp, mc, self.gl.gui.particles)
            button.draw(
                self.gl.gui.modern_canvas,
                alpha=self.gl.gui.transition.alpha,
                offset_y=self.gl.gui.transition.offset,
            )
            return
        hovered = (self.x < mp[0] < self.x + self.button.width
                   and self.y < mp[1] < self.y + self.button.height)
        image = self.button_h if hovered else (self.button_ or self.gl.gui.GUI_TEXTURES["button_bg"])
        if hovered and mc == 1:
            self.gl.sound.playGuiSound("click")
            if self.event:
                self.event()
        screen_y = self.gl.HEIGHT - self.y - image.height
        self.gl.gui.renderer.image(image, self.x, screen_y, layer=10)
        text_x = self.text_x if self.text_x is not None else self.x + image.width / 2
        self.gl.gui.renderer.text(
            self.text, text_x, screen_y + image.height / 2 - 7,
            size=12, anchor_x="center", layer=20,
        )
