"""One cached textured display list per rigid bone on the compatibility renderer."""

from io import BytesIO


class ModelView:
    def __init__(self):
        self.lists = {}; self.texture = None

    def clear(self,keep_rig=False):
        if self.lists and not keep_rig:
            from OpenGL import GL as gl
            for index in self.lists.values(): gl.glDeleteLists(index,1)
            self.lists.clear()
        if self.texture is not None:
            self.texture.delete(); self.texture = None

    def draw(self,player,rig,matrices,png):
        import pyglet
        pyglet.options['shadow_window'] = False
        from OpenGL import GL as gl
        program = int(gl.glGetIntegerv(gl.GL_CURRENT_PROGRAM))
        gl.glPushAttrib(gl.GL_ENABLE_BIT | gl.GL_CURRENT_BIT | gl.GL_TEXTURE_BIT | gl.GL_COLOR_BUFFER_BIT)
        gl.glPushMatrix()
        try:
            gl.glUseProgram(0); gl.glActiveTexture(gl.GL_TEXTURE0)
            if self.texture is None:
                self.texture = pyglet.image.load('player.png',file=BytesIO(png)).get_texture()
            tex = self.texture; gl.glEnable(tex.target); gl.glBindTexture(tex.target,tex.id)
            gl.glTexParameteri(tex.target,gl.GL_TEXTURE_MAG_FILTER,gl.GL_NEAREST)
            gl.glTexParameteri(tex.target,gl.GL_TEXTURE_MIN_FILTER,gl.GL_NEAREST)
            gl.glDisable(gl.GL_CULL_FACE); gl.glDisable(gl.GL_LIGHTING)
            gl.glColor4f(1,1,1,1); gl.glEnable(gl.GL_ALPHA_TEST); gl.glAlphaFunc(gl.GL_GREATER,.05)
            gl.glEnable(gl.GL_BLEND); gl.glBlendFunc(gl.GL_SRC_ALPHA,gl.GL_ONE_MINUS_SRC_ALPHA)
            x,y,z = player.position; gl.glTranslatef(x,y-player.FEET_OFFSET,z)
            gl.glRotatef(-player.rotation[1],0,1,0)
            scale = player.HEIGHT/32.; gl.glScalef(scale,scale,scale)
            for name,m in rig.meshes.items():
                if name not in self.lists:
                    idx = self.lists[name] = gl.glGenLists(1)
                    gl.glNewList(idx,gl.GL_COMPILE); gl.glBegin(gl.GL_TRIANGLES)
                    for i in m.indices:
                        gl.glTexCoord2f(*m.uvs[i]); gl.glVertex3f(*m.vertices[i])
                    gl.glEnd(); gl.glEndList()
                gl.glPushMatrix()
                try:
                    gl.glMultMatrixf(matrices[name].T.flatten().astype('f')); gl.glCallList(self.lists[name])
                finally: gl.glPopMatrix()
        finally:
            gl.glPopMatrix(); gl.glPopAttrib(); gl.glUseProgram(program)
