#!/usr/bin/env python3
"""Write the landing map's "Real Taichung" view: src/assets/boulevard/real.webp and src/data/real-map.json.

    python3 web/scripts/prepare-real-map.py <realmap folder>

The realmap folder is the map study that draws real Taichung from OpenStreetMap and matches it to the
game map (kept beside the Boulevard plan, outside this repository; its README lists the steps). It holds:

    out/real-close.png, out/real-close.json real Taichung at real distances, turned so Taiwan Blvd lies flat.
                                            Its `view` is the shape of the landing map and framed on the game's
                                            ground; the picture (`box`) is larger all round, so the view can be
                                            turned until north points up and still be full
    control.json, src/warp.py               the matching points and the smooth bend fitted through them
    extra-places.json                       real coordinates of places added to the game since the plan was drawn

This script only repackages those for the site: the picture as WebP, and for every corner of a grid over
the game map the spot of the real sheet it comes from, so the page can fold one map into the other.
All positions are fractions of the map frame (0..1 across, 0..1 down); the picture reaches beyond it.
"""
import hashlib, json, sys
from pathlib import Path

import numpy as np
from PIL import Image

WEB = Path(__file__).resolve().parents[1]
STEP = 8                      # tiles between grid corners
# The survey fit uses the 353 × 256 game layout prior to widening Taiwan Blvd.
STUDY_TOP, STUDY_BOTTOM, STUDY_HEIGHT = 104, 113, 256


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    study = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(study / 'src'))
    import warp

    city = json.loads((WEB / 'src/data/boulevard-preview.json').read_text())
    wide, tall = city['world']['width'], city['world']['height']
    band, = [band for band in city['world']['streetBands'] if band.get('id') == 'taiwan']
    _, boulevard_top, _, boulevard_bottom = band['bounds']
    boulevard_row = (boulevard_top + boulevard_bottom) / 2
    sheet = json.loads((study / 'out/real-close.json').read_text())
    u0, v0, u1, v1 = sheet['view']              # what the map frame shows, in kilometres
    pu0, pv0, pu1, pv1 = sheet['box']           # the whole picture
    _, _, to_real = warp.load(str(study / 'control.json'))

    def on_sheet(tiles):
        # The real-world survey and pins stay fixed. Squeeze the wider road
        # back into its original study band before sampling the existing fit.
        game = np.asarray(tiles, float)
        game[:, 1] = np.interp(game[:, 1], [0, boulevard_top, boulevard_bottom, tall],
                               [0, STUDY_TOP, STUDY_BOTTOM, STUDY_HEIGHT])
        km = to_real(game)
        return [[round(float((u - u0) / (u1 - u0)), 5), round(float((v - v0) / (v1 - v0)), 5)] for u, v in km]

    def flat(points):
        return [value for point in points for value in point]

    columns = sorted(set(range(0, wide, STEP)) | {wide})
    rows = sorted(set(range(0, tall, STEP)) | {tall})
    grid = [(x, y) for y in rows for x in columns]
    along = [(x, boulevard_row) for x in np.linspace(0, wide, 61)]
    anchor = on_sheet([(wide / 2, boulevard_row)])[0]
    # Taiwan Blvd lies level on both maps: the fold slides its middle from one spot to the other and never tilts it.
    if max(abs(y - anchor[1]) for _, y in on_sheet(along)) > .05:
        sys.exit('Taiwan Blvd does not lie level on the real sheet. Redraw it first.')

    places = {}
    for place_id, marker in city['markersById'].items():
        if place_id in sheet['places']:
            x, y = sheet['places'][place_id]['px']
            places[place_id] = [round((x / sheet['pxkm'] + pu0 - u0) / (u1 - u0), 5), round((y / sheet['pxkm'] + pv0 - v0) / (v1 - v0), 5)]
    # Places added to the game since the plan was drawn: their real coordinates, turned into the sheet's frame.
    supplementary = {}
    for extra in (study / 'extra-places.json', WEB / 'src/data/real-map-places.json'):
        if extra.exists():
            supplementary.update(json.loads(extra.read_text())['places'])
    if supplementary:
        sys.path.insert(0, str(study.parent / 'src'))
        import frame
        for place_id, at in supplementary.items():
            if place_id in city['markersById'] and place_id not in places:
                u, v = frame.uv(at['lat'], at['lon'])
                places[place_id] = [round((u - u0) / (u1 - u0), 5), round((v - v0) / (v1 - v0), 5)]
    missing = sorted(set(city['markersById']) - set(places) - {'guest-house'})
    if missing:
        sys.exit(f'No real position for: {", ".join(missing)}. Add them to the study and redraw.')

    picture = WEB / 'src/assets/boulevard/real.webp'
    Image.open(study / 'out/real-close.png').convert('RGB').save(picture, quality=84, method=6)
    data = {
        'schemaVersion': 2,
        'about': 'Real Taichung behind the landing map. Written by web/scripts/prepare-real-map.py; do not edit by hand.',
        'source': {
            'cityGeometryFingerprintSha256': city['geometryFingerprintSha256'],
            'pictureSha256': hashlib.sha256(picture.read_bytes()).hexdigest(),
            'mapData': 'OpenStreetMap contributors, ODbL',
        },
        # The view's size on the ground, how far it is turned from north-up, and where the whole picture lies around it.
        'sheet': {'kmWide': round(u1 - u0, 2), 'kmTall': round(v1 - v0, 2), 'turnedDegrees': sheet['turn'],
                  'picture': [round((pu0 - u0) / (u1 - u0), 5), round((pv0 - v0) / (v1 - v0), 5),
                              round((pu1 - u0) / (u1 - u0), 5), round((pv1 - v0) / (v1 - v0), 5)]},
        # The middle of Taiwan Blvd on each map.
        'anchor': {'game': [round(.5, 5), round(boulevard_row / tall, 5)], 'real': anchor},
        'mesh': {'columns': len(columns), 'rows': len(rows),
                 'game': flat([round(x / wide, 5), round(y / tall, 5)] for x, y in grid), 'real': flat(on_sheet(grid))},
        'boulevard': {'game': flat([round(float(x) / wide, 5), round(y / tall, 5)] for x, y in along), 'real': flat(on_sheet(along))},
        'places': places,
    }
    target = WEB / 'src/data/real-map.json'
    target.write_text(json.dumps(data, separators=(',', ':')) + '\n')
    print(f'{picture.relative_to(WEB)}: {picture.stat().st_size // 1024} KB; {target.relative_to(WEB)}: {target.stat().st_size // 1024} KB; '
          f'{len(places)} places; grid {len(columns)} x {len(rows)}; sheet {data["sheet"]["kmWide"]} x {data["sheet"]["kmTall"]} km')


if __name__ == '__main__':
    main()
