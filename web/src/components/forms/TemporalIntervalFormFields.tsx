import { useId } from 'react';
import {
  Controller,
  useWatch,
  type Control,
  type FieldPath,
  type FieldValues,
} from 'react-hook-form';
import { isHalfOpenIntervalValid, isValidIsoDate } from '@/core/utils/dates';
import { TemporalRangeBadge } from '../data-display/TemporalRangeBadge';
import { Button } from '../ui/Button';
import { cn } from '../ui/cn';
import { Input } from '../ui/Input';
import {
  normalizeOptionalIsoDate,
  TEMPORAL_VALIDATION_MESSAGES,
} from './temporalSchemas';

export interface TemporalIntervalFormFieldsProps<TFieldValues extends FieldValues> {
  control: Control<TFieldValues>;
  validFromName?: FieldPath<TFieldValues>;
  validToName?: FieldPath<TFieldValues>;
  validFromLabel?: string;
  validToLabel?: string;
  legend?: string;
  helperText?: string;
  disabled?: boolean;
  showPreview?: boolean;
  className?: string;
}

/**
 * Shared React Hook Form fieldset for half-open `[valid_from, valid_to)` intervals.
 * Enforces `valid_from < valid_to` both via exported `temporalIntervalSchema` (Zod)
 * and built-in Controller validation rules when used without a schema resolver.
 */
export function TemporalIntervalFormFields<TFieldValues extends FieldValues>({
  control,
  validFromName = 'valid_from' as FieldPath<TFieldValues>,
  validToName = 'valid_to' as FieldPath<TFieldValues>,
  validFromLabel = 'Valid From (Inclusive)',
  validToLabel = 'Valid To (Exclusive)',
  legend = 'Validity Interval [valid_from, valid_to)',
  helperText = 'Leave Valid To empty for an open-ended active interval extending to Present.',
  disabled = false,
  showPreview = true,
  className,
}: TemporalIntervalFormFieldsProps<TFieldValues>) {
  const idPrefix = useId();
  const validFromId = `${idPrefix}-valid-from`;
  const validToId = `${idPrefix}-valid-to`;
  const validFromErrorId = `${idPrefix}-valid-from-error`;
  const validToErrorId = `${idPrefix}-valid-to-error`;

  const watchedValidFrom = useWatch({ control, name: validFromName }) as string | undefined;
  const watchedValidTo = useWatch({ control, name: validToName }) as string | null | undefined;

  const normalizedFrom = typeof watchedValidFrom === 'string' ? watchedValidFrom.trim() : '';
  const normalizedTo = normalizeOptionalIsoDate(watchedValidTo);
  const canPreview =
    showPreview &&
    isValidIsoDate(normalizedFrom) &&
    isHalfOpenIntervalValid(normalizedFrom, normalizedTo);

  return (
    <fieldset
      disabled={disabled}
      className={cn(
        'rounded-[2px] border border-rule-hairline bg-vellum/40 p-4',
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <legend className="font-sans text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-secondary">
          {legend}
        </legend>
        {canPreview ? (
          <TemporalRangeBadge
            validFrom={normalizedFrom}
            validTo={normalizedTo}
            variant="compact"
          />
        ) : null}
      </div>

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Controller
          control={control}
          name={validFromName}
          rules={{
            required: TEMPORAL_VALIDATION_MESSAGES.validFromRequired,
            validate: (value) => {
              const str = typeof value === 'string' ? value.trim() : '';
              if (str.length === 0) {
                return TEMPORAL_VALIDATION_MESSAGES.validFromRequired;
              }
              return isValidIsoDate(str) || TEMPORAL_VALIDATION_MESSAGES.invalidIsoDate;
            },
          }}
          render={({ field, fieldState }) => (
            <div className="space-y-1">
              <label
                htmlFor={validFromId}
                className="block font-sans text-xs font-medium text-ink-primary"
              >
                {validFromLabel} <span className="text-vermilion">*</span>
              </label>
              <Input
                id={validFromId}
                type="date"
                monospace
                invalid={Boolean(fieldState.error)}
                aria-describedby={fieldState.error ? validFromErrorId : undefined}
                name={field.name}
                ref={field.ref}
                value={typeof field.value === 'string' ? field.value : ''}
                onChange={(event) => field.onChange(event.target.value)}
                onBlur={field.onBlur}
              />
              {fieldState.error?.message ? (
                <p
                  id={validFromErrorId}
                  role="alert"
                  className="font-sans text-xs text-vermilion"
                >
                  {fieldState.error.message}
                </p>
              ) : null}
            </div>
          )}
        />

        <Controller
          control={control}
          name={validToName}
          rules={{
            validate: (value) => {
              const end = normalizeOptionalIsoDate(
                typeof value === 'string' || value === null ? value : undefined,
              );
              if (end === null) {
                return true;
              }
              if (!isValidIsoDate(end)) {
                return TEMPORAL_VALIDATION_MESSAGES.invalidIsoDate;
              }
              if (isValidIsoDate(normalizedFrom) && !isHalfOpenIntervalValid(normalizedFrom, end)) {
                return TEMPORAL_VALIDATION_MESSAGES.validToMustExceedValidFrom;
              }
              return true;
            },
          }}
          render={({ field, fieldState }) => {
            const currentValue = typeof field.value === 'string' ? field.value : '';
            return (
              <div className="space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <label
                    htmlFor={validToId}
                    className="block font-sans text-xs font-medium text-ink-primary"
                  >
                    {validToLabel}
                  </label>
                  {currentValue.length > 0 && !disabled ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-5 px-1.5 font-mono text-[10px] text-ink-secondary"
                      onClick={() => field.onChange('')}
                    >
                      Clear (Present)
                    </Button>
                  ) : null}
                </div>
                <Input
                  id={validToId}
                  type="date"
                  monospace
                  invalid={Boolean(fieldState.error)}
                  aria-describedby={fieldState.error ? validToErrorId : undefined}
                  name={field.name}
                  ref={field.ref}
                  value={currentValue}
                  onChange={(event) => field.onChange(event.target.value)}
                  onBlur={field.onBlur}
                />
                {fieldState.error?.message ? (
                  <p
                    id={validToErrorId}
                    role="alert"
                    className="font-sans text-xs text-vermilion"
                  >
                    {fieldState.error.message}
                  </p>
                ) : null}
              </div>
            );
          }}
        />
      </div>

      {helperText ? (
        <p className="mt-2.5 font-sans text-xs text-ink-muted">{helperText}</p>
      ) : null}
    </fieldset>
  );
}
