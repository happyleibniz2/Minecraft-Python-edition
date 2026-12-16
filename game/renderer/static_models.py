"""CPU side of the shared indexed model renderer. No display, audio or image imports."""

from collections import defaultdict
from dataclasses import dataclass
import json
import math
from pathlib import Path

import numpy as np


@dataclass
class Mesh:
    vertices: np.ndarray
    normals: np.ndarray
    uvs: np.ndarray
    indices: np.ndarray

    def placed(self, matrix):
        linear = matrix[:3,:3]
        return Mesh(np.ascontiguousarray(self.vertices @ linear.T + matrix[:3,3], dtype='f'),
                    np.ascontiguousarray(self.normals @ linear.T, dtype='f'), self.uvs, self.indices)


def merge(parts):
    offset, indices = 0, []
    for part in parts:
        indices.append(part.indices + offset)
        offset += len(part.vertices)
    return Mesh(*(np.concatenate([getattr(p,k) for p in parts]) for k in ('vertices','normals','uvs')),
                np.concatenate(indices))


def rotation(angles=(0,0,0), pivot=(0,0,0)):
    x,y,z = np.radians(angles)
    a,b,c = math.cos(x),math.cos(y),math.cos(z)
    u,v,w = math.sin(x),math.sin(y),math.sin(z)
    r = np.array(((c*b,c*v*u-w*a,c*v*a+w*u), (w*b,w*v*u+c*a,w*v*a-c*u), (-v,b*u,b*a)))
    out = np.eye(4)
    out[:3,:3], out[:3,3] = r, pivot - r @ pivot
    return out


_FACES = {'north': (1,0,3,2), 'south': (4,5,6,7), 'west': (0,4,7,3),
          'east': (5,1,2,6), 'up': (3,7,6,2), 'down': (0,1,5,4)}


def cuboid(element, resolution):
    inflate = float(element.get('inflate',0))
    x,y,z = np.asarray(element['from'])-inflate
    X,Y,Z = np.asarray(element['to'])+inflate
    corners = np.array(((x,y,z),(X,y,z),(X,Y,z),(x,Y,z),(x,y,Z),(X,y,Z),(X,Y,Z),(x,Y,Z)))
    positions, normals, texcoords, triangles = [], [], [], []
    for face, entry in element.get('faces',{}).items():
        # A missing texture slot uses the external MTR material (notably the
        # minecart and boats). An explicitly null slot is a disabled face.
        if face not in _FACES or entry.get('texture', 0) is None:
            continue
        points = corners[list(_FACES[face])]
        normal = np.cross(points[1]-points[0], points[3]-points[0])
        length = np.linalg.norm(normal)
        if length == 0:
            continue
        i = len(positions)
        positions.extend(points); normals.extend([normal/length]*4)
        u,v,U,V = entry.get('uv',(0,0,16,16))
        uv = [(u,V),(U,V),(U,v),(u,v)]
        shift = int(entry.get('rotation',0))//90 % 4
        texcoords.extend((s/resolution[0],1-t/resolution[1]) for s,t in uv[shift:]+uv[:shift])
        triangles.extend((i,i+1,i+2,i,i+2,i+3))
    if not positions:
        return None
    mesh = Mesh(np.array(positions,'f'),np.array(normals,'f'),np.array(texcoords,'f'),np.array(triangles,'I'))
    if element.get('rotation'):
        mesh = mesh.placed(rotation(element['rotation'], element.get('origin',(0,0,0))))
    return mesh


class Blockbench:
    """Keep the named outliner groups needed by MTR's repeated car sections.

    BB4 stores definitions inline; BB5 separates `groups` from `outliner`.
    Editor visibility isn't an export filter: MTR explicitly selects groups.
    """
    def __init__(self, doc):
        resolution = doc.get('resolution',{})
        size = float(resolution.get('width',16)), float(resolution.get('height',16))
        if min(size) <= 0:
            raise ValueError('Invalid model UV resolution')
        elements = {e['uuid']:e for e in doc['elements'] if e.get('type','cube') == 'cube' and e.get('export',True)}
        groups = {g['uuid']:g for g in doc.get('groups',())}
        self.named = defaultdict(list)
        self.all = []

        def visit(nodes, parents, transform):
            for node in nodes:
                if isinstance(node, str):
                    if node not in elements:
                        continue
                    part = cuboid(elements[node], size)
                    if part is not None:
                        part = part.placed(transform)
                        self.all.append(part)
                        for name in parents:
                            self.named[name].append(part)
                else:
                    group = groups.get(node.get('uuid'), node)
                    if group.get('export',True):
                        local = transform
                        if group.get('rotation'):
                            local = transform @ rotation(group['rotation'],group.get('origin',(0,0,0)))
                        visit(node.get('children',()), parents | {group.get('name','')}, local)
        visit(doc.get('outliner', list(elements)), set(), np.eye(4))
        self._merged = {}

    def group(self, name):
        if name not in self._merged:
            parts = self.all if name is None else self.named.get(name)
            self._merged[name] = merge(parts) if parts else None
        return self._merged[name]


def obj_meshes(text):
    """Indexed OBJ polygons grouped by material. File references are data, never opened here."""
    coords, uvs, normals = [], [], []
    faces = defaultdict(list)
    material = ''
    for line in text.splitlines():
        fields = line.partition('#')[0].split()
        if not fields:
            continue
        kind, *args = fields
        if kind == 'v': coords.append(tuple(map(float,args[:3])))
        elif kind == 'vt': uvs.append(tuple(map(float,args[:2])))
        elif kind == 'vn': normals.append(tuple(map(float,args[:3])))
        elif kind == 'usemtl': material = ' '.join(args)
        elif kind == 'f' and len(args) >= 3:
            face = []
            for spec in args:
                indices = []
                for idx, values in zip((spec+'//').split('/'), (coords,uvs,normals)):
                    if idx:
                        k = int(idx); k = k-1 if k > 0 else len(values)+k
                        if not 0 <= k < len(values):
                            raise ValueError('OBJ index outside array')
                        indices.append(k)
                    else:
                        indices.append(None)
                face.append(tuple(indices))
            faces[material].append(face)
    result = {}
    for material, polygons in faces.items():
        index, pos, tex, norm, triangles = {}, [], [], [], []
        for face in polygons:
            ids = []
            for token in face:
                if token not in index:
                    i,j,k = token
                    index[token] = len(pos); pos.append(coords[i])
                    tex.append((0,0) if j is None else uvs[j]); norm.append((0,1,0) if k is None else normals[k])
                ids.append(index[token])
            for n in range(1,len(ids)-1):
                triangles.extend((ids[0],ids[n],ids[n+1]))
        result[material] = Mesh(np.array(pos,'f'),np.array(norm,'f'),np.array(tex,'f'),np.array(triangles,'I'))
    if not result:
        raise ValueError('OBJ contains no polygons')
    return result


def load_mesh_file(path):
    """Dispatch for the original engine model loader and its existing FBX mods."""
    path = Path(path)
    if path.suffix.lower() == '.fbx':
        from game.renderer.fbx_loader import load_fbx
        return load_fbx(path)
    if path.suffix.lower() == '.bbmodel':
        part = Blockbench(json.loads(path.read_bytes())).group(None)
        parts = [part] if part else []
    elif path.suffix.lower() == '.obj':
        parts = list(obj_meshes(path.read_text(encoding='utf-8-sig')).values())
    else:
        raise ValueError(f'Unsupported mesh format: {path.suffix}')
    return [dict(vertices=m.vertices,normals=m.normals,uvs=m.uvs,indices=m.indices,
                 indexed=True,num_vertices=len(m.vertices),num_faces=len(m.indices)//3) for m in parts]


def packed_meshes(asset):
    """Read static OBJ/FBX pack data in native model units."""
    if asset.name.lower().endswith('.fbx'):
        from game.renderer.fbx_loader import load_fbx_bytes
        return {i: Mesh(m['vertices'], m['normals'] if m['normals'] is not None else
                        np.tile(np.array([0,1,0],'f'),(len(m['vertices']),1)),
                        m['uvs'] if m['uvs'] is not None else np.zeros((len(m['vertices']),2),'f'),
                        m['indices']) for i,m in enumerate(load_fbx_bytes(asset.read()))}
    return obj_meshes(asset.read().decode('utf-8-sig'))
