"""Append the four new gym actors to an existing HD atlas without moving old frames."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import runpy

from PIL import Image

HD = runpy.run_path(str(Path(__file__).with_name('hd-sprites.py')))
FIELD_FRAME_COUNT = len(HD['ORDER'])
ACTORS = {'shuwen': True, 'hongyu': True, 'jiayi': False, 'agui': False}


def source_palette(file):
    signature, version, count, *colors = file.read_text().splitlines()
    assert (signature, version, count) == ('JASC-PAL', '0100', '16') and len(colors) == 16
    return [sum((int(channel) >> 3) << shift for channel, shift in zip(color.split(), (0, 5, 10)))
            for color in colors]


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
        frames = [(sheet, False, 0)] if kind == 'battle' else []
        if kind == 'overworld':
            for index in range(FIELD_FRAME_COUNT):
                cell = sheet.crop((0, index * 32, 16, (index + 1) * 32))
                frames.append((cell, False, index))
                if index in HD['WEST']:
                    frames.append((cell.transpose(Image.Transpose.FLIP_LEFT_RIGHT), True, index))
        # Keep exactly the native actor shapes and colors at every browser scale.
        hashes = {'nativeSha256':sha256(native_png.read_bytes()).hexdigest(),
                  'paletteSha256':sha256(palette_path.read_bytes()).hexdigest(),
                  'originalSha256':sha256(original.read_bytes()).hexdigest()}
        for cell, east, index in frames:
            picture = cell.resize((cell.width * 4, cell.height * 4), Image.Resampling.NEAREST)
            yield (dict(character=actor, kind=kind, frame=index, east=east, w=cell.width,
                        h=cell.height, pixels=HD['template'](cell)), picture,
                   {'actor':actor, 'kind':kind, 'frame':index, 'east':east, **hashes})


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
    for record,image,_ in matches:
        layout.paste(image,(record['atlasX'],record['atlasY']))
    assert layout.crop((0,0,atlas.width,atlas.height)).tobytes()==atlas.tobytes()
    updated={**base,'sprites':base['sprites']+[record for record,_,_ in matches]}
    (args.output/'sprites.json').write_text(json.dumps(updated,separators=(',',':'))+'\n')
    layout.save(args.output/base['atlas'],optimize=True)
    report=dict(priorCount=len(base['sprites']),appendedCount=len(matches),
                atlasSha256=sha256((args.output/base['atlas']).read_bytes()).hexdigest(),
                spritesSha256=sha256((args.output/'sprites.json').read_bytes()).hexdigest(),
                matches=[proof for _,_,proof in matches])
    (args.output/'EXPANSION-SPRITES.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f"{len(matches)} frames added. All {len(base['sprites'])} prior frame records and pixels retained.")


if __name__=='__main__':
    main()
