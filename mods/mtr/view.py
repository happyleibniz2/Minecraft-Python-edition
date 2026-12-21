"""Draw transit rolling stock, rail and sign meshes using the engine's shared indexed renderer."""

from collections import OrderedDict
import logging
import math
from typing import NamedTuple

import numpy as np

from game.renderer.static_models import Mesh, merge
from mods.mtr.geometry import rail_mesh, scenery_mesh, vehicle_mesh, vehicle_rig

RADIUS = 96.
RAIL_BATCH = 8


class Placement(NamedTuple):
    key: tuple
    pos: tuple
    yaw: float
    pitch: float
    stretch: float = 1.
    frame: tuple = ()  # per-instance (door clock, opening, reversed car, body roll)


def placements(network, catalog, eye):
    for (a,b),style in network.links.items():
        rail = catalog.rails.get(style) or catalog.rails.get('default_3d')
        if not rail or any(eye[i] < min(a[i],b[i])-RADIUS or eye[i] > max(a[i],b[i])+RADIUS for i in range(3)):
            continue
        delta = tuple(n-m for m,n in zip(a,b)); length = math.dist(a,b)
        interval = max(.25,float(rail.data.get('repeatInterval',1)))
        n = max(1,round(length/interval))
        yaw, pitch = math.degrees(math.atan2(delta[0],delta[2])), math.degrees(math.asin(delta[1]/length))
        for i in range(0,n,RAIL_BATCH):
            count = min(n-i,RAIL_BATCH)
            f = (i+count*.5)/n
            pos = (a[0]+delta[0]*f, a[1]+.5+delta[1]*f, a[2]+delta[2]*f)
            if math.dist(pos,eye) < RADIUS:
                yield Placement(('rail',rail.id,count), pos, yaw, pitch, length/(n*interval))
    for car in network.cars.values():
        pos,yaw,pitch,roll = car.body_pose()
        if car.stock in catalog.vehicles and math.dist(eye,pos) < RADIUS+12:
            value,opening,_ = car.door_state
            yield Placement(('vehicle',car.stock,0),pos,yaw,pitch,frame=(value,opening,car.direction<0,roll))
    for p,(ident,yaw) in network.signs.items():
        if ident in catalog.signs and math.dist(eye,p) < RADIUS:
            yield Placement(('sign',ident,1),(p[0],p[1]+.5,p[2]),yaw,0.)
    for p,(ident,yaw) in network.objects.items():
        if ident in catalog.objects and math.dist(eye,p) < RADIUS:
            yield Placement(('object',ident,1),(p[0],p[1]+.5,p[2]),yaw,0.)


class TransitView:
    def __init__(self):
        self.batches = OrderedDict()
        self.failed = set()

    @staticmethod
    def release(value):
        _, lists, textures = value
        for v in lists: v.delete()
        for tex in textures: tex.delete()

    def clear(self):
        for value in self.batches.values(): self.release(value)
        self.batches.clear(); self.failed.clear()

    def parts(self,catalog,key):
        kind,ident,count = key
        if kind == 'vehicle': return vehicle_mesh(catalog,catalog.vehicles[ident],doors_open=bool(count & 1),reversed_car=bool(count & 2))
        if kind == 'object': return scenery_mesh(catalog,catalog.objects[ident])
        if kind == 'rail':
            entry = catalog.rails[ident]
            interval = max(.25,float(entry.data.get('repeatInterval',1)))
            parts = []
            for m,tex in rail_mesh(catalog,entry):
                copies = []
                for i in range(count):
                    vertices = m.vertices.copy()
                    vertices[:,2] += (i+.5-count/2)*interval
                    copies.append(Mesh(vertices,m.normals,m.uvs,m.indices))
                parts.append((merge(copies),tex))
            return parts
        entry = catalog.signs[ident]
        texture = catalog.resolve(entry,entry.data['textureResource'])
        mesh = Mesh(np.array(((-.8,0,0),(.8,0,0),(.8,1,0),(-.8,1,0)),'f'),
                    np.array(((0,0,1),)*4,'f'),np.array(((0,0),(1,0),(1,1),(0,1)),'f'),
                    np.array((0,1,2,0,2,3,2,1,0,3,2,0),'I'))
        return [(mesh,texture)]

    def upload(self, renderer, parts):
        batches,vertices,textures=self._upload_groups(renderer,{None:parts})
        return batches[None],vertices,textures

    def _upload_groups(self,renderer,rig):
        import pyglet
        pyglet.options['shadow_window'] = False
        from game.resourcepacks import load_image
        from OpenGL import GL
        textures, groups, batches, vertices = [], {}, {}, []
        try:
            for rule,parts in rig.items():
                for _,asset in parts:
                    if asset is not None and asset not in groups:
                        texture = load_image(asset).get_texture()
                        textures.append(texture)
                        GL.glBindTexture(texture.target,texture.id)
                        GL.glTexParameteri(texture.target,GL.GL_TEXTURE_MAG_FILTER,GL.GL_NEAREST)
                        groups[asset] = pyglet.graphics.TextureGroup(texture)
                batch,lists = renderer.static_batch((m,groups.get(a)) for m,a in parts)
                batches[rule]=batch; vertices.extend(lists)
            return batches,vertices,textures
        except Exception:
            for vertex_list in vertices: vertex_list.delete()
            for texture in textures: texture.delete()
            raise

    def draw(self, catalog, jobs):
        from game.entity.FBXMob import get_shared_fbx_renderer
        renderer = get_shared_fbx_renderer()
        # Upload outside the draw pass: creating Pyglet batches may change GL state.
        for key in dict.fromkeys(j[0] for j in jobs):
            if key not in self.batches and key not in self.failed:
                try:
                    if key[0]=='vehicle':
                        self.batches[key]=self._upload_groups(renderer,vehicle_rig(catalog,catalog.vehicles[key[1]]))
                    else: self.batches[key] = self.upload(renderer,self.parts(catalog,key))
                except Exception:
                    logging.exception('Skipping unusable MTR model %s',key)
                    self.failed.add(key)
        with renderer.placements() as draw:
            for key,pos,yaw,pitch,stretch,frame in jobs:
                if key in self.batches:
                    batch=self.batches[key][0]
                    if frame:
                        value,opening,backwards,roll=frame
                        for rule,part_batch in batch.items():
                            if rule.visible(value,opening,backwards):
                                draw(part_batch,*pos,yaw=yaw,pitch=pitch,roll=roll,offset=rule.offset(value,opening))
                    else: draw(batch, *pos, yaw=yaw, pitch=pitch, stretch=stretch)
                    self.batches.move_to_end(key)
        while len(self.batches)>48:
            self.release(self.batches.popitem(last=False)[1])
