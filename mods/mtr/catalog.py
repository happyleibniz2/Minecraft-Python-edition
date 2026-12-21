"""Merge MTR 4 vehicle records and legacy add-on liveries by stable content ID."""

from dataclasses import dataclass, replace
import logging
import math

from game.resourcepacks import member
from mods.mtr.physics import Performance

MANIFEST = 'mtr:mtr_custom_resources.json'


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    owner: str
    pack: object
    data: dict


class Catalog:
    def __init__(self, resources):
        self.resources = resources
        self.builtins = {}
        self.documents = {}
        self.revision = 0
        self.rebuild()

    def install(self, owner, pack):
        if owner in self.builtins:
            raise ValueError(f'Transit provider already installed: {owner}')
        self.builtins[owner] = pack
        self.rebuild()

    def remove(self, owner):
        pack = self.builtins.pop(owner)
        self.documents.pop(pack,None)
        self.rebuild()
        pack.close()

    def resolve(self, entry, ref):
        return self.resources.find(ref, (entry.pack, *reversed(self.builtins.values())))

    def rebuild(self):
        self.revision += 1
        self.vehicles, self.rails, self.signs, self.facilities, self.objects = {}, {}, {}, {}, {}
        self.diagnostics = []
        aliases = {}
        layers = [(k,p,True) for k,p in self.builtins.items()]+[(p.path.name,p,False) for p in self.resources.packs]
        for owner, pack, builtin in layers:
            asset = pack.find(MANIFEST)
            if not asset:
                continue
            try:
                if pack not in self.documents:
                    self.documents[pack] = asset.json()
                doc = self.documents[pack]
                for key, registry in (('vehicles',self.vehicles),('rails',self.rails),('signs',self.signs),
                                      ('objects',self.objects),('facilities',self.facilities)):
                    # Pack data can customize rolling stock, rail and sign art;
                    # placeable blocks are registered only by native mod hooks.
                    if key == 'facilities' and not builtin:
                        continue
                    for row in doc.get(key, ()):
                        try:
                            ident = row['id']
                            if not isinstance(ident,str) or not ident:
                                raise ValueError('missing transit identifier')
                            if key == 'vehicles':
                                models = row.get('models')
                                if not isinstance(models,list) or not models:
                                    raise ValueError(f'no model for {ident}')
                                for m in models:
                                    member(m['modelResource'])
                                Performance.from_vehicle(row)
                                aliases.pop(ident,None)
                            elif key in ('rails','objects'):
                                member(row['modelResource'])
                                if key == 'rails':
                                    interval = float(row.get('repeatInterval',1))
                                    if not math.isfinite(interval) or interval <= 0:
                                        raise ValueError('invalid rail repeat interval')
                            elif key == 'signs': member(row['textureResource'])
                        except (TypeError,KeyError,ValueError,AttributeError) as exc:
                            self.diagnostics.append(f'{owner}: skipping {key} entry: {exc}')
                            continue
                        registry[ident] = Entry(ident,str(row.get('name',ident)),owner,pack,row)
                for ident,row in doc.get('custom_trains',{}).items():
                    if not isinstance(row,dict) or not isinstance(row.get('base_train_type'),str) or not isinstance(row.get('texture_id'),str):
                        self.diagnostics.append(f'{owner}: incomplete legacy livery {ident}'); continue
                    aliases[ident] = Entry(ident,row.get('name',ident),owner,pack,row)
                for ident,row in doc.get('custom_signs',{}).items():
                    self.signs[ident] = Entry(ident,ident,owner,pack,dict(textureResource=row['texture_id']))
            except (ValueError,TypeError,AttributeError,KeyError,OSError) as exc:
                self.diagnostics.append(f'{owner}: invalid transit manifest: {exc}')

        for ident, entry in aliases.items():
            family = entry.data.get('base_train_type','')
            # MTR 3 called a family a base_train_type; MTR 4 names each car.
            base = next((self.vehicles[k] for k in (family,family+'_cab_1',family+'_trailer') if k in self.vehicles),None)
            if not base:
                self.diagnostics.append(f'{entry.owner}: {ident}: unresolved base {family}')
                continue
            first = base.data['models'][0].get('textureResource')
            models = [dict(m,textureResource=entry.data['texture_id']) if m.get('textureResource') == first
                      else m.copy() for m in base.data['models']]
            self.vehicles[ident] = replace(entry,data=dict(base.data,id=ident,name=entry.name,models=models))
        for warning in self.diagnostics:
            logging.warning('MTR: %s', warning)
