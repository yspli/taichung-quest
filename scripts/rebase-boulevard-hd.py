#!/usr/bin/env python3
"""Pair the widened native camera references with the published HD art and new civic masters."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def encode(mask):
    return base64.b64encode(np.packbits(mask.ravel(), bitorder='little')).decode()


def decode(entry):
    width, height = entry['w'], entry['h']
    return np.unpackbits(np.frombuffer(base64.b64decode(entry['covers']), dtype=np.uint8),
                         count=width * height, bitorder='little').reshape(height, width).astype(bool)


def clipping(image, x, y, width, height):
    xmin, ymin = max(x, 0), max(y, 0)
    xmax, ymax = min(x + width, image.shape[1]), min(y + height, image.shape[0])
    if xmin >= xmax or ymin >= ymax:
        return None
    return np.s_[ymin:ymax, xmin:xmax], np.s_[ymin-y:ymax-y, xmin-x:xmax-x]


def world_projection(y, widening):
    old = widening['oldMedian']
    return y + (0 if y < old else widening['median'] - old if y == old else widening['addedRows'])


def origin(rect, margin):
    return (rect[0] - margin) * 16, (rect[1] - margin) * 16


def world_entries(pack, maps, images):
    entries = {}
    for key, row in maps.items():
        camera = pack['maps'][key]
        ox, oy = origin(row['worldRect'], camera['margin'])
        for entry in camera['buildings']:
            x, y, width, height = (entry[k] for k in ('x', 'y', 'w', 'h'))
            token = entry['sprite'], entry['picture'], x + ox, y + oy, width, height
            if token not in entries:
                entries[token] = (entry, np.zeros((height, width), bool), np.zeros((height, width, 3), np.uint8))
            _, seen, colors = entries[token]
            clip = clipping(images[key], x, y, width, height)
            if clip:
                visible, source = clip
                opaque = decode(entry)[source]
                source_seen = seen[source]
                colors[source][opaque & ~source_seen] = images[key][visible][opaque & ~source_seen]
                source_seen |= opaque
    return entries


def new_position(token, widening, old_city_hall, old_sign):
    name, _, x, y, _, _ = token
    if name == 'city-hall':
        target, = [p['worldRect'] for p in widening['placements'] if p['sprite'] == 'city-hall']
        return x + (target[0] - old_city_hall['x']) * 16, y + (target[1] - old_city_hall['y']) * 16
    if name == 'landmark-sign/city-hall':
        new_sign = widening['cityHallSign']['world']
        return x + (new_sign[0] - old_sign[0]) * 16, y + (new_sign[1] - old_sign[1]) * 16
    return x, world_projection(y // 16, widening) * 16 + y % 16


def regenerate_overview(target, old_overview, before, after, old_images, new_images, pack, widening):
    left, top, right, bottom = widening['radarGround']['worldRect']
    scale = 6
    old = Image.open(old_overview).convert('RGB')
    assert old.size == ((right-left)*scale, (bottom-top-widening['addedRows'])*scale)
    overview = Image.new('RGB', ((right-left)*scale, (bottom-top)*scale))
    reverse_y = {world_projection(y, widening): y for y in range(top, bottom - widening['addedRows'])}
    for y in range(top, bottom):
        old_y = reverse_y.get(y)
        if old_y is None:
            old_y = min(reverse_y.values(), key=lambda value: abs(world_projection(value, widening) - y))
        overview.paste(old.crop((0, (old_y-top)*scale, old.width, (old_y-top+1)*scale)), (0, (y-top)*scale))

    old_tiles = {}
    for key, row in before.items():
        x0, y0, x1, y1 = row['worldRect']
        ox, oy = origin(row['worldRect'], pack['maps'][key]['margin'])
        for y in range(y0, y1):
            for x in range(x0, x1):
                px, py = x*16-ox, y*16-oy
                old_tiles[x, world_projection(y, widening)] = old_images[key][py:py+16, px:px+16]
    changed = 0
    for key, row in after.items():
        x0, y0, x1, y1 = row['worldRect']
        ox, oy = origin(row['worldRect'], pack['maps'][key]['margin'])
        image = Image.fromarray(new_images[key])
        for y in range(y0, y1):
            for x in range(x0, x1):
                px, py = x*16-ox, y*16-oy
                if np.array_equal(old_tiles.get((x,y)), new_images[key][py:py+16, px:px+16]):
                    continue
                swatch = image.crop((px-32, py-32, px+48, py+48)).resize((30,30), Image.Resampling.LANCZOS)
                overview.paste(swatch.crop((12,12,18,18)), ((x-left)*scale, (y-top)*scale))
                changed += 1
    overview.save(target)
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('prior_world', 'prior_report', 'prior_placements', 'prior_overview', 'report', 'registration', 'rom', 'world', 'overview'):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    assert args.prior_world.resolve() != args.world.resolve()
    old, new, art = read(args.prior_report), read(args.report), read(args.registration)
    widening = new['cityHallBoulevard']
    assert not widening['transitMarkers'] and not widening['busSprites'] and not widening['shelters']
    before = {f'43.{m["number"]}': m for m in old['maps']}
    after = {f'43.{m["number"]}': m for m in new['maps']}
    assert before.keys() == after.keys() == art['nativeRefs'].keys()
    pack = read(args.prior_world / 'pack.json')
    shutil.copytree(args.prior_world, args.world, dirs_exist_ok=True)
    old_images, new_images = {}, {}
    for key, row in after.items():
        camera = pack['maps'][key]
        old_images[key] = np.asarray(Image.open(args.prior_world / camera['ref']).convert('RGB'))
        ref = art['nativeRefs'][key]
        path = Path(ref['file'])
        assert digest(path) == ref['sha256']
        new_images[key] = np.asarray(Image.open(path).convert('RGB'))
        width, height = (row['worldRect'][i+2] - row['worldRect'][i] for i in (0,1))
        assert ref['size'] == [(width + 2*camera['margin'])*16, (height+2*camera['margin'])*16]
        camera.update(width=ref['size'][0], height=ref['size'][1], cells=[width, height])
        shutil.copyfile(path, args.world / camera['ref'])

    old_city_hall, = [p for p in read(args.prior_placements)['placements'] if p['sprite'] == 'city-hall']
    old_sign, = [s['worldSign'] for s in old['landmarkSignArt']['placements'] if s['id'] == 'city-hall']
    entries = world_entries(pack, before, old_images)
    expected_signs = {token[0] for token, (entry, _, _) in entries.items() if entry.get('kind') == 'sign'}
    actual_signs = set()
    for key, row in after.items():
        camera, image = pack['maps'][key], new_images[key]
        ox, oy = origin(row['worldRect'], camera['margin'])
        buildings, signs = [], []
        for token, (entry, old_mask, colors) in entries.items():
            x, y = new_position(token, widening, old_city_hall, old_sign)
            x, y = x - ox, y - oy
            clip = clipping(image, x, y, entry['w'], entry['h'])
            if not clip:
                continue
            visible, source = clip
            kept = old_mask[source] & np.all(colors[source] == image[visible], axis=-1)
            if not kept.any():
                continue
            mask = np.zeros_like(old_mask)
            mask[source] = kept
            result = {**entry, 'x': x, 'y': y, 'covers': encode(mask)}
            if entry.get('kind') == 'sign':
                signs.append(result)
                actual_signs.add(entry['sprite'])
            else:
                buildings.append(result)
        for entry in art['approvedSharpMasks']:
            if entry['map'] != key:
                continue
            picture = Path(entry['picture'])
            assert digest(picture) == entry['pictureSha256'] and digest(Path(entry['master'])) == entry['masterSha256']
            x, y, width, height = entry['paddedBounds']
            asset = f'pictures/{picture.stem}.webp'
            Image.open(picture).convert('RGBA').save(args.world / asset, lossless=True, method=6)
            buildings.append(dict(sprite=entry['sprite'], mirrored=False, x=x, y=y, w=width, h=height,
                                  picture=asset, covers=entry['covers']))
        camera['buildings'] = buildings + signs
    assert expected_signs == actual_signs, (expected_signs - actual_signs, actual_signs - expected_signs)
    pack['originals'] = sorted(set(pack['originals']) | {e['sprite'] for e in art['approvedSharpMasks']})
    pack['romSha256'] = digest(args.rom)
    (args.world / 'pack.json').write_text(json.dumps(pack, separators=(',', ':')) + '\n')
    changed = regenerate_overview(args.overview, args.prior_overview, before, after, old_images, new_images, pack, widening)
    print(json.dumps(dict(status='PASS', romSha256=pack['romSha256'], cameras=len(pack['maps']),
                          signedLocations=len(actual_signs), civicRegistrations=len(art['approvedSharpMasks']),
                          updatedOverviewTiles=changed, packSha256=digest(args.world / 'pack.json'))))


if __name__ == '__main__':
    main()
