"""Pair the new gym actors and their source art without moving old atlas frames."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import runpy

import numpy as np
from PIL import Image

HD = runpy.run_path(str(Path(__file__).with_name('hd-sprites.py')))
FIELD_FRAME_COUNT = len(HD['ORDER'])
ACTORS = {'shuwen': True, 'hongyu': True, 'jiayi': False, 'agui': False}


def source_palette(file):
    signature, version, count, *colors = file.read_text().splitlines()
    assert (signature, version, count) == ('JASC-PAL', '0100', '16') and len(colors) == 16
    return [sum((int(channel) >> 3) << shift for channel, shift in zip(color.split(), (0, 5, 10)))
            for color in colors]


def field_poses(master):
    # The three poses are separated by clear columns. Their centers need not be
    # evenly spaced, and a hat can straddle the nominal third of the sheet.
    visible = (np.asarray(master.getchannel('A')) >= 48).any(axis=0)
    edges = np.flatnonzero(np.diff(np.pad(visible, 1)))
    if len(edges) != 6:
        raise ValueError('Expected three separated field poses (south, north, west)')
    return [master.crop((int(left), 0, int(right), master.height))
            for left, right in zip(edges[::2], edges[1::2], strict=True)]


def matched_frames(native, originals, actor, battle):
    folder = native / 'graphics/taichung/characters' / actor
    for kind in ('overworld', 'battle') if battle else ('overworld',):
        native_png = folder / (kind + '.png')
        palette_path = folder / (kind + '.pal')
        original = originals / (actor + ('-battle.png' if kind == 'battle' else '-field.png'))
        indexed = Image.open(native_png)
        assert indexed.mode == 'P'
        expected = (64, 64) if kind == 'battle' else (16, 32 * FIELD_FRAME_COUNT)
        assert indexed.size == expected, (actor, kind, indexed.size)
        sheet = HD['to_rgba'](indexed, source_palette(palette_path))
        master = Image.open(original).convert('RGBA')
        frames = [(sheet, master, 0)] if kind == 'battle' else []
        if kind == 'overworld':
            poses = field_poses(master)
            for index, source_index in enumerate(HD['ORDER']):
                cell = sheet.crop((0, index * 32, 16, (index + 1) * 32))
                frames.append((cell, poses[source_index // 3], index))
        hashes = {'nativeSha256':sha256(native_png.read_bytes()).hexdigest(),
                  'paletteSha256':sha256(palette_path.read_bytes()).hexdigest(),
                  'originalSha256':sha256(original.read_bytes()).hexdigest()}
        for cell, source, index in frames:
            picture, error = HD['fit'](cell, source)
            if picture is None or error > 40:
                raise ValueError(f'{actor} {kind} frame {index} no longer matches its original ({error:.1f})')
            if kind == 'overworld':
                # The compositor checks foreground occlusion against the native
                # silhouette. A fitted edge outside it can escape the dialogue mask.
                footprint = cell.getchannel('A').resize(picture.size, Image.Resampling.NEAREST)
                picture = Image.composite(picture, Image.new('RGBA', picture.size), footprint)
            views = [(cell, picture, False)]
            if kind == 'overworld' and index in HD['WEST']:
                flip = Image.Transpose.FLIP_LEFT_RIGHT
                views.append((cell.transpose(flip), picture.transpose(flip), True))
            for view, image, east in views:
                record = dict(character=actor, kind=kind, frame=index, east=east, w=view.width,
                              h=view.height, pixels=HD['template'](view))
                if kind == 'overworld':
                    record['preserveNativeFootprint'] = True
                yield (record, image, {'actor':actor, 'kind':kind, 'frame':index, 'east':east,
                                      'fitError':round(float(error), 2), **hashes})


def main():
    cli=ArgumentParser(description=__doc__)
    for arg in ('native','originals','base','output'):
        cli.add_argument(arg,type=Path)
    args=cli.parse_args()
    base=json.loads((args.base/'sprites.json').read_bytes())
    assert base['scale']==4 and base['version']==1 and not any(e['character'] in ACTORS for e in base['sprites'])
    atlas=Image.open(args.base/base['atlas']).convert('RGBA')
    args.output.mkdir(parents=True,exist_ok=True)
    y=atlas.height
    x=row=0
    matches=[]
    for actor,battle in ACTORS.items():
        for record,picture,proof in matched_frames(args.native,args.originals,actor,battle):
            if x+picture.width>atlas.width:
                x,y,row=0,y+row,0
            record.update(atlasX=x,atlasY=y)
            x+=picture.width
            row=max(row,picture.height)
            matches.append((record,picture,proof))
    layout=Image.new('RGBA',(atlas.width,y+row))
    layout.paste(atlas,(0,0))
    portraits_dir = args.output / 'portraits'
    portraits_dir.mkdir(exist_ok=True)
    portraits = {}
    for record,image,proof in matches:
        layout.paste(image,(record['atlasX'],record['atlasY']))
        if record['kind'] == 'battle':
            path = portraits_dir / f"{record['character']}.webp"
            portrait = image.convert('RGBa').resize((192, 192), Image.Resampling.LANCZOS).convert('RGBA')
            portrait.save(path, lossless=True, quality=100, method=6)
            portraits[record['character']] = {'sha256':sha256(path.read_bytes()).hexdigest(),
                                               'originalSha256':proof['originalSha256']}
    assert layout.crop((0,0,atlas.width,atlas.height)).tobytes()==atlas.tobytes()
    updated={**base,'sprites':base['sprites']+[record for record,_,_ in matches]}
    (args.output/'sprites.json').write_text(json.dumps(updated,separators=(',',':'))+'\n')
    layout.save(args.output/base['atlas'],optimize=True)
    report=dict(priorCount=len(base['sprites']),appendedCount=len(matches),
                atlasSha256=sha256((args.output/base['atlas']).read_bytes()).hexdigest(),
                spritesSha256=sha256((args.output/'sprites.json').read_bytes()).hexdigest(),
                matches=[proof for _,_,proof in matches], portraits=portraits)
    (args.output/'EXPANSION-SPRITES.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f"{len(matches)} frames added. All {len(base['sprites'])} prior frame records and pixels retained.")


if __name__=='__main__':
    main()
