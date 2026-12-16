"""Optional compiled terrain passes. All seed-dependent inputs are arguments.

No fast-math: cave/ore threshold comparisons and round-to-even heights must
agree with the original NumPy worker, including across chunk boundaries.
Decoration/bedrock still use the game's Python Random sequence in gen_worker.
"""

import math

import numpy as np
from numba import njit

from game.world.gen_worker import (
    _OCEAN, _BIG_MOUNTAINS, _MOUNTAINS, _DESERT, _TAIGA, _FOREST, _PLAINS,
    _AIR, _DIAMOND, _REDSTONE, _GOLD, _IRON, _LAPIS, _COAL, _EMERALD,
    _DIRT_LOOKUP, _STONE_LOOKUP, _C1, _C2, _C3, _M1, _M2, _INV_2_64,
)


@njit(inline='always')
def _grad(h, x, y, z):
    h &= 15
    u = y if h & 8 else x
    v = (x if h == 12 or h == 14 else z) if h & 12 else y
    return (u if h & 1 else -u) + (v if h & 2 else -v)


@njit(inline='always')
def _fade(t):
    return t*t*t * (t*(t*6 - 15) + 10)


@njit(inline='always')
def _mix(a, b, t):
    return a + t*(b - a)


@njit(cache=True)
def _noise(p, x, y, z):
    ix, iy, iz = math.floor(x), math.floor(y), math.floor(z)
    x, y, z = x-ix, y-iy, z-iz
    mask = p.size//2 - 1  # duplicated, power-of-two Perlin table
    ix, iy, iz = ix & mask, iy & mask, iz & mask
    a, b = p[ix]+iy, p[ix+1]+iy
    aa, ab, ba, bb = p[a]+iz, p[a+1]+iz, p[b]+iz, p[b+1]+iz
    u, v = _fade(x), _fade(y)
    lower = _mix(_mix(_grad(p[aa], x, y, z), _grad(p[ba], x-1, y, z), u),
                 _mix(_grad(p[ab], x, y-1, z), _grad(p[bb], x-1, y-1, z), u), v)
    if z == 0.0:  # all height/climate samples lie on this plane
        return lower
    upper = _mix(_mix(_grad(p[aa+1], x, y, z-1), _grad(p[ba+1], x-1, y, z-1), u),
                 _mix(_grad(p[ab+1], x, y-1, z-1), _grad(p[bb+1], x-1, y-1, z-1), u), v)
    return _mix(lower, upper, _fade(z))


@njit(cache=True)
def _cave(p, o, x, y, z, depth):
    threshold = 0.62 if depth < 5 else 0.46 - min(1.0, (depth-5)/48.0)*0.10
    if _noise(p, (x+o[0])/44, (y+o[14])/34, (z+o[1])/44) > threshold:
        return True
    return (abs(_noise(p, (x+o[4])/23, (y+o[15])/19, (z+o[5])/23)) < 0.045
            and abs(_noise(p, (x+o[8])/27, (y-o[14])/21, (z+o[9])/27)) < 0.045)


@njit(cache=True, nogil=True)
def column_fields(xs, zs, p, bp, o, sea, bottom, top):
    n = xs.size
    heights = np.empty(n, np.int64)
    biomes = np.empty(n, np.uint8)
    opened = np.empty(n, np.bool_)
    for i in range(n):
        x, z = xs[i], zs[i]
        continental = _noise(p, (x+o[0])/480, (z+o[1])/480, 0.)
        detail = _noise(p, (x+o[6])/45, (z+o[7])/45, 0.)
        if continental < -0.16:
            h = sea - 5 + (continental + 0.16)*72 + detail*5
        else:
            erosion = _noise(p, (x+o[2])/200, (z+o[3])/200, 0.)
            ridge = max(0., 1 - abs(_noise(p, (x+o[4])/120, (z+o[5])/120, 0.))*1.8)
            valley = abs(_noise(p, (x+o[8])/140, (z+o[9])/140, 0.))
            land = max(0., min(1., (continental + 0.18)/(0.28 + 0.18)))
            land = land*land*(3 - 2*land)
            h = sea + continental*18 + detail*5
            h += land*max(0., ridge-0.48)/0.52 * min(1.25, max(0., 0.65-erosion))*55
            h -= land*max(0., 0.16-valley)/0.16*10
        y = round(min(top-16, max(bottom+5, h)))
        if y < sea:
            biome = _OCEAN
        elif y >= 115:
            biome = _BIG_MOUNTAINS
        elif y >= 90:
            biome = _MOUNTAINS
        else:
            t = _noise(bp, (x+o[10])/260, (z+o[11])/260, 0.)
            humidity = _noise(bp, (x+o[12])/220, (z+o[13])/220, 0.)
            biome = (_DESERT if t > 0.24 and humidity < 0.08 else
                     _TAIGA if t < -0.22 else _FOREST if humidity > 0.14 else _PLAINS)
        heights[i], biomes[i] = y, biome
        opened[i] = biome != _OCEAN and y > bottom+4 and _cave(p, o, x, y, z, 0)
    return heights, biomes, opened


@njit(inline='always')
def _random_at(seed, x, y, z, salt):
    v = seed ^ np.uint64(salt) ^ (np.uint64(x)*_C1) ^ (np.uint64(y)*_C2) ^ (np.uint64(z)*_C3)
    v = (v ^ (v >> np.uint64(30)))*_M1
    v = (v ^ (v >> np.uint64(27)))*_M2
    return float(v ^ (v >> np.uint64(31))) * _INV_2_64


@njit(cache=True)
def _ore(seed, x, y, z, biome, stone):
    if _random_at(seed, x, y, z, 0xAF) >= 0.72:
        return stone
    s = _random_at(seed, x//2, y//2, z//2, 0xAE)
    total = 0.
    if y <= 16:
        deep = min(1., (16-y)/80.)
        total = 0.0015 + deep*0.007
        if s < total:
            return _DIAMOND
        total += 0.002 + deep*0.008
        if s < total:
            return _REDSTONE
    if y <= 32:
        total += 0.004
        if s < total:
            return _GOLD
    total += 0.002 + max(0., 1-abs(y-16)/96.)*0.012
    if s < total:
        return _IRON
    total += max(0., 1-abs(y)/64.)*0.005
    if s < total:
        return _LAPIS
    total += max(0., 1-abs(y-96)/128.)*0.014
    if s < total:
        return _COAL
    if (biome == _MOUNTAINS or biome == _BIG_MOUNTAINS) and -16 <= y <= 256 and s < total+0.004:
        return _EMERALD
    return stone


# random.Random(int) seeds MT19937 with little-endian 32-bit words. Its
# init_by_array starts from the same init_genrand(19650218) table every time.
# Batch independent columns across the inner loop so LLVM can vectorize the
# expensive recurrence. Only generate a short prefix; Python replays the
# original unlimited generator if rejection sampling ever exhausts it.
def _mt_template():
    value = 19650218
    table = [value]
    for i in range(1, 624):
        value = (1812433253 * (value ^ (value >> 30)) + i) & 0xffffffff
        table.append(value)
    return np.array(table, dtype=np.uint32)


_MT_TEMPLATE = _mt_template()


@njit(cache=True, nogil=True)
def decoration_words(seeds):
    n = len(seeds)
    mt = np.empty((624, n), dtype=np.uint32)
    previous = np.full(n, _MT_TEMPLATE[0], dtype=np.uint32)
    low = seeds.astype(np.uint32)
    high = (seeds >> np.uint64(32)).astype(np.uint32)
    for k in range(624):
        i = k+1 if k < 623 else 1
        for j in range(n):
            old = _MT_TEMPLATE[i] if k < 623 else mt[1,j]
            p = previous[j]
            key = high[j] + 1 if (k & 1 and high[j] != 0) else low[j]
            mt[i,j] = (old ^ ((p ^ (p >> 30))*1664525)) + key
            previous[j] = mt[i,j]
    for k in range(623):
        i = k+2 if k < 622 else 1
        for j in range(n):
            p = previous[j]
            mt[i,j] = (mt[i,j] ^ ((p ^ (p >> 30))*1566083941)) - i
            previous[j] = mt[i,j]
    mt[0,:] = 0x80000000
    words = np.empty((n, 24), dtype=np.uint32)
    for i in range(24):
        for j in range(n):
            y = (mt[i,j] & 0x80000000) | (mt[i+1,j] & 0x7fffffff)
            y = mt[i+397,j] ^ (y >> 1) ^ (0x9908b0df if y & 1 else 0)
            y ^= y >> 11
            y ^= (y << 7) & 0x9d2c5680
            y ^= (y << 15) & 0xefc60000
            words[j,i] = y ^ (y >> 18)
    return words


@njit(cache=True, nogil=True)
def fill_underground(out, x0, z0, bottom, heights, biomes, depths, p, o, seed):
    for lx in range(out.shape[1]):
        for lz in range(out.shape[2]):
            x, z = x0+lx, z0+lz
            height, biome, depth_limit = heights[lx,lz], biomes[lx,lz], depths[lx,lz]
            for ly in range(height-bottom):
                y, depth = ly+bottom, height-(ly+bottom)
                if ly > 4 and _cave(p, o, x, y, z, depth):
                    block = _AIR
                elif depth <= depth_limit:
                    block = _DIRT_LOOKUP[biome]
                else:
                    block = _ore(seed, x, y, z, biome, _STONE_LOOKUP[biome])
                out[ly,lx,lz] = block
