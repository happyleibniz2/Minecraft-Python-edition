"""Assemble car sections in original units and resolve material textures by pack priority."""

from collections import defaultdict
from functools import lru_cache

import numpy as np

from game.renderer.static_models import Blockbench, cuboid, merge, packed_meshes, rotation


@lru_cache(maxsize=3)
def blockbench(asset):
    return Blockbench(asset.json())


def _must(catalog, entry, key):
    asset = catalog.resolve(entry,key)
    if asset is None:
        raise ValueError(f'{entry.id}: missing {key}')
    return asset


def visible_part(part, doors_open, reversed_car):
    # FLOOR/DOORWAY/SEAT are simulation bounds; DISPLAY has its own pass.
    if part.get('type') in ('FLOOR','DOORWAY','SEAT','DISPLAY'): return False
    condition = part.get('condition','NORMAL')
    if condition == 'ON_ROUTE_FORWARDS': return not reversed_car
    if condition == 'ON_ROUTE_BACKWARDS': return reversed_car
    if condition == 'DOORS_OPENED': return doors_open
    if condition == 'DOORS_CLOSED': return not doors_open
    return condition == 'NORMAL'  # dispatched cars are on route; no seasonal pass


def vehicle_mesh(catalog, entry, doors_open=False, reversed_car=False):
    materials = defaultdict(list)
    total = 0
    for spec in entry.data['models']:
        model = _must(catalog,entry,spec['modelResource'])
        texture = catalog.resolve(entry,spec['textureResource']) if spec.get('textureResource') else None
        if model.name.endswith(('.obj','.fbx')):
            for m in packed_meshes(model).values():
                # Assembly below uses pixels internally. OBJ and FBX pack
                # models default to world units, optionally declared by author.
                units = float(spec.get('unitsPerBlock',1))
                if units <= 0 or not np.isfinite(units): raise ValueError('Invalid model units')
                m.vertices *= 16 / units
                materials[texture].append(m)
            continue
        if not model.name.endswith('.bbmodel'):
            raise ValueError(f'Unsupported transit model: {model.name}')
        bb = blockbench(model)
        if not spec.get('modelPropertiesResource'):
            full = bb.group(None)
            if full: materials[texture].append(full)
            continue
        props = _must(catalog,entry,spec['modelPropertiesResource']).json()
        defs = _must(catalog,entry,spec['positionDefinitionsResource']).json()
        positions = {v['name']:v for v in defs.get('positionDefinitions',())}
        for part in props.get('parts',()):
            if not visible_part(part,doors_open,reversed_car) or part.get('renderFromOpeningDoorTime'):
                continue
            for name in part.get('names',()):
                mesh = bb.group(name)
                if mesh is None:
                    continue
                for key in part.get('positionDefinitions',()):
                    definition = positions.get(key,{})
                    for field,sign in (('positions',1),('positionsFlipped',-1)):
                        for pos in definition.get(field,()):
                            total += len(mesh.vertices)
                            if total > 2_000_000:
                                raise ValueError('Transit car exceeds geometry budget')
                            matrix = np.diag((sign,1,sign,1)).astype(float)
                            # Our cuboids stay in Blockbench coordinates. MTR
                            # setModelPart + StoredVertexData.write convert a
                            # BB vertex to (-x,y,-z); undo that basis on the
                            # writeCache translation (flippedX,-y+offset,-z).
                            matrix[:3,3] = (-sign*pos.get('x',0),16*props.get('modelYOffset',0)-pos.get('y',0),pos.get('z',0))
                            if doors_open:
                                if part.get('doorAnimationType','STANDARD').startswith('PLUG_'):
                                    multiplier = part.get('doorXMultiplier',0)
                                    if multiplier: matrix[0,3] -= sign*np.sign(multiplier)*(abs(multiplier)+.05)
                                matrix[2,3] += sign * part.get('doorZMultiplier',0)
                            materials[texture].append(mesh.placed(matrix))
    parts = [(merge(group),material) for material,group in materials.items() if group]
    if not parts:
        raise ValueError(f'{entry.id} has no supported car geometry')
    low = np.min([m.vertices.min(axis=0) for m,_ in parts],axis=0)
    high = np.max([m.vertices.max(axis=0) for m,_ in parts],axis=0)
    center = (low+high)*.5
    center[1] = low[1]
    for mesh,_ in parts:
        mesh.vertices -= center
        mesh.vertices /= 16  # Blockbench pixels -> world blocks
    return parts


def rail_mesh(catalog, entry):
    ref = entry.data['modelResource']
    meshes = packed_meshes(_must(catalog,entry,ref))
    base = ref.rsplit('/',1)[0]+'/'
    mtl = catalog.resolve(entry,ref[:-4]+'.mtl')
    textures = {}
    if mtl:
        name = ''
        for line in mtl.read().decode('utf-8-sig').splitlines():
            if line.startswith('newmtl '): name = line[7:].strip()
            elif line.startswith('map_Kd '): textures[name] = base+line[7:].strip()
    fallback = entry.data.get('textureResource',ref[:-4]+'.png')
    return [(mesh,catalog.resolve(entry,textures.get(name,fallback))) for name,mesh in meshes.items()]


def scenery_mesh(catalog, entry):
    ref = entry.data['modelResource']
    if ref.endswith('.obj'):
        parts = rail_mesh(catalog,entry)
        scale = entry.data.get('scale',{})
        for mesh,_ in parts:
            mesh.vertices *= [scale.get(k,1) for k in 'xyz']
        return parts
    doc = _must(catalog,entry,ref).json()
    groups = defaultdict(list)
    for element in doc['elements']:
        # Standard block models bind textures per face, and specify rotation
        # as an axis/angle around a pivot rather than Blockbench's XYZ triple.
        cube = dict(element)
        rot = cube.get('rotation')
        if isinstance(rot,dict):
            cube['rotation'] = [rot.get('angle',0) if rot.get('axis')==k else 0 for k in 'xyz']
            cube['origin'] = rot.get('origin',(8,8,8))
        faces = defaultdict(dict)
        for side,face in cube.get('faces',{}).items():
            material = face.get('texture','').lstrip('#')
            faces[doc['textures'].get(material)][side] = face
        for material, subset in faces.items():
            part = cuboid(dict(cube,faces=subset),(16,16))
            if part is not None: groups[material].append(part)
    transform = rotation(doc.get('rotation',(0,0,0)),(8,8,8))
    transform[:3,3] -= (8,0,8)
    parts = []
    for material,group in groups.items():
        m = merge(group).placed(transform)
        m.vertices /= 16
        parts.append((m,catalog.resolve(entry,material) if material else None))
    if not parts: raise ValueError(f'{entry.id}: empty station model')
    return parts
