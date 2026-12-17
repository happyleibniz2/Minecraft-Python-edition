"""GPU-only moving lights: no world edits, baked mesh refreshes or save data."""

import math
from game.Lighting.SectionLighting import BLOCK_EMISSION

# Values from the supplied dynamiclights/item JSONs. Block-self sources use
# their native block emissions; water sensitivity is an item rule, not opacity.
RULES={'torch':(14,True),'soul_torch':(10,True),'redstone_torch':(7,True),'copper_torch':(14,True),
       'campfire':(15,True),'soul_campfire':(10,True),'lava_bucket':(15,True),'fire_charge':(10,True),
       'blaze_powder':(10,False),'blaze_rod':(10,False),'glow_berries':(14,False),
       'glow_ink_sac':(12,False),'glowstone_dust':(10,False),'nether_star':(8,False),
       'prismarine_crystals':(10,False),'spectral_arrow':(8,False)}


def luminance(item,underwater):
    value,sensitive=RULES.get(item,(BLOCK_EMISSION.get(item,0),False))
    return 0 if sensitive and underwater else value


class Lights:
    def __init__(self): self.sources=()

    def tick(self,scene,dt):
        p=scene.player; inv=getattr(p,'inventory',None); candidates=[]
        if inv is not None and not getattr(p,'is_spectator',False) and not getattr(p,'playerDead',False):
            stack=inv.inventory[inv.activeInventory]; value=luminance(stack[0],getattr(p,'in_water',False)) if stack[1] else 0
            if value: candidates.append((0,(*p.position,value)))
        water=getattr(getattr(scene,'cubes',None),'fluids',{})
        for drop in getattr(getattr(scene,'droppedBlock',None),'blocks',{}).values():
            distance=math.dist(p.position,drop.position)
            if distance>96: continue
            at=tuple(math.floor(n+.5) for n in drop.position); value=luminance(drop.name,at in water)
            if value: candidates.append((distance,(*drop.position,value)))
        candidates.sort(key=lambda v:v[0]); self.sources=tuple(v[1] for v in candidates[:8])

    def level(self,point):
        return max([0.,*(light-math.dist(point,(x,y,z))*15/7.75 for x,y,z,light in self.sources)])


def pre_init(api):
    fabric=api.get_service('fabric-api')(); lights=Lights(); fabric.install('moving_lights',lights)
    fabric.listen('end_client_tick',lights.tick); api.provide_service(lambda:lights)
