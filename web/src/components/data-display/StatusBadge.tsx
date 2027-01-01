/* eslint-disable react-refresh/only-export-components */
import type { components } from '@/core/api/generated/schema';
import { Badge, type BadgeProps, type BadgeTone, type BadgeVariant } from '../ui/Badge';

export type IssuerStatus = components['schemas']['IssuerStatus'];
export type InstrumentStatus = components['schemas']['InstrumentStatus'];
export type ListingStatus = components['schemas']['ListingStatus'];
export type SecurityType = components['schemas']['SecurityType'];
export type DelistingReason = components['schemas']['DelistingReason'];
export type CorporateActionStatus = components['schemas']['CorporateActionStatus'];
export type CorporateActionType = components['schemas']['CorporateActionType'];
export type LineageEventType = components['schemas']['LineageEventType'];
export type AffectedEntityRole = components['schemas']['AffectedEntityRole'];
export type AffectedEntityType = components['schemas']['AffectedEntityType'];
export type SecurityIdentifierType = components['schemas']['SecurityIdentifierType'];
export type ListingIdentifierType = components['schemas']['ListingIdentifierType'];
export type ResolutionIdentifierType = components['schemas']['ResolutionIdentifierType'];
export type RunStatus = components['schemas']['RunStatus'];

export interface StatusMeta {
  label: string;
  tone: BadgeTone;
  variant?: BadgeVariant;
}

export const ISSUER_STATUS_META: Record<IssuerStatus, StatusMeta> = {
  active: { label: 'Active', tone: 'teal', variant: 'stamp' },
  merged: { label: 'Merged', tone: 'cobalt', variant: 'subtle' },
  bankrupt: { label: 'Bankrupt', tone: 'vermilion', variant: 'stamp' },
  inactive: { label: 'Inactive', tone: 'muted', variant: 'subtle' },
};

export const INSTRUMENT_STATUS_META: Record<InstrumentStatus, StatusMeta> = {
  active: { label: 'Active', tone: 'teal', variant: 'stamp' },
  delisted: { label: 'Delisted', tone: 'vermilion', variant: 'subtle' },
  merged: { label: 'Merged', tone: 'cobalt', variant: 'subtle' },
  bankrupt: { label: 'Bankrupt', tone: 'vermilion', variant: 'stamp' },
  matured: { label: 'Matured', tone: 'muted', variant: 'subtle' },
};

export const LISTING_STATUS_META: Record<ListingStatus, StatusMeta> = {
  active: { label: 'Active', tone: 'teal', variant: 'stamp' },
  delisted: { label: 'Delisted', tone: 'vermilion', variant: 'subtle' },
  suspended: { label: 'Suspended', tone: 'ochre', variant: 'subtle' },
};

export const SECURITY_TYPE_META: Record<SecurityType, StatusMeta> = {
  common_stock: { label: 'Common Stock', tone: 'cobalt', variant: 'outline' },
  preferred_stock: { label: 'Preferred', tone: 'ochre', variant: 'outline' },
  adr: { label: 'ADR', tone: 'teal', variant: 'outline' },
  etf: { label: 'ETF', tone: 'default', variant: 'outline' },
  debt: { label: 'Debt', tone: 'muted', variant: 'outline' },
};

export const DELISTING_REASON_META: Record<DelistingReason, StatusMeta> = {
  merger: { label: 'Merger', tone: 'cobalt', variant: 'subtle' },
  bankruptcy: { label: 'Bankruptcy', tone: 'vermilion', variant: 'stamp' },
  voluntary: { label: 'Voluntary', tone: 'ochre', variant: 'subtle' },
  non_compliance: { label: 'Non-Compliance', tone: 'vermilion', variant: 'subtle' },
};

export const CORPORATE_ACTION_STATUS_META: Record<CorporateActionStatus, StatusMeta> = {
  pending: { label: 'Pending', tone: 'ochre', variant: 'outline' },
  applied: { label: 'Applied', tone: 'teal', variant: 'stamp' },
  skipped_noop: { label: 'Skipped (No-Op)', tone: 'muted', variant: 'subtle' },
  quarantined: { label: 'Quarantined', tone: 'ochre', variant: 'stamp' },
  failed: { label: 'Failed', tone: 'vermilion', variant: 'stamp' },
  superseded: { label: 'Superseded', tone: 'muted', variant: 'outline' },
};

export const CORPORATE_ACTION_TYPE_META: Record<CorporateActionType, StatusMeta> = {
  ticker_change: { label: 'Ticker Change', tone: 'cobalt', variant: 'subtle' },
  identifier_change: { label: 'Identifier Change', tone: 'cobalt', variant: 'subtle' },
  delisting: { label: 'Delisting', tone: 'vermilion', variant: 'subtle' },
  merger: { label: 'Merger', tone: 'cobalt', variant: 'stamp' },
  acquisition: { label: 'Acquisition', tone: 'cobalt', variant: 'stamp' },
  spinoff: { label: 'Spinoff', tone: 'teal', variant: 'subtle' },
  conversion: { label: 'Conversion', tone: 'ochre', variant: 'subtle' },
  bankruptcy: { label: 'Bankruptcy', tone: 'vermilion', variant: 'stamp' },
  exchange_transfer: { label: 'Exchange Transfer', tone: 'teal', variant: 'outline' },
  issuer_rename: { label: 'Issuer Rename', tone: 'default', variant: 'subtle' },
  primary_update: { label: 'Primary Update', tone: 'default', variant: 'outline' },
  status_update: { label: 'Status Update', tone: 'ochre', variant: 'outline' },
};

export const LINEAGE_EVENT_TYPE_META: Record<LineageEventType, StatusMeta> = {
  merger: { label: 'Merger', tone: 'cobalt', variant: 'subtle' },
  acquisition: { label: 'Acquisition', tone: 'cobalt', variant: 'outline' },
  spinoff: { label: 'Spinoff', tone: 'teal', variant: 'subtle' },
  conversion: { label: 'Conversion', tone: 'ochre', variant: 'subtle' },
  bankruptcy: { label: 'Bankruptcy', tone: 'vermilion', variant: 'stamp' },
};

export const AFFECTED_ENTITY_ROLE_META: Record<AffectedEntityRole, StatusMeta> = {
  target: { label: 'Target', tone: 'default', variant: 'outline' },
  predecessor: { label: 'Predecessor', tone: 'ochre', variant: 'subtle' },
  successor: { label: 'Successor', tone: 'teal', variant: 'subtle' },
  created: { label: 'Created', tone: 'teal', variant: 'outline' },
  cascaded: { label: 'Cascaded', tone: 'muted', variant: 'subtle' },
  promoted_primary: { label: 'Promoted Primary', tone: 'cobalt', variant: 'subtle' },
};

export const AFFECTED_ENTITY_TYPE_META: Record<AffectedEntityType, StatusMeta> = {
  issuer: { label: 'Issuer', tone: 'default', variant: 'outline' },
  instrument: { label: 'Instrument', tone: 'cobalt', variant: 'outline' },
  listing: { label: 'Listing', tone: 'teal', variant: 'outline' },
  lineage: { label: 'Lineage', tone: 'ochre', variant: 'outline' },
};

export const IDENTIFIER_TYPE_META: Record<ResolutionIdentifierType, StatusMeta> = {
  ISIN: { label: 'ISIN', tone: 'cobalt', variant: 'outline' },
  CUSIP: { label: 'CUSIP', tone: 'cobalt', variant: 'outline' },
  FIGI_COMPOSITE: { label: 'FIGI Composite', tone: 'teal', variant: 'outline' },
  SHARE_CLASS_FIGI: { label: 'Share Class FIGI', tone: 'teal', variant: 'outline' },
  SEDOL: { label: 'SEDOL', tone: 'ochre', variant: 'outline' },
  RIC: { label: 'RIC', tone: 'ochre', variant: 'outline' },
  BBG_TICKER: { label: 'BBG Ticker', tone: 'default', variant: 'outline' },
  FIGI_EXCHANGE: { label: 'FIGI Exchange', tone: 'teal', variant: 'outline' },
};

export const RUN_STATUS_META: Record<RunStatus, StatusMeta> = {
  running: { label: 'Running', tone: 'cobalt', variant: 'subtle' },
  succeeded: { label: 'Succeeded', tone: 'teal', variant: 'stamp' },
  partial_success: { label: 'Partial Success', tone: 'ochre', variant: 'stamp' },
  failed: { label: 'Failed', tone: 'vermilion', variant: 'stamp' },
};

export interface StatusEnumMap {
  issuerStatus: IssuerStatus;
  instrumentStatus: InstrumentStatus;
  listingStatus: ListingStatus;
  securityType: SecurityType;
  delistingReason: DelistingReason;
  corporateActionStatus: CorporateActionStatus;
  corporateActionType: CorporateActionType;
  lineageEventType: LineageEventType;
  affectedEntityRole: AffectedEntityRole;
  affectedEntityType: AffectedEntityType;
  identifierType: ResolutionIdentifierType;
  runStatus: RunStatus;
}

export type StatusKind = keyof StatusEnumMap;

export const STATUS_META_MAPS: {
  [K in StatusKind]: Record<StatusEnumMap[K], StatusMeta>;
} = {
  issuerStatus: ISSUER_STATUS_META,
  instrumentStatus: INSTRUMENT_STATUS_META,
  listingStatus: LISTING_STATUS_META,
  securityType: SECURITY_TYPE_META,
  delistingReason: DELISTING_REASON_META,
  corporateActionStatus: CORPORATE_ACTION_STATUS_META,
  corporateActionType: CORPORATE_ACTION_TYPE_META,
  lineageEventType: LINEAGE_EVENT_TYPE_META,
  affectedEntityRole: AFFECTED_ENTITY_ROLE_META,
  affectedEntityType: AFFECTED_ENTITY_TYPE_META,
  identifierType: IDENTIFIER_TYPE_META,
  runStatus: RUN_STATUS_META,
};

export function getStatusMeta<K extends StatusKind>(
  kind: K,
  value: StatusEnumMap[K],
): StatusMeta {
  const map = STATUS_META_MAPS[kind];
  return map[value] ?? { label: String(value), tone: 'default', variant: 'outline' };
}

export type StatusBadgeProps<K extends StatusKind = StatusKind> = {
  kind: K;
  value: StatusEnumMap[K];
  variant?: BadgeVariant;
  className?: string;
} & Omit<BadgeProps, 'tone' | 'variant' | 'children'>;

export function StatusBadge<K extends StatusKind>({
  kind,
  value,
  variant,
  className,
  ...rest
}: StatusBadgeProps<K>) {
  const meta = getStatusMeta(kind, value);

  return (
    <Badge
      tone={meta.tone}
      variant={variant ?? meta.variant ?? 'subtle'}
      data-status-kind={kind}
      data-status-value={value}
      className={className}
      {...rest}
    >
      {meta.label}
    </Badge>
  );
}
