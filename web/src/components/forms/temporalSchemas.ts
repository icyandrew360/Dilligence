import { z } from 'zod';
import { isHalfOpenIntervalValid, isValidIsoDate } from '@/core/utils/dates';

export const TEMPORAL_VALIDATION_MESSAGES = {
  validFromRequired: 'Valid From date is required (YYYY-MM-DD).',
  effectiveDateRequired: 'Effective Date is required (YYYY-MM-DD).',
  invalidIsoDate: 'Enter a valid ISO date in YYYY-MM-DD format.',
  validToMustExceedValidFrom:
    'Valid To must be strictly after Valid From (half-open [valid_from, valid_to) interval).',
  validToMustExceedEffectiveDate:
    'Valid To must be strictly after Effective Date (half-open [effective_date, valid_to) interval).',
} as const;

/**
 * Normalize an optional form date input (`""`, `null`, `undefined`) into `null`
 * for FastAPI Pydantic `date | None` payloads.
 */
export function normalizeOptionalIsoDate(
  value: string | null | undefined,
): string | null {
  if (value === null || value === undefined) {
    return null;
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

const optionalIsoDateField = z
  .string()
  .nullable()
  .optional()
  .refine(
    (val) => {
      const normalized = normalizeOptionalIsoDate(val);
      return normalized === null || isValidIsoDate(normalized);
    },
    { message: TEMPORAL_VALIDATION_MESSAGES.invalidIsoDate },
  );

/**
 * Base Zod shape for half-open `[valid_from, valid_to)` interval forms.
 * Compose into feature schemas via `.extend(...)` and `.superRefine(refineTemporalInterval)`.
 */
export const temporalIntervalFieldsShape = {
  valid_from: z
    .string()
    .trim()
    .min(1, TEMPORAL_VALIDATION_MESSAGES.validFromRequired)
    .refine(isValidIsoDate, TEMPORAL_VALIDATION_MESSAGES.invalidIsoDate),
  valid_to: optionalIsoDateField,
};

export function refineTemporalInterval(
  data: { valid_from: string; valid_to?: string | null },
  ctx: z.RefinementCtx,
  fieldNames: { validTo?: string } = {},
): void {
  const validTo = normalizeOptionalIsoDate(data.valid_to);
  if (validTo === null) {
    return;
  }
  if (isValidIsoDate(data.valid_from) && isValidIsoDate(validTo)) {
    if (!isHalfOpenIntervalValid(data.valid_from, validTo)) {
      ctx.addIssue({
        code: 'custom',
        path: [fieldNames.validTo ?? 'valid_to'],
        message: TEMPORAL_VALIDATION_MESSAGES.validToMustExceedValidFrom,
      });
    }
  }
}

export const temporalIntervalSchema = z
  .object(temporalIntervalFieldsShape)
  .superRefine((data, ctx) => refineTemporalInterval(data, ctx));

export type TemporalIntervalFormValues = z.input<typeof temporalIntervalSchema>;

/**
 * Base Zod shape for SCD2 temporal transition forms (`effective_date`, `valid_to`, `require_active`).
 * Compose into feature schemas via `.extend(...)` and `.superRefine(refineTemporalTransition)`.
 */
export const temporalTransitionFieldsShape = {
  effective_date: z
    .string()
    .trim()
    .min(1, TEMPORAL_VALIDATION_MESSAGES.effectiveDateRequired)
    .refine(isValidIsoDate, TEMPORAL_VALIDATION_MESSAGES.invalidIsoDate),
  valid_to: optionalIsoDateField,
  require_active: z.boolean(),
};

export function refineTemporalTransition(
  data: { effective_date: string; valid_to?: string | null },
  ctx: z.RefinementCtx,
  fieldNames: { validTo?: string } = {},
): void {
  const validTo = normalizeOptionalIsoDate(data.valid_to);
  if (validTo === null) {
    return;
  }
  if (isValidIsoDate(data.effective_date) && isValidIsoDate(validTo)) {
    if (!isHalfOpenIntervalValid(data.effective_date, validTo)) {
      ctx.addIssue({
        code: 'custom',
        path: [fieldNames.validTo ?? 'valid_to'],
        message: TEMPORAL_VALIDATION_MESSAGES.validToMustExceedEffectiveDate,
      });
    }
  }
}

export const temporalTransitionSchema = z
  .object(temporalTransitionFieldsShape)
  .superRefine((data, ctx) => refineTemporalTransition(data, ctx));

export type TemporalTransitionFormValues = z.input<typeof temporalTransitionSchema>;
