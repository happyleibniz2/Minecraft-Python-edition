"""Simulation state shared by water physics and persistence (no renderer)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FluidState:
    level: int = 0
    source: bool = False
    falling: bool = False


# The engine has only 8 water levels and 2 flags. These objects are frozen;
# flowing/editing one voxel replaces its dict entry, never mutates the value.
_WATER_STATES = tuple(FluidState(level, source, falling) for level in range(8)
                      for source in (False, True) for falling in (False, True))
SOURCE_WATER = _WATER_STATES[2]


def water_state(level, source, falling):
    level = max(0, min(7, int(level)))
    return _WATER_STATES[level * 4 + 2 * bool(source) + bool(falling)]


def water_face_vertices(pos, face_index, height, lower_height=0, gameTime=0.0):
    """Fluid-level geometry. Waves use shader time, not baked vertex offsets."""
    x, y, z = pos
    x0, x1 = x - 0.5, x + 0.5
    z0, z1 = z - 0.5, z + 0.5
    bottom = y - 0.5 + lower_height
    top = y - 0.5 + height
    faces = (
        (x0, bottom, z0, x0, bottom, z1, x0, top, z1, x0, top, z0),
        (x1, bottom, z1, x1, bottom, z0, x1, top, z0, x1, top, z1),
        (x0, bottom, z0, x1, bottom, z0, x1, bottom, z1, x0, bottom, z1),
        (x0, top, z0, x1, top, z0, x1, top, z1, x0, top, z1),
        (x1, bottom, z0, x0, bottom, z0, x0, top, z0, x1, top, z0),
        (x0, bottom, z1, x1, bottom, z1, x1, top, z1, x0, top, z1),
    )
    return faces[face_index]
