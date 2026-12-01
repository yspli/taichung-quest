import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { TWELVE_GYM_IDS } from '../src/badge-view-model.ts';

const read = file => readFileSync(new URL(file, import.meta.url));
const manifest = JSON.parse(read('../src/data/expansion-gym-leaders.json'));
const geometry = JSON.parse(read('../src/data/boulevard-preview.json'));
const badges = JSON.parse(read('../src/data/badge-display.json'));
const catalog = new Map(geometry.extraSights.map(place => [place.id, place]));
const locale = read('../src/i18n.ts').toString();
const digest = file => createHash('sha256').update(read(file)).digest('hex');

test('new gym teams, locale, and portrait assets use the fixed expansion slots', () => {
  assert.deepEqual(Object.keys(manifest.gyms), TWELVE_GYM_IDS.slice(10));
  for (const [id, site] of Object.entries(manifest.gyms)) {
    assert.equal(TWELVE_GYM_IDS[site.gymIndex], id);
    assert.equal(digest(`../src/assets/leaders/portraits/${site.art}.webp`),site.portraitSha256);
    assert.equal(site.species.length,3);
    for (const mon of site.species) {
      assert.equal(digest(`../src/assets/pokemon/icon/${mon.toLowerCase()}.png`),site.iconSha256[mon]);
      assert.ok(locale.includes(`'${mon[0] + mon.slice(1).toLowerCase()}': '`));
    }
  }
});

test('paired expansion projects the gym door separately from the outdoor capture', () => {
  for (const [id, site] of Object.entries(manifest.gyms)) {
    const place = catalog.get(id);
    const marker = geometry.markersById[id];
    if (badges.badges.length === 10) {
      assert.equal(place?.gymPresentation, undefined);
      continue;
    }
    assert.equal(place.gymStatus, 'playable');
    assert.equal(place.gymLeaderEn, site.leader.en);
    assert.equal(place.gymLeaderZh, site.leader.zh);
    assert.equal(marker.kind, 'landmark-gym');
    assert.equal(place.landmarkHallRef, marker.gymMapId);
    assert.equal(marker.captureBit, id === 'green-museumbrary' ? 10 : 16);
    assert.notDeepEqual(marker.captureInteraction.world, marker.world);
    assert.ok(geometry.mapsByNativeKey[`43:${site.gymIndex + 70}`]?.mapId === marker.gymMapId);
  }
});
