"""Inventory ingredient overlay. All focus and mouse hit tests use the same layout as drawing."""

from dataclasses import dataclass
from collections import deque

from mods.jei.recipes import Index, transfer


def label(item): return item.replace('_',' ').title()


@dataclass(frozen=True)
class Panel:
    x:int
    y:int
    w:int
    h:int
    cols:int
    rows:int

    @classmethod
    def layout(cls,modal):
        s = modal.gl; side = (s.WIDTH-modal.window.width)//2
        width = min(max(154,side-10),290,s.WIDTH-10); height = max(100,min(s.HEIGHT-12,348))
        return cls(s.WIDTH-width-5,(s.HEIGHT-height)//2,width,height,max(1,(width-12)//27),max(1,(height-104)//27))

    def hit(self,pos):
        x,y = pos[0]-self.x,pos[1]-self.y
        if not (0<=x<self.w and 0<=y<self.h): return None
        if y<24: return 'title'
        if y<48: return 'search'
        if y>=self.h-26: return 'prev' if x<self.w//2 else 'next'
        if 52<=y<52+27*self.rows and 5<=x<5+27*self.cols:
            return (int(y)-52)//27*self.cols+(int(x)-5)//27
        return 'panel'


class Browser:
    def __init__(self):
        self.index = Index(); self.session = None; self.visible = True; self.query = ''
        self.favorites = set(); self.only_favorites = False
        self.focus = None; self.page = 0; self.editing = False; self.notice = ''
        self.trail = deque(maxlen=32)
        self.scene = None

    def attach(self,scene):
        if self.scene is not scene:
            saved = getattr(getattr(scene,'worldGen',None),'_saved_mod_state',{}).get('jei',{})
            self.load(scene,saved)

    def load(self,scene,data):
        self.scene=scene; self.session=None; self.trail.clear(); self.focus=None
        values=data.get('bookmarks',[]) if isinstance(data,dict) else []
        self.favorites = {v for v in values[:1024] if isinstance(v,str) and len(v)<=256} if isinstance(values,list) else set()
        self.only_favorites=False; self.query=''

    def save(self,scene):
        self.attach(scene)
        return {'bookmarks':sorted(self.favorites)}

    def close(self):
        world=getattr(self.scene,'worldGen',None)
        if world is not None:
            world._saved_mod_state=dict(getattr(world,'_saved_mod_state',{}),jei=self.save(self.scene))
        self.session=self.scene=None

    def sync(self,modal):
        if not modal or not modal.visible or not getattr(modal,'slot_owner',None): return False
        self.attach(modal.gl)
        session = modal,modal.generation
        if self.session!=session:
            self.session=session; self.focus=None; self.page=0; self.editing=False; self.notice=''; self.trail.clear()
        self.index.refresh(modal.gl)
        return True

    def results(self):
        if self.focus:
            item,mode=self.focus
            return (self.index.outputs if mode=='recipes' else self.index.uses).get(item,())
        items = self.index.search(self.query)
        return tuple(v for v in items if v in self.favorites) if self.only_favorites else items

    def visible_rows(self,panel):
        rows = self.results(); size = 1 if self.focus else panel.rows*panel.cols
        pages = max(1,(len(rows)+size-1)//size)
        self.page %= pages
        return rows[self.page*size:(self.page+1)*size],pages

    def under_mouse(self,modal,pos):
        panel = Panel.layout(modal); hit = panel.hit(pos) if self.visible else None
        if hit is not None:
            rows,_ = self.visible_rows(panel)
            if self.focus and rows:
                recipe=rows[0]; x,y=pos[0]-panel.x-6,pos[1]-panel.y
                if 50<=y<74: return recipe.output
                if 0<=x<81 and 94<=y<94+27*((len(recipe.inputs)+2)//3):
                    i=int(y-94)//27*3+int(x)//27
                    if i<len(recipe.inputs): return recipe.inputs[i]
            elif not self.focus and isinstance(hit,int):
                if hit<len(rows): return rows[hit]
            return None
        cell = modal.cell_at(pos)
        if cell is not None:
            owner=modal.slot_owner
            store,idx = owner._resolve(cell) if hasattr(owner,'_resolve') else (owner.inventory,cell)
            stack = store.get(idx)
            if stack and stack[1]: return stack[0]
        return None

    def show(self,item,mode):
        if item:
            if self.focus!=(item,mode): self.trail.append((self.focus,self.page))
            self.visible=True; self.focus=(item,mode); self.editing=False; self.page=0; self.notice=''

    def back(self):
        self.focus,self.page=self.trail.pop() if self.trail else (None,0)
        self.notice=''

    def fill(self,modal):
        rows,_ = self.visible_rows(Panel.layout(modal))
        if self.focus and rows:
            _,self.notice = transfer(modal.gl,modal.slot_owner,rows[0])

    def key(self,modal,symbol,modifiers):
        if not self.sync(modal): return False
        if self.editing:
            if symbol in (65293,65307): self.editing=False
            elif symbol==65288: self.query=self.query[:-1]
            elif 32<=symbol<127 and len(self.query)<80:
                char=chr(symbol)
                if modifiers & 1: char={'-':'_','\\':'|','2':'@'}.get(char,char)
                self.query+=char
            self.page=0; return True
        if symbol==ord('j'):
            self.visible=not self.visible; self.focus=None; self.trail.clear(); return True
        if symbol in (ord('r'),ord('u')):
            item = self.under_mouse(modal,modal.gl.host.mouse_pos) or (self.focus[0] if self.focus else None)
            if item: self.show(item,'recipes' if symbol==ord('r') else 'uses'); return True
        if not self.visible: return False
        if symbol==ord('/'):
            self.focus=None; self.trail.clear(); self.editing=True; self.only_favorites=False; self.page=0
        elif symbol in (65307,65288) and self.focus:
            self.back()
        elif symbol in (65361,65363): self.page+=1 if symbol==65363 else -1
        elif symbol==ord('a'):
            item=self.under_mouse(modal,modal.gl.host.mouse_pos)
            if item and (item in self.favorites or len(self.favorites)<1024): self.favorites.symmetric_difference_update({item})
        elif symbol==ord('b'):
            self.only_favorites=not self.only_favorites; self.focus=None; self.trail.clear(); self.page=0
        elif symbol==65293 and self.focus: self.fill(modal)
        else: return False
        return True

    def click(self,modal,pos,buttons):
        if not self.sync(modal) or not self.visible: return False
        p=Panel.layout(modal); hit=p.hit(pos)
        if hit is None:
            self.editing=False; return False
        if hit in ('prev','next'): self.page+=1 if hit=='next' else -1
        elif self.focus:
            local_y=pos[1]-p.y
            if hit=='title': self.back()
            elif p.h-58<=local_y<p.h-27: self.fill(modal)
            elif buttons[0] or buttons[2]: self.show(self.under_mouse(modal,pos),'uses' if buttons[2] else 'recipes')
        elif hit=='search': self.editing=True
        elif isinstance(hit,int):
            item=self.under_mouse(modal,pos)
            if buttons[0] or buttons[2]: self.show(item,'uses' if buttons[2] else 'recipes')
        return True

    def scroll(self,scene,steps):
        modal=getattr(scene,'active_modal',None)
        if not self.sync(modal) or not self.visible or Panel.layout(modal).hit(scene.host.mouse_pos) is None: return False
        self.page-=steps; return True

    def draw(self,modal):
        if not self.sync(modal) or not self.visible: return
        s=modal.gl; p=Panel.layout(modal); r=s.gui.renderer
        top=s.HEIGHT-p.y; left=p.x+6; rows,pages=self.visible_rows(p)
        def line(value,y,size=9):
            # Keep long IDs inside narrow panels (hover/read via search).
            text=str(value); limit=max(12,(p.w-12)//(size*2//3+1))
            r.text(text if len(text)<=limit else text[:limit-1]+'…',left,top-y,size=size,layer=85,shadow=False)
        def icon(item,x,y):
            texture=s.inventory_textures.get(item)
            if texture is not None: r.image(texture,x,y,23,23,layer=83)
            else: r.text(item[:3],x,y+6,size=8,layer=84)
        r.rect(p.x,top-p.h,p.w,p.h,color=(26,31,42,247),layer=80)
        r.rect(p.x+3,top-46,p.w-6,21,color=(46,56,70,255),layer=81)
        if self.focus:
            item,mode=self.focus; line('‹ JEI  /  '+mode.title(),17); line(label(item),40)
            if rows:
                recipe=rows[0]; line(f'{recipe.count} × {label(recipe.output)}',68,10)
                line('Shapeless crafting',87)
                for i,ingredient in enumerate(recipe.inputs):
                    x=left+(i%3)*27; y=top-118-(i//3)*27
                    r.rect(x-1,y-1,25,25,color=(67,74,87,255),layer=82); icon(ingredient,x,y)
                y=122+27*((len(recipe.inputs)+2)//3-1)
                for ingredient in dict.fromkeys(recipe.inputs):
                    y+=15
                    if y<p.h-76: line(f'{recipe.inputs.count(ingredient)} × {label(ingredient)}',y)
                r.rect(p.x+3,top-p.h+28,p.w-6,28,color=(47,82,65,255),layer=82)
                line('Fill grid  [Enter]',p.h-37)
            else: line('No matching crafting recipes',74)
            if self.notice: line(self.notice,p.h-63)
        else:
            line('JEI · '+('Bookmarks [B]' if self.only_favorites else 'Items [B: bookmarks]'),17)
            line((self.query or ('Search' if self.editing else '/ Search'))+('▏' if self.editing else ''),40)
            for i,item in enumerate(rows):
                x=p.x+5+i%p.cols*27; y=top-77-i//p.cols*27
                r.rect(x,y,25,25,color=(79,72,48,255) if item in self.favorites else (55,62,75,255),layer=82)
                icon(item,x+1,y+1)
            if not rows: line('No matching items',73)
            hover=self.under_mouse(modal,s.host.mouse_pos)
            line(label(hover) if hover else 'R recipes · U uses · A save',p.h-32)
        line(f'‹   {self.page+1} / {pages}   ›',p.h-8)


def pre_init(api):
    browser=Browser(); api.provide_service(lambda:browser)
    api.subscribe('container_key',browser.key,capture=True)
    api.subscribe('container_click',browser.click,capture=True)
    api.subscribe('game_scroll',browser.scroll,capture=True)
    api.subscribe('render_container',browser.draw)
    api.subscribe('world_save',browser.save); api.subscribe('world_load',browser.load)
    api.subscribe('world_reset',lambda scene:browser.load(scene,{})); api.on_unload(browser.close)
