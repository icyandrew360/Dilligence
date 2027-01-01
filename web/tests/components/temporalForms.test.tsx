import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { describe, expect, it, vi } from 'vitest';
import {
  TEMPORAL_VALIDATION_MESSAGES,
  TemporalIntervalFormFields,
  TemporalTransitionFormFields,
  temporalIntervalSchema,
  temporalTransitionSchema,
  type TemporalIntervalFormValues,
  type TemporalTransitionFormValues,
} from '@/components/forms';

function IntervalFormHarness({
  onSubmit,
  defaultValues = { valid_from: '', valid_to: '' },
  useZod = true,
}: {
  onSubmit: (values: TemporalIntervalFormValues) => void;
  defaultValues?: TemporalIntervalFormValues;
  useZod?: boolean;
}) {
  const { control, handleSubmit } = useForm<TemporalIntervalFormValues>({
    defaultValues,
    ...(useZod ? { resolver: zodResolver(temporalIntervalSchema) } : {}),
  });

  return (
    <form onSubmit={handleSubmit((data) => onSubmit(data))} noValidate>
      <TemporalIntervalFormFields control={control} />
      <button type="submit">Save Interval</button>
    </form>
  );
}

function TransitionFormHarness({
  onSubmit,
  defaultValues = { effective_date: '', valid_to: '', require_active: false },
}: {
  onSubmit: (values: TemporalTransitionFormValues) => void;
  defaultValues?: TemporalTransitionFormValues;
}) {
  const { control, handleSubmit } = useForm<TemporalTransitionFormValues>({
    defaultValues,
    resolver: zodResolver(temporalTransitionSchema),
  });

  return (
    <form onSubmit={handleSubmit((data) => onSubmit(data))} noValidate>
      <TemporalTransitionFormFields control={control} />
      <button type="submit">Apply Transition</button>
    </form>
  );
}

describe('FE-03: TemporalIntervalFormFields', () => {
  it('blocks submission with an inline error when valid_from === valid_to or valid_from > valid_to (Zod)', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();

    render(<IntervalFormHarness onSubmit={onSubmit} />);

    const fromInput = screen.getByLabelText(/Valid From/i);
    const toInput = screen.getByLabelText(/Valid To/i);

    // Equal dates violate half-open [valid_from, valid_to)
    await user.type(fromInput, '2024-06-01');
    await user.type(toInput, '2024-06-01');
    await user.click(screen.getByRole('button', { name: 'Save Interval' }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        TEMPORAL_VALIDATION_MESSAGES.validToMustExceedValidFrom,
      );
    });
    expect(onSubmit).not.toHaveBeenCalled();

    // valid_from > valid_to also fails
    await user.clear(toInput);
    await user.type(toInput, '2024-05-15');
    await user.click(screen.getByRole('button', { name: 'Save Interval' }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        TEMPORAL_VALIDATION_MESSAGES.validToMustExceedValidFrom,
      );
    });
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('submits valid bounded & open-ended intervals and supports clearing Valid To back to Present', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();

    render(
      <IntervalFormHarness
        onSubmit={onSubmit}
        defaultValues={{ valid_from: '2024-01-01', valid_to: '2024-12-31' }}
      />,
    );

    expect(screen.getByText('[2024-01-01 → 2024-12-31]')).toBeInTheDocument();

    // Clear valid_to back to open-ended Present
    await user.click(screen.getByRole('button', { name: 'Clear (Present)' }));
    expect(screen.getByText('[2024-01-01 → Present]')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Save Interval' }));
    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({
        valid_from: '2024-01-01',
        valid_to: '',
      });
    });
  });

  it('also enforces valid_from < valid_to via built-in Controller rules without a Zod resolver', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();

    render(
      <IntervalFormHarness
        onSubmit={onSubmit}
        useZod={false}
        defaultValues={{ valid_from: '2024-06-01', valid_to: '2024-06-01' }}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Save Interval' }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        TEMPORAL_VALIDATION_MESSAGES.validToMustExceedValidFrom,
      );
    });
    expect(onSubmit).not.toHaveBeenCalled();
  });
});

describe('FE-03: TemporalTransitionFormFields', () => {
  it('enforces effective_date < valid_to and toggles require_active', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();

    render(
      <TransitionFormHarness
        onSubmit={onSubmit}
        defaultValues={{
          effective_date: '2024-07-01',
          valid_to: '2024-07-01',
          require_active: false,
        }}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Apply Transition' }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        TEMPORAL_VALIDATION_MESSAGES.validToMustExceedEffectiveDate,
      );
    });
    expect(onSubmit).not.toHaveBeenCalled();

    // Fix valid_to and toggle require_active on
    const toInput = screen.getByLabelText(/Valid To/i);
    await user.clear(toInput);
    await user.type(toInput, '2025-07-01');

    const requireActiveSwitch = screen.getByRole('switch', {
      name: /Require existing active interval/i,
    });
    expect(requireActiveSwitch).toHaveAttribute('aria-checked', 'false');
    await user.click(requireActiveSwitch);
    expect(requireActiveSwitch).toHaveAttribute('aria-checked', 'true');

    await user.click(screen.getByRole('button', { name: 'Apply Transition' }));
    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({
        effective_date: '2024-07-01',
        valid_to: '2025-07-01',
        require_active: true,
      });
    });
  });
});
