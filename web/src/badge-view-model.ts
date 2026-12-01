export const BADGE_ASSET_SET = 'taichung-badges-masters-v1';
export const BADGE_GYM_IDS = ['old-taichung-station', 'taichung-park', 'miyahara',
  'natural-science-museum', 'calligraphy-greenway', 'confucius-temple', 'fine-arts-museum',
  'fengjia-night-market', 'wanhe-temple', 'taichung-theater'] as const;

export const TWELVE_GYM_IDS = [...BADGE_GYM_IDS, 'green-museumbrary', 'baseball-stadium'] as const;

const matchesOrder = (ids: unknown, expected: readonly string[]) => Array.isArray(ids)
  && ids.length === expected.length && ids.every((id, index) => id === expected[index]);

export const matchesBadgeGymOrder = (ids: unknown) => matchesOrder(ids, BADGE_GYM_IDS) || matchesOrder(ids, TWELVE_GYM_IDS);

export function extendedGymCount(presentation: unknown): 12 | undefined {
  if (!presentation || typeof presentation !== 'object') return;
  const metadata = presentation as Record<string, unknown>;
  if (metadata.schemaVersion === 1 && typeof metadata.assetSetId === 'string' && metadata.assetSetId.length
    && matchesOrder(metadata.gymIds, TWELVE_GYM_IDS)) return 12;
}

/** Packet identity does not assert an artwork/name layout. Main pairs this
 * explicit slot list only when the combined native badges match this set. */
export function pairedBadgePresentation(value: unknown, romSha256: string, romBytes: number,
  assetSetId = BADGE_ASSET_SET, gymIds: readonly string[] = BADGE_GYM_IDS) {
  if (!value || typeof value !== 'object' || !/^[a-f\d]{64}$/.test(romSha256)) return false;
  const build = value as Record<string, unknown>;
  const binding = build.badgePresentation as Record<string, unknown> | undefined;
  return typeof build.sha256 === 'string' && build.sha256.toLowerCase() === romSha256 && build.bytes === romBytes
    && !!binding && binding.schemaVersion === 1 && binding.assetSetId === assetSetId
    && matchesBadgeGymOrder(gymIds) && matchesOrder(binding.gymIds, gymIds);
}
