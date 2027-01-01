import type { HTMLAttributes } from 'react';
import { cn } from './cn';

export type BadgeTone =
  | 'default'
  | 'outline'
  | 'teal'
  | 'vermilion'
  | 'cobalt'
  | 'ochre'
  | 'muted';

export type BadgeVariant = 'stamp' | 'subtle' | 'outline';

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
  variant?: BadgeVariant;
}

const STAMP_CLASSES: Record<BadgeTone, string> = {
  default: 'border-ink-primary bg-ink-primary text-ivory',
  outline: 'border-rule-strong bg-ivory text-ink-primary',
  teal: 'border-teal bg-teal text-ivory',
  vermilion: 'border-vermilion bg-vermilion text-ivory',
  cobalt: 'border-cobalt bg-cobalt text-ivory',
  ochre: 'border-ochre bg-ochre text-ivory',
  muted: 'border-rule-hairline bg-vellum text-ink-muted',
};

const SUBTLE_CLASSES: Record<BadgeTone, string> = {
  default: 'border-rule-hairline bg-vellum text-ink-primary',
  outline: 'border-rule-hairline bg-ivory text-ink-primary',
  teal: 'border-teal/35 bg-teal/10 text-teal',
  vermilion: 'border-vermilion/35 bg-vermilion/10 text-vermilion',
  cobalt: 'border-cobalt/35 bg-cobalt/10 text-cobalt',
  ochre: 'border-ochre/40 bg-pit-wash text-ochre',
  muted: 'border-rule-hairline bg-vellum text-ink-muted',
};

const OUTLINE_CLASSES: Record<BadgeTone, string> = {
  default: 'border-ink-primary bg-transparent text-ink-primary',
  outline: 'border-rule-hairline bg-transparent text-ink-secondary',
  teal: 'border-teal bg-transparent text-teal',
  vermilion: 'border-vermilion bg-transparent text-vermilion',
  cobalt: 'border-cobalt bg-transparent text-cobalt',
  ochre: 'border-ochre bg-transparent text-ochre',
  muted: 'border-rule-hairline bg-transparent text-ink-muted',
};

export function Badge({
  className,
  tone = 'default',
  variant = 'subtle',
  ...props
}: BadgeProps) {
  const toneClass =
    variant === 'stamp'
      ? STAMP_CLASSES[tone]
      : variant === 'outline'
        ? OUTLINE_CLASSES[tone]
        : SUBTLE_CLASSES[tone];

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-[2px] border px-1.5 py-0.5',
        'font-mono text-[10px] font-semibold uppercase leading-none tracking-[0.1em] tabular-nums-strict whitespace-nowrap',
        toneClass,
        className,
      )}
      {...props}
    />
  );
}
