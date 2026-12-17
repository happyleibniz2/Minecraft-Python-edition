"""Seeded weighted Voronoi regions; registry lifetime is the owning mod's."""

from functools import lru_cache
from game.world.gen_worker import coordinate_seed


@lru_cache(maxsize=4096)
def site(seed,cx,cz):
    key=coordinate_seed(seed,cx,0,cz,0x5442)
    return cx*128+16+(key&95),cz*128+16+((key>>8)&95),key>>16


class Regions:
    def __init__(self,api):
        self.api=api; self.regions={}; self.revision=0

    def register(self,name,weight,provider):
        if name in self.regions or weight<0: raise ValueError(f'Invalid region {name}')
        self.regions[name]=(weight,provider); self.revision+=1
        def remove():
            del self.regions[name]; self.revision+=1
        self.api.on_unload(remove)

    def pick(self,world,x,z,base):
        if not self.regions or base=='ocean': return None
        cx,cz=x//128,z//128
        _,ticket=min(((x-sx)**2+(z-sz)**2,t) for dx in (-1,0,1) for dz in (-1,0,1)
                     for sx,sz,t in (site(world.seed,cx+dx,cz+dz),))
        # The default vanilla overworld region keeps its share of terrain.
        ticket%=10+sum(w for w,_ in self.regions.values())
        if ticket<10: return None
        ticket-=10
        for weight,provider in self.regions.values():
            if ticket<weight: return provider(world,x,z,base)
            ticket-=weight


def pre_init(api):
    regions=Regions(api); api.get_service('fabric-api')().install('terrain_regions',regions)
    api.provide_service(lambda:regions)
