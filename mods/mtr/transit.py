"""MTR lifecycle, builder controls and player interaction with the shared network."""

import math
import time

import pyglet
pyglet.options['shadow_window'] = False

from game.resourcepacks import Pack, installed
from mods.mtr.catalog import Catalog
from mods.mtr.network import Network
from mods.mtr.physics import DEFAULT_LIMIT, SPEED_STEPS
from mods.mtr.view import TransitView, placements

TABS = ('facilities','vehicles','rails','signs','objects')
TOOLS = {'connector','dispatch','brush','key'}
OPERATOR_KEYS = ('mtr_basic_driver_key','mtr_guard_key','mtr_advanced_driver_key','mtr_creative_driver_key')


def key_authorized(stack, state, now_ms):
    if not stack[1] or stack[0] not in OPERATOR_KEYS:
        return False
    if not state.get(f'required_key{OPERATOR_KEYS.index(stack[0])}', True):
        return False
    if stack[0] == 'mtr_creative_driver_key':
        return True
    metadata = stack[2] if len(stack) > 2 and isinstance(stack[2], dict) else {}
    expiry = metadata.get('expiry_time', 0)
    return isinstance(expiry, int) and expiry >= now_ms


class Transit:
    def __init__(self, resources=None):
        self.catalog = Catalog(resources if resources is not None else installed())
        self.view = TransitView()
        self.scene = None
        self.reset()

    def reset(self):
        self.network = Network()
        self.first = self.rider = None
        self.alight = False
        self.open_gates = {}
        self.stock, self.style, self.sign = 'sp1900_cab_1','default_3d','!arrow_left'
        self.track_limit = DEFAULT_LIMIT
        self.object = 'teapot'
        self.menu = False
        self.query = ''
        self.editing = None
        self.draft = ''
        self.tab = self.page = self.cursor = 0
        self.menu_cache = None

    def install(self, api, owner):
        pack = Pack(api.get_asset_path('assets.zip'))
        self.catalog.install(owner,pack)
        self.view.clear()
        def uninstall():
            self.view.clear()
            self.catalog.remove(owner)
            self.menu_cache = None
            if self.rider is not None and self.scene is not None:
                car = self.network.cars.get(self.rider)
                if car is None or car.stock not in self.catalog.vehicles:
                    self.leave(self.scene)
        api.on_unload(uninstall)
        for entry in self.catalog.facilities.values():
            if entry.owner != owner: continue
            asset = self.catalog.resolve(entry,entry.data['texture'])
            if asset is None:
                raise ValueError(f'Missing facility art for {entry.id}')
            if entry.data['role'] in TOOLS:
                api.register_item(entry.id,asset,1)
            else:
                api.register_block(entry.id,asset)
                api.subscribe('block_removed:'+entry.id,self.removed)

    def close(self):
        if self.scene is not None:
            world = getattr(self.scene,'worldGen',None)
            if world is not None:
                world._saved_mod_state = dict(getattr(world,'_saved_mod_state',{}), mtr=self.world_save(self.scene))
            self.leave(self.scene)
            for p,(cube,_) in self.open_gates.items():
                if self.scene.cubes.cubes.get(p) is cube:
                    self.scene.cubes.collidable[p] = cube
        self.view.clear()
        self.reset()

    def choices(self):
        key = self.catalog.revision,self.tab,self.page,self.query
        if self.menu_cache is None or self.menu_cache[0] != key:
            registry = getattr(self.catalog,TABS[self.tab])
            owners = ['All',*sorted({v.owner for v in registry.values()})]
            owner = owners[self.page%len(owners)]
            entries = tuple(v for v in registry.values() if (owner=='All' or v.owner==owner) and
                            self.query in (v.name+' '+v.id).lower())
            self.menu_cache = key,owner,entries
        return self.menu_cache[1:]

    def choose(self,scene):
        owner,entries = self.choices()
        if not entries: return
        entry = entries[self.cursor%len(entries)]
        if self.tab == 0:
            qty = 1 if entry.data['role'] in TOOLS else 16
            metadata = None
            if entry.id in OPERATOR_KEYS[:-1]:
                metadata = {'expiry_time': time.time_ns()//1_000_000 + 3_600_000}
            left = scene.player.inventory.giveItem(entry.id,qty,metadata=metadata)
            scene.gui.showText(f'Added {qty-left} × {entry.name}')
        else:
            setattr(self, ('','stock','style','sign','object')[self.tab],entry.id)
            scene.gui.showText('Selected '+entry.name)
        self.first = None
        self.menu = False

    def game_key(self,scene,symbol):
        if self.editing is not None:
            if symbol == 65293:  # commit search or platform name
                if self.editing == 'filter': self.query=self.draft.strip().lower(); self.cursor=0
                elif self.draft.strip() and self.editing in self.network.nodes:
                    self.network.nodes[self.editing]=self.draft.strip()
                self.editing=None
            elif symbol == 65307: self.editing=None
            elif symbol == 65288: self.draft=self.draft[:-1]
            elif 32 <= symbol < 127 and len(self.draft)<48: self.draft+=chr(symbol)
            return True
        if symbol == ord('k'):
            self.menu = not self.menu
            return True
        if not self.menu:
            if symbol == 65471:  # F2: name the platform under the crosshair
                pos = getattr(scene,'target_block',None)
                entry = self.catalog.facilities.get(scene.cubes.name_at(pos)) if pos is not None else None
                if entry and entry.data['role']=='station':
                    self.touch_node(pos,entry); self.editing=pos; self.draft=''
                    return True
            if symbol == ord('b') and self.rider is not None:
                car = self.network.cars.get(self.rider)
                if car and not car.doors_open:
                    self.alight = True
                    scene.gui.showText('Alighting when the platform doors open')
                else: self.leave(scene)
                return True
            return False
        if symbol == 65289:  # Tab
            self.tab = (self.tab+1)%len(TABS); self.page = self.cursor = 0; self.query=''
        elif symbol == ord('/'):
            self.editing='filter'; self.draft=''
        elif self.tab==2 and symbol in (ord('-'),ord('='),ord('+')):
            i=SPEED_STEPS.index(self.track_limit)
            self.track_limit=SPEED_STEPS[max(0,min(len(SPEED_STEPS)-1,i+(-1 if symbol==ord('-') else 1)))]
        elif symbol in (ord('['),ord(']')):
            self.page += 1 if symbol==ord(']') else -1; self.cursor=0
        elif symbol in (65362,65364): self.cursor += 1 if symbol==65364 else -1
        elif symbol == 65293: self.choose(scene)
        elif symbol == 65307: self.menu=False
        return True

    def game_scroll(self,scene,steps):
        if not self.menu: return False
        self.cursor -= steps
        return True

    def touch_node(self,pos,entry):
        if pos not in self.network.nodes:
            label = f'{entry.name} ({pos[0]}, {pos[2]})' if entry.data['role']=='station' else ''
            self.network.node(pos,label)

    def nearest(self,pos):
        return min((p for p,label in self.network.nodes.items() if label and math.dist(pos,p)<=48),
                   key=lambda p:math.dist(pos,p),default=None)

    def departure_timer(self,pos):
        # A platform is a single node here. SavedRailBase.closeTo uses padded
        # bounds by axis, then chooses by approximate Manhattan distance.
        nearby = (p for p,label in self.network.nodes.items() if label and
                  all(abs(a-b)<=5 for a,b in zip(p,pos)))
        stop = min(nearby,key=lambda p:sum(abs(a-b) for a,b in zip(p,pos)),default=None)
        arrivals = self.network.arrivals(stop,self.catalog.vehicles) if stop is not None else ()
        if not arrivals or arrivals[0][0] != 0: return ''
        seconds = int(self.network.cars[arrivals[0][1]].dwell)
        return f'{seconds//60%10}:{seconds%60:02}'

    def leave(self,scene,platform=None):
        car = self.network.cars.get(self.rider)
        if platform is not None or (car and car.dwell):
            pos = platform if platform is not None else car.path[car.index]
            scene.player.position = [pos[0],pos[1]+.5+scene.player.FEET_OFFSET,pos[2]]
            scene.player.dy = scene.player.fall_distance = 0.
        self.rider = None
        self.alight = False

    def support_removed(self, scene, position, block, state):
        if 'mtr_fixture' in state:
            self.network.objects.pop(tuple(position),None)

    def removed(self,scene,position,block):
        p = tuple(position)
        car = self.network.cars.get(self.rider)
        if car and p in car.path: self.leave(scene)
        self.network.remove(p)
        self.open_gates.pop(p,None)
        if self.first and self.first[1]==p: self.first=None

    def item_used(self,scene,player,stack,slot,block,placement,entity):
        if self.menu or self.editing is not None: return True
        if not block: return False
        pos = tuple(block)
        held = self.catalog.facilities.get(stack[0]) if stack[1] else None
        tool = held.data['role'] if held else None
        message = scene.gui.showText
        if tool == 'brush':
            if self.object not in self.catalog.objects: return True
            state = scene.cubes.block_states.setdefault(pos,{})
            if self.network.objects.get(pos,(None,))[0] == self.object:
                del self.network.objects[pos]; state.pop('mtr_fixture',None)
                message('Scenery removed')
            else:
                self.network.objects[pos] = self.object, round(player.rotation[1]/90)*-90
                state['mtr_fixture'] = True
                message(self.catalog.objects[self.object].name)
            return True
        target = self.catalog.facilities.get(scene.cubes.name_at(pos))
        if target is None: return False
        role = target.data['role']
        if role == 'operator' and not player.is_spectator:
            state = scene.cubes.state_at(pos)
            if key_authorized(stack,state,time.time_ns()//1_000_000):
                if not state.get('pressed_ticks'):
                    scene.cubes.set_redstone_state(pos,pressed_ticks=40)
                message('Operator button powered')
            else: message('A valid driver or guard key is required')
            return True
        if role in ('node','station'):
            self.touch_node(pos,target)
        if tool in ('connector','dispatch'):
            allowed = role == 'station' or (tool=='connector' and role=='node')
            if not allowed:
                message('Select a station platform'+(' or track waypoint' if tool=='connector' else ''))
            elif tool=='dispatch' and getattr(player,'shift',0)>.1:
                candidates = [(math.dist(c.pose()[0],pos),n) for n,c in self.network.cars.items() if pos in c.path]
                if candidates:
                    _,n=min(candidates)
                    if n==self.rider: self.leave(scene)
                    del self.network.cars[n]; message(f'Service {n} withdrawn')
                else: message('No service calls here')
                self.first=None
            elif self.first is None or self.first[0]!=tool:
                self.first = tool,pos
                message('First endpoint selected. Use the same tool at the other end.')
            else:
                a = self.first[1]; self.first = None
                try:
                    if tool == 'connector':
                        if getattr(player,'shift',0)>.1:
                            self.network.disconnect(a,pos)
                            if self.rider not in self.network.cars: self.rider=None
                            message('Track disconnected')
                        else:
                            self.network.connect(a,pos,self.style,self.track_limit); message(f'Track connected · {self.track_limit:g} km/h')
                    else:
                        if self.stock not in self.catalog.vehicles: raise ValueError('Choose an installed vehicle first')
                        number = self.network.dispatch(a,pos,self.stock,self.catalog.vehicles[self.stock].data)
                        message(f'Service {number}: {self.catalog.vehicles[self.stock].name}')
                except ValueError as exc: message(str(exc))
            return True
        if stack[1] or player.is_spectator: return False  # allow normal block placement
        if role == 'station':
            arrivals = self.network.arrivals(pos,self.catalog.vehicles)
            boarding = next((n for eta,n in arrivals if eta==0 and self.network.cars[n].doors_open),None)
            if self.rider is not None:
                if self.network.cars[self.rider].doors_open: self.leave(scene)
                else: self.alight = True
            elif boarding is not None:
                self.rider = boarding; message(f'Boarded service {self.rider} (B to leave)')
            else: message(self.board(pos))
        elif role == 'display': message(self.board(self.nearest(pos)))
        elif role == 'departure':
            countdown = self.departure_timer(pos)
            if countdown: message(countdown)
        elif role == 'ticket':
            self.network.tickets += 1
            message(f'Transit ticket issued · {self.network.tickets} available')
        elif role == 'gate':
            if pos not in self.open_gates and self.network.tickets:
                self.network.tickets -= 1
                self.open_gates[pos] = scene.cubes.cubes[pos], 3.
                scene.cubes.collidable.pop(pos,None); message('Ticket accepted · gate open')
            elif pos not in self.open_gates: message('A transit ticket is required')
        elif role == 'sign':
            if self.sign in self.catalog.signs:
                self.network.signs[pos] = self.sign,round(player.rotation[1]/90)*-90
                message(self.catalog.signs[self.sign].name)
        else: return False
        return True

    def board(self,stop):
        if stop is None: return 'No connected platform within 48 blocks'
        arrivals = self.network.arrivals(stop,self.catalog.vehicles)
        if not arrivals: return f'{self.network.nodes[stop]} · No running services'
        eta,n = arrivals[0]
        status = ('Boarding' if self.network.cars[n].doors_open else 'At platform') if not eta else f'{math.ceil(eta)} s'
        return f'{self.network.nodes[stop]} · Service {n} · '+status

    def player_movement(self,scene,player,dt):
        if self.rider is None: return False
        if player.playerDead or player.is_spectator:
            self.rider=None; return False
        return True

    def client_tick(self,scene,dt):
        if self.scene is None and not self.network.nodes:
            saved = getattr(getattr(scene,'worldGen',None),'_saved_mod_state',{}).get('mtr')
            if saved: self.world_load(scene,saved)
        self.scene = scene
        car = self.network.cars.get(self.rider)
        platform = None
        if self.alight and car and car.stock in self.catalog.vehicles:
            delay,stop = car.next_boarding()
            if delay<=dt: platform=stop
        for car in self.network.cars.values():
            if car.stock in self.catalog.vehicles:
                car.advance(dt)
        car = self.network.cars.get(self.rider)
        if platform is not None: self.leave(scene,platform)
        elif car:
            p = scene.player; p.position = car.passenger_eye(p.FEET_OFFSET)
            p.dy = p.velocity_x = p.velocity_z = p.fall_distance = 0.
        for pos,(cube,remaining) in list(self.open_gates.items()):
            if scene.cubes.cubes.get(pos) is not cube: del self.open_gates[pos]
            elif remaining <= dt and not scene.player.intersects_block(pos):
                scene.cubes.collidable[pos]=cube; del self.open_gates[pos]
            else: self.open_gates[pos]=cube,max(0.,remaining-dt)

    def render_hud(self,scene,dt):
        if not scene.allowEvents.get('showCrosshair',True): return
        if self.editing is not None:
            lines = [('Filter inventory' if self.editing=='filter' else 'Name platform')+': '+self.draft+'_',
                     'Type · Enter: accept   Esc: cancel']
        elif self.menu:
            owner,entries = self.choices(); i = self.cursor%len(entries) if entries else 0
            lines = ['MTR · '+TABS[self.tab].title()+' · '+owner,
                     f'{i+1}/{len(entries)}  {entries[i].name}' if entries else 'Empty',
                     'Tab: category   [ ]: provider   /: search   Wheel: browse',
                      'Enter: take / select     K: close']
            if self.tab==2: lines.append(f'New link speed: {self.track_limit:g} km/h    − / =: change')
        elif self.rider is not None and self.rider in self.network.cars:
            c = self.network.cars[self.rider]; stop = c.path[-1 if c.direction>0 else 0]
            lines = [f'Service {self.rider} → {self.network.nodes[stop]}',
                     (f'Doors {c.door_state[2].lower()} · {math.ceil(c.dwell)} s' if c.dwell else
                      f'{c.speed*3.6:.0f} km/h · {c.motion} · B: alight')]
        else:
            pos = getattr(scene,'target_block',None)
            if pos is None: return
            entry = self.catalog.facilities.get(scene.cubes.name_at(pos))
            if not entry or entry.data['role'] != 'departure': return
            countdown = self.departure_timer(pos)
            if not countdown: return
            lines = [countdown]
        x,y = scene.WIDTH//2, scene.HEIGHT//2+45
        scene.gui.renderer.rect(x-196,y-18*len(lines),392,18*len(lines)+9,color=(18,25,32,220),layer=30)
        for i,line in enumerate(lines):
            scene.gui.renderer.text(line,x,y-i*18-9,size=10,anchor_x='center',layer=31)

    def render_world(self,scene,dt):
        if pyglet.options['headless']: return
        jobs = list(placements(self.network,self.catalog,scene.player.position))
        if jobs: self.view.draw(self.catalog,jobs)

    def world_save(self,scene):
        return dict(network=self.network.save(),stock=self.stock,rail=self.style,sign=self.sign,
                     object=self.object,rider=self.rider,alight=self.alight,track_limit=self.track_limit)

    def world_reset(self,scene):
        self.reset(); self.scene=scene

    def world_load(self,scene,data):
        self.reset(); self.scene = scene
        self.network = Network.load(data.get('network',{}))
        for attr,key,registry in (('stock','stock',self.catalog.vehicles),('style','rail',self.catalog.rails),
                                  ('sign','sign',self.catalog.signs),('object','object',self.catalog.objects)):
            if data.get(key) in registry: setattr(self,attr,data[key])
        car = self.network.cars.get(data.get('rider'))
        if car and car.stock in self.catalog.vehicles:
            self.rider=data['rider']; self.alight=bool(data.get('alight',False))
        if data.get('track_limit') in SPEED_STEPS: self.track_limit=data['track_limit']
