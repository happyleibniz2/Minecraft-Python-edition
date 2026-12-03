"""Modal inventory surface backed by the native pyglet GUI renderer."""

import pyglet
pyglet.options["shadow_window"] = False

from pyglet.window import key


class ModalWindow:
    def __init__(self, gl):
        self.gl = gl
        self.cellPositions = {}
        self.updateFunctions = []
        self.clickEvent = None
        self.lastClickCall = []
        self.clickWait = 1
        self.windowId = 0
        self.window = None
        self.closeEvent = None
        self.visible = False

    def setWindow(self, win):
        self.window = win

    def destroyWindow(self):
        self.gl.allowEvents.update({
            "keyboardAndMouse": True, "grabMouse": True,
            "movePlayer": True, "showCrosshair": True,
        })
        if self.drawWindow in self.gl.updateEvents:
            self.gl.updateEvents.remove(self.drawWindow)
        self.visible = False
        if self.closeEvent:
            self.closeEvent()

    def drawWindow(self):
        self.clickWait += 1
        if self.clickWait == 25:
            self.clickWait = 1
            self.lastClickCall = []
        self.gl.allowEvents.update({
            "keyboardAndMouse": False, "grabMouse": False,
            "movePlayer": False, "showCrosshair": False,
        })
        win = self.window
        origin_x = self.gl.WIDTH // 2 - win.width // 2
        origin_y = self.gl.HEIGHT // 2 - win.height // 2
        style_manager = getattr(self.gl, "visual_style_manager", None)
        if style_manager is None or not style_manager.draw_modal_panel(win, origin_x, origin_y):
            self.gl.gui.renderer.image(win, origin_x, origin_y, layer=40)

        host = getattr(self.gl, "host", None)
        mp = host.mouse_pos if host else (0, 0)
        click = host.mouse_buttons if host else (False, False, False)
        hover = self.gl.gui.GUI_TEXTURES["selected"]
        for cell, (position, _stack) in self.cellPositions.items():
            w, h = (position[2], position[3]) if len(position) > 2 else (32, 32)
            x, y = origin_x + position[0], origin_y + position[1]
            if x < mp[0] < x + w and y < mp[1] < y + h:
                if any(click) and self.clickEvent and self.lastClickCall != [click, cell]:
                    self.clickEvent(click, cell)
                    self.lastClickCall = [click, cell]
                self.gl.gui.renderer.image(
                    hover, x, self.gl.HEIGHT - y - h, width=w, height=h, layer=45,
                )
        for callback in tuple(self.updateFunctions):
            callback(win, mp)
        if host and host.key_down(key.ESCAPE):
            self.destroyWindow()

    def show(self):
        if self.visible:
            return
        self.gl.updateEvents.append(self.drawWindow)
        self.windowId = len(self.gl.updateEvents) - 1
        self.visible = True
