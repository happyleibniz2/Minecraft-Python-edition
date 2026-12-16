import random
import math
import threading

import numpy as np

# Coefficients of grad(h, x, y, z) for each low nibble. A batch can gather
# these directly instead of constructing a chain of np.where temporaries.
_GX = np.array((-1,1,-1,1,-1,1,-1,1,0,0,0,0,-1,0,1,0), dtype=np.int8)
_GY = np.array((-1,-1,1,1,0,0,0,0,-1,1,-1,1,-1,1,-1,1), dtype=np.int8)
_GZ = np.array((0,0,0,0,-1,-1,1,1,-1,-1,1,1,0,-1,0,1), dtype=np.int8)

class PerlinNoise(threading.Thread):
    def __call__(self, x, y):
        """Sum the octaves at (x, y).

        The octave table lists every scale twice, so each unique scale is
        evaluated once here and its weight doubled. That halves the noise work
        while producing bit-identical results.
        """
        cache = self._cache
        key = (x, y)
        cached = cache.get(key)
        if cached is not None:
            return cached

        total = 0.0
        noise2d = self.noise2d
        for scale, weight in self._octaves:
            total += noise2d(x * scale, y * scale) * weight
        value = int(total * self.avg)

        if len(cache) >= self._cache_limit:
            cache.clear()
        cache[key] = value
        return value

    def __init__(self, seed=10000, mh=0):
        super().__init__()
        self.m = 65536
        p = list(range(self.m))
        random.Random(seed).shuffle(p)
        self.p = p + p
        p = self.perlins = tuple((1 / i, i) for i in (16, 20, 22, 31, 32, 64, 512) for j in range(2))
        self.pp = p
        self.avg = mh * len(p) / sum(f + i for f, i in p)

        # collapse the duplicated octaves into (scale, combined weight)
        combined = {}
        for scale, height in p:
            combined[scale] = combined.get(scale, 0) + height
        self._octaves = tuple(combined.items())

        # terrain and biome lookups repeat the same columns constantly
        self._cache = {}
        self._cache_limit = 1 << 16

        # NumPy mirror of the permutation table.  Keeping this around means a
        # batched terrain pass only pays the list -> ndarray conversion once,
        # instead of once per noise field.
        self._p_np = np.asarray(self.p, dtype=np.int64)

    def updateAvg(self, mh):
        self.avg = mh * len(self.pp) / sum(f + i for f, i in self.pp)
        self._cache.clear()

    def noise2d(self, x, y):
        """``noise`` with z fixed at 0, inlined for speed.

        Note this is *not* plain 2D noise: with z = 0 the original still
        interpolates between the z and z-1 lattice planes (w = fade(0) = 0
        selects the first, but ``grad`` still consumes z). The maths below is
        therefore kept identical to ``noise`` and only avoids recomputing
        floors, modulo and attribute lookups.
        """
        p = self.p
        m = self.m
        xf = math.floor(x)
        yf = math.floor(y)
        X = xf % m
        Y = yf % m
        x -= xf
        y -= yf

        u = x * x * x * (x * (x * 6 - 15) + 10)
        v = y * y * y * (y * (y * 6 - 15) + 10)

        A = p[X] + Y
        B = p[X + 1] + Y
        AA = p[A]
        AB = p[A + 1]
        BA = p[B]
        BB = p[B + 1]

        grad = self.grad
        x1 = x - 1
        y1 = y - 1
        # w = fade(0) = 0, so only the z-plane terms survive the outer lerp
        a = grad(p[AA], x, y, 0)
        b = grad(p[BA], x1, y, 0)
        c = grad(p[AB], x, y1, 0)
        d = grad(p[BB], x1, y1, 0)
        lower = (a + u * (b - a))
        upper = (c + u * (d - c))
        return lower + v * (upper - lower)

    @staticmethod
    def _grad_many(h, x, y, z):
        """Vectorised version of :meth:`grad` (same branchless formula)."""
        h = h & 15
        return _GX[h] * x + _GY[h] * y + _GZ[h] * z

    def noise2d_many(self, x, y):
        """Evaluate :meth:`noise2d` for NumPy arrays in one pass.

        The maths is intentionally identical to the scalar implementation;
        only the Python loop is replaced with array operations.  This is the
        hot path used by chunk generation.
        """
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        p = self._p_np
        m = self.m

        xf = np.floor(x)
        yf = np.floor(y)
        X = xf.astype(np.int64) % m
        Y = yf.astype(np.int64) % m
        x = x - xf
        y = y - yf

        u = x * x * x * (x * (x * 6 - 15) + 10)
        v = y * y * y * (y * (y * 6 - 15) + 10)

        A = p[X] + Y
        B = p[X + 1] + Y
        AA = p[A]
        AB = p[A + 1]
        BA = p[B]
        BB = p[B + 1]

        x1 = x - 1
        y1 = y - 1
        a = self._grad_many(p[AA], x, y, 0.0)
        b = self._grad_many(p[BA], x1, y, 0.0)
        c = self._grad_many(p[AB], x, y1, 0.0)
        d = self._grad_many(p[BB], x1, y1, 0.0)
        lower = a + u * (b - a)
        upper = c + u * (d - c)
        return lower + v * (upper - lower)

    def noise_many(self, x, y, z):
        """Evaluate the full 3-D :meth:`noise` for NumPy arrays."""
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        z = np.asarray(z, dtype=np.float64)
        p = self._p_np
        m = self.m

        xf = np.floor(x)
        yf = np.floor(y)
        zf = np.floor(z)
        X = xf.astype(np.int64) % m
        Y = yf.astype(np.int64) % m
        Z = zf.astype(np.int64) % m
        x = x - xf
        y = y - yf
        z = z - zf

        u = x * x * x * (x * (x * 6 - 15) + 10)
        v = y * y * y * (y * (y * 6 - 15) + 10)
        w = z * z * z * (z * (z * 6 - 15) + 10)

        A = p[X] + Y
        AA = p[A] + Z
        AB = p[A + 1] + Z
        B = p[X + 1] + Y
        BA = p[B] + Z
        BB = p[B + 1] + Z

        x1, y1, z1 = x - 1, y - 1, z - 1
        grad = self._grad_many
        a = grad(p[AA], x, y, z)
        b = grad(p[BA], x1, y, z)
        c = grad(p[AB], x, y1, z)
        d = grad(p[BB], x1, y1, z)
        e = grad(p[AA + 1], x, y, z1)
        f = grad(p[BA + 1], x1, y, z1)
        g = grad(p[AB + 1], x, y1, z1)
        h = grad(p[BB + 1], x1, y1, z1)

        lower_y = a + u * (b - a)
        upper_y = c + u * (d - c)
        lower = lower_y + v * (upper_y - lower_y)
        lower_y = e + u * (f - e)
        upper_y = g + u * (h - g)
        upper = lower_y + v * (upper_y - lower_y)
        return lower + w * (upper - lower)

    def fade(self, t): return t * t * t * (t * (t * 6 - 15) + 10)

    def lerp(self, t, a, b): return a + t * (b - a)

    def grad(self, hash, x, y, z):
        h = hash & 15
        u = y if h & 8 else x
        v = (x if h == 12 or h == 14 else z) if h & 12 else y
        return (u if h & 1 else -u) + (v if h & 2 else -v)

    def noise(self, x, y, z=0):
        p, fade, lerp, grad = self.p, self.fade, self.lerp, self.grad
        xf, yf, zf = math.floor(x), math.floor(y), math.floor(z)
        X, Y, Z = xf % self.m, yf % self.m, zf % self.m
        x -= xf
        y -= yf
        z -= zf
        u, v, w = fade(x), fade(y), fade(z)
        A = p[X] + Y
        AA = p[A] + Z
        AB = p[A + 1] + Z
        B = p[X + 1] + Y
        BA = p[B] + Z
        BB = p[B + 1] + Z
        return lerp(w, lerp(v, lerp(u, grad(p[AA], x, y, z), grad(p[BA], x - 1, y, z)),
                            lerp(u, grad(p[AB], x, y - 1, z), grad(p[BB], x - 1, y - 1, z))),
                    lerp(v, lerp(u, grad(p[AA + 1], x, y, z - 1), grad(p[BA + 1], x - 1, y, z - 1)),
                         lerp(u, grad(p[AB + 1], x, y - 1, z - 1), grad(p[BB + 1], x - 1, y - 1, z - 1))))


class NoiseGeneratorPerlin:  # Used in Normal Minecraft
    def __init__(self):
        self.permutations = [0] * 512
        self.xCoord_03 = random.random() * 256.0
        self.yCoord_03 = random.random() * 256.0
        self.zCoord_03 = random.random() * 256.0

        for j in range(256):
            self.permutations[j] = j

        for j in range(256):
            k = random.randint(j, 255)
            self.permutations[j], self.permutations[k] = self.permutations[k], self.permutations[j]
            self.permutations[j + 256] = self.permutations[j]

    def generate_noise(self, d, d1, d2):
        d3 = d + self.xCoord_03
        d4 = d1 + self.yCoord_03
        d5 = d2 + self.zCoord_03
        i = int(d3) & 255
        j = int(d4) & 255
        k = int(d5) & 255
        d3 -= int(d3)
        d4 -= int(d4)
        d5 -= int(d5)
        d6 = d3 * d3 * d3 * (d3 * (d3 * 6.0 - 15.0) + 10.0)
        d7 = d4 * d4 * d4 * (d4 * (d4 * 6.0 - 15.0) + 10.0)
        d8 = d5 * d5 * d5 * (d5 * (d5 * 6.0 - 15.0) + 10.0)
        l = self.permutations[i] + j
        i1 = self.permutations[l] + k
        j1 = self.permutations[l + 1] + k
        l1 = self.permutations[i + 1] + j
        i2 = self.permutations[l1] + k
        j2 = self.permutations[l1 + 1] + k
        return self.lerp(d8, self.lerp(d7, self.lerp(d6, self.grad(self.permutations[i1], d3, d4, d5),
                                                     self.grad(self.permutations[i2], d3 - 1.0, d4, d5)),
                                       self.lerp(d6, self.grad(self.permutations[j1], d3, d4 - 1.0, d5),
                                                 self.grad(self.permutations[j2], d3 - 1.0, d4 - 1.0, d5))),
                         self.lerp(d7, self.lerp(d6, self.grad(self.permutations[i1 + 1], d3, d4, d5 - 1.0),
                                                 self.grad(self.permutations[i2 + 1], d3 - 1.0, d4, d5 - 1.0)),
                                   self.lerp(d6, self.grad(self.permutations[j1 + 1], d3, d4 - 1.0, d5 - 1.0),
                                             self.grad(self.permutations[j2 + 1], d3 - 1.0, d4 - 1.0, d5 - 1.0))))

    def lerp(self, d, d1, d2):
        return d1 + d * (d2 - d1)

    def func_4110_a(self, i, d, d1):
        j = i & 15
        d2 = (1 - ((j & 8) >> 3)) * d
        d3 = d1 if j >= 4 else 0.0
        return (-d2 if j & 1 else d2) + (-d3 if j & 2 else d3)

    def grad(self, i, d, d1, d2):
        j = i & 15
        d3 = d1 if j >= 8 else d
        d4 = d2 if j >= 4 else (d1 if j in (12, 14) else d)
        return (-d3 if j & 1 else d3) + (-d4 if j & 2 else d4)

    def func_801_a(self, d, d1):
        return self.generate_noise(d, d1, 0.0)

    def func_805_a(self, ad, d, d1, d2, i, j, k, d3, d4, d5, d6):
        if j == 1:
            for i4 in range(i):
                d15 = (d + i4) * d3 + self.xCoord_03
                j4 = int(d15)
                if d15 < j4:
                    j4 -= 1
                k4 = j4 & 255
                d15 -= j4
                d18 = d15 * d15 * d15 * (d15 * (d15 * 6.0 - 15.0) + 10.0)
                for l4 in range(k):
                    d20 = (d2 + l4) * d5 + self.zCoord_03
                    j5 = int(d20)
                    if d20 < j5:
                        j5 -= 1
                    i6 = j5 & 255
                    d20 -= j5
                    d22 = d20 * d20 * d20 * (d20 * (d20 * 6.0 - 15.0) + 10.0)
                    l = self.permutations[k4] + 0
                    j1 = self.permutations[l] + i6
                    k1 = self.permutations[k4 + 1] + 0
                    k6 = self.permutations[k1] + i6
                    d9 = self.lerp(d18, self.func_4110_a(self.permutations[j1], d15, d20),
                                   self.grad(self.permutations[k6], d15 - 1.0, 0.0, d20))
                    d11 = self.lerp(d18, self.grad(self.permutations[j1 + 1], d15, 0.0, d20 - 1.0),
                                    self.grad(self.permutations[k6 + 1], d15 - 1.0, 0.0, d20 - 1.0))
                    d26 = self.lerp(d22, d9, d11)
                    ad[i4] += d26 / d6
        else:
            i1 = 0
            d7 = 1.0 / d6
            i2 = -1
            for l4 in range(i):
                d20 = (d + l4) * d3 + self.xCoord_03
                j5 = int(d20)
                if d20 < j5:
                    j5 -= 1
                i6 = j5 & 255
                d20 -= j5
                d22 = d20 * d20 * d20 * (d20 * (d20 * 6.0 - 15.0) + 10.0)
                for l in range(k):
                    d24 = (d2 + l) * d5 + self.zCoord_03
                    k6 = int(d24)
                    if d24 < k6:
                        k6 -= 1
                    l6 = k6 & 255
                    d24 -= k6
                    d25 = d24 * d24 * d24 * (d24 * (d24 * 6.0 - 15.0) + 10.0)
                    for i7 in range(j):
                        d26 = (d1 + i7) * d4 + self.yCoord_03
                        j7 = int(d26)
                        if d26 < j7:
                            j7 -= 1
                        k7 = j7 & 255
                        d26 -= j7
                        d27 = d26 * d26 * d26 * (d26 * (d26 * 6.0 - 15.0) + 10.0)
                        if i7 == 0 or k7 != i2:
                            i2 = k7
                            j2 = self.permutations[i6] + k7
                            k2 = self.permutations[j2] + l6
                            l2 = self.permutations[j2 + 1] + l6
                            i3 = self.permutations[i6 + 1] + k7
                            k3 = self.permutations[i3] + l6
                            l3 = self.permutations[i3 + 1] + l6
                            d13 = self.lerp(d22, self.grad(self.permutations[k2], d20, d26, d24),
                                            self.grad(self.permutations[k3], d20 - 1.0, d26, d24))
                            d15 = self.lerp(d22, self.grad(self.permutations[l2], d20, d26 - 1.0, d24),
                                            self.grad(self.permutations[l3], d20 - 1.0, d26 - 1.0, d24))
                            d16 = self.lerp(d22, self.grad(self.permutations[k2 + 1], d20, d26, d24 - 1.0),
                                            self.grad(self.permutations[k3 + 1], d20 - 1.0, d26, d24 - 1.0))
                            d18 = self.lerp(d22, self.grad(self.permutations[l2 + 1], d20, d26 - 1.0, d24 - 1.0),
                                            self.grad(self.permutations[l3 + 1], d20 - 1.0, d26 - 1.0, d24 - 1.0))
                        d28 = self.lerp(d27, d13, d15)
                        d29 = self.lerp(d27, d16, d18)
                        d30 = self.lerp(d25, d28, d29)
                        ad[i1] += d30 / d7
                        i1 += 1
