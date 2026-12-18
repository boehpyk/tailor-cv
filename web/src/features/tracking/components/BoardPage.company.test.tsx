import { screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { __resetForTests } from '@/features/auth/authStore';
import { USER_A, signInAs, stubAccountFetch } from '@/test/accountFetch';

import { boardServer, makeCard, renderBoard } from '../test/support';

import type { BoardCard } from '../types';

/**
 * posting-company-name T20 RED (AC-12, AC-22): a board card is named by its own title, else the
 * posting's company, else its job title, else its fetched title, else its preview, rendered as plain text. A server that
 * predates the slice leaves `company` and `job_title` undefined, which reads as absent.
 */

const PREVIEW = 'We are looking for a platform engineer…';

function postingWith(fields: {
  company?: string | null;
  job_title?: string | null;
  title?: string | null;
}): BoardCard['posting'] {
  return {
    job_posting_id: 'posting-1',
    source: 'pasted',
    title: null,
    company: null,
    job_title: null,
    source_url: null,
    preview: PREVIEW,
    ...fields,
  };
}

function serve(card: BoardCard): void {
  stubAccountFetch(boardServer({ 'user-a': [card] }).routes());
}

beforeEach(() => {
  signInAs(USER_A);
});

afterEach(() => {
  vi.unstubAllGlobals();
  __resetForTests();
});

describe('BoardPage — the card name chain (AC-12)', () => {
  it("names a card by its own title first, over the posting's company", async () => {
    serve(makeCard({ title: 'My own title', posting: postingWith({ company: 'Acme Corp' }) }));
    renderBoard();

    expect(await screen.findByText('My own title')).toBeInTheDocument();
    expect(screen.queryByText('Acme Corp')).not.toBeInTheDocument();
  });

  it('names an untitled card by the posting company, over the job title', async () => {
    serve(
      makeCard({
        title: null,
        posting: postingWith({ company: 'Acme Corp', job_title: 'Data Engineer' }),
      }),
    );
    renderBoard();

    expect(await screen.findByText('Acme Corp')).toBeInTheDocument();
    expect(screen.queryByText('Data Engineer')).not.toBeInTheDocument();
  });

  it('names an untitled, company-less card by the job title', async () => {
    serve(makeCard({ title: null, posting: postingWith({ job_title: 'Data Engineer' }) }));
    renderBoard();

    expect(await screen.findByText('Data Engineer')).toBeInTheDocument();
    expect(screen.queryByText(PREVIEW)).not.toBeInTheDocument();
  });

  it('names a card whose company and job title are null by the fetched title', async () => {
    serve(makeCard({ title: null, posting: postingWith({ title: 'Fetched Page Title' }) }));
    renderBoard();

    expect(await screen.findByText('Fetched Page Title')).toBeInTheDocument();
    expect(screen.queryByText(PREVIEW)).not.toBeInTheDocument();
  });

  it('names a card with nothing else by the preview', async () => {
    serve(makeCard({ title: null, posting: postingWith({}) }));
    renderBoard();

    expect(await screen.findByText(PREVIEW)).toBeInTheDocument();
  });

  it('reads company and job_title left undefined by an older API as absent, keeping the title', async () => {
    const older = {
      ...postingWith({ title: 'Fetched Page Title' }),
      company: undefined,
      job_title: undefined,
    };
    serve(makeCard({ title: null, posting: older as unknown as BoardCard['posting'] }));
    renderBoard();

    expect(await screen.findByText('Fetched Page Title')).toBeInTheDocument();
  });

  it('renders a company as text, never as markup', async () => {
    serve(makeCard({ title: null, posting: postingWith({ company: '<b>Acme</b>' }) }));
    const { container } = renderBoard();

    expect(await screen.findByText('<b>Acme</b>')).toBeInTheDocument();
    expect(container.querySelector('b')).toBeNull();
  });
});
