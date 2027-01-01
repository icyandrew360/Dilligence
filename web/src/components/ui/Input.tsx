import { forwardRef, type InputHTMLAttributes, type TextareaHTMLAttributes } from 'react';
import { cn } from './cn';

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  invalid?: boolean;
  monospace?: boolean;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { className, invalid = false, monospace = false, type = 'text', ...props },
  ref,
) {
  return (
    <input
      ref={ref}
      type={type}
      aria-invalid={invalid || undefined}
      className={cn(
        'flex h-8 w-full rounded-[3px] border bg-ivory px-2.5 py-1 text-sm text-ink-primary placeholder:text-ink-muted transition-colors',
        'focus-visible:outline-none focus-visible:ring-1',
        invalid
          ? 'border-vermilion focus-visible:border-vermilion focus-visible:ring-vermilion'
          : 'border-rule-hairline focus-visible:border-ink-primary focus-visible:ring-ink-primary',
        'disabled:cursor-not-allowed disabled:bg-vellum disabled:text-ink-muted disabled:opacity-70',
        monospace && 'font-mono text-xs tabular-nums-strict',
        className,
      )}
      {...props}
    />
  );
});

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  invalid?: boolean;
  monospace?: boolean;
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { className, invalid = false, monospace = false, ...props },
  ref,
) {
  return (
    <textarea
      ref={ref}
      aria-invalid={invalid || undefined}
      className={cn(
        'flex min-h-20 w-full rounded-[3px] border bg-ivory px-2.5 py-2 text-sm text-ink-primary placeholder:text-ink-muted transition-colors',
        'focus-visible:outline-none focus-visible:ring-1',
        invalid
          ? 'border-vermilion focus-visible:border-vermilion focus-visible:ring-vermilion'
          : 'border-rule-hairline focus-visible:border-ink-primary focus-visible:ring-ink-primary',
        'disabled:cursor-not-allowed disabled:bg-vellum disabled:text-ink-muted disabled:opacity-70',
        monospace && 'font-mono text-xs tabular-nums-strict',
        className,
      )}
      {...props}
    />
  );
});
