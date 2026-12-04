from collections import deque
from random import randint


class Explosion:
    def __init__(self, gl, pos, fr, bc):
        self.gl, self.pos, self.fr, self.bc = gl, list(pos), fr, bc

    def run(self):
        """Collect chained blasts iteratively and commit one block transaction."""
        centers = deque((tuple(self.pos),))
        visited_centers = set()
        removals = set()
        while centers:
            center = centers.popleft()
            if center in visited_centers:
                continue
            visited_centers.add(center)
            self.gl.particles.addParticle(
                center, self.bc, numbers=range(-15, 15), direction="down", count=100,
            )
            removals.add(center)
            radius_x = self.fr // 2 + randint(-1, 1)
            radius_y = self.fr // 2 + randint(-1, 1)
            radius_z = self.fr // 2 + randint(-1, 1)
            for x in range(-(self.fr // 2) + randint(-1, 1), radius_x + 1):
                for y in range(-(self.fr // 2) + randint(-1, 1), radius_y + 1):
                    for z in range(-(self.fr // 2) + randint(-1, 1), radius_z + 1):
                        position = (center[0] + x, center[1] + y, center[2] + z)
                        cube = self.gl.cubes.cubes.get(position)
                        if cube is None:
                            continue
                        removals.add(position)
                        if cube.name == "tnt" and position not in visited_centers:
                            centers.append(position)
        return self.gl.cubes.apply_block_batch(
            (position, None) for position in sorted(removals)
        )
