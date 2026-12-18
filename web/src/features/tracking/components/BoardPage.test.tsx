import { screen, waitFor, within } from '@testing-library/react';
import { act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { __resetForTests } from '@/features/auth/authStore';
import { USER_A, bearerFor, callsTo, hang, signInAs, stubAccountFetch } from '@/test/accountFetch';

import {
  BOARD_PATH,
  apiError,
  boardServer,
  cardWithText,
  makeCard,
  datedCard,
  manyCards,
  otherCard,
  renderBoard,
  rowsOfPanel,
  statusSelectOf,
} from '../test/support';

import type { BoardCard } from '../types';

/**
 * tracking-board-list-tabs T6 RED: the board as one list under a tab strip — default All (AC-1),
 * tablist and counts (AC-2), sort (AC-3), pagination (AC-4), the URL as state (AC-5, AC-6, F-11,
 * F-12), loading / error / empty / empty tab (AC-11, F-13) and the keyboard (AC-13); plus what a row
 * shows (slice 3.1's AC-32, kept). Mounted directly (`BoardPage`, account scope) in a data router
 * so the location is observable; every request recorded.
 *
 * Written from the spec. The skeleton still renders the six columns, so each assertion is red on
 * the missing list. Wording is the spec's; the one constant imported is where it names a sentence it
 * does not quote.
 */

const STAGE_LABELS = ['To apply', 'Applied', 'Interviewing', 'Offer', 'Rejected', 'Withdrawn'];
const TAB_NAMES_EMPTY = ['All (0)', ...STAGE_LABELS.map((label) => `${label} (0)`)];

const search = (router: { state: { location: { search: string } } }): string =>
  router.state.location.search;

const titlesOfRows = (): string[] =>
  rowsOfPanel().map((row) => within(row).getByText(/^Card number \d+$/).textContent);

const activeTab = (): HTMLElement => {
  const selected = screen
    .getAllByRole('tab')
    .filter((tab) => tab.getAttribute('aria-selected') === 'true');
  expect(selected).toHaveLength(1);
  return selected[0] as HTMLElement;
};

function serve(cards: readonly BoardCard[]) {
  const server = boardServer({ 'user-a': cards });
  const fetch = stubAccountFetch(server.routes());
  return { server, fetch };
}

beforeEach(() => {
  signInAs(USER_A);
});

afterEach(() => {
  vi.unstubAllGlobals();
  __resetForTests();
});

describe('BoardPage — the four states (AC-32, T-38)', () => {
  it('loading: "Loading your board…" as a status, with no tab strip yet', async () => {
    stubAccountFetch({ ...boardServer({}).routes(), [`GET ${BOARD_PATH}`]: hang });

    renderBoard();

    expect(await screen.findByText('Loading your board…')).toHaveAttribute('role', 'status');
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.queryByText('Nothing on your board yet')).not.toBeInTheDocument();
  });

  it('error: "Couldn\'t load your board" as an alert with Retry — never the empty state; Retry asks again', async () => {
    const server = boardServer({ 'user-a': [makeCard()] });
    const fetch = stubAccountFetch({
      ...server.routes(),
      [`GET ${BOARD_PATH}`]: (call, n) =>
        n === 1 ? apiError(503, 'service_unavailable') : server.getBoard(call, n),
    });
    const user = userEvent.setup();

    renderBoard();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("Couldn't load your board");
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.queryByText('Nothing on your board yet')).not.toBeInTheDocument();
    expect(screen.queryByText('Loading your board…')).not.toBeInTheDocument();
    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Platform role at Acme')).toBeInTheDocument();
    expect(screen.getByRole('tablist')).toBeInTheDocument();
    expect(callsTo(fetch, 'GET', BOARD_PATH)).toHaveLength(2);
  });

  it('empty board: "Nothing on your board yet" with a link to /history, and no tab strip (AC-11)', async () => {
    serve([]);

    renderBoard();

    expect(await screen.findByText('Nothing on your board yet')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: 'Add tailored applications from your history' });
    expect(link).toHaveAttribute('href', '/history');
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.queryByRole('tabpanel')).not.toBeInTheDocument();
  });

  it('reads the board once, with the bearer', async () => {
    const { fetch } = serve([makeCard()]);

    renderBoard();
    await screen.findByText('Platform role at Acme');

    const reads = callsTo(fetch, 'GET', BOARD_PATH);
    expect(reads).toHaveLength(1);
    expect(reads[0]?.authorization).toBe(bearerFor(USER_A));
  });
});

describe('BoardPage — the tab strip and the default tab (AC-1, AC-2)', () => {
  it('AC-1: /board with no query selects All and lists every card, whatever its stage', async () => {
    serve([
      datedCard(1, { stage: 'to_apply' }),
      datedCard(2, { stage: 'offer' }),
      datedCard(3, { stage: 'withdrawn' }),
    ]);

    renderBoard();
    await screen.findByText('Card number 1');

    expect(activeTab()).toHaveAccessibleName('All (3)');
    expect(titlesOfRows()).toEqual(['Card number 1', 'Card number 2', 'Card number 3']);
    expect(screen.queryByRole('navigation', { name: 'Board pages' })).not.toBeInTheDocument();
  });

  it('AC-2: a tablist "Filter by status" with seven tabs in order, each named with its count', async () => {
    serve([
      datedCard(1, { stage: 'to_apply' }),
      datedCard(2, { stage: 'to_apply' }),
      datedCard(3, { stage: 'applied' }),
      datedCard(4, { stage: 'rejected' }),
    ]);

    renderBoard();
    await screen.findByText('Card number 1');

    expect(screen.getByRole('tablist')).toHaveAccessibleName('Filter by status');
    expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual([
      'All (4)',
      'To apply (2)',
      'Applied (1)',
      'Interviewing (0)',
      'Offer (0)',
      'Rejected (1)',
      'Withdrawn (0)',
    ]);
  });

  it('AC-2: the tabs and the panel are wired — aria-controls the panel, which is labelled by the active tab', async () => {
    serve([makeCard()]);

    renderBoard();
    await screen.findByText('Platform role at Acme');

    const panel = screen.getByRole('tabpanel');
    for (const tab of screen.getAllByRole('tab')) {
      expect(tab).toHaveAttribute('aria-controls', panel.id);
    }
    expect(panel.id).not.toBe('');
    expect(panel).toHaveAccessibleName('All (1)');
  });

  it('AC-13: roving tabindex — the selected tab is tabbable, the other six are not', async () => {
    serve([makeCard()]);

    renderBoard('user-a', undefined, '/board?tab=applied');
    await screen.findByRole('tab', { name: /^Applied/ });

    const tabs = screen.getAllByRole('tab');
    expect(tabs.map((tab) => tab.getAttribute('tabindex'))).toEqual([
      '-1',
      '-1',
      '0',
      '-1',
      '-1',
      '-1',
      '-1',
    ]);
  });

  it('shows how many cards each tab holds even when the board is shown on a stage tab', async () => {
    serve([datedCard(1, { stage: 'offer' }), datedCard(2, { stage: 'applied' })]);

    renderBoard('user-a', undefined, '/board?tab=offer');
    await screen.findByText('Card number 1');

    expect(screen.getByRole('tab', { name: 'All (2)' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Applied (1)' })).toBeInTheDocument();
    expect(titlesOfRows()).toEqual(['Card number 1']);
  });
});

describe('BoardPage — sort (AC-3)', () => {
  it('lists newest stage change first on every tab, ties by id descending, whatever order the server sends', async () => {
    serve([
      otherCard(1, { stage_changed_at: '2026-09-01T10:00:00Z' }),
      otherCard(2, { stage_changed_at: '2026-09-03T10:00:00Z' }),
      otherCard(3, { stage_changed_at: '2026-09-02T10:00:00Z' }),
      otherCard(4, { stage_changed_at: '2026-09-03T10:00:00Z' }),
    ]);

    renderBoard();
    await screen.findByText('Card number 1');

    // 4 and 2 tie on the date: the greater id (app-4) first.
    expect(titlesOfRows()).toEqual([
      'Card number 4',
      'Card number 2',
      'Card number 3',
      'Card number 1',
    ]);
  });

  it('a stage tab keeps the same order among its own cards', async () => {
    serve([
      otherCard(1, { stage: 'applied', stage_changed_at: '2026-09-01T10:00:00Z' }),
      otherCard(2, { stage: 'to_apply', stage_changed_at: '2026-09-09T10:00:00Z' }),
      otherCard(3, { stage: 'applied', stage_changed_at: '2026-09-05T10:00:00Z' }),
    ]);

    renderBoard('user-a', undefined, '/board?tab=applied');
    await screen.findByText('Card number 1');

    expect(titlesOfRows()).toEqual(['Card number 3', 'Card number 1']);
  });
});

describe('BoardPage — each row shows its status (AC-1, AC-7)', () => {
  it('on All every row carries a Status select valued at its own stage', async () => {
    serve([
      datedCard(1, { stage: 'to_apply' }),
      datedCard(2, { stage: 'interviewing' }),
      datedCard(3, { stage: 'withdrawn' }),
    ]);

    renderBoard();
    await screen.findByText('Card number 1');

    expect(statusSelectOf(cardWithText('Card number 1'))).toHaveValue('to_apply');
    expect(statusSelectOf(cardWithText('Card number 2'))).toHaveValue('interviewing');
    expect(statusSelectOf(cardWithText('Card number 3'))).toHaveValue('withdrawn');
  });

  it('the select offers all six stages, labelled, in board order — including the current one', async () => {
    serve([makeCard({ stage: 'applied' })]);

    renderBoard();
    await screen.findByText('Platform role at Acme');

    const options = within(statusSelectOf(cardWithText('Platform role at Acme'))).getAllByRole(
      'option',
    );
    expect(options.map((option) => option.textContent)).toEqual(STAGE_LABELS);
    expect(options.map((option) => (option as HTMLOptionElement).value)).toEqual([
      'to_apply',
      'applied',
      'interviewing',
      'offer',
      'rejected',
      'withdrawn',
    ]);
  });

  it('a row shows its tracked date beside the change date', async () => {
    serve([
      makeCard({ tracked_at: '2026-09-20T10:00:00Z', stage_changed_at: '2026-09-21T10:00:00Z' }),
    ]);

    renderBoard();
    await screen.findByText('Platform role at Acme');

    const times = Array.from(cardWithText('Platform role at Acme').querySelectorAll('time')).map(
      (time) => time.getAttribute('datetime'),
    );
    expect(times).toContain('2026-09-20T10:00:00Z');
    expect(times).toContain('2026-09-21T10:00:00Z');
  });
});

describe('BoardPage — pagination, 50 to a page (AC-4)', () => {
  it('51 cards: exactly 50 on page 1, "Page 1 of 2", Previous disabled, Next enabled', async () => {
    serve(manyCards(51));

    renderBoard();
    await screen.findByText('Card number 1');

    expect(rowsOfPanel()).toHaveLength(50);
    const nav = screen.getByRole('navigation', { name: 'Board pages' });
    expect(within(nav).getByText('Page 1 of 2')).toBeInTheDocument();
    expect(within(nav).getByRole('button', { name: /previous/i })).toBeDisabled();
    expect(within(nav).getByRole('button', { name: /next/i })).toBeEnabled();
    expect(screen.queryByText('Card number 51')).not.toBeInTheDocument();
  });

  it('Next shows the rest on page 2 and is then disabled; Previous comes back', async () => {
    serve(manyCards(51));
    const user = userEvent.setup();

    renderBoard();
    await screen.findByText('Card number 1');
    await user.click(screen.getByRole('button', { name: /next/i }));

    expect(await screen.findByText('Card number 51')).toBeInTheDocument();
    expect(titlesOfRows()).toEqual(['Card number 51']);
    const nav = screen.getByRole('navigation', { name: 'Board pages' });
    expect(within(nav).getByText('Page 2 of 2')).toBeInTheDocument();
    expect(within(nav).getByRole('button', { name: /next/i })).toBeDisabled();
    expect(within(nav).getByRole('button', { name: /previous/i })).toBeEnabled();

    await user.click(within(nav).getByRole('button', { name: /previous/i }));

    expect(await screen.findByText('Card number 1')).toBeInTheDocument();
    expect(rowsOfPanel()).toHaveLength(50);
  });

  it('exactly 50 cards: one page, so no pagination control renders', async () => {
    serve(manyCards(50));

    renderBoard();
    await screen.findByText('Card number 1');

    expect(rowsOfPanel()).toHaveLength(50);
    expect(screen.queryByRole('navigation', { name: 'Board pages' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /next/i })).not.toBeInTheDocument();
  });

  it('pagination is per tab: a stage tab with 51 cards pages, while All counts them all', async () => {
    serve([...manyCards(51, 'applied'), datedCard(60, { stage: 'offer' })]);

    renderBoard('user-a', undefined, '/board?tab=applied');
    await screen.findByText('Card number 1');

    expect(rowsOfPanel()).toHaveLength(50);
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'All (52)' })).toBeInTheDocument();
  });

  it('moving to another page focuses the tab panel, so a keyboard user starts at the top of the new page', async () => {
    serve(manyCards(51));
    const user = userEvent.setup();

    renderBoard();
    await screen.findByText('Card number 1');
    await user.click(screen.getByRole('button', { name: /next/i }));
    await screen.findByText('Card number 51');

    expect(screen.getByRole('tabpanel')).toHaveFocus();
  });
});

describe('BoardPage — the URL is the state (AC-5)', () => {
  it('selecting a stage tab sets ?tab=, resets the page, and shows only that stage', async () => {
    serve([...manyCards(51), datedCard(60, { stage: 'applied' })]);
    const user = userEvent.setup();

    const { router } = renderBoard('user-a', undefined, '/board?page=2');
    await screen.findByText('Card number 51');
    await user.click(screen.getByRole('tab', { name: /^Applied/ }));

    expect(await screen.findByText('Card number 60')).toBeInTheDocument();
    expect(search(router)).toBe('?tab=applied');
    expect(titlesOfRows()).toEqual(['Card number 60']);
    expect(activeTab()).toHaveAccessibleName('Applied (1)');
  });

  it('selecting All removes the tab parameter', async () => {
    serve([datedCard(1, { stage: 'applied' })]);
    const user = userEvent.setup();

    const { router } = renderBoard('user-a', undefined, '/board?tab=applied');
    await screen.findByText('Card number 1');
    await user.click(screen.getByRole('tab', { name: /^All/ }));

    await waitFor(() => {
      expect(search(router)).toBe('');
    });
    expect(activeTab()).toHaveAccessibleName('All (1)');
  });

  it('paging sets ?page=n, and page 1 removes the parameter', async () => {
    serve(manyCards(51));
    const user = userEvent.setup();

    const { router } = renderBoard();
    await screen.findByText('Card number 1');
    await user.click(screen.getByRole('button', { name: /next/i }));
    await screen.findByText('Card number 51');
    expect(search(router)).toBe('?page=2');

    await user.click(screen.getByRole('button', { name: /previous/i }));
    await screen.findByText('Card number 1');
    expect(search(router)).toBe('');
  });

  it('a tab and a page are history entries: Back restores the previous page, then the previous tab', async () => {
    serve([...manyCards(51), datedCard(60, { stage: 'applied' })]);
    const user = userEvent.setup();

    const { router } = renderBoard();
    await screen.findByText('Card number 1');
    await user.click(screen.getByRole('button', { name: /next/i }));
    await screen.findByText('Card number 51');
    await user.click(screen.getByRole('tab', { name: /^Applied/ }));
    await screen.findByText('Card number 60');
    expect(search(router)).toBe('?tab=applied');

    await act(async () => {
      await router.navigate(-1);
    });
    expect(await screen.findByText('Card number 51')).toBeInTheDocument();
    expect(search(router)).toBe('?page=2');
    expect(activeTab()).toHaveAccessibleName(/^All/);

    await act(async () => {
      await router.navigate(-1);
    });
    expect(await screen.findByText('Card number 1')).toBeInTheDocument();
    expect(search(router)).toBe('');
  });

  it('reloading /board?tab=applied&page=2 shows that tab and that page', async () => {
    serve([...manyCards(51, 'applied'), datedCard(60, { stage: 'offer' })]);

    renderBoard('user-a', undefined, '/board?tab=applied&page=2');

    expect(await screen.findByText('Card number 51')).toBeInTheDocument();
    expect(titlesOfRows()).toEqual(['Card number 51']);
    expect(activeTab()).toHaveAccessibleName('Applied (51)');
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
  });
});

describe('BoardPage — a garbage query is repaired, never an error (AC-6, F-11, F-12)', () => {
  it.each(['<script>alert(1)</script>', 'nonsense', 'APPLIED', ''])(
    'tab=%j renders All and never prints the value',
    async (value) => {
      serve([datedCard(1, { stage: 'applied' }), datedCard(2, { stage: 'offer' })]);

      renderBoard('user-a', undefined, `/board?tab=${encodeURIComponent(value)}`);
      await screen.findByText('Card number 1');

      expect(activeTab()).toHaveAccessibleName('All (2)');
      expect(titlesOfRows()).toEqual(['Card number 1', 'Card number 2']);
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      if (value !== '') {
        expect(document.body.textContent).not.toContain(value);
      }
    },
  );

  it.each(['0', '-1', 'abc', '1.5', '1e9', '99999', '01'])(
    'page=%s is not a positive integer: page 1',
    async (value) => {
      serve(manyCards(51));

      renderBoard('user-a', undefined, `/board?page=${value}`);
      await screen.findByText('Card number 1');

      expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
      expect(rowsOfPanel()).toHaveLength(50);
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    },
  );

  it('F-11: a page beyond the last renders the last page, and the URL is replaced, not pushed', async () => {
    serve(manyCards(51));

    const { router } = renderBoard('user-a', undefined, '/board?page=9');

    expect(await screen.findByText('Card number 51')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    await waitFor(() => {
      expect(search(router)).toBe('?page=2');
    });
    expect(router.state.historyAction).toBe('REPLACE');
  });

  it('a page parameter on a one-page board is dropped from the URL (replaced) and page 1 shows', async () => {
    serve(manyCards(3));

    const { router } = renderBoard('user-a', undefined, '/board?page=4');

    expect(await screen.findByText('Card number 1')).toBeInTheDocument();
    await waitFor(() => {
      expect(search(router)).toBe('');
    });
    expect(router.state.historyAction).toBe('REPLACE');
    expect(rowsOfPanel()).toHaveLength(3);
  });
});

describe('BoardPage — an empty tab is not an empty board (AC-11)', () => {
  it('a stage tab with no cards says "No applications with this status." inside the panel', async () => {
    serve([datedCard(1, { stage: 'to_apply' })]);

    renderBoard('user-a', undefined, '/board?tab=applied');
    await screen.findByRole('tab', { name: 'Applied (0)' });

    const panel = screen.getByRole('tabpanel');
    expect(within(panel).getByText('No applications with this status.')).toBeInTheDocument();
    expect(screen.queryByText('Nothing on your board yet')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Add tailored applications from your history' }),
    ).not.toBeInTheDocument();
    expect(within(panel).queryAllByRole('listitem')).toHaveLength(0);
    expect(screen.getByRole('tablist')).toBeInTheDocument();
  });

  it('clicking an empty tab shows the tab note; the tab strip stays so the user can leave it', async () => {
    serve([datedCard(1, { stage: 'to_apply' })]);
    const user = userEvent.setup();

    renderBoard();
    await screen.findByText('Card number 1');
    await user.click(screen.getByRole('tab', { name: /^Offer/ }));

    expect(await screen.findByText('No applications with this status.')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /^All/ }));
    expect(await screen.findByText('Card number 1')).toBeInTheDocument();
  });

  it('an empty board shows no tab with a count at all', async () => {
    serve([]);

    renderBoard('user-a', undefined, '/board?tab=applied');
    await screen.findByText('Nothing on your board yet');

    expect(screen.queryAllByRole('tab')).toHaveLength(0);
    expect(TAB_NAMES_EMPTY).toHaveLength(7);
  });
});

describe('BoardPage — keyboard (AC-13)', () => {
  async function focusedBoard(entry = '/board') {
    serve([datedCard(1, { stage: 'to_apply' }), datedCard(2, { stage: 'applied' })]);
    const user = userEvent.setup();
    const rendered = renderBoard('user-a', undefined, entry);
    await screen.findAllByText(/^Card number/);
    act(() => {
      activeTab().focus();
    });
    return { user, ...rendered };
  }

  it('ArrowRight selects and focuses the next tab, and the URL follows', async () => {
    const { user, router } = await focusedBoard();

    await user.keyboard('{ArrowRight}');

    const toApply = await screen.findByRole('tab', { name: /^To apply/ });
    await waitFor(() => {
      expect(toApply).toHaveAttribute('aria-selected', 'true');
    });
    expect(toApply).toHaveFocus();
    expect(search(router)).toBe('?tab=to_apply');
  });

  it('ArrowLeft goes back, wrapping from All to Withdrawn as the document tabs do', async () => {
    const { user } = await focusedBoard();

    await user.keyboard('{ArrowLeft}');

    const withdrawn = await screen.findByRole('tab', { name: /^Withdrawn/ });
    await waitFor(() => {
      expect(withdrawn).toHaveAttribute('aria-selected', 'true');
    });
    expect(withdrawn).toHaveFocus();
  });

  it('End selects the last tab and Home the first', async () => {
    const { user } = await focusedBoard('/board?tab=applied');

    await user.keyboard('{End}');
    await waitFor(() => {
      expect(screen.getByRole('tab', { name: /^Withdrawn/ })).toHaveAttribute(
        'aria-selected',
        'true',
      );
    });
    expect(screen.getByRole('tab', { name: /^Withdrawn/ })).toHaveFocus();

    await user.keyboard('{Home}');
    await waitFor(() => {
      expect(screen.getByRole('tab', { name: /^All/ })).toHaveAttribute('aria-selected', 'true');
    });
    expect(screen.getByRole('tab', { name: /^All/ })).toHaveFocus();
  });

  it('Tab leaves the tab strip for the panel — one stop for the strip, not seven', async () => {
    const { user } = await focusedBoard();

    await user.tab();

    expect(screen.getByRole('tabpanel')).toContainElement(document.activeElement as HTMLElement);
    expect(screen.getByRole('tabpanel')).not.toBe(document.activeElement);
  });
});

describe('BoardPage — a card (AC-32)', () => {
  it('shows the title, the CV label, "since {date}", the run link and the Status select, Edit title and Remove', async () => {
    serve([makeCard({ tailoring_run_id: 'run-9' })]);

    renderBoard();
    await screen.findByText('Platform role at Acme');

    const card = cardWithText('Platform role at Acme');
    expect(within(card).getByText('Backend roles')).toBeInTheDocument();
    expect(within(card).getByText(/since/i)).toBeInTheDocument();
    const open = within(card)
      .getAllByRole('link')
      .find((link) => link.getAttribute('href') === '/history/run-9/cv');
    expect(open).toBeDefined();
    expect(statusSelectOf(card)).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /edit title/i })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /remove from board/i })).toBeInTheDocument();
  });

  it('builds the run link from the account scope — /history/{id}/cv, never /runs/', async () => {
    serve([makeCard({ tailoring_run_id: 'run-7' })]);

    renderBoard();
    await screen.findByText('Platform role at Acme');

    const hrefs = within(cardWithText('Platform role at Acme'))
      .getAllByRole('link')
      .map((link) => link.getAttribute('href'));
    expect(hrefs).toContain('/history/run-7/cv');
    expect(hrefs.some((href) => href?.startsWith('/runs/'))).toBe(false);
  });

  it('title falls back to the posting title, then to the preview', async () => {
    serve([
      otherCard(1, { title: null }),
      otherCard(2, {
        title: null,
        posting: {
          job_posting_id: 'p2',
          source: 'pasted',
          title: null,
          company: null,
          job_title: null,
          source_url: null,
          preview: 'Only a preview survives here',
        },
      }),
    ]);

    renderBoard();

    expect(await screen.findByText('Senior Platform Engineer')).toBeInTheDocument();
    expect(screen.getByText('Only a preview survives here')).toBeInTheDocument();
    expect(screen.queryByText('Card number 1')).not.toBeInTheDocument();
  });

  it('CV line falls back to the filename, then to "CV deleted"', async () => {
    serve([
      otherCard(1, {
        base_cv: { base_cv_id: 'c', label: null, original_filename: 'plain-name.pdf' },
      }),
      otherCard(2, { base_cv: null }),
    ]);

    renderBoard();
    await screen.findByText('Card number 1');

    expect(within(cardWithText('Card number 1')).getByText('plain-name.pdf')).toBeInTheDocument();
    expect(within(cardWithText('Card number 1')).queryByText('CV deleted')).not.toBeInTheDocument();
    expect(within(cardWithText('Card number 2')).getByText('CV deleted')).toBeInTheDocument();
  });

  it('a posting URL is an external link that opens safely; no URL, no link', async () => {
    serve([
      otherCard(1, {
        posting: {
          job_posting_id: 'p1',
          source: 'fetched',
          title: 'Has a link',
          company: null,
          job_title: null,
          source_url: 'https://jobs.example.com/platform',
          preview: 'x',
        },
      }),
      otherCard(2),
    ]);

    renderBoard();
    await screen.findByText('Card number 1');

    const external = within(cardWithText('Card number 1'))
      .getAllByRole('link')
      .find((link) => link.getAttribute('href') === 'https://jobs.example.com/platform');
    expect(external).toHaveAttribute('target', '_blank');
    expect(external?.getAttribute('rel')?.split(/\s+/)).toEqual(
      expect.arrayContaining(['noopener', 'noreferrer']),
    );
    const noUrl = within(cardWithText('Card number 2')).getAllByRole('link');
    expect(noUrl.some((link) => link.getAttribute('target') === '_blank')).toBe(false);
  });

  it('a card whose run and posting are missing is still listed and removable', async () => {
    serve([otherCard(1, { title: null, run: null, posting: null, base_cv: null })]);

    renderBoard();

    await screen.findByText('CV deleted');
    const removes = screen.getAllByRole('button', { name: /remove from board/i });
    expect(removes).toHaveLength(1);
    expect(
      within(cardWithText('CV deleted')).getByRole('button', { name: /remove from board/i }),
    ).toBeInTheDocument();
  });
});
