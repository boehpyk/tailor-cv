import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { createAppQueryClient } from '@/queryClient';

import { JobPostingPanel } from './JobPostingPanel';

/**
 * posting-company-name T20 RED (ADR-0045; AC-20, AC-21). The optional **Company (optional)** field
 * next to both posting inputs: sent trimmed or as `null`, kept across a mode switch and a failed
 * submit, cleared on success, and `invalid_company_name` shown at the field.
 *
 * Against the T19 skeleton the input is not rendered, so every test is red on the missing field
 * (`Unable to find a label with the text of: /company/i`), not on an import.
 */

const POSTING = 'We are hiring a platform engineer. '.repeat(8);

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const CREATED = {
  id: '0192f0a1-0000-7000-8000-000000000001',
  source: 'pasted',
  source_url: null,
  title: null,
  company: 'Acme Corp',
  character_count: 280,
  text: POSTING,
  created_at: '2026-09-09T10:00:00Z',
  expires_at: '2026-09-10T10:00:00Z',
};

function stubServer(post: () => Promise<Response>): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
    init?.method === 'POST' ? post() : Promise.resolve(jsonResponse(200, { items: [] })),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function postedBody(fetchMock: ReturnType<typeof vi.fn>): Record<string, unknown> {
  const call = fetchMock.mock.calls.find(
    ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
  ) as [unknown, RequestInit] | undefined;
  expect(call).toBeDefined();
  const body = call?.[1].body;
  expect(typeof body).toBe('string');
  return JSON.parse(body as string) as Record<string, unknown>;
}

async function renderPanel(): Promise<void> {
  render(
    <QueryClientProvider client={createAppQueryClient()}>
      <JobPostingPanel />
    </QueryClientProvider>,
  );
  await screen.findByLabelText(/job posting text/i);
}

function companyInput(): HTMLInputElement {
  return screen.getByLabelText<HTMLInputElement>(/company/i);
}

function fillPosting(): void {
  fireEvent.change(screen.getByLabelText(/job posting text/i), { target: { value: POSTING } });
}

async function submit(): Promise<void> {
  const button = await screen.findByRole('button', { name: /add job posting/i });
  await waitFor(() => {
    expect(button).toBeEnabled();
  });
  fireEvent.click(button);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('JobPostingPanel — the company field (AC-20)', () => {
  it('shows a Company (optional) text input with autocomplete=organization and maxLength 120', async () => {
    stubServer(() => Promise.resolve(jsonResponse(201, CREATED)));
    await renderPanel();

    const input = screen.getByRole('textbox', { name: /company \(optional\)/i });
    expect(input).toHaveAttribute('autocomplete', 'organization');
    expect(input).toHaveAttribute('maxlength', '120');
  });

  it('sends the trimmed company with a pasted posting', async () => {
    const fetchMock = stubServer(() => Promise.resolve(jsonResponse(201, CREATED)));
    await renderPanel();
    fillPosting();
    fireEvent.change(companyInput(), { target: { value: '  Acme Corp  ' } });

    await submit();

    await waitFor(() => {
      expect(postedBody(fetchMock)).toEqual({
        source: 'pasted',
        text: POSTING,
        company: 'Acme Corp',
      });
    });
  });

  it('sends the trimmed company with a link', async () => {
    const fetchMock = stubServer(() => Promise.resolve(jsonResponse(201, CREATED)));
    await renderPanel();
    fireEvent.click(screen.getByRole('radio', { name: /link to the posting/i }));
    fireEvent.change(screen.getByLabelText(/job posting url/i), {
      target: { value: 'https://jobs.example.com/postings/1234' },
    });
    fireEvent.change(companyInput(), { target: { value: ' Acme Corp ' } });

    await submit();

    await waitFor(() => {
      expect(postedBody(fetchMock)).toEqual({
        source: 'fetched',
        url: 'https://jobs.example.com/postings/1234',
        company: 'Acme Corp',
      });
    });
  });

  it('sends company null when the field is blank or only spaces', async () => {
    const fetchMock = stubServer(() => Promise.resolve(jsonResponse(201, CREATED)));
    await renderPanel();
    fillPosting();
    fireEvent.change(companyInput(), { target: { value: '   ' } });

    await submit();

    await waitFor(() => {
      expect(postedBody(fetchMock)).toEqual({ source: 'pasted', text: POSTING, company: null });
    });
  });

  it('keeps the typed company when switching between paste and link', async () => {
    stubServer(() => Promise.resolve(jsonResponse(201, CREATED)));
    await renderPanel();
    fireEvent.change(companyInput(), { target: { value: 'Acme Corp' } });

    fireEvent.click(screen.getByRole('radio', { name: /link to the posting/i }));
    expect(companyInput()).toHaveValue('Acme Corp');

    fireEvent.click(screen.getByRole('radio', { name: /paste the text/i }));
    expect(companyInput()).toHaveValue('Acme Corp');
  });
});

describe('JobPostingPanel — the company after a submit (AC-21)', () => {
  it('clears the company, with the text, after a successful capture', async () => {
    stubServer(() => Promise.resolve(jsonResponse(201, CREATED)));
    await renderPanel();
    fillPosting();
    fireEvent.change(companyInput(), { target: { value: 'Acme Corp' } });

    await submit();

    await waitFor(() => {
      expect(companyInput()).toHaveValue('');
    });
  });

  it.each([
    [
      'a 422 on the text',
      422,
      { error: { code: 'posting_text_too_short', message: 'Too short.' } },
    ],
    ['a fetch failure', 502, { error: { code: 'source_rejected', message: 'The site refused.' } }],
    ['a 503', 503, { error: { code: 'service_unavailable', message: 'Try later.' } }],
  ])('keeps the typed company after %s', async (_name, status, body) => {
    stubServer(() => Promise.resolve(jsonResponse(status, body)));
    await renderPanel();
    fillPosting();
    fireEvent.change(companyInput(), { target: { value: 'Acme Corp' } });

    await submit();

    await screen.findByRole('alert');
    expect(companyInput()).toHaveValue('Acme Corp');
  });

  it('shows invalid_company_name at the field, named by aria-describedby', async () => {
    const message = 'That company name cannot be used.';
    stubServer(() =>
      Promise.resolve(jsonResponse(422, { error: { code: 'invalid_company_name', message } })),
    );
    await renderPanel();
    fillPosting();
    fireEvent.change(companyInput(), { target: { value: 'A'.repeat(120) } });

    await submit();

    await waitFor(() => {
      expect(companyInput()).toHaveAttribute('aria-describedby');
    });
    const describedBy = companyInput().getAttribute('aria-describedby') ?? '';
    const note = document.getElementById(describedBy.split(' ')[0] ?? '');
    expect(note).not.toBeNull();
    expect(note).toHaveTextContent(message);
    expect(companyInput()).toHaveValue('A'.repeat(120));
  });
});
