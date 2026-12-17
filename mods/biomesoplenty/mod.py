"""Overworld middle/plateau/shore biome mapping and native surface decoration."""

from bisect import bisect_right
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from game.resourcepacks import Asset
from game.world.gen_worker import BLOCK_NAMES, BLOCK_IDS, coordinate_seed


WOODS=('redwood','fir','maple','jacaranda','origin_oak','dead','magic','umbran')
SURFACES=('black_sand','white_sand','orange_sand','origin_grass_block','dried_salt','lavender')
BLOCKS=(*SURFACES,*(w+s for w in WOODS for s in ('_log','_leaves')))
PREFIX='biomesoplenty_'


class BiomePack:
    def __init__(self,rules):
        self.tables=rules['regions']; self.biomes=rules['biomes']
        self.palette=(*BLOCK_NAMES,*(PREFIX+b for b in BLOCKS)); self.ids={n:i for i,n in enumerate(self.palette)}

    def select(self,region,world,x,z,base):
        o=world._noise_offsets; noise=world.perlinBiomes.noise2d
        t=bisect_right((-.45,-.15,.2,.55),noise((x+o[10])/260,(z+o[11])/260))
        h=bisect_right((-.35,-.1,.1,.3),noise((x+o[12])/220,(z+o[13])/220))
        height=world.sample_height(x,z); weird=world._terrain_parameters(x,z)[2]
        rare=self.tables['rare']['RARE_BIOMES_BOP'][t][h] if region=='rare' else None
        table=self.tables['primary' if region=='rare' else region]
        kind='BEACH' if height<=world.SEA_LEVEL+1 else 'PLATEAU' if height>=90 else 'MIDDLE'
        core=table[kind+'_BIOMES_BOP'][t][h]; variant=table.get(kind+'_BIOMES_VARIANT_BOP')
        return rare or (variant[t][h] if weird>=0 and variant else None) or core

    def materials(self,ident):
        features=self.biomes[ident]['features']
        if ident.startswith(('volcan','volcano')): surface='black_sand'
        elif ident in ('dryland','wasteland','wasteland_steppe'): surface='orange_sand'
        elif ident in ('cold_desert','dune_beach'): surface='white_sand'
        elif ident=='origin_valley': surface='origin_grass_block'
        else: surface=None
        wood=None
        if any('tree' in v for v in features):
            wood=next((v for token,v in [('redwood','redwood'),('conifer','fir'),('fir_','fir'),('maple','maple'),('seasonal','maple'),
                         ('dead','dead'),('lavender','jacaranda'),('mystic','magic'),('ominous','umbran'),('origin','origin_oak')] if token in ident), 'oak')
        return surface,wood,('flower_lavender' in features)

    def color(self,ident,kind,colormaps):
        data=self.biomes.get(ident)
        if not data: return None
        value=data['effects'].get(kind+'_color')
        if value:
            rgb=int(value.removeprefix('#'),16) if isinstance(value,str) else value
            return (rgb>>16&255,rgb>>8&255,rgb&255)
        if kind in ('grass','foliage'):
            return getattr(colormaps,kind+'_map').sample(data['temperature'],data['downfall'])

    def decorate(self,world,origin,volume):
        # All workers return the same immutable base palette. Apply the current
        # registry only on the parent thread, before bulk OR sliced publication.
        out=volume.copy(); x0,z0=origin
        for ix in range(out.shape[1]):
            for iz in range(out.shape[2]):
                x,z=x0+ix,z0+iz; biome=world.sample_biome(x,z)
                if biome not in self.biomes: continue
                surface,wood,flowers=self.styles[biome]; top=world.sample_height(x,z)-world.MIN_Y
                col=out[:,ix,iz]; above=col[top+1:]
                above[np.isin(above,(9,10,11,12))]=0  # replace the native vegetation in this region
                if surface and col[top] in (2,3,5,7): col[top]=self.ids[PREFIX+surface]
                if not col[top]: continue
                if flowers and coordinate_seed(world.seed,x,0,z,921)%4==0: col[top+1]=self.ids[PREFIX+'lavender']
                if not wood: continue
                # Tree centers and their crowns agree across 4x4 chunk boundaries.
                gx,gz=x//8,z//8; key=coordinate_seed(world.seed,gx,0,gz,828); tx=gx*8+2+key%4; tz=gz*8+2+(key>>8)%4
                if abs(x-tx)>2 or abs(z-tz)>2 or world.sample_biome(tx,tz)!=biome: continue
                y=world.sample_height(tx,tz)-world.MIN_Y
                if world.is_cave(tx,world.MIN_Y+y,tz,world.MIN_Y+y): continue
                height=(8 if wood=='redwood' else 5)+(key>>12)%3
                log,leaf=(9,10) if wood=='oak' else (self.ids[PREFIX+wood+'_log'],self.ids[PREFIX+wood+'_leaves'])
                if x==tx and z==tz: col[y+1:y+height+1]=log; col[y+height+1]=leaf
                elif abs(x-tx)+abs(z-tz)<4: col[max(top+1,y+height-2):y+height+1]=leaf
        return out,self.palette


def pre_init(api):
    fabric=api.get_service('fabric-api')(); bus=api.get_service('glitchcore')(); regions=api.get_service('terrablender')()
    pack=BiomePack(json.loads(Path(api.get_asset_path('rules.json')).read_bytes())); pack.styles={n:pack.materials(n) for n in pack.biomes}
    # Read original artwork locally when installed. No JAR or third-party art is required to run.
    jar=next(Path('mods_origin/compiled').glob('BiomesOPlenty-*.jar'),None)
    archive=ZipFile(jar) if jar else None
    if archive: api.on_unload(archive.close)
    def art(name,fallback):
        key='assets/biomesoplenty/textures/block/'+name+'.png'
        return Asset(archive,key) if archive and key in archive.NameToInfo else str(Path('textures/blocks')/(fallback+'.png'))
    for name in BLOCKS:
        if name.endswith('_log'):
            side=art(name,'ts/log_oak s'); end=art(name+'_top','ts/log_oak t'); textures=(side,side,end,end,side,side)
        elif name.endswith('_leaves'):
            textures=art({'maple_leaves':'red_maple_leaves','dead_leaves':'dead_leaves'}.get(name,name),'leaves_oak')
        elif name=='origin_grass_block': textures=art('origin_grass_block_top','grass/grass_block_top')
        elif name=='lavender': textures=art(name,'sapling')
        else: textures=art(name,'sand')
        fabric.block(PREFIX+name,textures,'alpha' if name.endswith('_leaves') or name=='lavender' else 'solid')
    def register(event):
        for name,weight in [('primary',10),('secondary',8),('rare',2)]:
            event.registry.register('biomesoplenty:'+name,weight,lambda w,x,z,b,n=name:pack.select(n,w,x,z,b))
    bus.listen(bus.worldgen_event,register)
    # Fire during our own hook so the loader owns the registrations and their undo.
    bus.fire(bus.worldgen_event(regions))
    fabric.install('biome_surface_pack',pack)
    api.provide_service(lambda:pack)
