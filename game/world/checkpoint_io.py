"""Data-only checkpoint codec and crash-safe installation. No scene or GL calls here."""

import gzip
import math
import os
from pathlib import Path
import pickle
import shutil
import tempfile
import zlib

import numpy as np

from game.world.WorldLibrary import SAVE_FILENAME, touch_world

VERSION = 5
MAGIC = b'MCPYWLD\x05'


class UnsupportedVersion(ValueError):
    pass


class _DataReader(pickle.Unpickler):
    def find_class(self, module, name):
        raise pickle.UnpicklingError('World saves must contain data, not Python objects')


BAD_RECORD = (EOFError, pickle.UnpicklingError, ValueError, TypeError, IndexError, KeyError, gzip.BadGzipFile, zlib.error)


def _vector(value, length):
    return isinstance(value,(list,tuple)) and len(value)==length and all(
        isinstance(v,(int,float)) and math.isfinite(v) for v in value)


def _stack(value):
    return (isinstance(value,(tuple,list)) and len(value) in (2,3) and isinstance(value[0],str)
            and isinstance(value[1],int) and value[1]>=0 and (len(value)==2 or isinstance(value[2],dict)))


def section_entries(sections, size):
    sx, sy, sz = size
    for (cx, cy, cz), (names, data) in sections.items():
        values = np.frombuffer(data, dtype='<u2').reshape(sy, sz, sx)
        ys, zs, xs = np.nonzero(values)
        yield from zip(zip((xs+cx*sx).tolist(), (ys+cy*sy).tolist(), (zs+cz*sz).tolist()),
                       map(names.__getitem__, values[ys,zs,xs].tolist()))


def _validate(data):
    if not isinstance(data, dict): raise ValueError('Invalid world record')
    if 'blocks' not in data and 'sections' not in data and 'version' not in data:
        data = {'version': 1, 'seed': None, 'blocks': data}
    version = data.get('version', 1)
    if not isinstance(version, int) or not 1 <= version <= VERSION:
        raise UnsupportedVersion(f'Unsupported world save version: {version}')
    if 'sections' in data:
        size = data.get('section_size'); sections = data['sections']
        if not (isinstance(size,(tuple,list)) and len(size)==3 and all(type(n) is int and 0<n<=64 for n in size)
                and isinstance(sections,dict)): raise ValueError('Invalid block sections')
        count = 0
        for key,(names,raw) in sections.items():
            if not (isinstance(key,tuple) and len(key)==3 and all(type(n) is int for n in key)
                    and isinstance(names,tuple) and names and names[0]=='' and all(isinstance(n,str) for n in names)
                    and isinstance(raw,bytes) and len(raw)==2*size[0]*size[1]*size[2]): raise ValueError('Invalid block section')
            values = np.frombuffer(raw, dtype='<u2')
            if int(values.max()) >= len(names): raise ValueError('Unknown block palette entry')
            count += int(np.count_nonzero(values))
        if count != data.get('block_count'): raise ValueError('Incomplete block snapshot')
    elif not isinstance(data.get('blocks'),dict) or not all(
            isinstance(p,tuple) and len(p)==3 and all(isinstance(v,int) for v in p) and isinstance(n,str)
            for p,n in data['blocks'].items()): raise ValueError('Invalid legacy block table')
    for field in ('block_states','fluids','mod_state'):
        if not isinstance(data.get(field,{}),dict): raise ValueError('Invalid '+field)
    player=data.get('player')
    if player is not None:
        if not isinstance(player,dict) or not _vector(player.get('position'),3) or not _vector(player.get('rotation',(0,0)),2):
            raise ValueError('Invalid saved player')
        items=player.get('inventory',{})
        if not isinstance(items,dict) or not all(isinstance(k,int) and _stack(v) for k,v in items.items()):
            raise ValueError('Invalid inventory')
        if player.get('cursor') and not _stack(player['cursor']): raise ValueError('Invalid carried item')
        if not all(_stack(v) for v in player.get('pending_returns',())): raise ValueError('Invalid returned items')
    if 'spawn_position' in data and not _vector(data['spawn_position'],3): raise ValueError('Invalid respawn point')
    if 'environment' in data and not _vector(data['environment'],2): raise ValueError('Invalid world clock')
    for pos,name,count,meta,vel,delay,visible in data.get('drops',()):
        if not (_vector(pos,3) and _vector(vel,3) and isinstance(name,str) and isinstance(count,int) and count>0):
            raise ValueError('Invalid dropped stack')
    return data


def _read(path):
    with path.open('rb') as src:
        header=src.read(len(MAGIC))
        if header==MAGIC:
            with gzip.GzipFile(fileobj=src) as stream:
                data=_DataReader(stream).load()
                if stream.read(1): raise ValueError('Trailing checkpoint data')  # also verify gzip CRC and length
        else:
            if len(header)==len(MAGIC) and header.startswith(MAGIC[:-1]): raise UnsupportedVersion('Save requires a different game version')
            src.seek(0); data=_DataReader(src).load()
    return _validate(data)


def read_world(directory, *, compact=False):
    path=Path(directory)/SAVE_FILENAME
    try:
        data=_read(path)
    except (UnsupportedVersion,PermissionError): raise
    except (*BAD_RECORD, FileNotFoundError) as original:
        backup=path.with_suffix(path.suffix+'.bak')
        if not backup.is_file(): raise ValueError(f'No readable checkpoint: {path.name}') from original
        data=_read(backup); data['_used_backup']=True
    if not compact and 'sections' in data:
        data['blocks']=dict(section_entries(data.pop('sections'),data['section_size']))
        for p,name in data['blocks'].items():
            if name=='water': data['fluids'].setdefault(p,(0,True,False))
    return data


def write_world(directory, data, name, keep_backup=False):
    """Write in the destination directory. The old primary remains readable until replace succeeds."""
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=True)
    dest=directory/SAVE_FILENAME; backup=directory/(SAVE_FILENAME+'.bak')
    with tempfile.TemporaryDirectory(prefix='.checkpoint-',dir=directory) as tmp:
        pending=Path(tmp)/'new'; previous=Path(tmp)/'previous'
        with pending.open('wb') as out:
            out.write(MAGIC)
            with gzip.GzipFile(fileobj=out,mode='wb',compresslevel=1,mtime=0) as stream:
                pickle.dump(data,stream,protocol=4)
            out.flush(); os.fsync(out.fileno())
        # Reject malformed mod payloads/short writes before rotating a known-good save.
        _read(pending)
        if dest.exists() and not keep_backup:
            try: _read(dest)
            except UnsupportedVersion: raise
            except BAD_RECORD: keep_backup=True  # don't rotate new corruption over a good backup
        if dest.exists() and not keep_backup:
            # Independent file: if the final replace fails, later damage to
            # the primary must not also damage its backup through a hard link.
            with dest.open('rb') as src,previous.open('wb') as out:
                shutil.copyfileobj(src,out); out.flush(); os.fsync(out.fileno())
            os.replace(previous,backup)
        os.replace(pending,dest)
        if os.name=='posix':
            fd=os.open(directory,os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)
    touch_world(directory,name=name,seed=data['seed'])
    return str(dest)
