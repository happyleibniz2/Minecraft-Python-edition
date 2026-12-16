"""47-tile CTM. U/V axes agree with the actual six cube_vertices quads."""

# Set bits mean connected at left/right/top/bottom then TL/TR/BL/BR. A
# diagonal only affects a corner if both adjacent edges also connect.
MASKS = (0,2,3,1,10,9,14,11,47,143,95,63,8,138,203,73,6,5,7,13,31,79,207,175,
         12,174,255,93,142,75,46,139,127,191,111,159,4,38,55,21,39,29,23,77,223,239,15)
INDEX = {mask: index for index, mask in enumerate(MASKS)}
# (texture right, texture up): pyglet UV (0,0) is bottom-left.
AXES = (((0,0,1),(0,1,0)), ((0,0,-1),(0,1,0)), ((1,0,0),(0,0,1)),
        ((1,0,0),(0,0,-1)), ((-1,0,0),(0,1,0)), ((1,0,0),(0,1,0)))


class FaceTiles:
    def __init__(self, tiles):
        self.tiles = tiles

    def select(self, blocks, cube, face):
        u, v = AXES[face]
        x, y, z = cube.p

        def connected(a, b):
            p = (x+a*u[0]+b*v[0], y+a*u[1]+b*v[1], z+a*u[2]+b*v[2])
            return getattr(blocks.get(p), 'name', None) == cube.name

        mask = sum(1 << i for i,(a,b) in enumerate(((-1,0),(1,0),(0,1),(0,-1))) if connected(a,b))
        for i,(sides,a,b) in enumerate(((5,-1,1),(6,1,1),(9,-1,-1),(10,1,-1)), 4):
            if mask & sides == sides and connected(a,b):
                mask |= 1 << i
        return self.tiles[INDEX[mask]]
