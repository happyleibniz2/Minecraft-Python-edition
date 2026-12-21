"""Automatic train motion, in blocks, seconds and blocks/s (one block ≈ one metre)."""

from bisect import bisect_right
from dataclasses import dataclass
import math


DEFAULT_LIMIT = 60.0  # km/h; link limits use the units shown in the builder
SPEED_STEPS = (25, 40, 60, 80, 120, 160)


def positive(value, maximum, label):
    try: value = float(value)
    except (TypeError, ValueError, OverflowError) as exc: raise ValueError(f'Invalid {label.lower()}') from exc
    if not math.isfinite(value) or not .01 <= value <= maximum:
        raise ValueError(f'{label} must be between 0.01 and {maximum}')
    return value


@dataclass(frozen=True)
class Performance:
    max_speed_kmh: float = 80.
    acceleration: float = 1.1
    braking: float = 1.2
    length: float = 16.

    @classmethod
    def from_vehicle(cls, vehicle):
        motion = vehicle.get('motion', {})
        if not isinstance(motion, dict): raise ValueError('Expected a vehicle motion object')
        return cls(positive(motion.get('maxSpeedKmh', 80), 600, 'Maximum speed'),
                   positive(motion.get('acceleration', 1.1), 10, 'Acceleration'),
                   positive(motion.get('braking', 1.2), 10, 'Service braking'),
                   positive(vehicle.get('length', 16), 256, 'Car length'))


class Leg:
    """Exact accelerate/cruise/brake curve between two permitted node speeds."""
    def __init__(self, length, v0, v1, limit, traction, brake):
        self.length, self.v0, self.v1 = length, v0, v1
        self.traction, self.brake = traction, brake
        # Solve the meeting point of v²=v0²+2ax and v²=v1²+2b(L-x).
        peak2 = (2*traction*brake*length + brake*v0*v0 + traction*v1*v1)/(traction+brake)
        self.peak = min(limit, math.sqrt(peak2))
        self.t_acc = max(0., (self.peak-v0)/traction)
        self.t_brake = max(0., (self.peak-v1)/brake)
        self.x_acc = (v0+self.peak)*self.t_acc/2
        self.x_brake = (v1+self.peak)*self.t_brake/2
        self.t_cruise = max(0., length-self.x_acc-self.x_brake)/self.peak
        self.duration = self.t_acc + self.t_cruise + self.t_brake

    def sample(self, t):
        if t < self.t_acc:
            return self.v0*t+.5*self.traction*t*t, self.v0+self.traction*t, 'Accelerating'
        if t < self.t_acc+self.t_cruise:
            return self.x_acc+self.peak*(t-self.t_acc), self.peak, 'Cruising'
        remaining = max(0., self.duration-t)
        return (max(0., self.length-remaining*(self.v1+.5*self.brake*remaining)),
                self.v1+self.brake*remaining, 'Braking')

    def time_at_distance(self, x):
        if x <= 0: return 0.
        if x >= self.length: return self.duration
        if x < self.x_acc:
            return 2*x/(self.v0+math.sqrt(self.v0**2+2*self.traction*x))
        rest = self.length-x
        if rest < self.x_brake:
            return self.duration-2*rest/(self.v1+math.sqrt(self.v1**2+2*self.brake*rest))
        return self.t_acc+(x-self.x_acc)/self.peak


class MotionPlan:
    """Both directions are planned once. Braking looks beyond the current link."""
    def __init__(self, path, stops, limits_kmh, performance):
        self.path, self.stops = path, stops
        self.chainage = [0.]
        self.tangents, self.legs = [], {}
        self.half_span = min(9., max(.5, performance.length*.34))
        lengths=[]
        for a,b in zip(path,path[1:]):
            length=math.dist(a,b)
            if not math.isfinite(length) or length<=0: raise ValueError('Invalid track segment')
            lengths.append(length); self.chainage.append(self.chainage[-1]+length)
            self.tangents.append(tuple((n-m)/length for m,n in zip(a,b)))
        limits=[min(v,performance.max_speed_kmh)/3.6 for v in limits_kmh]
        caps=[0.]*len(path)
        for i in range(1,len(path)-1):
            if stops[i]: continue
            dot=sum(a*b for a,b in zip(self.tangents[i-1],self.tangents[i]))
            bend=math.acos(max(-1.,min(1.,dot)))
            caps[i]=min(limits[i-1],limits[i])
            if bend>1e-4:
                radius=min(lengths[i-1],lengths[i],self.half_span*2)/bend
                caps[i]=min(caps[i],math.sqrt(max(1.,1.4*radius)))

        for step in (1,-1):
            order=list(range(len(path)))[::step]
            speeds=[caps[i] for i in order]; sections=[]
            for i,j in zip(order,order[1:]):
                k=min(i,j); bound=.65*min(performance.acceleration,performance.braking)
                gravity=max(-bound,min(bound,9.81*self.tangents[k][1]*step))
                # Bound gravity on voxel-scale ramps so even extreme buildable
                # grades remain climbable and every platform is reachable.
                sections.append((lengths[k],limits[k],performance.acceleration-gravity,performance.braking+gravity))
            for k in reversed(range(len(sections))):
                length,_,_,brake=sections[k]
                speeds[k]=min(speeds[k],math.sqrt(speeds[k+1]**2+2*brake*length))
            for k,(length,limit,traction,brake) in enumerate(sections):
                speeds[k+1]=min(speeds[k+1],math.sqrt(speeds[k]**2+2*traction*length))
                self.legs[order[k],step]=Leg(length,speeds[k],speeds[k+1],limit,traction,brake)

    def point(self, s):
        # Extend the end tangent for a virtual bogie overhanging a terminus.
        i=max(0,min(len(self.tangents)-1,bisect_right(self.chainage,s)-1))
        return tuple(v+d*(s-self.chainage[i]) for v,d in zip(self.path[i],self.tangents[i]))

    def body_pose(self, s, speed):
        mid=self.point(s); rear=self.point(s-self.half_span); front=self.point(s+self.half_span)
        dx,dy,dz=(f-r for f,r in zip(front,rear)); yaw=math.atan2(dx,dz)
        pitch=math.atan2(dy,math.hypot(dx,dz))
        a=math.atan2(mid[0]-rear[0],mid[2]-rear[2]); b=math.atan2(front[0]-mid[0],front[2]-mid[2])
        turn=math.atan2(math.sin(b-a),math.cos(b-a))
        roll=max(-4., min(4.,math.degrees(math.atan2(turn*speed**2/self.half_span,9.81))*.18))
        return (mid[0],mid[1]+.55,mid[2]),math.degrees(yaw),math.degrees(pitch),roll
