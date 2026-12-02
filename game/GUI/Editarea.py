"""Focusable text field using pyglet key symbols and batched labels."""

import pyglet
pyglet.options["shadow_window"] = False

from pyglet.window import key


class Editarea:
    MAX_LENGTH = 27

    def __init__(self, gl, text, x, y):
        self.text = ""
        self.hintText = text
        self.x = x
        self.y = y
        self.gl = gl
        self.event = None
        self.focused = False
        self.curFade = [1, True]
        self.bg = gl.gui.GUI_TEXTURES["edit_bg"]

    def update(self, mp, mc, keys):
        hovered = (self.x < mp[0] < self.x + self.bg.width
                   and self.y < mp[1] < self.y + self.bg.height)
        if mc == 1:
            self.focused = hovered
        if self.focused:
            host = getattr(self.gl, "host", None)
            shift = bool(host and (host.key_down(key.LSHIFT) or host.key_down(key.RSHIFT)))
            for symbol in keys:
                if symbol == key.BACKSPACE:
                    self.text = self.text[:-1]
                elif symbol in (key.ENTER, key.ESCAPE):
                    self.focused = False
                    if self.event:
                        self.event(self.text)
                elif 32 <= symbol <= 126 and len(self.text) < self.MAX_LENGTH:
                    self.text += chr(symbol).upper() if shift else chr(symbol)

        screen_y = self.gl.HEIGHT - self.y - self.bg.height
        self.gl.gui.renderer.image(self.bg, self.x, screen_y, layer=10)
        baseline = screen_y + self.bg.height / 2 - 7
        if self.text:
            self.gl.gui.renderer.text(self.text, self.x + 10, baseline, size=12, layer=20)
        elif not self.focused:
            self.gl.gui.renderer.text(
                self.hintText, self.x + 10, baseline, size=12,
                color=self.gl.gui.renderer.style.hint_color, layer=20, shadow=False,
            )
        if self.focused:
            self.curFade[0] += -0.1 if self.curFade[1] else 0.2
            if self.curFade[0] > 1:
                self.curFade[:] = [1, True]
            elif self.curFade[0] < 0:
                self.curFade[:] = [0, False]
            cursor_x = self.x + 12 + self.gl.gui.renderer.measure_text(self.text, 12)
            self.gl.gui.renderer.text(
                "_", cursor_x, baseline, size=12, opacity=self.curFade[0], layer=21,
            )

    def setEvent(self, event):
        self.event = event
