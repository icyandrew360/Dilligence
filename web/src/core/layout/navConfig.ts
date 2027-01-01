export interface NavChapter {
  index: string;
  label: string;
  to: string;
  matchPrefixes: ReadonlyArray<string>;
}

export const SIDEBAR_CHAPTERS: ReadonlyArray<NavChapter> = [
  {
    index: '01',
    label: 'Universe',
    to: '/universe',
    matchPrefixes: ['/universe'],
  },
  {
    index: '02',
    label: 'Issuers',
    to: '/issuers',
    matchPrefixes: ['/issuers', '/instruments', '/listings'],
  },
  {
    index: '03',
    label: 'Resolution',
    to: '/resolve',
    matchPrefixes: ['/resolve'],
  },
  {
    index: '04',
    label: 'Lineage',
    to: '/lineage',
    matchPrefixes: ['/lineage'],
  },
  {
    index: '05',
    label: 'Filings',
    to: '/filings',
    matchPrefixes: ['/filings'],
  },
  {
    index: '06',
    label: 'Corp. Actions',
    to: '/corporate-actions',
    matchPrefixes: ['/corporate-actions'],
  },
];

export interface RoadmapItem {
  label: string;
  description: string;
}

/**
 * Reserved forthcoming volumes per `internal_doc/systemArchitecture.md`.
 */
export const PLATFORM_ROADMAP_ITEMS: ReadonlyArray<RoadmapItem> = [
  {
    label: 'Prices',
    description: 'Daily market prices, volumes, and adjusted return series (forthcoming)',
  },
  {
    label: 'Fundamentals',
    description: 'Point-in-time standardized financial statement facts and revisions (forthcoming)',
  },
  {
    label: 'Ingestion Runs',
    description: 'Connector orchestrator schedules, watermarks, and run audit logs (forthcoming)',
  },
];
