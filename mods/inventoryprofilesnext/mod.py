"""Inventory operations move real stacks; slot-local wear travels with its item."""

from copy import deepcopy
from game.Items import max_stack_size
from game.SlotMechanics import is_empty,same_item


def swap(inv,a,b):
    inv.inventory[a],inv.inventory[b]=inv.inventory[b],inv.inventory[a]
    wa=inv.durability.pop(a,None); wb=inv.durability.pop(b,None)
    if wa is not None: inv.durability[b]=wa
    if wb is not None: inv.durability[a]=wb


def sort_storage(inv,locked):
    targets=[i for i in inv.STORAGE_SLOTS if i not in locked]
    packed=[]
    for i in targets:
        stack=inv.inventory[i]
        if is_empty(stack): continue
        rest=stack[1]; wear=inv.durability.get(i); limit=max_stack_size(stack[0])
        for existing,w in packed:
            if w==wear and same_item(existing,stack):
                move=min(rest,limit-existing[1]); existing[1]+=move; rest-=move
                if rest==0: break
        while rest:
            n=min(rest,limit); new=deepcopy(stack); new[1]=n; packed.append((new,wear)); rest-=n
    if len(packed)>len(targets): return False  # invalid overstacked save; leave untouched
    packed.sort(key=lambda pair:(pair[0][0],-pair[0][1]))
    for index,i in enumerate(targets):
        stack,wear=packed[index] if index<len(packed) else (['',0],None)
        inv.inventory[i]=stack; inv.durability.pop(i,None)
        if wear is not None: inv.durability[i]=wear
    return True


class Profiles:
    def __init__(self,bindings):
        self.bindings=bindings; self.scene=None; self.locks=set(); self.pages={}; self.last=None

    def attach(self,scene):
        if self.scene is not scene:
            self.load(scene,getattr(getattr(scene,'worldGen',None),'_saved_mod_state',{}).get('inventoryprofilesnext',{}))

    def save(self,scene):
        self.attach(scene); return {'locks':sorted(self.locks),'profiles':deepcopy(self.pages)}

    def load(self,scene,data):
        self.scene=scene; self.last=None; self.pages={}
        self.locks={i for i in data.get('locks',()) if isinstance(i,int) and 0<=i<36}
        for key,row in data.get('profiles',{}).items():
            if key in ('1','2','3') and isinstance(row,list) and len(row)==9: self.pages[key]=deepcopy(row)

    def close(self):
        world=getattr(self.scene,'worldGen',None)
        if world is not None: world._saved_mod_state=dict(getattr(world,'_saved_mod_state',{}),inventoryprofilesnext=self.save(self.scene))

    def key(self,modal,symbol,modifiers):
        scene=modal.gl; self.attach(scene); inv=scene.player.inventory
        # Modified shortcuts deliberately coexist with JEI's R/U and text field.
        symbol,shift,ctrl=self.bindings.chord(symbol,modifiers)
        if not ctrl or symbol not in map(ord,'sl123'): return False
        if not is_empty(inv.draggingItem): scene.gui.showText('Put down the held stack first'); return True
        if symbol==ord('s'):
            msg='Storage sorted' if sort_storage(inv,self.locks) else 'Not enough slots'
        elif symbol==ord('l'):
            cell=self.bindings.player_slot(modal)
            if cell is None: return True
            self.locks.symmetric_difference_update({cell}); msg='Slot locked' if cell in self.locks else 'Slot unlocked'
        else:
            key=chr(symbol)
            if shift:
                self.pages[key]=[deepcopy(inv.inventory[i]) if not is_empty(inv.inventory[i]) else None for i in inv.HOTBAR_SLOTS]; msg='Saved layout '+key
            elif key in self.pages:
                # Keep locked and already-correct hotbar slots out of the donor set.
                row=self.pages[key]; fixed=self.locks|{i for i,s in enumerate(row) if s and same_item(s,inv.inventory[i])}; missing=0
                for i,want in enumerate(row):
                    if not want or i in fixed: continue
                    src=next((j for j in (*inv.STORAGE_SLOTS,*inv.HOTBAR_SLOTS) if j not in fixed and same_item(want,inv.inventory[j])),None)
                    if src is None: missing+=1; continue
                    swap(inv,i,src); fixed.add(i)
                msg=f'Layout {key}: {missing} missing'
            else: msg='No saved layout '+key
        self.last=None; scene.gui.showText(msg); return True

    def tick(self,scene,dt):
        self.attach(scene); player=getattr(scene,'player',None); inv=getattr(player,'inventory',None)
        if inv is None or getattr(scene,'active_modal',None) or getattr(player,'playerDead',False): self.last=None; return
        slot=inv.activeInventory; stack=inv.inventory[slot]
        if is_empty(stack) and self.last and self.last[0]==slot and slot not in self.locks:
            src=next((i for i in inv.STORAGE_SLOTS if i not in self.locks and same_item(self.last[1],inv.inventory[i])),None)
            if src is not None: swap(inv,slot,src); stack=inv.inventory[slot]
        if is_empty(stack): self.last=None
        elif not self.last or self.last[0]!=slot or not same_item(self.last[1],stack): self.last=slot,deepcopy(stack)

    def draw(self,modal):
        self.attach(modal.gl); owner=modal.slot_owner
        for i in self.locks:
            cell=i+getattr(owner,'HOTBAR_OFFSET',0)
            if cell in modal.cellPositions:
                x,y=modal.cellPositions[cell][0][:2]; scene=modal.gl
                scene.gui.renderer.rect((scene.WIDTH-modal.window.width)//2+x, (scene.HEIGHT+modal.window.height)//2-y-4,
                                        7,4,color=(244,178,42,255),layer=60)


def pre_init(api):
    profiles=Profiles(api.get_service('libipn')()); resolve=api.get_service('fabric-language-kotlin')
    for event,name in [('container_key','key'),('render_container','draw'),('client_tick','tick'),('world_save','save'),('world_load','load')]:
        api.subscribe(event,resolve({'Profiles':profiles},'Profiles::'+name),capture=event=='container_key')
    api.subscribe('world_reset',lambda scene:profiles.load(scene,{})); api.on_unload(profiles.close)
    api.provide_service(lambda:profiles)
