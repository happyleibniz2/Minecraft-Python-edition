"""Read-only, namespaced assets. Later packs override earlier ones; nothing is extracted."""

import io
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from game import runtime_paths

ROOT = Path(__file__).resolve().parents[1]
MAX_ASSET = 64 * 1024 * 1024
ID = re.compile(r'([a-z0-9_.-]+):([a-z0-9_./-]+)\Z')


def member(resource):
    m = ID.fullmatch(resource)
    if not m or m[1] in ('.','..') or any(part in ('','.','..') for part in m[2].split('/')):
        raise ValueError(f'Invalid resource id: {resource!r}')
    return 'assets/' + m[1] + '/' + m[2]


@dataclass(frozen=True)
class Asset:
    pack: object
    name: str

    def read(self):
        return self.pack.read(self.name)

    def json(self):
        return json.loads(self.read().decode('utf-8-sig'))


class Pack:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.archive = None if self.path.is_dir() else ZipFile(self.path)
        try:
            meta = json.loads(self.read('pack.mcmeta'))
            if not isinstance(meta.get('pack'), dict):
                raise ValueError('Missing pack metadata')
        except Exception:
            self.close()
            raise

    def _file(self, name):
        path = (self.path/name).resolve()
        path.relative_to(self.path)
        return path

    def find(self, resource):
        name = member(resource)
        exists = name in self.archive.NameToInfo if self.archive else self._file(name).is_file()
        return Asset(self, name) if exists else None

    def read(self, name):
        if self.archive:
            info = self.archive.getinfo(name)
            if info.file_size > MAX_ASSET:
                raise ValueError(f'Oversized pack asset: {name}')
            return self.archive.read(info)
        path = self._file(name)
        if path.stat().st_size > MAX_ASSET:
            raise ValueError(f'Oversized pack asset: {name}')
        return path.read_bytes()

    def close(self):
        if self.archive:
            self.archive.close()


class ResourcePacks:
    def __init__(self, root):
        self.packs = []
        root = Path(root)
        if root.is_dir():
            paths = sorted(root.iterdir(), key=lambda p: (p.name.casefold(), p.name))
            selection = root/'enabled.json'
            if selection.is_file():
                try:
                    names = json.loads(selection.read_text(encoding='utf-8-sig'))
                    if not isinstance(names,list) or not all(isinstance(n,str) and Path(n).name==n
                            and n not in ('','.','..') for n in names):
                        raise ValueError('expected a list of immediate pack filenames')
                    paths = [root/n for n in dict.fromkeys(names)]
                except (ValueError,OSError) as exc:
                    logging.warning('Invalid resource pack selection: %s',exc)
                    paths = []
            for path in paths:
                if path.name.startswith('.') or not ((path/'pack.mcmeta').is_file() or path.suffix.lower() == '.zip'):
                    continue
                try:
                    self.packs.append(Pack(path))
                except (OSError, ValueError, KeyError, BadZipFile, AttributeError) as exc:
                    logging.warning('Skipping resource pack %s: %s', path, exc)

    def find(self, resource, defaults=()):
        for pack in (*reversed(self.packs), *defaults):
            asset = pack.find(resource)
            if asset:
                return asset
        return None

    def close(self):
        for pack in self.packs:
            pack.close()


@lru_cache(maxsize=1)
def installed():
    # User-accessible when compiled (the folder beside the executable); the
    # project root when running from source, so existing setups are unchanged.
    return ResourcePacks(runtime_paths.resourcepacks_dir())


def load_image(source):
    """Called only at an interactive image upload boundary."""
    import pyglet
    pyglet.options['shadow_window'] = False
    if isinstance(source, Asset):
        return pyglet.image.load(source.name, file=io.BytesIO(source.read()))
    return pyglet.image.load(str(source))


def texture_source(path, packs=None):
    """Map the engine's block/item PNG paths to Minecraft resource locations."""
    parts = Path(path).parts
    if len(parts) < 3 or parts[0] != 'textures' or parts[1] not in ('blocks','items'):
        return path
    name = Path(path).stem
    aliases = {'log_oak s':'oak_log','log_oak t':'oak_log_top','log_oak b':'oak_log_top',
               'planks_oak':'oak_planks','leaves_oak':'oak_leaves','sapling':'oak_sapling'}
    name = aliases.get(name, name.replace(' ', '_'))
    key = f'minecraft:textures/{"block" if parts[1] == "blocks" else "item"}/{name}.png'
    if not ID.fullmatch(key):
        return path
    return (packs if packs is not None else installed()).find(key) or path
