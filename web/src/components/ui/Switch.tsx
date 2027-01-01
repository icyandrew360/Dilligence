import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from 'react';
import * as SwitchPrimitive from '@radix-ui/react-switch';
import { cn } from './cn';

export interface SwitchProps extends ComponentPropsWithoutRef<typeof SwitchPrimitive.Root> {
  accent?: 'ink' | 'cobalt';
}

export const Switch = forwardRef<ElementRef<typeof SwitchPrimitive.Root>, SwitchProps>(
  function Switch({ className, accent = 'ink', ...props }, ref) {
    return (
      <SwitchPrimitive.Root
        ref={ref}
        className={cn(
          'peer inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-[3px] border border-rule-strong bg-vellum p-0.5 transition-colors',
          'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink-primary',
          'disabled:cursor-not-allowed disabled:opacity-45',
          accent === 'cobalt'
            ? 'data-[state=checked]:border-cobalt data-[state=checked]:bg-cobalt'
            : 'data-[state=checked]:border-ink-primary data-[state=checked]:bg-ink-primary',
          className,
        )}
        {...props}
      >
        <SwitchPrimitive.Thumb
          className={cn(
            'pointer-events-none block h-3.5 w-3.5 rounded-[2px] bg-ink-primary transition-transform',
            'data-[state=checked]:translate-x-4 data-[state=checked]:bg-ivory',
          )}
        />
      </SwitchPrimitive.Root>
    );
  },
);
