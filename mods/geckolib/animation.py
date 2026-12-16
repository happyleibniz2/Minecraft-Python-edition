"""Pure sampler for the numeric subset of Bedrock .animation.json files."""

from bisect import bisect_right
from math import isfinite


def vector(value):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError('Expected a numeric XYZ vector')
    result = tuple(float(v) for v in value)
    if not all(map(isfinite, result)):
        raise ValueError('Non-finite axis')
    return result


class Track:
    def __init__(self, data):
        keys = []
        for raw_time, v in (data if isinstance(data, dict) else {0: data}).items():
            t = float(raw_time)
            if not isfinite(t) or t < 0:
                raise ValueError('Invalid key time')
            if isinstance(v, dict):
                start = vector(v.get('pre', v.get('vector', v.get('post'))))
                end = vector(v.get('post', v.get('vector', start)))
                mode = v.get('lerp_mode', 'linear')
            else:
                start = end = vector(v)
                mode = 'linear'
            if mode not in ('linear', 'step', 'catmullrom'):
                raise ValueError(f'Unsupported key interpolation: {mode}')
            keys.append((t, start, end, mode))
        if not keys:
            raise ValueError('Empty animation track')
        self.keys = sorted(keys)
        self.times = tuple(k[0] for k in self.keys)

    def sample(self, time):
        i = bisect_right(self.times, time)-1
        if i < 0:
            return self.keys[0][1]
        t, _, a, mode = self.keys[i]
        if i+1 == len(self.keys) or mode == 'step':
            return a
        t1, b, _, _ = self.keys[i+1]
        f = (time-t)/(t1-t)
        if mode == 'catmullrom':
            before = self.keys[max(0,i-1)][2]
            after = self.keys[min(len(self.keys)-1,i+2)][1]
            return tuple(.5*(2*x+(-p+y)*f+(2*p-5*x+4*y-q)*f*f+(-p+3*x-3*y+q)*f**3)
                         for p,x,y,q in zip(before,a,b,after))
        return tuple(x+(y-x)*f for x,y in zip(a,b))


class Clip:
    def __init__(self, data):
        self.tracks = {bone: {k: Track(v) for k,v in channels.items() if k in ('rotation','position','scale')}
                       for bone,channels in data['bones'].items()}
        last = max((t.times[-1] for tracks in self.tracks.values() for t in tracks.values()), default=0.)
        self.length = float(data.get('animation_length', last))
        if not isfinite(self.length) or self.length < last:
            raise ValueError('Invalid animation length')
        self.loop = data.get('loop', False)

    @classmethod
    def from_document(cls, document, name):
        return cls(document['animations'][name])

    def pose(self, elapsed):
        time = max(0., float(elapsed))
        if self.loop is True and self.length:
            time %= self.length
        elif time > self.length and self.loop != 'hold_on_last_frame':
            return {}
        return {bone:{channel:track.sample(time) for channel,track in tracks.items()}
                for bone,tracks in self.tracks.items()}
