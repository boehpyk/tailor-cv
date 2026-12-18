import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { __resetForTests } from '@/features/auth/authStore';
import { USER_A, hang, signInAs, stubAccountFetch } from '@/test/accountFetch';
import { jsonResponse } from '@/test/fixtures';

import {
  APPLICATIONS_PATH,
  BOARD_PATH,
  apiError,
  boardServer,
  cardWithText,
  makeCard,
  renderBoard,
  statusSelectOf,
} from '../test/support';

import type { BoardCard } from '../types';
import type { RouteHandler } from '@/test/accountFetch';

/**
 * T29 (`qa`, test-after) — AC-40: accessibility and link safety of the board; rewritten for the list
 * in tracking-board-list-tabs T6 (RED): the tablist and panel replace the six regions, the Status
 * select replaces Move to (AC-7), and AC-12's "no sideways scroll" is the tab strip wrapping.
 *
 * Every assertion below was observed red under a named mutation of production code, restored
 * byte-exact (`git diff --stat -- web/src` empty afterwards). Mutation → red is written beside each
 * test as `MUT:`.
 */

const TITLE = 'Platform role at Acme';
const STAGES_IN_ORDER = ['To apply', 'Applied', 'Interviewing', 'Offer', 'Rejected', 'Withdrawn'];

function serve(cards: readonly BoardCard[], overrides: Record<string, RouteHandler> = {}) {
  const server = boardServer({ 'user-a': cards });
  stubAccountFetch({ ...server.routes(), ...overrides });
  return server;
}

function withPostingUrl(source_url: string | null): BoardCard {
  const card = makeCard();
  return {
    ...card,
    posting: card.posting === null ? null : { ...card.posting, source_url },
  };
}

/** The text of the elements an `aria-describedby` points at, in order. */
function descriptionOf(element: HTMLElement): string {
  return (element.getAttribute('aria-describedby') ?? '')
    .split(/\s+/)
    .filter((id) => id !== '')
    .map((id) => document.getElementById(id)?.textContent ?? '')
    .join(' ');
}

beforeEach(() => {
  signInAs(USER_A);
});

afterEach(() => {
  vi.unstubAllGlobals();
  __resetForTests();
});

describe('tracking-board-list-tabs — the tab strip is a labelled tablist (AC-2, AC-12)', () => {
  it('exposes one tablist, seven named tabs in order, and one panel named by the active tab; no column regions remain', async () => {
    serve([makeCard()]);
    renderBoard();
    await screen.findByText(TITLE);

    expect(screen.getByRole('tablist')).toHaveAccessibleName('Filter by status');
    expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(
      ['All', ...STAGES_IN_ORDER].map(
        (label) => `${label} (${label === 'All' || label === 'To apply' ? '1' : '0'})`,
      ),
    );
    expect(screen.getAllByRole('tabpanel')).toHaveLength(1);
    expect(screen.getByRole('tabpanel')).toHaveAccessibleName('All (1)');
    expect(screen.queryAllByRole('region')).toHaveLength(0);
  });

  it('the strip wraps inside itself: no unprefixed overflow-x or nowrap on the tablist, and flex-wrap present (AC-12)', async () => {
    serve([makeCard()]);
    renderBoard();
    await screen.findByText(TITLE);

    const tokens = screen
      .getByRole('tablist')
      .className.split(/\s+/)
      .filter((token) => token !== '' && !token.includes(':'));
    expect(tokens).toContain('flex-wrap');
    expect(tokens.filter((token) => /^overflow-x-|^flex-nowrap$|^w-max$/.test(token))).toEqual([]);
  });

  it('the pagination, when shown, is a navigation landmark named "Board pages" with named buttons', async () => {
    serve(
      Array.from({ length: 51 }, (_, i) =>
        makeCard({
          id: `a${String(i)}`,
          tailoring_run_id: `r${String(i)}`,
          title: `T${String(i)}`,
        }),
      ),
    );
    renderBoard();
    // Same stage_changed_at, so the id-descending tiebreak puts a0 (T0) on page 2; T50 is on page 1.
    await screen.findByText('T50');

    const nav = screen.getByRole('navigation', { name: 'Board pages' });
    expect(within(nav).getByRole('button', { name: /previous/i })).toBeInTheDocument();
    expect(within(nav).getByRole('button', { name: /next/i })).toBeInTheDocument();
  });
});

describe('AC-40 — every control is labelled, and says which card it belongs to', () => {
  it('Status is a native <select> with an accessible name, valued at the stage, described by the card title (AC-7)', async () => {
    serve([makeCard()]);
    renderBoard();
    await screen.findByText(TITLE);

    const status = statusSelectOf(cardWithText(TITLE));

    expect(status.tagName).toBe('SELECT');
    expect(status).toHaveAccessibleName('Status');
    expect(status).toHaveValue('to_apply');
    expect(descriptionOf(status)).toBe(TITLE);
  });

  it('Edit title and Remove from board are described by the same card title', async () => {
    serve([makeCard()]);
    renderBoard();
    await screen.findByText(TITLE);
    const card = cardWithText(TITLE);

    // MUT: BoardCard.tsx — delete `describedBy={titleId}` on `CardTitleEditor` → red (first).
    // MUT: BoardCard.tsx — Remove's `aria-describedby={…titleId}` → undefined → red (second).
    expect(descriptionOf(within(card).getByRole('button', { name: 'Edit title' }))).toBe(TITLE);
    expect(descriptionOf(within(card).getByRole('button', { name: 'Remove from board' }))).toBe(
      TITLE,
    );
  });

  it('an untitled card is named by its company, and its controls are described by it (posting-company-name T22)', async () => {
    const posting = {
      job_posting_id: 'posting-1',
      source: 'pasted',
      title: null,
      company: 'Acme Corp',
      job_title: 'Data Engineer',
      source_url: null,
      preview: 'We are looking for a platform engineer…',
    } as const;
    serve([makeCard({ title: null, posting })]);
    renderBoard();
    await screen.findByText('Acme Corp');
    const element = cardWithText('Acme Corp');

    expect(descriptionOf(statusSelectOf(element))).toBe('Acme Corp');
    expect(descriptionOf(within(element).getByRole('button', { name: 'Edit title' }))).toBe(
      'Acme Corp',
    );
    expect(descriptionOf(within(element).getByRole('button', { name: 'Remove from board' }))).toBe(
      'Acme Corp',
    );
  });

  it('the title input is labelled, and its counter is linked by aria-describedby', async () => {
    serve([makeCard()]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);
    await user.click(within(cardWithText(TITLE)).getByRole('button', { name: 'Edit title' }));

    const input = screen.getByRole('textbox', { name: 'Title' });

    // MUT: CardTitleEditor.tsx — `aria-describedby={failure === null ? counterId : …}` → undefined
    // when there is no failure → description '' → red.
    expect(descriptionOf(input)).toBe(`${String(TITLE.length)} / 120`);
    expect(input).toHaveAttribute('aria-invalid', 'false');
  });

  it('a refused title: aria-invalid, and the alert is linked alongside the counter', async () => {
    serve([makeCard()], {
      [`PUT ${APPLICATIONS_PATH}/:id/title`]: () =>
        jsonResponse(422, { error: { code: 'validation_error', message: 'Too fancy' } }),
    });
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);
    await user.click(within(cardWithText(TITLE)).getByRole('button', { name: 'Edit title' }));
    await user.type(screen.getByRole('textbox', { name: 'Title' }), '!{Enter}');

    const alert = await screen.findByRole('alert');
    const input = screen.getByRole('textbox', { name: 'Title' });

    // MUT: CardTitleEditor.tsx — `aria-invalid={failure !== null}` → `{false}` → red (first).
    // MUT: CardTitleEditor.tsx — drop `${errorId}` from the describedby → red (second).
    expect(alert).toHaveTextContent('Too fancy');
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(descriptionOf(input)).toContain('Too fancy');
    expect(descriptionOf(input)).toContain('/ 120');
  });

  it('a refused removal: the alert is linked to the Remove button, after the card title', async () => {
    serve([makeCard()], {
      [`DELETE ${APPLICATIONS_PATH}/:id`]: () => apiError(503, 'service_unavailable'),
    });
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);
    await user.click(
      within(cardWithText(TITLE)).getByRole('button', { name: 'Remove from board' }),
    );

    const alert = await screen.findByText('Not removed — try again.');
    const remove = within(cardWithText(TITLE)).getByRole('button', { name: 'Remove from board' });

    // MUT: BoardCard.tsx — Remove's `aria-describedby` → `titleId` only → description lacks the note → red.
    expect(alert).toHaveAttribute('role', 'alert');
    expect(descriptionOf(remove)).toBe(`${TITLE} Not removed — try again.`);
  });
});

describe('AC-40 — the polite live region exists in every state', () => {
  const states: readonly [string, () => void][] = [
    [
      'loading',
      () => stubAccountFetch({ ...boardServer({}).routes(), [`GET ${BOARD_PATH}`]: hang }),
    ],
    [
      'error',
      () =>
        stubAccountFetch({
          ...boardServer({}).routes(),
          [`GET ${BOARD_PATH}`]: () => apiError(503, 'service_unavailable'),
        }),
    ],
    ['empty', () => serve([])],
    ['success', () => serve([makeCard()])],
  ];

  it.each(states)('%s: an aria-live="polite" atomic region is mounted', async (name, arrange) => {
    arrange();
    const { container } = renderBoard();
    if (name === 'success') {
      await screen.findByText(TITLE);
    } else if (name === 'empty') {
      await screen.findByText('Nothing on your board yet');
    } else if (name === 'error') {
      await screen.findByText("Couldn't load your board");
    } else {
      await screen.findByText('Loading your board…');
    }

    // MUT: BoardPage.tsx — `aria-live="polite"` → `aria-live="off"` → red in all four states.
    const live = container.querySelector('[aria-live="polite"]');
    expect(live).not.toBeNull();
    expect(live).toHaveAttribute('aria-atomic', 'true');
  });
});

describe('AC-40 — the posting link renders only for http(s)', () => {
  it('http and https (any case) render one external link with rel="noopener noreferrer"', async () => {
    serve([withPostingUrl('https://jobs.example.com/p/1')]);
    renderBoard();
    await screen.findByText(TITLE);

    const link = within(cardWithText(TITLE)).getByRole('link', { name: 'Job posting' });

    // MUT: BoardCard.tsx — `rel="noopener noreferrer"` → `rel="noopener"` → red (rel).
    expect(link).toHaveAttribute('href', 'https://jobs.example.com/p/1');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it.each(['http://jobs.example.com/p/1', 'HTTPS://JOBS.EXAMPLE.COM/p/1'])(
    '%s is linked',
    async (url) => {
      serve([withPostingUrl(url)]);
      renderBoard();
      await screen.findByText(TITLE);

      expect(
        within(cardWithText(TITLE)).getByRole('link', { name: 'Job posting' }),
      ).toBeInTheDocument();
    },
  );

  it.each([
    'javascript:alert(document.cookie)',
    'JaVaScRiPt:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    'ftp://files.example.com/p',
    '//evil.example/p',
    ' https://leading-space.example/p',
    'not a url',
    '',
  ])('%j renders no link at all', async (url) => {
    serve([withPostingUrl(url)]);
    renderBoard();
    await screen.findByText(TITLE);
    const card = cardWithText(TITLE);

    // MUT: BoardCard.tsx `safePostingUrl` — `return url !== null ? url : null` (guard removed) → red
    // for every row; and `/^https?:\/\//i` → `/^(https?|javascript):/i` → red for the javascript rows.
    expect(within(card).queryByRole('link', { name: 'Job posting' })).not.toBeInTheDocument();
    expect(card.querySelector('a[href]:not([href^="/"])')).toBeNull();
    // Positive control: the same card still has its own internal link, so "no link" is not "no card".
    expect(within(card).getByRole('link', { name: 'Open tailored CV' })).toBeInTheDocument();
  });
});
