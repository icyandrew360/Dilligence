/**
 * Root TanStack Query key namespace registry.
 * Feature slices extend these root tuples inside `features/<name>/queries.ts`
 * so cross-domain invalidations stay deterministic and collision-free.
 */
export const rootQueryKeys = {
  health: ['health'] as const,
  search: ['search'] as const,
  issuers: ['issuers'] as const,
  instruments: ['instruments'] as const,
  listings: ['listings'] as const,
  resolution: ['resolution'] as const,
  universe: ['universe'] as const,
  lineage: ['lineage'] as const,
  filings: ['filings'] as const,
  corporateActions: ['corporate-actions'] as const,
} as const;
