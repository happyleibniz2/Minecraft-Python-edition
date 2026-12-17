"""Modal inventory surface backed by the native pyglet GUI renderer."""

import pyglet
pyglet.options["shadow_window"] = False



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
        self.slot_owner = None
        self._pressed = None
        self._dragged = set()
        self._overlay_press = None
        self._overlay_consumed = False
        self.generation = 0

    def setWindow(self, win):
        self.window = win

    @staticmethod
    def cell_bounds(position):
        """Return the full 36px slot rectangle in top-left coordinates.

        Items occupy the inner 32px. Including the two-pixel border on every
        side makes the whole visible slot clickable, not just its center.
        """
        if len(position) > 2:
            return position[0], position[1], position[2], position[3]
        return position[0] - 2, position[1] - 2, 36, 36

    def cell_at(self, mouse_pos):
        """Return the slot under a top-left-origin mouse position."""
        if self.window is None:
            return None
        origin_x = self.gl.WIDTH // 2 - self.window.width // 2
        origin_y = self.gl.HEIGHT // 2 - self.window.height // 2
        for cell, (position, _stack) in self.cellPositions.items():
            x, y, w, h = self.cell_bounds(position)
            x += origin_x
            y += origin_y
            if x <= mouse_pos[0] <= x + w and y <= mouse_pos[1] <= y + h:
                return cell
        return None

    def destroyWindow(self):
        self.gl.allowEvents.update({
            "keyboardAndMouse": True, "grabMouse": True,
            "movePlayer": True, "showCrosshair": True,
        })
        if self.drawWindow in self.gl.updateEvents:
            self.gl.updateEvents.remove(self.drawWindow)
        self.visible = False
        self.gl.active_modal = None
        if self.closeEvent:
            self.closeEvent()

    def handle_gesture(self, buttons, cell):
        loader = getattr(self.gl, 'mod_loader', None)
        if not (loader and self.slot_owner and loader.events.listeners.get('slot_drag')):
            self.clickWait += 1
            if self.clickWait >= 25:
                self.clickWait = 1
                self.lastClickCall = []
            if cell is not None and any(buttons) and self.clickEvent and self.lastClickCall != [buttons, cell]:
                self.clickEvent(buttons, cell)
                self.lastClickCall = [buttons, cell]
            return
        pressed = tuple(buttons) if any(buttons) else None
        if pressed != self._pressed:
            self._pressed = pressed
            self._dragged.clear()
        if pressed and self.clickEvent and cell is not None and cell not in self._dragged:
            if not self._dragged or not any(loader.post('slot_drag', modal=self, cell=cell, buttons=pressed)):
                self.clickEvent(buttons, cell)
            self._dragged.add(cell)

    def drawWindow(self):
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
        hovered_cell = self.cell_at(mp)
        self.handle_pointer(click, mp, hovered_cell)
        if hovered_cell is not None:
            position = self.cellPositions[hovered_cell][0]
            cell_x, cell_y, w, h = self.cell_bounds(position)
            x, y = origin_x + cell_x, origin_y + cell_y
            self.gl.gui.renderer.image(
                hover, x, self.gl.HEIGHT - y - h, width=w, height=h, layer=45,
            )
        for callback in tuple(self.updateFunctions):
            callback(win, mp)
        loader = getattr(self.gl,'mod_loader',None)
        if loader: loader.post('render_container',modal=self)

    def handle_pointer(self,buttons,pos,cell):
        press = tuple(buttons) if any(buttons) else None
        if press != self._overlay_press:
            self._overlay_press = press
            loader = getattr(self.gl,'mod_loader',None)
            self._overlay_consumed = bool(press and loader and any(loader.post(
                'container_click',modal=self,pos=pos,buttons=press)))
        if not self._overlay_consumed: self.handle_gesture(buttons,cell)

    def handle_key(self,symbol,modifiers):
        loader = getattr(self.gl,'mod_loader',None)
        if loader and any(loader.post('container_key',modal=self,symbol=symbol,modifiers=modifiers)): return
        if symbol==65307: self.destroyWindow()  # Escape, including on the opening frame

    def show(self):
        if self.visible:
            return
        self._dragged.clear()
        self._pressed = None
        self._overlay_press = None; self._overlay_consumed = False
        self.gl.active_modal = self
        self.generation += 1
        self.gl.updateEvents.append(self.drawWindow)
        self.windowId = len(self.gl.updateEvents) - 1
        self.visible = True
