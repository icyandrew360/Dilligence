import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useForm } from 'react-hook-form';
import { describe, expect, it, vi } from 'vitest';
import { apiClient } from '@/core/api/client';
import {
  ApiProblemError,
  PROBLEM_MEDIA_TYPE,
  type ProblemDetail,
} from '@/core/api/problem';
import {
  AmbiguityResolutionDialog,
  applyProblemValidationErrors,
  ProblemAlert,
  type ResolvedSecurityMatch,
} from '@/components/feedback';
import { server } from '../mocks/server';

const AMBIGUOUS_MATCHES: ResolvedSecurityMatch[] = [
  {
    issuer_id: '11111111-1111-4111-8111-111111111111',
    instrument_id: '22222222-2222-4222-8222-222222222222',
    listing_id: '33333333-3333-4333-8333-333333333333',
    matched_scheme: 'TICKER',
    matched_value: 'ABC',
    valid_from: '2018-01-01',
    valid_to: null,
    exchange: 'XNYS',
    currency: 'USD',
    ticker: 'ABC',
    security_type: 'common_stock',
    legal_name: 'AmerisourceBergen Corp.',
    cik: '1140859',
    country: 'US',
  },
  {
    issuer_id: '44444444-4444-4444-8444-444444444444',
    instrument_id: '55555555-5555-4555-8555-555555555555',
    listing_id: '66666666-6666-4666-8666-666666666666',
    matched_scheme: 'TICKER',
    matched_value: 'ABC',
    valid_from: '2019-03-15',
    valid_to: '2024-01-01',
    exchange: 'XNAS',
    currency: 'USD',
    ticker: 'ABC',
    security_type: 'adr',
    legal_name: 'Alpha Beta Capital ADR',
    cik: '987654',
    country: 'GB',
  },
];

describe('FE-03: ProblemAlert & AmbiguityResolutionDialog (MSW RFC 9457 integration)', () => {
  it('renders 409 ambiguous_resolution from MSW, copies X-Request-ID, and selects a candidate in AmbiguityResolutionDialog', async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    server.use(
      http.get('/api/v1/resolve/ticker', () =>
        HttpResponse.json<ProblemDetail>(
          {
            type: 'https://dilligence.dev/problems/ambiguous-resolution',
            title: 'Conflict',
            status: 409,
            detail:
              "Ticker 'ABC' on 2022-06-30 matched multiple exchanges (XNYS, XNAS); specify exchange to disambiguate",
            code: 'ambiguous_resolution',
            instance: 'urn:dilligence:request:req-409-ambig',
            matches: AMBIGUOUS_MATCHES,
          },
          {
            status: 409,
            headers: {
              'Content-Type': PROBLEM_MEDIA_TYPE,
              'X-Request-ID': 'req-409-ambig',
            },
          },
        ),
      ),
    );

    const onSelectMatch = vi.fn();

    function TestHarness() {
      const [problem, setProblem] = useState<ApiProblemError | null>(null);
      const [dialogOpen, setDialogOpen] = useState(false);

      const runLookup = async () => {
        try {
          await apiClient.get('/api/v1/resolve/ticker', {
            query: { ticker: 'ABC', as_of: '2022-06-30' },
          });
        } catch (err) {
          if (err instanceof ApiProblemError) {
            setProblem(err);
          }
        }
      };

      return (
        <div>
          <button type="button" onClick={() => void runLookup()}>
            Resolve ABC
          </button>
          <ProblemAlert
            error={problem}
            onResolveAmbiguity={() => setDialogOpen(true)}
          />
          <AmbiguityResolutionDialog
            open={dialogOpen}
            onOpenChange={setDialogOpen}
            problem={problem}
            onSelectMatch={onSelectMatch}
          />
        </div>
      );
    }

    render(<TestHarness />);

    await user.click(screen.getByRole('button', { name: 'Resolve ABC' }));

    await waitFor(() => {
      expect(screen.getByTestId('problem-code')).toHaveTextContent('ambiguous_resolution');
    });

    expect(screen.getByTestId('problem-request-id')).toHaveTextContent('req-409-ambig');

    // Copy X-Request-ID
    await user.click(screen.getByRole('button', { name: 'Copy Request ID req-409-ambig' }));
    expect(writeText).toHaveBeenCalledWith('req-409-ambig');

    // Open disambiguation dialog from ProblemAlert CTA
    await user.click(screen.getByRole('button', { name: /Disambiguate \(2 matches\)/i }));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('AmerisourceBergen Corp.')).toBeInTheDocument();
    expect(screen.getByText('CIK 0001140859')).toBeInTheDocument();
    expect(screen.getByText('Alpha Beta Capital ADR')).toBeInTheDocument();
    expect(screen.getByText('[2019-03-15 → 2024-01-01]')).toBeInTheDocument();

    // Select the second candidate (XNAS)
    await user.click(screen.getByRole('button', { name: 'Select XNAS' }));

    expect(onSelectMatch).toHaveBeenCalledTimes(1);
    expect(onSelectMatch).toHaveBeenCalledWith(AMBIGUOUS_MATCHES[1], 1);
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  it('displays DB constraint, item_index, and maps 422 validation errors onto React Hook Form', async () => {
    const user = userEvent.setup();

    const constraintProblem = new ApiProblemError(
      {
        type: 'about:blank',
        title: 'Conflict',
        status: 409,
        detail: 'Overlapping interval detected.',
        code: 'temporal_overlap',
        constraint: 'uq_issuer_history_no_overlap',
        item_index: 2,
      },
      'req-overlap-1',
    );

    render(<ProblemAlert error={constraintProblem} />);

    expect(screen.getByTestId('problem-constraint')).toHaveTextContent(
      'constraint: uq_issuer_history_no_overlap',
    );
    expect(screen.getByTestId('problem-item-index')).toHaveTextContent('item #2');

    // Verify 422 validation error rendering & RHF mapping via MSW
    server.use(
      http.post('/api/v1/issuers', () =>
        HttpResponse.json<ProblemDetail>(
          {
            type: 'about:blank',
            title: 'Unprocessable Entity',
            status: 422,
            detail: 'Validation failed',
            code: 'validation_error',
            errors: [
              {
                loc: ['body', 'valid_to'],
                msg: 'valid_to must be strictly after valid_from',
                type: 'value_error',
              },
            ],
          },
          {
            status: 422,
            headers: {
              'Content-Type': PROBLEM_MEDIA_TYPE,
              'X-Request-ID': 'req-422-val',
            },
          },
        ),
      ),
    );

    function ValidationFormHarness() {
      const [apiError, setApiError] = useState<ApiProblemError | null>(null);
      const {
        register,
        setError,
        handleSubmit,
        formState: { errors },
      } = useForm<{ valid_to: string }>({ defaultValues: { valid_to: '' } });

      const onSubmit = async () => {
        try {
          await apiClient.post('/api/v1/issuers', { body: { valid_to: '2020-01-01' } });
        } catch (err) {
          if (err instanceof ApiProblemError) {
            setApiError(err);
            applyProblemValidationErrors(err, setError);
          }
        }
      };

      return (
        <form onSubmit={handleSubmit(onSubmit)}>
          <input aria-label="Valid To Field" {...register('valid_to')} />
          {errors.valid_to ? (
            <span data-testid="rhf-field-error">{errors.valid_to.message}</span>
          ) : null}
          <button type="submit">Submit 422</button>
          <ProblemAlert error={apiError} />
        </form>
      );
    }

    render(<ValidationFormHarness />);
    await user.click(screen.getByRole('button', { name: 'Submit 422' }));

    await waitFor(() => {
      expect(screen.getByTestId('rhf-field-error')).toHaveTextContent(
        'valid_to must be strictly after valid_from',
      );
    });
    expect(screen.getByTestId('problem-validation-errors')).toHaveTextContent(
      'valid_to:valid_to must be strictly after valid_from',
    );
  });
});
