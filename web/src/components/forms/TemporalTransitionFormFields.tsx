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
import { Switch } from '../ui/Switch';
import {
  normalizeOptionalIsoDate,
  TEMPORAL_VALIDATION_MESSAGES,
} from './temporalSchemas';

export interface TemporalTransitionFormFieldsProps<TFieldValues extends FieldValues> {
  control: Control<TFieldValues>;
  effectiveDateName?: FieldPath<TFieldValues>;
  validToName?: FieldPath<TFieldValues>;
  requireActiveName?: FieldPath<TFieldValues>;
  effectiveDateLabel?: string;
  validToLabel?: string;
  requireActiveLabel?: string;
  requireActiveDescription?: string;
  legend?: string;
  disabled?: boolean;
  showPreview?: boolean;
  className?: string;
}

/**
 * Shared React Hook Form fieldset for SCD2 temporal transitions:
 * `effective_date` (closes prior active interval and opens new interval),
 * optional `valid_to` (enforcing `effective_date < valid_to`), and `require_active` toggle.
 */
export function TemporalTransitionFormFields<TFieldValues extends FieldValues>({
  control,
  effectiveDateName = 'effective_date' as FieldPath<TFieldValues>,
  validToName = 'valid_to' as FieldPath<TFieldValues>,
  requireActiveName = 'require_active' as FieldPath<TFieldValues>,
  effectiveDateLabel = 'Effective Date',
  validToLabel = 'Valid To (Exclusive)',
  requireActiveLabel = 'Require existing active interval',
  requireActiveDescription = 'Return 409 Conflict if no active record covers the effective date.',
  legend = 'Temporal Transition [effective_date, valid_to)',
  disabled = false,
  showPreview = true,
  className,
}: TemporalTransitionFormFieldsProps<TFieldValues>) {
  const idPrefix = useId();
  const effectiveDateId = `${idPrefix}-effective-date`;
  const validToId = `${idPrefix}-valid-to`;
  const requireActiveId = `${idPrefix}-require-active`;
  const effectiveErrorId = `${idPrefix}-effective-date-error`;
  const validToErrorId = `${idPrefix}-valid-to-error`;

  const watchedEffectiveDate = useWatch({ control, name: effectiveDateName }) as
    | string
    | undefined;
  const watchedValidTo = useWatch({ control, name: validToName }) as string | null | undefined;

  const normalizedEffective =
    typeof watchedEffectiveDate === 'string' ? watchedEffectiveDate.trim() : '';
  const normalizedTo = normalizeOptionalIsoDate(watchedValidTo);
  const canPreview =
    showPreview &&
    isValidIsoDate(normalizedEffective) &&
    isHalfOpenIntervalValid(normalizedEffective, normalizedTo);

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
            validFrom={normalizedEffective}
            validTo={normalizedTo}
            variant="compact"
          />
        ) : null}
      </div>

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Controller
          control={control}
          name={effectiveDateName}
          rules={{
            required: TEMPORAL_VALIDATION_MESSAGES.effectiveDateRequired,
            validate: (value) => {
              const str = typeof value === 'string' ? value.trim() : '';
              if (str.length === 0) {
                return TEMPORAL_VALIDATION_MESSAGES.effectiveDateRequired;
              }
              return isValidIsoDate(str) || TEMPORAL_VALIDATION_MESSAGES.invalidIsoDate;
            },
          }}
          render={({ field, fieldState }) => (
            <div className="space-y-1">
              <label
                htmlFor={effectiveDateId}
                className="block font-sans text-xs font-medium text-ink-primary"
              >
                {effectiveDateLabel} <span className="text-vermilion">*</span>
              </label>
              <Input
                id={effectiveDateId}
                type="date"
                monospace
                invalid={Boolean(fieldState.error)}
                aria-describedby={fieldState.error ? effectiveErrorId : undefined}
                name={field.name}
                ref={field.ref}
                value={typeof field.value === 'string' ? field.value : ''}
                onChange={(event) => field.onChange(event.target.value)}
                onBlur={field.onBlur}
              />
              {fieldState.error?.message ? (
                <p
                  id={effectiveErrorId}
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
              if (
                isValidIsoDate(normalizedEffective) &&
                !isHalfOpenIntervalValid(normalizedEffective, end)
              ) {
                return TEMPORAL_VALIDATION_MESSAGES.validToMustExceedEffectiveDate;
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

      {/* require_active toggle */}
      <Controller
        control={control}
        name={requireActiveName}
        render={({ field }) => (
          <div className="mt-3.5 flex items-start justify-between gap-3 border-t border-rule-hairline pt-3">
            <div className="space-y-0.5">
              <label
                htmlFor={requireActiveId}
                className="block cursor-pointer font-sans text-xs font-medium text-ink-primary"
              >
                {requireActiveLabel}
              </label>
              <p className="font-sans text-xs text-ink-muted">{requireActiveDescription}</p>
            </div>
            <Switch
              id={requireActiveId}
              accent="cobalt"
              checked={Boolean(field.value)}
              onCheckedChange={(checked) => field.onChange(checked)}
              disabled={disabled}
              aria-label={requireActiveLabel}
            />
          </div>
        )}
      />
    </fieldset>
  );
}
