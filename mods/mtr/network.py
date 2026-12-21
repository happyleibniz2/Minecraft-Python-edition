"""Local transit network. Positions are block centers; speeds are blocks/second."""

from heapq import heappop, heappush
import math

from mods.mtr.doors import CLOSE_AT, DOOR_TIME, DWELL, OPEN_AT, clock
from mods.mtr.physics import DEFAULT_LIMIT, MotionPlan, Performance, positive

MAX_LINK = 256


def edge(a,b):
    return (a,b) if a < b else (b,a)


class Shuttle:
    def __init__(self, stock, plan, performance):
        self.stock, self.plan, self.performance = stock, plan, performance
        self.index, self.direction = 0, 1
        self.elapsed, self.dwell = 0., DWELL
        self.period = sum(leg.duration for leg in plan.legs.values()) + 2*(sum(plan.stops)-1)*DWELL

    @property
    def path(self): return self.plan.path

    @property
    def leg(self): return self.plan.legs[self.index,self.direction]

    @property
    def travelled(self): return self.leg.sample(self.elapsed)[0] if not self.dwell else 0.

    @property
    def speed(self): return self.leg.sample(self.elapsed)[1] if not self.dwell else 0.

    @property
    def motion(self): return self.leg.sample(self.elapsed)[2] if not self.dwell else 'At platform'

    @property
    def door_state(self): return clock(self.dwell)

    @property
    def doors_open(self):
        value,opening,_ = self.door_state
        return opening and value >= .5  # sufficient clearance; never board a closing door

    def endpoints(self):
        return self.path[self.index], self.path[self.index+self.direction]

    def pose(self):
        pos,yaw,pitch,_ = self.body_pose()
        return pos,yaw,pitch

    def body_pose(self):
        distance,speed,_ = self.leg.sample(self.elapsed) if not self.dwell else (0.,0.,'')
        chainage = self.plan.chainage[self.index]+self.direction*distance
        return self.plan.body_pose(chainage,speed)

    def passenger_eye(self,eye_height):
        pos,yaw,pitch,roll=self.body_pose()
        y,p,r=map(math.radians,(yaw,pitch,roll))
        # Feet rest on the banking car floor; keep the camera's vertical upright.
        up=(-math.cos(y)*math.sin(r)-math.sin(y)*math.sin(p)*math.cos(r),
            math.cos(p)*math.cos(r), math.sin(y)*math.sin(r)-math.cos(y)*math.sin(p)*math.cos(r))
        return [pos[0]+.35*up[0],pos[1]+.35*up[1]+eye_height,pos[2]+.35*up[2]]

    def next_boarding(self):
        """Time and platform of the first usable doorway, even across a long frame."""
        elapsed=DWELL-self.dwell; clearance=OPEN_AT+DOOR_TIME/2
        if self.dwell and elapsed<CLOSE_AT:
            return max(0.,clearance-elapsed),self.path[self.index]
        i=self.index+self.direction
        while not self.plan.stops[i]: i+=self.direction
        return self.eta(self.path[i])+clearance,self.path[i]

    def arrive(self):
        self.index += self.direction
        if self.index in (0,len(self.path)-1):
            self.direction *= -1
        self.elapsed = 0.
        self.dwell = DWELL if self.plan.stops[self.index] else 0.

    def advance(self, seconds):
        if not math.isfinite(seconds) or seconds<=0: return
        seconds %= self.period
        while seconds > 0:
            if self.dwell:
                spent = min(seconds,self.dwell)
                seconds -= spent
                self.dwell -= spent
                if self.dwell < 1e-10: self.dwell = 0.
                if seconds <= 0: break
            remaining = self.leg.duration-self.elapsed
            if seconds < remaining-1e-10:
                self.elapsed += seconds
                break
            seconds = max(0., seconds-remaining)
            self.arrive()

    def eta(self, stop):
        if stop not in self.path: return None
        if self.dwell and self.path[self.index] == stop: return 0.
        i, step = self.index, self.direction
        seconds = self.dwell - self.elapsed
        for _ in range(2*len(self.path)):
            j = i+step
            seconds += self.plan.legs[i,step].duration
            if self.path[j] == stop: return seconds
            if self.plan.stops[j]: seconds += DWELL
            if j in (0,len(self.path)-1): step *= -1
            i = j


class Network:
    def __init__(self):
        self.nodes = {}  # position -> station label or empty waypoint
        self.links = {}
        self.speed_limits = {}  # km/h, independent of decorative rail profile
        self.neighbors = {}
        self.cars = {}
        self.next_id = 1
        self.tickets = 0
        self.signs = {}
        self.objects = {}

    def node(self, pos, label):
        self.nodes[pos] = label
        self.neighbors.setdefault(pos, set())

    def connect(self, a, b, style, speed_limit=DEFAULT_LIMIT):
        if a not in self.nodes or b not in self.nodes or a == b:
            raise ValueError('Choose two different track nodes or platforms')
        if math.dist(a,b) > MAX_LINK:
            raise ValueError(f'Links are at most {MAX_LINK} blocks; add a waypoint')
        limit=positive(speed_limit,600,'Track speed limit')
        link=edge(a,b)
        if link in self.links and self.speed_limits[link]!=limit and any(
                any(edge(x,y)==link for x,y in zip(c.path,c.path[1:])) for c in self.cars.values()):
            raise ValueError('Withdraw the service before changing its track speed')
        self.links[link] = style; self.speed_limits[link]=limit
        self.neighbors[a].add(b)
        self.neighbors[b].add(a)

    def disconnect(self, a, b):
        link = edge(a,b)
        if link not in self.links: raise ValueError('These endpoints have no direct track')
        del self.links[link]
        del self.speed_limits[link]
        self.neighbors[a].discard(b); self.neighbors[b].discard(a)
        for n,car in list(self.cars.items()):
            if any(edge(p,q)==link for p,q in zip(car.path, car.path[1:])): del self.cars[n]

    def remove(self, p):
        self.signs.pop(p,None)
        self.objects.pop(p,None)
        self.nodes.pop(p,None)
        for q in self.neighbors.pop(p, ()):
            self.neighbors[q].discard(p)
            self.links.pop(edge(p,q),None)
            self.speed_limits.pop(edge(p,q),None)
        for number in [n for n,car in self.cars.items() if p in car.path]:
            del self.cars[number]

    def route(self, a, b):
        if not self.nodes.get(a) or not self.nodes.get(b) or a == b:
            raise ValueError('Dispatch between two different station platforms')
        heap, cost, parent = [(0.,a)], {a:0.}, {}
        while heap:
            dist,p = heappop(heap)
            if dist != cost[p]: continue
            if p == b:
                path = [b]
                while path[-1] != a: path.append(parent[path[-1]])
                return tuple(reversed(path))
            for q in self.neighbors[p]:
                next_dist = dist+math.dist(p,q)
                if next_dist < cost.get(q,math.inf):
                    parent[q], cost[q] = p, next_dist
                    heappush(heap,(next_dist,q))
        raise ValueError('No connected track between these platforms')

    def _shuttle(self,path,stock,performance):
        stops=tuple(bool(self.nodes[p]) for p in path)
        if not stops[0] or not stops[-1]: raise ValueError('Missing terminal platforms')
        limits=[self.speed_limits[edge(a,b)] for a,b in zip(path,path[1:])]
        return Shuttle(stock, MotionPlan(path,stops,limits,performance),performance)

    def dispatch(self, a, b, stock, vehicle=None):
        path = self.route(a,b)
        car = self._shuttle(path,stock,Performance.from_vehicle(vehicle or {}))
        number = self.next_id
        self.next_id += 1
        self.cars[number] = car
        return number

    def arrivals(self, stop, available):
        result = []
        for n,car in self.cars.items():
            if car.stock in available:
                eta = car.eta(stop)
                if eta is not None: result.append((eta,n))
        return sorted(result)

    def save(self):
        return dict(version=2,nodes=list(self.nodes.items()), links=[(a,b,s,self.speed_limits[a,b]) for (a,b),s in self.links.items()],
                    cars=[(n,dict(stock=c.stock,path=c.path,index=c.index,direction=c.direction,elapsed=c.elapsed,
                                  dwell=c.dwell,performance=vars(c.performance).copy())) for n,c in self.cars.items()], tickets=self.tickets,
                    signs=list(self.signs.items()), objects=list(self.objects.items()), next_id=self.next_id)

    @classmethod
    def load(cls, data):
        net = cls()
        if not isinstance(data,dict) or data.get('version') not in (1,2): return net
        for p,name in data.get('nodes',()): net.node(tuple(p),name)
        for a,b,style,*limit in data.get('links',()): net.connect(tuple(a),tuple(b),style,*limit)
        for n,record in data.get('cars',()):
            path=tuple(map(tuple,record['path'])); i=record.get('index',0); step=record.get('direction',1)
            if (step not in (-1,1) or not 0<=i<len(path) or not 0<=i+step<len(path)
                    or not all(edge(a,b) in net.links for a,b in zip(path,path[1:]))): continue
            if data['version']==1:
                perf=Performance(max_speed_kmh=positive(record.get('speed',8)*3.6,600,'Legacy speed'))
            else:
                p=record['performance']; perf=Performance.from_vehicle(dict(length=p['length'],motion=dict(
                    maxSpeedKmh=p['max_speed_kmh'],acceleration=p['acceleration'],braking=p['braking'])))
            car=net._shuttle(path,record['stock'],perf); car.index,car.direction=i,step
            dwell=float(record.get('dwell',0.)); elapsed=(car.leg.time_at_distance(record.get('travelled',0.)) if data['version']==1 else float(record['elapsed']))
            if not (0<=dwell<=DWELL and 0<=elapsed<=car.leg.duration): raise ValueError('Invalid saved train position')
            car.dwell,car.elapsed=dwell,elapsed; net.cars[int(n)]=car
        net.next_id = max(int(data.get('next_id',1)),max(net.cars,default=0)+1)
        net.tickets = int(data.get('tickets',0))
        net.signs = {tuple(p):s for p,s in data.get('signs',())}
        net.objects = {tuple(p):s for p,s in data.get('objects',())}
        return net
