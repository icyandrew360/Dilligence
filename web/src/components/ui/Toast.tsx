/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { X } from 'lucide-react';
import { cn } from './cn';

export type ToastTone = 'default' | 'success' | 'warning' | 'error' | 'info';

export interface ToastInput {
  title: string;
  description?: string;
  tone?: ToastTone;
  /** Auto-dismiss duration in ms. Pass `0` to keep open until manually dismissed. */
  durationMs?: number;
}

export interface ToastItem extends Required<Pick<ToastInput, 'title' | 'tone' | 'durationMs'>> {
  id: string;
  description?: string;
}

export interface ToastContextValue {
  toasts: ReadonlyArray<ToastItem>;
  toast: (input: ToastInput) => string;
  dismiss: (id: string) => void;
  clearAll: () => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const TONE_ACCENT_CLASSES: Record<ToastTone, string> = {
  default: 'border-l-ink-primary',
  success: 'border-l-teal',
  warning: 'border-l-ochre',
  error: 'border-l-vermilion',
  info: 'border-l-cobalt',
};

const TONE_EYEBROW_LABELS: Record<ToastTone, { label: string; className: string }> = {
  default: { label: 'NOTICE', className: 'text-ink-secondary' },
  success: { label: 'RECORDED', className: 'text-teal' },
  warning: { label: 'ADVISORY', className: 'text-ochre' },
  error: { label: 'ERROR', className: 'text-vermilion' },
  info: { label: 'UPDATE', className: 'text-cobalt' },
};

let toastCounter = 0;

export interface ToastProviderProps {
  children: ReactNode;
  defaultDurationMs?: number;
}

export function ToastProvider({ children, defaultDurationMs = 5000 }: ToastProviderProps) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const timersRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  const dismiss = useCallback((id: string) => {
    const existingTimer = timersRef.current.get(id);
    if (existingTimer !== undefined) {
      clearTimeout(existingTimer);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const clearAll = useCallback(() => {
    for (const timer of timersRef.current.values()) {
      clearTimeout(timer);
    }
    timersRef.current.clear();
    setToasts([]);
  }, []);

  const toast = useCallback(
    (input: ToastInput): string => {
      toastCounter += 1;
      const id = `toast-${toastCounter}`;
      const durationMs = input.durationMs ?? defaultDurationMs;
      const item: ToastItem = {
        id,
        title: input.title,
        description: input.description,
        tone: input.tone ?? 'default',
        durationMs,
      };

      setToasts((prev) => [...prev, item]);

      if (durationMs > 0) {
        const timer = setTimeout(() => {
          timersRef.current.delete(id);
          setToasts((prev) => prev.filter((t) => t.id !== id));
        }, durationMs);
        timersRef.current.set(id, timer);
      }

      return id;
    },
    [defaultDurationMs],
  );

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      for (const timer of timers.values()) {
        clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  const value = useMemo<ToastContextValue>(
    () => ({ toasts, toast, dismiss, clearAll }),
    [toasts, toast, dismiss, clearAll],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <ToastViewport toasts={toasts} onDismiss={dismiss} />
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error('useToast must be used within a <ToastProvider>.');
  }
  return ctx;
}

export interface ToastViewportProps {
  toasts: ReadonlyArray<ToastItem>;
  onDismiss: (id: string) => void;
  className?: string;
}

export function ToastViewport({ toasts, onDismiss, className }: ToastViewportProps) {
  if (toasts.length === 0) {
    return null;
  }

  return (
    <div
      aria-label="Notifications"
      className={cn(
        'pointer-events-none fixed bottom-5 right-5 z-50 flex w-full max-w-sm flex-col gap-2',
        className,
      )}
    >
      {toasts.map((item) => {
        const eyebrow = TONE_EYEBROW_LABELS[item.tone];
        const isAlert = item.tone === 'error' || item.tone === 'warning';
        return (
          <div
            key={item.id}
            role={isAlert ? 'alert' : 'status'}
            aria-live={isAlert ? 'assertive' : 'polite'}
            className={cn(
              'pointer-events-auto flex items-start justify-between gap-3 rounded-[2px] border border-rule-strong border-l-[3px] bg-ivory px-3.5 py-3 text-ink-primary',
              TONE_ACCENT_CLASSES[item.tone],
            )}
          >
            <div className="min-w-0 flex-1">
              <p
                className={cn(
                  'font-mono text-[10px] font-semibold uppercase tracking-[0.12em]',
                  eyebrow.className,
                )}
              >
                {eyebrow.label}
              </p>
              <p className="mt-0.5 font-sans text-sm font-medium text-ink-primary">{item.title}</p>
              {item.description ? (
                <p className="mt-0.5 font-sans text-xs text-ink-secondary">{item.description}</p>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => onDismiss(item.id)}
              aria-label={`Dismiss notification: ${item.title}`}
              className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[2px] border border-rule-hairline bg-vellum text-ink-secondary hover:border-ink-primary hover:text-ink-primary"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
