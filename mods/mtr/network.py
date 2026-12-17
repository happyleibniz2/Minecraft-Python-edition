"""Local transit network. Positions are block centers; speeds are blocks/second."""

from dataclasses import dataclass
from heapq import heappop, heappush
import math

DWELL = 10.  # PlatformSchema.dwellTime = 10000 ms
MAX_LINK = 256


def edge(a,b):
    return (a,b) if a < b else (b,a)


@dataclass
class Shuttle:
    stock: str
    path: tuple
    index: int = 0
    direction: int = 1
    travelled: float = 0.
    dwell: float = DWELL
    speed: float = 8.

    @property
    def doors_open(self):
        # Two poses representing MTR Vehicle.simulateStopped's door commands.
        elapsed = DWELL - self.dwell
        return 1. <= elapsed < max(DWELL / 2, DWELL - 4.2)

    def endpoints(self):
        return self.path[self.index], self.path[self.index+self.direction]

    def pose(self):
        a,b = self.endpoints()
        length = math.dist(a,b)
        f = self.travelled / length
        dx,dy,dz = (n-m for m,n in zip(a,b))
        return ((a[0]+dx*f, a[1]+.55+dy*f, a[2]+dz*f),
                math.degrees(math.atan2(dx,dz)), math.degrees(math.asin(dy/length)))

    def arrive(self, nodes):
        self.index += self.direction
        if self.index in (0,len(self.path)-1):
            self.direction *= -1
        self.travelled = 0.
        self.dwell = DWELL if nodes[self.path[self.index]] else 0.

    def advance(self, nodes, seconds):
        while seconds > 0:
            if self.dwell:
                spent = min(seconds,self.dwell)
                seconds -= spent
                self.dwell -= spent
                if seconds <= 0: break
            remaining = math.dist(*self.endpoints()) - self.travelled
            if seconds*self.speed < remaining:
                self.travelled += seconds*self.speed
                break
            seconds -= remaining/self.speed
            self.arrive(nodes)

    def eta(self, nodes, stop):
        if stop not in self.path: return None
        if self.dwell and self.path[self.index] == stop: return 0.
        i, step = self.index, self.direction
        seconds = self.dwell - self.travelled/self.speed
        for _ in range(2*len(self.path)):
            j = i+step
            seconds += math.dist(self.path[i],self.path[j])/self.speed
            if self.path[j] == stop: return seconds
            if nodes[self.path[j]]: seconds += DWELL
            if j in (0,len(self.path)-1): step *= -1
            i = j


class Network:
    def __init__(self):
        self.nodes = {}  # position -> station label or empty waypoint
        self.links = {}
        self.neighbors = {}
        self.cars = {}
        self.next_id = 1
        self.tickets = 0
        self.signs = {}
        self.objects = {}

    def node(self, pos, label):
        self.nodes[pos] = label
        self.neighbors.setdefault(pos, set())

    def connect(self, a, b, style):
        if a not in self.nodes or b not in self.nodes or a == b:
            raise ValueError('Choose two different track nodes or platforms')
        if math.dist(a,b) > MAX_LINK:
            raise ValueError(f'Links are at most {MAX_LINK} blocks; add a waypoint')
        self.links[edge(a,b)] = style
        self.neighbors[a].add(b)
        self.neighbors[b].add(a)

    def disconnect(self, a, b):
        link = edge(a,b)
        if link not in self.links: raise ValueError('These endpoints have no direct track')
        del self.links[link]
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

    def dispatch(self, a, b, stock):
        path = self.route(a,b)
        number = self.next_id
        self.next_id += 1
        self.cars[number] = Shuttle(stock,path)
        return number

    def arrivals(self, stop, available):
        result = []
        for n,car in self.cars.items():
            if car.stock in available:
                eta = car.eta(self.nodes,stop)
                if eta is not None: result.append((eta,n))
        return sorted(result)

    def save(self):
        return dict(version=1,nodes=list(self.nodes.items()), links=[(a,b,s) for (a,b),s in self.links.items()],
                    cars=[(n,vars(c).copy()) for n,c in self.cars.items()], tickets=self.tickets,
                    signs=list(self.signs.items()), objects=list(self.objects.items()), next_id=self.next_id)

    @classmethod
    def load(cls, data):
        net = cls()
        if not isinstance(data,dict) or data.get('version') != 1: return net
        for p,name in data.get('nodes',()): net.node(tuple(p),name)
        for a,b,style in data.get('links',()): net.connect(tuple(a),tuple(b),style)
        for n,record in data.get('cars',()):
            fields = dict(record,path=tuple(map(tuple,record['path'])))
            fields.pop('paused', None)  # v1 saves could contain the obsolete Joban hold
            car = Shuttle(**fields)
            if (len(car.path)>=2 and car.direction in (-1,1) and 0<=car.index<len(car.path)
                    and 0<=car.index+car.direction<len(car.path) and car.speed>0
                    and all(edge(a,b) in net.links for a,b in zip(car.path,car.path[1:]))):
                net.cars[int(n)] = car
        net.next_id = max(int(data.get('next_id',1)),max(net.cars,default=0)+1)
        net.tickets = int(data.get('tickets',0))
        net.signs = {tuple(p):s for p,s in data.get('signs',())}
        net.objects = {tuple(p):s for p,s in data.get('objects',())}
        return net
