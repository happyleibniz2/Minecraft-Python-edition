"""Lazy third-person skin renderer; no GL or image module in the simulation."""

import json
import math
from pathlib import Path

import pyglet
pyglet.options['shadow_window'] = False

from mods.skinlayers3d.mesh import PARTS, build_skin


class Avatar:
    def __init__(self, walk):
        self.walk = walk
        self.lists = {}
        self.time = 0.

    def bake(self, gl):
        skins = Path('skins')
        path = next((p for p in (skins/'player.png', skins/'player_slim.png') if p.is_file()),
                    Path('textures/mobs/player/wide/steve.png'))
        img = pyglet.image.load(str(path))
        if (img.width, img.height) != (64,64):
            raise ValueError(f'Unsupported player skin dimensions: {path}')
        pixels = img.get_image_data().get_data('RGBA', -64*4)
        for bone, faces in build_skin(pixels, path.name == 'player_slim.png').items():
            self.lists[bone] = index = gl.glGenLists(1)
            gl.glNewList(index, gl.GL_COMPILE)
            gl.glBegin(gl.GL_QUADS)
            for color, vertices in faces:
                gl.glColor4ub(*color)
                for p in vertices:
                    gl.glVertex3f(*p)
            gl.glEnd()
            gl.glEndList()

    def render(self, scene, dt):
        player = scene.player
        if player.cameraType == 1 or player.is_spectator or player.playerDead or pyglet.options['headless']:
            return
        from OpenGL import GL as gl
        if not self.lists:
            self.bake(gl)
        speed = math.hypot(player.velocity_x, player.velocity_z)
        self.time += min(speed, 8.) * dt * .4
        pose = self.walk.pose(self.time)
        strength = min(1., speed/3)
        old = int(gl.glGetIntegerv(gl.GL_CURRENT_PROGRAM))
        gl.glPushAttrib(gl.GL_ENABLE_BIT | gl.GL_CURRENT_BIT)
        gl.glPushMatrix()
        try:
            gl.glUseProgram(0)
            gl.glDisable(gl.GL_TEXTURE_2D)
            gl.glDisable(gl.GL_CULL_FACE)
            x,y,z = player.position
            gl.glTranslatef(x, y-player.FEET_OFFSET+player.HEIGHT, z)
            gl.glRotatef(-player.rotation[1], 0,1,0)
            scale = player.HEIGHT/32.
            gl.glScalef(scale,-scale,scale)
            for bone, index in self.lists.items():
                gl.glPushMatrix()
                gl.glTranslatef(*PARTS[bone][2])
                angle = pose.get(bone, {}).get('rotation', (0.,0.,0.))[0]*strength
                gl.glRotatef(player.rotation[0] if bone == 'head' else angle, 1,0,0)
                gl.glCallList(index)
                gl.glPopMatrix()
        finally:
            gl.glPopMatrix()
            gl.glPopAttrib()
            gl.glUseProgram(old)

    def close(self):
        if self.lists:
            from OpenGL.GL import glDeleteLists
            for index in self.lists.values():
                glDeleteLists(index, 1)
            self.lists.clear()


def pre_init(api):
    with open(api.get_asset_path('walk.animation.json'), encoding='utf-8') as file:
        walk = api.get_service('geckolib')(json.load(file), 'walk')
    avatar = Avatar(walk)
    api.subscribe('render_player', avatar.render)
    api.on_unload(avatar.close)
