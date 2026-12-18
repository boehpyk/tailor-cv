import { screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { __resetForTests } from '@/features/auth/authStore';
import {
  USER_A,
  historyPage,
  makeHistoryEntry,
  ok,
  signInAs,
  signedInRoutes,
  stubAccountFetch,
} from '@/test/accountFetch';
import { renderWithRouter } from '@/test/render';

import type { HistoryEntry } from '../types';

/**
 * posting-company-name T20 RED (AC-12, AC-22): a history row is named by the posting's company, else
 * its job title, else its fetched title, else its preview, as plain text; a row with no posting keeps the missing-posting
 * note. A server that predates the slice leaves both fields undefined, read as absent.
 */

const PREVIEW = 'We are looking for a platform engineer…';

function postingWith(fields: {
  company?: string | null;
  job_title?: string | null;
  title?: string | null;
}): NonNullable<HistoryEntry['posting']> {
  return {
    id: 'posting-1',
    source: 'pasted',
    title: null,
    company: null,
    job_title: null,
    source_url: null,
    preview: PREVIEW,
    ...fields,
  };
}

async function renderOne(entry: HistoryEntry): Promise<void> {
  stubAccountFetch({
    ...signedInRoutes(USER_A),
    'GET /api/me/tailoring-runs': ok(historyPage([entry], null)),
  });
  renderWithRouter('/history');
  await screen.findAllByRole('listitem');
}

beforeEach(() => {
  signInAs(USER_A);
});

afterEach(() => {
  vi.unstubAllGlobals();
  __resetForTests();
});

describe('HistoryPage — the row name chain (AC-12)', () => {
  it('names a row by the company, over the job title', async () => {
    await renderOne(
      makeHistoryEntry({
        posting: postingWith({ company: 'Acme Corp', job_title: 'Data Engineer' }),
      }),
    );

    expect(screen.getByText('Acme Corp')).toBeInTheDocument();
    expect(screen.queryByText('Data Engineer')).not.toBeInTheDocument();
  });

  it('names a company-less row by the job title', async () => {
    await renderOne(makeHistoryEntry({ posting: postingWith({ job_title: 'Data Engineer' }) }));

    expect(screen.getByText('Data Engineer')).toBeInTheDocument();
    expect(screen.queryByText(PREVIEW)).not.toBeInTheDocument();
  });

  it('names a row whose company and job title are null by the fetched title', async () => {
    await renderOne(makeHistoryEntry({ posting: postingWith({ title: 'Fetched Page Title' }) }));

    expect(screen.getByText('Fetched Page Title')).toBeInTheDocument();
    expect(screen.queryByText(PREVIEW)).not.toBeInTheDocument();
  });

  it('names a row with nothing else by the preview', async () => {
    await renderOne(makeHistoryEntry({ posting: postingWith({}) }));

    expect(screen.getByText(PREVIEW)).toBeInTheDocument();
  });

  it('reads company and job_title left undefined by an older API as absent, keeping the title', async () => {
    const older = {
      ...postingWith({ title: 'Fetched Page Title' }),
      company: undefined,
      job_title: undefined,
    };
    await renderOne(makeHistoryEntry({ posting: older as unknown as HistoryEntry['posting'] }));

    expect(screen.getByText('Fetched Page Title')).toBeInTheDocument();
  });

  it('renders a company as text, never as markup', async () => {
    await renderOne(makeHistoryEntry({ posting: postingWith({ company: '<b>Acme</b>' }) }));

    expect(screen.getByText('<b>Acme</b>')).toBeInTheDocument();
    expect(document.querySelector('main b')).toBeNull();
  });
});
