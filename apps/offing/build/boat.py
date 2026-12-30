"""Builds apps/offing/boat.glb from the Elmo's Fire model in apps/elmos-fire/boat.glb.

    python3 apps/offing/build/boat.py      (needs numpy)

Run it again whenever the source model changes, then bump BUILD in apps/offing/index.html.
It leaves out what you cannot see from the cockpit (cabin, engine, everything under the water), merges
the rest by material so it draws quickly, and splits it into three nodes the game can move:
  fixed  hull, deck and standing rig
  boom   boom, its lashing and the upper mainsheet block; origin on the mast, z aft
  helm   tiller, lowered from its stowed angle; origin on the rudder stock
Axes are x starboard, y up, z aft, waterline at y = 0. z = 0 is moved from the bow to where the game wants it.
"""
import json, struct
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
SRC, OUT = HERE / '../../elmos-fire/boat.glb', HERE / '../boat.glb'
MAST_Z, GAME_MAST = 3.025, -1.15            # the mast in the model, and in the game
BOOM = np.array([0, 2.139, MAST_Z])         # gooseneck
STOCK = np.array([0, .51, 6.865])           # rudder stock
TILLER_DROP = np.radians(-33)               # stowed at about 55 degrees, sailed at about 22

INSIDE = {'Window inside', 'Window rim inside', 'Headliner', 'Forepeak headliner', 'Liner step', 'Cabin light', 'Round vent', 'Speaker',
          'Fore hatch inside', 'Slot underside', 'Slot brace', 'Deck vent inside', 'Mast step plate', 'Post cap', 'Foredeck shelf', 'Shelf opening',
          'Sliding hatch inside', 'Hatch coaming', 'Hatch coaming side', 'Bulkhead liner', 'Instrument side board', 'Instrument shelf',
          'Instrument backs', 'Fuse box', 'Gauge back', 'Instrument wiring', 'Bulkhead panel seam', 'Compass back', 'Companionway frame',
          'Companionway sill', 'Seat underside', 'Washboard lower inside', 'Washboard upper inside'}
MOVING = {'Mainsheet', 'Mainsheet tail', 'Topping lift'}   # the game draws these, since they move
ON_BOOM = {'Boom', 'Boom end', 'Gooseneck', 'Boom lashing', 'Lashing turns', 'Block strop', 'Topping lift hook'}
ON_BOOM_IF_HIGH = {'Mainsheet block', 'Sheave', 'Block pin'}

raw = SRC.read_bytes()
n = struct.unpack('<I', raw[12:16])[0]
doc, blob = json.loads(raw[20:20 + n]), raw[28 + n:]
TYPE = {5120: 'i1', 5121: 'u1', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
SIZE = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}


def read(i):
    a = doc['accessors'][i]; v = doc['bufferViews'][a['bufferView']]
    off, w = v.get('byteOffset', 0) + a.get('byteOffset', 0), SIZE[a['type']]
    item = np.dtype(TYPE[a['componentType']])
    step = v.get('byteStride') or item.itemsize * w
    return np.ndarray((a['count'], w), item, blob, off, (step, item.itemsize)).copy()


groups = {}


def part_of(path, name, lo):
    if not {'hull', 'deck', 'rig'} & set(path[:3]) or set(path) & INSIDE or name in MOVING:
        return None
    # halyards parked on the pulpit: with sails up they would cut through the jib
    if any(p.startswith(('Jib halyard', 'Spinnaker halyard')) for p in path) and lo[2] < 1 and 'sheave' not in name:
        return None
    if any(p.startswith('Tiller') for p in path):
        return 'helm'
    if set(path) & ON_BOOM or (set(path) & ON_BOOM_IF_HIGH and lo[1] > 1.6):
        return 'boom'
    return 'fixed'


def walk(i, parent, path):
    node = doc['nodes'][i]
    world = parent @ (np.array(node['matrix']).reshape(4, 4).T if 'matrix' in node else np.eye(4))
    assert not {'translation', 'rotation', 'scale'} & node.keys()
    name = node.get('name', ''); path = path + [name]
    if 'mesh' in node:
        for p in doc['meshes'][node['mesh']]['primitives']:
            at = p['attributes']
            pos = read(at['POSITION']) @ world[:3, :3].T + world[:3, 3]
            part = part_of(path, name, pos.min(0))
            if not part: continue
            nor = read(at['NORMAL']).astype(float) @ np.linalg.inv(world[:3, :3])
            idx = read(p['indices']).reshape(-1, 3).astype(np.uint32)
            if np.linalg.det(world[:3, :3]) < 0: idx = idx[:, ::-1]
            if part == 'boom': pos = pos - BOOM
            elif part == 'helm':
                c, s = np.cos(TILLER_DROP), np.sin(TILLER_DROP); turn = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
                pos, nor = (pos - STOCK) @ turn.T, nor @ turn.T
            else: pos = pos + [0, 0, GAME_MAST - MAST_Z]
            nor /= np.maximum(np.linalg.norm(nor, axis=1, keepdims=True), 1e-9)
            uv = read(at['TEXCOORD_0']) if 'TEXCOORD_0' in at and 'baseColorTexture' in doc['materials'][p['material']]['pbrMetallicRoughness'] else None
            groups.setdefault((part, p['material']), []).append((pos, nor, read(at['COLOR_0']), uv, idx))
    for c in node.get('children', []): walk(c, world, path)


for r in doc['scenes'][doc.get('scene', 0)]['nodes']: walk(r, np.eye(4), [])

out = bytearray(); views, accs, meshes, mats, texs, imgs = [], [], {}, [], [], []


def view(data):
    out.extend(b'\0' * (-len(out) % 4)); views.append({'buffer': 0, 'byteOffset': len(out), 'byteLength': len(data)}); out.extend(data)
    return len(views) - 1


def put(a, comp, kind, **more):
    a = np.ascontiguousarray(a, TYPE[comp]); v = view(a.tobytes())
    if comp in (5120, 5121): views[v]['byteStride'] = 4
    accs.append({'bufferView': v, 'componentType': comp, 'count': len(a), 'type': kind, **more}); return len(accs) - 1


seen = {}
def material(i):
    if i in seen: return seen[i]
    m = json.loads(json.dumps(doc['materials'][i])); t = m['pbrMetallicRoughness'].get('baseColorTexture')
    if t:
        old = doc['textures'][t['index']]; im = doc['images'][old['source']]; v = doc['bufferViews'][im['bufferView']]; o = v.get('byteOffset', 0)
        imgs.append({'mimeType': im['mimeType'], 'bufferView': view(blob[o:o + v['byteLength']])})
        texs.append({'source': len(imgs) - 1, 'sampler': old['sampler']}); t['index'] = len(texs) - 1
    mats.append(m); seen[i] = len(mats) - 1; return seen[i]


tris = 0
for (part, m), L in sorted(groups.items()):
    base = np.cumsum([0] + [len(q[0]) for q in L[:-1]]); pos = np.concatenate([q[0] for q in L]).astype('<f4')
    idx = np.concatenate([q[4] + b for q, b in zip(L, base)]); tris += len(idx)
    nor = np.zeros((len(pos), 4), 'i1'); nor[:, :3] = np.round(np.concatenate([q[1] for q in L]) * 127)
    at = {'POSITION': put(pos, 5126, 'VEC3', min=pos.min(0).tolist(), max=pos.max(0).tolist()), 'NORMAL': put(nor, 5120, 'VEC3', normalized=True),
          'COLOR_0': put(np.concatenate([q[2] for q in L]), 5121, 'VEC4', normalized=True)}
    if L[0][3] is not None: at['TEXCOORD_0'] = put(np.concatenate([q[3] for q in L]), 5126, 'VEC2')
    comp = 5123 if len(pos) < 65535 else 5125
    meshes.setdefault(part, []).append({'attributes': at, 'indices': put(idx.reshape(-1, 1), comp, 'SCALAR'), 'material': material(m)})

names = list(meshes); out.extend(b'\0' * (-len(out) % 4))
gltf = {'asset': {'version': '2.0', 'generator': 'apps/offing/build/boat.py'}, 'extensionsUsed': doc.get('extensionsUsed', []), 'scene': 0,
        'scenes': [{'nodes': list(range(len(names)))}], 'nodes': [{'name': k, 'mesh': i} for i, k in enumerate(names)], 'meshes': [{'name': k, 'primitives': meshes[k]} for k in names],
        'accessors': accs, 'bufferViews': views, 'buffers': [{'byteLength': len(out)}], 'materials': mats, 'textures': texs, 'images': imgs, 'samplers': doc['samplers']}
js = json.dumps(gltf, separators=(',', ':')).encode(); js += b' ' * (-len(js) % 4)
OUT.write_bytes(struct.pack('<4sII', b'glTF', 2, 28 + len(js) + len(out)) + struct.pack('<I4s', len(js), b'JSON') + js + struct.pack('<I4s', len(out), b'BIN\0') + out)
print(f'{OUT.name}: {OUT.stat().st_size:,} bytes, {tris:,} triangles,', {k: len(v) for k, v in meshes.items()}, 'draw calls')
