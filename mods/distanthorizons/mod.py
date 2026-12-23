"""A budgeted surface quadtree. Its leaves are visual terrain, never live cubes."""

from collections import deque
import math
import numpy as np
import pyglet
pyglet.options['shadow_window']=False


DH_MIN_TILE = {'LOW': 16, 'MEDIUM': 8, 'HIGH': 4}


def tiles(center,radius=512,detail='MEDIUM'):
    # ``detail`` only changes the quadtree leaf size; the default keeps the
    # historical MEDIUM behaviour so existing callers and tests are unchanged.
    min_size=DH_MIN_TILE.get(str(detail).upper(),8)
    cx,cz=center
    def descend(x,z,size):
        distance=max(x-cx,cx-x-size,z-cz,cz-z-size,0)
        if distance>=radius: return
        if size>min_size and distance<size*3:
            half=size//2
            for dx,dz in ((0,0),(half,0),(0,half),(half,half)):
                yield from descend(x+dx,z+dz,half)
        elif distance+size>32: yield (x,z,size)
    for x in range((cx-radius)//128*128,cx+radius,128):
        for z in range((cz-radius)//128*128,cz+radius,128): yield from descend(x,z,128)


class Horizon:
    radius=512
    def __init__(self):
        self.enabled=True; self.world=None; self.key=None; self.pending=deque(); self.cache={}; self.dirty=False
        self.vertices=self.colors=None
        self.geometry=None; self.brightness=None
        self.detail='MEDIUM'; self.radius=512

    def keypress(self,scene,symbol):
        if symbol!=65477: return False  # F8
        self.enabled=not self.enabled; scene.gui.showText('Distant terrain '+('on' if self.enabled else 'off')); return True

    def clear(self):
        if self.geometry is not None: self.geometry.delete(); self.geometry=None
        self.key=self.world=self.vertices=self.colors=None; self.pending.clear(); self.cache.clear(); self.dirty=False

    def update(self,scene,dt):
        world=getattr(scene,'worldGen',None)
        if not self.enabled or world is None or not hasattr(world,'sample_height'): return
        regions=getattr(scene,'terrain_regions',None); version=(regions,getattr(regions,'revision',0))
        if self.world is not world or self.key and self.key[-1]!=version: self.clear(); self.world=world
        x,_,z=scene.player.position; center=(math.floor(x/32)*32,math.floor(z/32)*32)
        key=(center,len(world.generated_chunks)//16,version)
        if self.key!=key:
            planned=set(tiles(center,self.radius,self.detail)); near=getattr(world,'GENERATION_RADIUS',96)
            for tile in tuple(planned):
                tx,tz,size=tile
                if size<=32 and math.hypot(tx+size/2-x,tz+size/2-z)<near and any(
                        (xx,zz) in world.generated_chunks for xx in range(tx,tx+size,4) for zz in range(tz,tz+size,4)):
                    planned.remove(tile)
            self.cache={k:v for k,v in self.cache.items() if k in planned}
            self.pending=deque(sorted(planned-self.cache.keys(),key=lambda t:(math.hypot(t[0]-x,t[1]-z),t)))
            self.key=key; self.dirty=True
        for _ in range(min(12,len(self.pending))):
            tile=self.pending.popleft(); tx,tz,size=tile; mx,mz=tx+size//2,tz+size//2
            corners=[(tx,tz),(tx,tz+size),(tx+size,tz+size),(tx+size,tz)]
            heights=[max(world.SEA_LEVEL,world.sample_height(a,b))+.40 for a,b in corners]
            biome=world.sample_biome(mx,mz)
            base={'ocean':(.19,.44,.73),'desert':(.80,.72,.47),'mountains':(.48,.49,.43),'big_mountains':(.54,.55,.52)}.get(biome,(.39,.57,.31))
            pack=getattr(scene,'biome_surface_pack',None)
            if pack and biome in pack.biomes:
                tint=pack.biomes[biome]['effects'].get('grass_color')
                if tint: base=tuple(int(tint[i:i+2],16)/255 for i in (1,3,5))
            shade=max(.65,min(1.05,.86+(heights[0]-heights[2])/(size*4)))
            verts=[(a-.5,h,b-.5) for (a,b),h in zip(corners,heights)]
            self.cache[tile]=([verts[i] for i in (0,1,2,0,2,3)],tuple(shade*c for c in base)); self.dirty=True

    def render(self,scene,dt):
        if not self.enabled or not self.cache or getattr(scene,'in_water',False) or pyglet.options['headless']: return
        from OpenGL import GL as gl
        from game.graphics import FixedFunctionVertexList
        brightness=round(max(.15,scene.light.sky_brightness)*64)/64
        if self.dirty:
            self.vertices=np.asarray([pt for vs,_ in self.cache.values() for pt in vs],dtype='f')
            self.colors=np.repeat(np.asarray([c for _,c in self.cache.values()],dtype='f'),6,axis=0)
            if self.geometry is not None: self.geometry.delete()
            self.geometry=FixedFunctionVertexList(len(self.vertices),('v3f',self.vertices),('c3f',self.colors*brightness))
            self.brightness=brightness; self.dirty=False
        elif brightness!=self.brightness:
            self.geometry.colors=self.colors*brightness; self.brightness=brightness
        old=int(gl.glGetIntegerv(gl.GL_CURRENT_PROGRAM)); buffer=int(gl.glGetIntegerv(gl.GL_ARRAY_BUFFER_BINDING))
        vao=int(gl.glGetIntegerv(gl.GL_VERTEX_ARRAY_BINDING)); gl.glBindVertexArray(0)
        gl.glPushAttrib(gl.GL_ENABLE_BIT|gl.GL_CURRENT_BIT|gl.GL_FOG_BIT|gl.GL_DEPTH_BUFFER_BIT); gl.glPushClientAttrib(gl.GL_CLIENT_VERTEX_ARRAY_BIT)
        try:
            gl.glUseProgram(0); gl.glBindBuffer(gl.GL_ARRAY_BUFFER,0); gl.glDisable(gl.GL_TEXTURE_2D); gl.glDisable(gl.GL_LIGHTING)
            gl.glDisable(gl.GL_CULL_FACE); gl.glDisable(gl.GL_BLEND); gl.glEnable(gl.GL_DEPTH_TEST); gl.glDepthMask(True)
            gl.glEnable(gl.GL_FOG); gl.glFogi(gl.GL_FOG_MODE,gl.GL_LINEAR); gl.glFogf(gl.GL_FOG_START,80.); gl.glFogf(gl.GL_FOG_END,self.radius)
            self.geometry.draw(gl.GL_TRIANGLES)
        finally:
            gl.glPopClientAttrib(); gl.glBindVertexArray(vao); gl.glBindBuffer(gl.GL_ARRAY_BUFFER,buffer); gl.glPopAttrib(); gl.glUseProgram(old)


def pre_init(api):
    fabric=api.get_service('fabric-api')(); horizon=Horizon(); fabric.install('distant_terrain',horizon)
    fabric.listen('end_client_tick',horizon.update); fabric.listen('key_pressed',horizon.keypress)
    api.subscribe('distant_terrain',horizon.render); api.on_unload(horizon.clear)
    api.provide_service(lambda:horizon)
