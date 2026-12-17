"""Read YSM spec-2 authoring packs, either loose directories or root-manifest ZIPs."""

import json
import struct
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from mods.yes_steve_model.rig import Rig, PlayerClip

PACK_ERRORS = (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,BadZipFile,RuntimeError,OverflowError)


def member(name):
    if not isinstance(name,str) or any(c in name for c in ('\\',':','\0')) or any(
            s in ('','.','..') for s in name.split('/')):
        raise ValueError(f'Invalid model asset path: {name!r}')
    return name


BUILTIN_ROOT = 'assets/yes_steve_model/builtin/'


class Pack:
    def __init__(self,path,prefix=''):
        self.path = Path(path).resolve()
        self.prefix = member(prefix)+'/' if prefix else ''
        doc = self.json('ysm.json')
        if doc.get('spec') != 2: raise ValueError('Expected YSM spec 2')
        self.name = str(doc['metadata']['name'])[:90]
        files = doc['files']['player']
        self.geometry = member(files['model']['main'])
        anim = files.get('animation',{}).get('main')
        self.anim = member(anim) if anim else None
        self.textures = {}
        for texture in files['texture']:
            path = member(texture['uv'] if isinstance(texture,dict) else texture)
            if not path.lower().endswith('.png'): continue
            self.textures.setdefault(Path(path).stem,path)
        if not self.textures: raise ValueError('No player PNG textures')
        default = doc.get('properties',{}).get('default_texture')
        self.default = default if default in self.textures else next(iter(self.textures))

    def read(self,name,limit):
        name = member(name)
        if self.path.is_dir():
            path = (self.path/name).resolve(); path.relative_to(self.path)
            if path.stat().st_size>limit: raise ValueError('Model asset too large')
            return path.read_bytes()
        with ZipFile(self.path) as z:
            key = self.prefix+name
            if z.getinfo(key).file_size>limit: raise ValueError('Model asset too large')
            return z.read(key)

    def json(self,name):
        return json.loads(self.read(name,8*1024*1024).decode('utf-8-sig'))

    def png(self,key):
        data = self.read(self.textures[key],16*1024*1024)
        if len(data)<33 or not data.startswith(b'\x89PNG\r\n\x1a\n') or data[12:16]!=b'IHDR': raise ValueError('Expected PNG texture')
        dims = struct.unpack('>II',data[16:24])
        if min(dims)<1 or max(dims)>4096: raise ValueError('Invalid texture dimensions')
        return data

    def build(self):
        rig = Rig(self.json(self.geometry)); animations = self.json(self.anim)['animations'] if self.anim else {}
        return rig,{name:PlayerClip(data,rig.bones) for name,data in animations.items() if name in STATES}


STATES = ('idle','walk','run','sneak','sneaking','jump','swim','swim_stand','attacked','fly')


def jar_models(path):
    """Index just the built-in authoring data of a user-installed mod JAR."""
    with ZipFile(path) as archive:
        return sorted(n[:-len('/ysm.json')] for n in archive.namelist()
                      if n.startswith(BUILTIN_ROOT) and n.endswith('/ysm.json'))


def discover(builtin,custom):
    packs,issues = {},[]
    for root,user in ((Path(builtin),False),(Path(custom),True)):
        if not root.is_dir(): continue
        for path in sorted(root.iterdir(),key=lambda p:p.name.casefold()):
            if user and path.is_file() and path.suffix.lower()=='.jar':
                try:
                    roots=jar_models(path)
                    if not roots: raise ValueError('no YSM built-in manifests')
                    for prefix in roots:
                        try: packs[f'local/{path.stem}/{prefix[len(BUILTIN_ROOT):]}']=Pack(path,prefix)
                        except PACK_ERRORS as exc: issues.append(f'{path.name}/{prefix}: {exc}')
                except PACK_ERRORS as exc: issues.append(f'{path.name}: {exc}')
                continue
            if not ((path.is_dir() and (path/'ysm.json').is_file()) or path.suffix.lower()=='.zip'):
                if path.suffix.lower()=='.ysm': issues.append(f'{path.name}: native binary format; use an authoring pack')
                continue
            try:
                ident = path.name if path.is_dir() else path.stem
                packs[('local/'+ident) if user else ident] = Pack(path)
            except PACK_ERRORS as exc: issues.append(f'{path.name}: {exc}')
    return packs,issues
