"""Import BOP climate table data and biome attributes for the native overworld."""

import json
from pathlib import Path
import re
from zipfile import ZipFile


def build(jar,src,out):
    tables={}
    for region,prefix in [('primary',''),('secondary','Secondary'),('rare','Rare')]:
        text=next(src.rglob(f'BOP{prefix}OverworldBiomeBuilder.java')).read_text(encoding='utf8')
        tables[region]={}
        for name,body in re.findall(r'(\w+_BOP) = new ResourceKey\[\]\[\]\{(.*?)\};',text,re.S):
            rows=[[(v.split('.')[-1].lower() if v.startswith('BOPBiomes.') else None) for v in
                   re.findall(r'(?:BOPBiomes|Biomes)\.\w+|\bnull\b',row)] for row in re.findall(r'\{([^{}]*)\}',body)]
            if len(rows)==5 and all(len(row)==5 for row in rows): tables[region][name]=rows
    biomes={}
    with ZipFile(jar) as z:
        for n in z.namelist():
            if not (n.startswith('data/biomesoplenty/worldgen/biome/') and n.endswith('.json')): continue
            data=json.loads(z.read(n)); ident=Path(n).stem
            biomes[ident]={k:data[k] for k in ('temperature','downfall','effects')}
            biomes[ident]['features']=[v.split(':')[1] for layer in data['features'] for v in layer if v.startswith('biomesoplenty:')]
    out.write_text(json.dumps({'regions':tables,'biomes':biomes},indent=1)+'\n',encoding='utf8')
    print(len(biomes),'biome definitions;',sum(map(len,tables.values())),'climate tables')


if __name__=='__main__':
    root=Path('mods_origin/compiled'); jar=next(root.glob('BiomesOPlenty-*.jar'))
    build(jar,root/'decompiled'/jar.stem/'src',Path('mods/biomesoplenty/rules.json'))
