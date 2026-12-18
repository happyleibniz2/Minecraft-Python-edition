"""A 27-slot storage container. Its backing slots belong to the world block."""

from types import SimpleNamespace

from game.GUI.ModalWindow import ModalWindow
from game.SlotMechanics import is_empty


class Chest:
    GRID_SLOTS=range(27)
    HOTBAR_OFFSET=100
    RESULT_SLOT=None
    can_craft=False

    def __init__(self,player,block,scene):
        self.scene=scene; self.position=block.p; self.playerInventory=player.inventory
        state=scene.cubes.block_states.setdefault(block.p,{})
        self.grid=state.setdefault('chest_items',{})
        for i in self.GRID_SLOTS: self.grid.setdefault(i,['',0])
        self.window=win=ModalWindow(scene); win.slot_owner=self
        win.setWindow(SimpleNamespace(width=338,height=308)); win.draw_background=self.background
        for i in self.GRID_SLOTS: win.cellPositions[i]=[(8+36*(i%9),25+36*(i//9)),None]
        for i in range(36):
            y=264 if i<9 else 150+36*((i-9)//9)
            win.cellPositions[self.HOTBAR_OFFSET+i]=[(8+36*(i%9),y),None]
        win.clickEvent=self.click; win.closeEvent=self.close; win.updateFunctions.append(self.draw); win.show()

    @property
    def draggingItem(self): return self.playerInventory.draggingItem

    @draggingItem.setter
    def draggingItem(self,stack): self.playerInventory.draggingItem=stack

    def _resolve(self,cell):
        return (self.playerInventory.inventory,cell-self.HOTBAR_OFFSET) if cell>=self.HOTBAR_OFFSET else (self.grid,cell)

    def click(self,buttons,cell):
        self.playerInventory.click_slot(*self._resolve(cell),buttons)

    def close(self):
        if not is_empty(self.draggingItem):
            self.playerInventory.pending_returns.append(self.draggingItem); self.draggingItem=[]
            self.playerInventory.reclaim_items()

    def background(self,left,bottom):
        r=self.scene.gui.renderer; top=bottom+self.window.window.height
        r.rect(left,bottom,338,308,color=(38,42,49,250),layer=40)
        r.text('Chest',left+8,top-16,size=11,layer=44); r.text('Inventory',left+8,top-143,size=10,layer=44)
        for ((x,y),_) in self.window.cellPositions.values():
            r.rect(left+x,top-y-32,32,32,color=(84,91,99,255),layer=42)

    def draw(self,win,mouse):
        s=self.scene; left=(s.WIDTH-win.width)//2; top=(s.HEIGHT+win.height)//2
        def item(stack,x,y,layer):
            if is_empty(stack): return
            image=s.inventory_textures.get(stack[0]) or s.inventory_textures.get('debug')
            s.gui.renderer.image(image,x,y,26,26,layer=layer)
            if stack[1]>1: s.gui.renderer.text(str(stack[1]),x+24,y+1,size=9,anchor_x='right',layer=layer+1)
        for cell,((x,y),_) in self.window.cellPositions.items():
            store,i=self._resolve(cell); item(store[i],left+x+3,top-y-30,50)
        item(self.draggingItem,mouse[0]-12,s.HEIGHT-mouse[1]-12,70)
