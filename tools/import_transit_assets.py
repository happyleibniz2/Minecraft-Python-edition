"""Build small data-only transit packs from the six extracted reference mods.

Run from the repo root: python tools/import_transit_assets.py (requires Pillow).
Retain vehicle assembly coordinates and UVs; discard editor history, embedded
previews, sounds, scripts, classes and duplicate high-resolution texture data.
"""

import io
import json
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PIL import Image


# Block id, player-facing label, network behavior, upstream texture path.
KITS = {
    'mtr': [
        ('platform','Station platform','station','block/platform_hk_1'),
        ('rail_node','Track waypoint','node','block/metal'),
        ('pids','Passenger information display','display','block/pids_1'),
        ('railway_sign','Railway sign','sign','block/metal'),
        ('connector','Rail connector','connector','item/rail_connector_60'),
        ('dashboard','Dispatch dashboard','dispatch','item/railway_dashboard'),
        ('object_brush','Station scenery brush','brush','item/railway_sign_pole'),
        ('basic_driver_key','Basic driver key','key','item/driver_key'),
        ('guard_key','Guard key','key','item/driver_key'),
        ('advanced_driver_key','Advanced driver key','key','item/driver_key'),
        ('creative_driver_key','Creative driver key','key','item/driver_key')],
    'jsblock': [('departure_timer','Joban departure timer','departure','block/countdown_timer'),
                ('rv_pids','Railway Vision PIDS','display','block/pids/rv_default'),
                ('operator_button','Operator button','operator','block/operator_button'),
                ('buffer_stop','East Rail buffer stop','node','block/buffer_stop')],
    'londonunderground': [('platform_tfl_1','London Underground platform','station','block/tube_platforms/platform_edge'),
                          ('roundel','Underground roundel','sign','block/londonunderground'),
                          ('pids_northern','Northern line PID','display','block/metal')],
    'londonundergroundtrains': [],
    'russianmetro': [('moscow_new_ticket_machine','Moscow ticket machine','ticket','block/moscow_new_ticket_machine'),
                     ('moscow_old_ticket_barrier_entrance','Moscow ticket barrier','gate','block/moscow_old_ticket_barrier_neutral'),
                     ('metro_logo','Moscow Metro emblem','sign','block/moscow_metro_logo'),
                     ('train_stop_sign','First car stop sign','node','block/train_stop_sign')],
    'tjmetro': [('platform_tj_1','Tianjin Metro platform','station','block/marble_gray'),
                ('pids_tianjin','Tianjin passenger information','display','block/pids_tianjin'),
                ('ticket_barrier_tianjin','Tianjin transfer gate','gate','block/ticket_barrier_tianjin'),
                ('logo','Tianjin Metro logo','sign','block/logo')],
}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def station_models(assets, ns, files, refs):
    """Resolve one static appearance per blockstate, including inherited MTR
    models. Runtime props need neither a Java block-state mapper nor Blockbench.
    """
    from functools import lru_cache
    core = next(assets.parent.parent.glob('MTR-fabric-*/assets'))
    lang_path = assets/ns/'lang/en_us.json'
    lang = json.loads(lang_path.read_bytes()) if lang_path.is_file() else {}

    @lru_cache(maxsize=None)
    def inherit(ref):
        domain, path = (ref if ':' in ref else 'minecraft:'+ref).split(':',1)
        for root in (assets,core):
            source = root/domain/'models'/(path+'.json')
            if source.is_file():
                d = json.loads(source.read_bytes())
                base,tex = inherit(d['parent']) if 'parent' in d else ([],{})
                return d.get('elements',base),dict(tex,**d.get('textures',{}))
        if domain=='minecraft' and path in ('block/cube_all','block/cube_column','block/cube_bottom_top','block/cube'):
            faces = {}
            for side in ('up','down','east','west','north','south'):
                material = {'block/cube_all':'all','block/cube_column':'end' if side in ('up','down') else 'side',
                            'block/cube_bottom_top':{'up':'top','down':'bottom'}.get(side,'side')}.get(path,side)
                faces[side] = {'texture':'#'+material,'uv':[0,0,16,16]}
            return [{'from':[0,0,0],'to':[16,16,16],'faces':faces}],{}
        return [],{}

    objects = []
    for path in sorted((assets/ns/'blockstates').glob('*.json')):
        state = json.loads(path.read_bytes()); apps = list(state.get('variants',{}).values())
        apps.extend(m['apply'] for m in state.get('multipart',[]) if 'apply' in m)
        for app in apps:
            if isinstance(app,list): app=app[0]
            elements, tex = inherit(app['model'])
            if not elements: continue
            resolved = {}
            for key,ref in tex.items():
                seen=set()
                while ref.startswith('#') and ref not in seen:
                    seen.add(ref);ref=tex.get(ref[1:],'')
                if not ref or ref.startswith('#'):continue
                domain,name=(ref if ':' in ref else 'minecraft:'+ref).split(':',1)
                resource=f'{domain}:textures/{name}.png'; resolved[key]=resource;refs.add(resource)
            ident=ns+'_'+path.stem
            ref=f'{ns}:models/fixture/{path.stem}.json'
            files['assets/'+ref.replace(':','/')] = encoded(dict(elements=elements,textures=resolved,
                rotation=[app.get('x',0),app.get('y',0),0]))
            objects.append(dict(id=ident,name=lang.get('block.'+ns+'.'+path.stem,path.stem),modelResource=ref))
            break
    return objects


def build(root, dest):
    meta = json.loads((root/'fabric.mod.json').read_bytes())
    ns = meta['id']
    if ns not in KITS:
        return
    assets = root/'assets'
    files = {}
    refs = set()
    catalog_path = assets/'mtr/mtr_custom_resources.json'
    catalog = json.loads(catalog_path.read_bytes()) if catalog_path.is_file() else {}
    catalog = {k:v for k,v in catalog.items() if k in ('vehicles','custom_trains','signs','custom_signs','rails','objects')}
    for v in catalog.get('vehicles', []):
        for key in list(v):
            if key not in ('id','name','color','transportMode','length','models','tags'):
                del v[key]
        for m in v['models']:
            refs.update(value for key,value in m.items() if key.endswith('Resource'))
    for v in catalog.get('custom_trains', {}).values():
        refs.add(v['texture_id'])
    for v in catalog.get('signs', []):
        refs.add(v['textureResource'])
    for v in catalog.get('custom_signs', {}).values():
        refs.add(v['texture_id'])
    for cfg in sorted((assets/'mtrsteamloco/rails').glob('*.json')):
        r = json.loads(cfg.read_bytes())
        if r.get('model','').endswith('.obj'):
            catalog.setdefault('rails', []).append(dict(id=cfg.stem, name=r['name'],
                modelResource=r['model'], repeatInterval=r.get('repeatInterval',1)))
    objects = catalog.setdefault('objects',[])
    for cfg in sorted((assets/'mtrsteamloco/eyecandies').glob('*.json')):
        r=json.loads(cfg.read_bytes())
        if r.get('model','').endswith('.obj'):
            objects.append(dict(id=ns+'_'+cfg.stem,name=r['name'],modelResource=r['model']))
    if ns=='jsblock':
        for source in sorted((assets/ns/'models/complex').rglob('*.obj')):
            objects.append(dict(id='jsblock_'+source.stem,name=source.stem.upper(),
                                modelResource='jsblock:'+source.relative_to(assets/ns).as_posix()))
    for rail in [*catalog.get('rails', []),*objects]:
        model = rail['modelResource']
        path = assets/model.replace(':','/')
        refs.add(model)
        if rail.get('textureResource'): refs.add(rail['textureResource'])
        for dep in sorted(path.parent.iterdir()):
            if dep.suffix.lower() in ('.png','.mtl'):
                refs.add(model.rsplit('/',1)[0]+'/'+dep.name)
    objects.extend(station_models(assets,ns,files,refs))
    catalog['facilities'] = [dict(id=ns+'_'+i,name=n,role=r,texture=f'{ns}:textures/{t}.png')
                             for i,n,r,t in KITS[ns]]
    for entry in catalog['facilities']:
        refs.add(entry['texture'])
        assert (assets/entry['texture'].replace(':','/')).is_file(), entry
    for ref in sorted(refs):
        path = assets/ref.replace(':','/')
        if not path.is_file():  # e.g. vanilla boat texture supplied by an optional user pack
            continue
        data = path.read_bytes()
        if path.suffix == '.png':
            with Image.open(io.BytesIO(data)) as img:
                if max(img.size)>512:
                    img.thumbnail((512,512), Image.Resampling.NEAREST)
                    stream = io.BytesIO(); img.save(stream,'PNG'); data = stream.getvalue()
        elif path.suffix == '.bbmodel':
            d = json.loads(data)
            data = encoded({k:d[k] for k in ('name','resolution','meta','elements','groups','outliner') if k in d})
        files['assets/'+ref.replace(':','/')] = data
    files['assets/mtr/mtr_custom_resources.json'] = encoded(catalog)
    files['pack.mcmeta'] = encoded({'pack':{'description':meta['name'],'pack_format':34}})
    files['source.json'] = encoded({k:meta.get(k) for k in ('id','name','version','authors','license','contact','depends')})
    if (root/'LICENSE').is_file():
        files['LICENSE'] = (root/'LICENSE').read_bytes()
    path = dest/ns/'assets.zip'; path.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(path,'w') as archive:
        for name,data in sorted(files.items()):
            archive.writestr(ZipInfo(name),data,compress_type=ZIP_DEFLATED,compresslevel=6)
    print(f'{ns}: {len(files)} resources, {path.stat().st_size/1048576:.2f} MiB')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', choices=KITS, action='append')
    args = parser.parse_args()
    selected = set(args.only or KITS)
    origin = Path('mods_origin')
    # Stage only visual data, metadata and licenses. station_models resolves
    # inherited geometry against the core even for a single add-on build.
    with TemporaryDirectory() as temp:
        roots = {}
        for jar in sorted((origin/'compiled').glob('*.jar')):
            with ZipFile(jar) as z:
                if 'fabric.mod.json' not in z.namelist(): continue
                ns = json.loads(z.read('fabric.mod.json'))['id']
                if ns not in selected | {'mtr'}: continue
                root = Path(temp)/jar.stem
                for name in z.namelist():
                    if name in ('fabric.mod.json','LICENSE') or (name.startswith('assets/') and
                            Path(name).suffix.lower() in ('.json','.png','.mtl','.obj','.bbmodel','.fbx')):
                        z.extract(name,root)
                roots[ns] = root
        for folder in sorted(origin.iterdir()):
            if (folder/'fabric.mod.json').is_file():
                roots.setdefault(json.loads((folder/'fabric.mod.json').read_bytes())['id'],folder)
        for ns in sorted(selected):
            if ns not in roots: parser.error(f'Missing transit source: {ns}')
            build(roots[ns],Path('mods'))


if __name__ == '__main__': main()
