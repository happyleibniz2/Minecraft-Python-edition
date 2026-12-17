"""CPU-side Bedrock geometry. Cubes/pivots are in model pixels; +Y is up."""

import math
import numpy as np

from game.renderer.static_models import cuboid, merge, rotation
from mods.geckolib.animation import Track, vector


def triple(value):
    return vector([value]*3 if isinstance(value,(int,float)) else value)


def cube_mesh(c, bone, atlas):
    origin, size = triple(c['origin']), triple(c['size'])
    # Some supplied models author thin planes and reversed boxes with signed
    # edges. Keep the two endpoints (and hence their face UVs) in that order;
    # the unfolded texture uses nonnegative lengths.
    uv = c.get('uv',[0,0]); dx,dy,dz = map(abs,size)
    if isinstance(uv,dict):
        panels = {side:(*face['uv'],*face.get('uv_size',{'up':(dx,dz),'down':(dx,dz),
                  'west':(dz,dy),'east':(dz,dy)}.get(side,(dx,dy)))) for side,face in uv.items()}
    else:
        u,v = uv
        panels = {'west':(u+dz+dx,v+dz,dz,dy),'north':(u+dz,v+dz,dx,dy),
                  'east':(u,v+dz,dz,dy),'south':(u+2*dz+dx,v+dz,dx,dy),
                  'up':(u+dz,v,dx,dz),'down':(u+dz+dx,v+dz,dx,-dz)}
    flip = c.get('mirror',bone.get('mirror',False)) and not isinstance(uv,dict)
    if flip: panels['east'],panels['west'] = panels['west'],panels['east']
    faces = {k:{'uv': (u+w,v,u,v+h) if flip else (u,v,u+w,v+h)} for k,(u,v,w,h) in panels.items()}
    inflate = float(c.get('inflate',bone.get('inflate',0)))
    if not math.isfinite(inflate): raise ValueError('Invalid inflate')
    pad = [(-inflate if d<0 else inflate) for d in size]
    return cuboid({'from':[a-p for a,p in zip(origin,pad)],'to':[a+b+p for a,b,p in zip(origin,size,pad)],
                   'origin':triple(c.get('pivot',(0,0,0))),'rotation':triple(c.get('rotation',(0,0,0))),'faces':faces},atlas)


class Rig:
    def __init__(self, doc):
        geo = doc['minecraft:geometry'][0]; desc = geo['description']; bones = geo['bones']
        atlas = tuple(int(desc[k]) for k in ('texture_width','texture_height'))
        if min(atlas)<=0 or max(atlas)>4096 or not 1<=len(bones)<=1024: raise ValueError('Invalid rig dimensions')
        if sum(len(b.get('cubes',())) for b in bones)>8192: raise ValueError('Too many cubes')
        by_name = {b['name']:b for b in bones}
        if len(by_name)!=len(bones): raise ValueError('Duplicate bone')
        self.bones, self.meshes = {}, {}

        def append(name, ancestors):
            if name in self.bones: return
            if name not in by_name or name in ancestors or len(ancestors)>96: raise ValueError('Invalid bone hierarchy')
            b = by_name[name]; parent = b.get('parent')
            if parent: append(parent,ancestors | {name})
            self.bones[name] = parent,np.array(triple(b.get('pivot',(0,0,0)))),np.array(triple(b.get('rotation',(0,0,0))))
            if not (b.get('neverRender') or b.get('never_render')):
                pieces = [m for c in b.get('cubes',()) if (m:=cube_mesh(c,b,atlas)) is not None]
                if pieces: self.meshes[name] = merge(pieces)
        for name in by_name: append(name,set())
        if not self.meshes: raise ValueError('No supported cubes in player model')
        self.rest = self.matrices({})

    def matrices(self,pose):
        world = {}
        for name,(parent,pivot,angles) in self.bones.items():
            channels = pose.get(name,{})
            if not channels and not np.any(angles):
                world[name] = world[parent] if parent else np.eye(4)
                continue
            matrix = rotation(angles+channels.get('rotation',(0,0,0)))
            matrix[:3,:3] *= channels.get('scale',(1,1,1))
            matrix[:3,3] = pivot+channels.get('position',(0,0,0))-matrix[:3,:3]@pivot
            world[name] = world[parent]@matrix if parent else matrix
        return world


def numeric_key(value):
    if isinstance(value,dict):
        return {k:(triple(v) if k in ('pre','post','vector') else v) for k,v in value.items()}
    return triple(value)


class PlayerClip:
    def __init__(self, data, bones):
        self.tracks, self.omitted = {}, []
        for name, channels in data.get('bones',{}).items():
            if name not in bones: continue
            for kind,value in channels.items():
                if kind not in ('rotation','position','scale'): continue
                try:
                    if isinstance(value,dict) and any(k in value for k in ('pre','post','vector')):
                        keys = {0:numeric_key(value)}
                    elif isinstance(value,dict): keys = {k:numeric_key(v) for k,v in value.items()}
                    else: keys = {0:numeric_key(value)}
                    self.tracks[name,kind] = Track(keys)
                except (ValueError,TypeError,KeyError):
                    # Dynamic Molang channels must not discard the other bones
                    # in an otherwise usable clip. No pack expression is executed.
                    self.omitted.append((name,kind))
        end = max((t.times[-1] for t in self.tracks.values()),default=0.)
        self.length = float(data.get('animation_length',end)); self.loop = data.get('loop',False)
        if not math.isfinite(self.length) or self.length<0: raise ValueError('Invalid clip duration')

    def sample(self,time):
        if self.loop is True and self.length: time %= self.length
        elif self.length and time>self.length and self.loop != 'hold_on_last_frame': return {}
        pose = {}
        for (bone,kind),track in self.tracks.items(): pose.setdefault(bone,{})[kind] = track.sample(time)
        return pose
