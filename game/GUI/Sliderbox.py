"""Mouse-driven pyglet 2.x slider widget."""


class Sliderbox:
    def __init__(self, gl, text, maxval, x, y):
        self.text = text
        self.maxval = maxval
        self.x = x
        self.y = y
        self.gl = gl
        self.event = None
        self.val = 100
        self.lastButtonClicked = False
        self.bg = gl.gui.GUI_TEXTURES["edit_bg"]
        self.slider = gl.gui.GUI_TEXTURES["slider"]

    def setEvent(self, event):
        self.event = event

    def update(self, mp):
        host = getattr(self.gl, "host", None)
        left_down = bool(host is not None and host.mouse_buttons[0])
        hovered = (self.x < mp[0] < self.x + self.bg.width
                   and self.y < mp[1] < self.y + self.bg.height)
        if hovered and left_down:
            ratio = max(0.0, min(1.0, (mp[0] - self.x) / self.bg.width))
            self.val = round(ratio * self.maxval)
            self.lastButtonClicked = True
        if self.lastButtonClicked and not left_down:
            self.gl.sound.playGuiSound("click")
            if self.event:
                self.event(self.val)
            self.lastButtonClicked = False

        travel = max(0, self.bg.width - self.slider.width)
        slider_x = self.x + travel * self.val / self.maxval
        screen_y = self.gl.HEIGHT - self.y - self.bg.height
        self.gl.gui.renderer.image(self.bg, self.x, screen_y, layer=10)
        self.gl.gui.renderer.image(self.slider, slider_x, screen_y, layer=11)
        self.gl.gui.renderer.text(
            self.text, self.x, screen_y + self.bg.height + 15, size=12, layer=20,
        )
