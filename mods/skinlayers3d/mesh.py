"""Convert a standard 64x64 skin (top-down RGBA) to colored pixel surfaces.

Part-local coordinates are in pixels, Y down. Only exposed edges of contiguous
overlay pixels need side walls. No image library or graphics context is needed.
"""

# size, local corner, world-model pivot, base atlas, outer atlas
PARTS = {
    'head': ((8,8,8),(-4,-8,-4),(0,8,0),(0,0),(32,0)),
    'body': ((8,12,4),(-4,0,-2),(0,8,0),(16,16),(16,32)),
    'right_arm': ((4,12,4),(-4,0,-2),(-4,8,0),(40,16),(40,32)),
    'left_arm': ((4,12,4),(0,0,-2),(4,8,0),(32,48),(48,48)),
    'right_leg': ((4,12,4),(-2,0,-2),(-2,20,0),(0,16),(0,32)),
    'left_leg': ((4,12,4),(-2,0,-2),(2,20,0),(16,48),(0,48)),
}


def build_skin(rgba, slim=False):
    if len(rgba) != 64*64*4:
        raise ValueError('Expected a 64x64 RGBA player skin')
    mesh = {}
    for bone, (size, origin, _, base, overlay) in PARTS.items():
        w,h,d = size
        if slim and bone.endswith('_arm'):
            w = 3
            if bone == 'right_arm':
                origin = (-3,0,-2)
        quads = mesh[bone] = []
        faces = ( # atlas offset, face size, corner, pixel U/V vectors, outward normal
            ((d,0),(w,d),(0,0,d),(1,0,0),(0,0,-1),(0,-1,0)),
            ((d+w,0),(w,d),(0,h,0),(1,0,0),(0,0,1),(0,1,0)),
            ((0,d),(d,h),(0,0,d),(0,0,-1),(0,1,0),(-1,0,0)),
            ((d,d),(w,h),(0,0,0),(1,0,0),(0,1,0),(0,0,-1)),
            ((d+w,d),(d,h),(w,0,0),(0,0,1),(0,1,0),(1,0,0)),
            ((2*d+w,d),(w,h),(w,0,d),(-1,0,0),(0,1,0),(0,0,1)),
        )
        for atlas in (base, overlay):
            raised = atlas == overlay
            for (du,dv),(fw,fh),corner,u,v,n in faces:
                u0,v0 = atlas[0]+du, atlas[1]+dv
                for y in range(fh):
                    for x in range(fw):
                        pix = ((v0+y)*64+u0+x)*4
                        color = tuple(rgba[pix:pix+4])
                        if not color[3]:
                            continue
                        quad = tuple(tuple(origin[k]+corner[k]+(x+a)*u[k]+(y+b)*v[k]
                                           for k in range(3)) for a,b in ((0,0),(1,0),(1,1),(0,1)))
                        if not raised:
                            quads.append((color, quad))
                            continue
                        outer = tuple(tuple(c+.5*nk for c,nk in zip(p,n)) for p in quad)
                        quads.append((color, outer))
                        for edge,(nx,ny) in enumerate(((x,y-1),(x+1,y),(x,y+1),(x-1,y))):
                            if 0 <= nx < fw and 0 <= ny < fh and rgba[((v0+ny)*64+u0+nx)*4+3]:
                                continue
                            j = (edge+1)%4
                            quads.append((color, (quad[edge],quad[j],outer[j],outer[edge])))
    return mesh
