"""Local player model selection, animation and per-world appearance."""

import logging
import math
from pathlib import Path

import pyglet
pyglet.options['shadow_window'] = False

from mods.yes_steve_model.packs import discover, PACK_ERRORS
from mods.yes_steve_model.view import ModelView


class Wardrobe:
    def __init__(self,builtin,custom):
        self.packs,self.issues = discover(builtin,custom)
        for issue in self.issues: logging.warning('YSM: %s',issue)
        self.models = (None,*self.packs)
        self.view = ModelView(); self.opened = False; self.cursor = 0
        self.model = self.texture = self.rig = self.png = None
        self.clips = {}; self.state = ''; self.elapsed = 0.; self.scene = None
        self.apply('default' if 'default' in self.packs else None)

    def apply(self,ident,texture=None):
        if ident is not None:
            pack = self.packs[ident]
            texture = texture if texture in pack.textures else pack.default
            if (ident,texture)==(self.model,self.texture): return
            rig,clips = (self.rig,self.clips) if ident==self.model else pack.build()
            png = pack.png(texture)
        else: rig,clips,texture,png = None,{},None,None
        self.view.clear(keep_rig=rig is self.rig and rig is not None)
        self.model,self.texture,self.rig,self.clips,self.png = ident,texture,rig,clips,png
        self.state = ''; self.elapsed = 0.

    def key(self,scene,symbol):
        if self.opened or symbol!=ord('y') or getattr(scene,'active_modal',None): return False
        self.opened = True; self.cursor = self.models.index(self.model); self.preview_texture = self.texture
        return True

    def edit(self,scene,symbol):
        if not self.opened: return False
        if symbol in (65362,65364):
            self.cursor = (self.cursor+(1 if symbol==65364 else -1))%len(self.models)
            ident = self.models[self.cursor]
            self.preview_texture = self.packs[ident].default if ident else None
        elif symbol == ord('t') and self.models[self.cursor]:
            textures = list(self.packs[self.models[self.cursor]].textures)
            self.preview_texture = textures[(textures.index(self.preview_texture)+1)%len(textures)]
        elif symbol==65293:
            try:
                self.apply(self.models[self.cursor],self.preview_texture); self.opened=False
                scene.gui.showText('YSM: '+(self.model or 'base skin'))
            except PACK_ERRORS as exc: scene.gui.showText(f'Cannot wear this model: {exc}')
        elif symbol in (65307,ord('y')): self.opened=False
        return True

    def hud(self,scene,dt):
        if not self.opened: return
        ident = self.models[self.cursor]; r=scene.gui.renderer; x=scene.WIDTH//2; y=scene.HEIGHT//2
        r.rect(x-185,y-35,370,77,color=(23,29,39,242),layer=80)
        for i,line in enumerate(('Yes Steve Model · Wardrobe',
                f'{self.cursor+1}/{len(self.models)}  '+(self.packs[ident].name+' · '+self.preview_texture if ident else 'Use base skin'),
                '↑ ↓ model    T texture    Enter wear    Esc back')):
            r.text(line,x,y+21-i*20,size=10,anchor_x='center',layer=81)

    def tick(self,scene,dt):
        if self.scene is not scene:
            saved = getattr(getattr(scene,'worldGen',None),'_saved_mod_state',{}).get('yes_steve_model')
            if saved: self.load(scene,saved)
            self.scene=scene
        if not self.model: return
        p = scene.player; speed = math.hypot(p.velocity_x,p.velocity_z)
        water = p.in_water
        if water: state='swim' if speed>.05 else 'swim_stand'
        elif getattr(p,'hurt_time',0)>0: state='attacked'
        elif not p._has_support(*p.position): state='jump'
        elif p.shift>.1: state='sneak' if speed>.05 else 'sneaking'
        elif getattr(p,'is_sprinting',False): state='run'
        elif speed>.05: state='walk'
        else: state='idle'
        if state not in self.clips: state='idle'
        if state!=self.state: self.state=state; self.elapsed=0.
        self.elapsed+=max(0.,dt)

    def render(self,scene,dt):
        p = scene.player
        if not self.rig or p.cameraType==1 or p.is_spectator or p.playerDead or pyglet.options['headless']: return False
        clip = self.clips.get(self.state)
        pose = clip.sample(self.elapsed) if clip else {}
        try: self.view.draw(p,self.rig,self.rig.matrices(pose) if pose else self.rig.rest,self.png)
        except Exception as exc:
            logging.exception('YSM could not render %s',self.model)
            self.apply(None); scene.gui.showText(f'YSM: returning to base skin ({exc})'); return False
        return True

    def save(self,scene):
        return {'model_id':self.model or 'default','select_texture':self.texture or 'default','disabled':self.model is None}

    def load(self,scene,data):
        self.scene=scene; self.opened=False
        ident = data.get('model_id','default') if isinstance(data,dict) else 'default'
        texture=str(data.get('select_texture','')) if isinstance(data,dict) else ''
        if texture.lower().endswith('.png'): texture=texture[:-4]
        try:
            self.apply(None if isinstance(data,dict) and data.get('disabled') else ident,
                       texture)
        except PACK_ERRORS as exc:
            logging.warning('YSM saved appearance unavailable: %s',exc); self.apply(None)

    def close(self):
        world = getattr(self.scene,'worldGen',None)
        if world is not None:
            world._saved_mod_state = dict(getattr(world,'_saved_mod_state',{}),yes_steve_model=self.save(self.scene))
        self.view.clear()


def pre_init(api):
    wardrobe = Wardrobe(api.get_asset_path('models'),Path('ysm_models'))
    api.provide_service(lambda:wardrobe)
    api.subscribe('game_key',wardrobe.key); api.subscribe('game_key',wardrobe.edit,capture=True)
    api.subscribe('client_tick',wardrobe.tick); api.subscribe('render_hud',wardrobe.hud)
    api.subscribe('render_player',wardrobe.render,capture=True)
    api.subscribe('world_save',wardrobe.save); api.subscribe('world_load',wardrobe.load)
    api.subscribe('world_reset',lambda scene:wardrobe.load(scene,{})); api.on_unload(wardrobe.close)
