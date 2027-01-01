import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { Slot } from '@radix-ui/react-slot';
import { cn } from './cn';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'destructive' | 'cobalt';
export type ButtonSize = 'sm' | 'md' | 'lg' | 'icon';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  asChild?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    'border-ink-primary bg-ink-primary text-ivory hover:bg-ink-primary/90 focus-visible:outline-ink-primary',
  secondary:
    'border-ink-primary bg-ivory text-ink-primary hover:bg-vellum focus-visible:outline-ink-primary',
  ghost:
    'border-transparent bg-transparent text-ink-secondary hover:border-rule-hairline hover:bg-ivory hover:text-ink-primary focus-visible:outline-ink-primary',
  destructive:
    'border-vermilion bg-vermilion text-ivory hover:bg-vermilion/90 focus-visible:outline-vermilion',
  cobalt:
    'border-cobalt bg-cobalt text-ivory hover:bg-cobalt/90 focus-visible:outline-cobalt',
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'h-7 px-2.5 text-xs',
  md: 'h-8 px-3.5 text-xs',
  lg: 'h-10 px-4 text-sm',
  icon: 'h-8 w-8 p-0',
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    className,
    variant = 'secondary',
    size = 'md',
    asChild = false,
    type = 'button',
    ...props
  },
  ref,
) {
  const Comp = asChild ? Slot : 'button';

  return (
    <Comp
      ref={ref}
      type={asChild ? undefined : type}
      className={cn(
        'inline-flex items-center justify-center gap-1.5 rounded-[3px] border font-sans font-medium whitespace-nowrap transition-colors',
        'focus-visible:outline-2 focus-visible:outline-offset-1',
        'disabled:pointer-events-none disabled:opacity-45',
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      {...props}
    />
  );
});
