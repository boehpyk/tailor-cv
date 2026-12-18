import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { __resetForTests } from '@/features/auth/authStore';
import {
  USER_A,
  bearerFor,
  callsTo,
  hang,
  ok,
  signInAs,
  stubAccountFetch,
  tokenFor,
} from '@/test/accountFetch';

import { boardKey } from '../hooks/trackingKeys';
import {
  APPLICATIONS_PATH,
  BOARD_PATH,
  apiError,
  boardServer,
  cardWithText,
  datedCard,
  deferred,
  makeCard,
  manyCards,
  newClient,
  otherCard,
  renderBoard,
  rowsOfPanel,
  statusSelectOf,
} from '../test/support';

import type { BoardCard } from '../types';
import type { RouteHandler } from '@/test/accountFetch';

/**
 * tracking-board-list-tabs T7 RED — the status change by select (AC-7, AC-8, AC-9) and its failure
 * rows (F-7 409, F-8 404, F-9 network / 503, F-10 429, F-11 the last card on the last page), plus the
 * slice-3.1 guards that still hold (a refetch cannot undo a move, overlapping moves, a 401 retried).
 * Drag-and-drop is gone (ADR-0029 decision 7, amended): there is no drag case here.
 *
 * Every optimistic claim is made with a **deferred** `PUT`: the request is held open, so "the row
 * showed the new status before the server answered" is observed, not inferred from a fast stub.
 * Written from the spec; the skeleton still has the old Move to control and the columns, so each
 * test is red on the missing Status select / tab panel.
 *
 * The 409 `code` is the one the board's copy and fake already use (`…_version_conflict`).
 */

const STAGE_PATH = `PUT ${APPLICATIONS_PATH}/:id/stage`;
const TITLE = 'Platform role at Acme';

function serve(
  cards: readonly BoardCard[] = [makeCard()],
  overrides: Record<string, RouteHandler> = {},
) {
  const server = boardServer({ 'user-a': cards });
  const fetch = stubAccountFetch({ ...server.routes(), ...overrides });
  return { server, fetch };
}

/** A server whose `PUT …/stage` waits for `release()` and then behaves like the real one. */
function serveGated(cards: readonly BoardCard[] = [makeCard()]) {
  const gate = deferred<null>();
  const server = boardServer({ 'user-a': cards });
  const fetch = stubAccountFetch({
    ...server.routes(),
    [STAGE_PATH]: async (call, n) => {
      await gate.promise;
      return server.move(call, n);
    },
  });
  return {
    server,
    fetch,
    release: () => {
      gate.resolve(null);
    },
  };
}

function stagePuts(fetch: { calls: readonly { method: string; path: string }[] }) {
  return fetch.calls.filter((call) => call.method === 'PUT' && call.path.endsWith('/stage'));
}

const statusOf = (title: string): HTMLElement => statusSelectOf(cardWithText(title));

/** A refusal whose board refetch hangs: only a restored snapshot can bring the row back. */
function refuse(response: () => Response | Promise<Response>, cards = [makeCard()]) {
  const server = boardServer({ 'user-a': cards });
  const fetch = stubAccountFetch({
    ...server.routes(),
    [`GET ${BOARD_PATH}`]: (call, n) => (n === 1 ? server.getBoard(call, n) : hang()),
    [STAGE_PATH]: response,
  });
  return { server, fetch };
}

const settle = () =>
  act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 40));
  });

beforeEach(() => {
  signInAs(USER_A);
});

afterEach(() => {
  vi.unstubAllGlobals();
  __resetForTests();
});

describe('Change status by select (AC-7, AC-8)', () => {
  it('shows the new status at once — before the request resolves — and sends {stage, version}; counts follow', async () => {
    const { fetch, release } = serveGated();
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);
    expect(statusOf(TITLE)).toHaveValue('to_apply');

    await user.selectOptions(statusOf(TITLE), 'Interviewing');

    await waitFor(() => {
      expect(statusOf(TITLE)).toHaveValue('interviewing');
    });
    expect(screen.getByRole('tab', { name: 'To apply (0)' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Interviewing (1)' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'All (1)' })).toBeInTheDocument();
    const [put] = callsTo(fetch, 'PUT', `${APPLICATIONS_PATH}/:id/stage`);
    expect(put?.path).toBe(`${APPLICATIONS_PATH}/app-1/stage`);
    expect(put?.body).toEqual({ stage: 'interviewing', version: 3 });
    expect(put?.authorization).toBe(bearerFor(USER_A));
    release();
    await waitFor(() => {
      expect(statusOf(TITLE)).toBeEnabled();
    });
    expect(statusOf(TITLE)).toHaveValue('interviewing');
  });

  it("while a row's change is pending its select is disabled; another row's is not; enabled once settled", async () => {
    const { release } = serveGated([makeCard(), otherCard(2)]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);

    await user.selectOptions(statusOf(TITLE), 'Offer');

    await waitFor(() => {
      expect(statusOf(TITLE)).toBeDisabled();
    });
    expect(statusOf('Card number 2')).toBeEnabled();
    release();
    await waitFor(() => {
      expect(statusOf(TITLE)).toBeEnabled();
    });
    expect(statusOf(TITLE)).toHaveValue('offer');
  });

  it('a same-tick double change sends one request — the isMutating guard, not isPending', async () => {
    const { fetch, release } = serveGated();
    renderBoard();
    await screen.findByText(TITLE);
    const select = statusOf(TITLE);

    act(() => {
      fireEvent.change(select, { target: { value: 'interviewing' } });
      fireEvent.change(select, { target: { value: 'offer' } });
    });
    await waitFor(() => {
      expect(stagePuts(fetch)).toHaveLength(1);
    });
    release();
    await waitFor(() => {
      expect(statusOf(TITLE)).toBeEnabled();
    });

    expect(stagePuts(fetch)).toHaveLength(1);
    expect(callsTo(fetch, 'PUT', `${APPLICATIONS_PATH}/:id/stage`)[0]?.body).toEqual({
      stage: 'interviewing',
      version: 3,
    });
    expect(statusOf(TITLE)).toHaveValue('interviewing');
  });

  it("replaces the card with the server's: a second change sends the new version", async () => {
    const { fetch } = serve();
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);

    await user.selectOptions(statusOf(TITLE), 'Applied');
    await waitFor(() => {
      expect(statusOf(TITLE)).toBeEnabled();
    });
    await user.selectOptions(statusOf(TITLE), 'Offer');

    await waitFor(() => {
      expect(stagePuts(fetch)).toHaveLength(2);
    });
    expect(callsTo(fetch, 'PUT', `${APPLICATIONS_PATH}/:id/stage`)[1]?.body).toEqual({
      stage: 'offer',
      version: 4,
    });
  });

  it('on All the row stays listed after the change and keeps focus on its select, wherever it lands', async () => {
    const { release } = serveGated([datedCard(1), datedCard(2), datedCard(3)]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText('Card number 3');

    await user.selectOptions(statusOf('Card number 3'), 'Interviewing');
    release();

    await waitFor(() => {
      expect(statusOf('Card number 3')).toBeEnabled();
    });
    // The change is the newest, so on All the row is now first (OQ-1 = sort by stage_changed_at).
    expect(within(rowsOfPanel()[0] as HTMLElement).getByText('Card number 3')).toBeInTheDocument();
    await waitFor(() => {
      expect(statusOf('Card number 3')).toHaveFocus();
    });
    expect(await screen.findByText('Moved Card number 3 to Interviewing.')).toBeInTheDocument();
  });
});

describe('A card re-sorted off page 2 of All (AC-9)', () => {
  it("focus goes to the next row's select on that page, and the row is no longer on page 2", async () => {
    const { release } = serveGated(manyCards(52));
    const user = userEvent.setup();
    renderBoard('user-a', undefined, '/board?page=2');
    await screen.findByText('Card number 51');

    await user.selectOptions(statusOf('Card number 51'), 'Interviewing');
    release();

    // The change is the newest, so on All the row sorts to the top of page 1.
    await waitFor(() => {
      expect(screen.queryByText('Card number 51')).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(statusOf('Card number 52')).toHaveFocus();
    });
  });
});

describe('A card leaves a stage tab when its status changes (AC-9)', () => {
  const entry = '/board?tab=to_apply';
  const three = () => [datedCard(1), datedCard(2), datedCard(3)];

  it('the moved card is gone from the tab once the change succeeds, the counts follow, and it is announced politely', async () => {
    const { release } = serveGated(three());
    const user = userEvent.setup();
    renderBoard('user-a', undefined, entry);
    await screen.findByText('Card number 2');

    await user.selectOptions(statusOf('Card number 2'), 'Offer');
    release();

    await waitFor(() => {
      expect(screen.queryByText('Card number 2')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'To apply (2)' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Offer (1)' })).toBeInTheDocument();
    const announcement = await screen.findByText('Moved Card number 2 to Offer.');
    expect(announcement.closest('[aria-live="polite"], [role="status"]')).not.toBeNull();
    expect(announcement.closest('[aria-live="assertive"], [role="alert"]')).toBeNull();
  });

  it("focus goes to the next row's select", async () => {
    const { release } = serveGated(three());
    const user = userEvent.setup();
    renderBoard('user-a', undefined, entry);
    await screen.findByText('Card number 2');

    await user.selectOptions(statusOf('Card number 2'), 'Offer');
    release();

    await waitFor(() => {
      expect(statusOf('Card number 3')).toHaveFocus();
    });
  });

  it("the last row moved: focus goes to the previous row's select", async () => {
    const { release } = serveGated(three());
    const user = userEvent.setup();
    renderBoard('user-a', undefined, entry);
    await screen.findByText('Card number 3');

    await user.selectOptions(statusOf('Card number 3'), 'Offer');
    release();

    await waitFor(() => {
      expect(statusOf('Card number 2')).toHaveFocus();
    });
  });

  it('the only row moved: focus goes to the tab panel, which then says the tab is empty', async () => {
    const { release } = serveGated([datedCard(1)]);
    const user = userEvent.setup();
    renderBoard('user-a', undefined, entry);
    await screen.findByText('Card number 1');

    await user.selectOptions(statusOf('Card number 1'), 'Offer');
    release();

    await waitFor(() => {
      expect(screen.getByRole('tabpanel')).toHaveFocus();
    });
    expect(screen.getByText('No applications with this status.')).toBeInTheDocument();
  });
});

describe('A refetch landing mid-change cannot undo it (T-41)', () => {
  it('the in-flight board read is cancelled, so its stale answer never overwrites the optimistic status', async () => {
    const server = boardServer({ 'user-a': [makeCard()] });
    const stale = deferred<null>();
    const gate = deferred<null>();
    const fetch = stubAccountFetch({
      ...server.routes(),
      [`GET ${BOARD_PATH}`]: async (call, n) => {
        if (n === 2) {
          await stale.promise;
        }
        return server.getBoard(call, n);
      },
      [STAGE_PATH]: async (call, n) => {
        await gate.promise;
        return server.move(call, n);
      },
    });
    const client = newClient();
    const user = userEvent.setup();
    renderBoard('user-a', client);
    await screen.findByText(TITLE);

    act(() => {
      void client.invalidateQueries({ queryKey: boardKey('user-a') });
    });
    await waitFor(() => {
      expect(callsTo(fetch, 'GET', BOARD_PATH)).toHaveLength(2);
    });
    await user.selectOptions(statusOf(TITLE), 'Interviewing');
    await waitFor(() => {
      expect(statusOf(TITLE)).toHaveValue('interviewing');
    });
    await act(async () => {
      stale.resolve(null);
      await new Promise((resolve) => setTimeout(resolve, 30));
    });

    expect(statusOf(TITLE)).toHaveValue('interviewing');
    gate.resolve(null);
  });
});

describe('A refused change rolls back with its own copy (AC-10, F-7, F-9, F-10)', () => {
  it.each([
    [
      'F-10 429 rate_limited',
      () => apiError(429, 'rate_limited', {}, { 'Retry-After': '30' }),
      /Too many changes.*try again in 30 seconds/i,
    ],
    [
      'F-9 503 service_unavailable',
      () => apiError(503, 'service_unavailable'),
      'Not moved — try again.',
    ],
    [
      'F-9 a network failure',
      () => Promise.reject(new TypeError('Failed to fetch')),
      'Not moved — try again.',
    ],
  ])(
    '%s: the select shows the previous status from the snapshot (the refetch hangs), is enabled again, the reason is an alert, and the write is not retried',
    async (_name, response, copy) => {
      const { fetch } = refuse(response);
      const user = userEvent.setup();
      renderBoard();
      await screen.findByText(TITLE);

      await user.selectOptions(statusOf(TITLE), 'Interviewing');

      expect(await screen.findByRole('alert')).toHaveTextContent(copy);
      await waitFor(() => {
        expect(statusOf(TITLE)).toHaveValue('to_apply');
      });
      expect(statusOf(TITLE)).toBeEnabled();
      await settle();
      expect(stagePuts(fetch)).toHaveLength(1);
    },
  );

  it('F-7 409: rolled back, the board refetched, "changed in another tab", the select shows the server\'s stage', async () => {
    const server = boardServer({ 'user-a': [makeCard()] });
    const fetch = stubAccountFetch({
      ...server.routes(),
      [STAGE_PATH]: () =>
        apiError(409, 'tracked_application_version_conflict', { current_version: 9 }),
    });
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);

    await user.selectOptions(statusOf(TITLE), 'Interviewing');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This application changed in another tab — your board is up to date.',
    );
    await waitFor(() => {
      expect(callsTo(fetch, 'GET', BOARD_PATH).length).toBeGreaterThanOrEqual(2);
    });
    expect(statusOf(TITLE)).toHaveValue('to_apply');
    expect(statusOf(TITLE)).toBeEnabled();
  });

  it('F-8 404 on All: the row is removed, the other row stays, with "no longer on your board"', async () => {
    const server = boardServer({ 'user-a': [makeCard(), otherCard(2)] });
    stubAccountFetch({
      ...server.routes(),
      // The refetch hangs: only the mutation's own `onError` can remove the row.
      [`GET ${BOARD_PATH}`]: (call, n) => (n === 1 ? server.getBoard(call, n) : hang()),
      [STAGE_PATH]: () => {
        server.cardsOf('user-a').splice(0, 1);
        return apiError(404, 'tracked_application_not_found');
      },
    });
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);

    await user.selectOptions(statusOf(TITLE), 'Interviewing');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This application is no longer on your board.',
    );
    await waitFor(() => {
      expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    });
    expect(screen.getByText('Card number 2')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'All (1)' })).toBeInTheDocument();
  });

  it("F-8 404 on a stage tab: the row is gone and focus goes to the next row's select", async () => {
    const server = boardServer({ 'user-a': [datedCard(1), datedCard(2), datedCard(3)] });
    stubAccountFetch({
      ...server.routes(),
      [`GET ${BOARD_PATH}`]: (call, n) => (n === 1 ? server.getBoard(call, n) : hang()),
      [STAGE_PATH]: () => apiError(404, 'tracked_application_not_found'),
    });
    const user = userEvent.setup();
    renderBoard('user-a', undefined, '/board?tab=to_apply');
    await screen.findByText('Card number 2');

    await user.selectOptions(statusOf('Card number 2'), 'Offer');

    await waitFor(() => {
      expect(screen.queryByText('Card number 2')).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(statusOf('Card number 3')).toHaveFocus();
    });
  });

  it('F-9 on a stage tab: the refused row comes back to its tab, with its select enabled and focused', async () => {
    refuse(() => apiError(503, 'service_unavailable'), [datedCard(1), datedCard(2)]);
    const user = userEvent.setup();
    renderBoard('user-a', undefined, '/board?tab=to_apply');
    await screen.findByText('Card number 2');

    await user.selectOptions(statusOf('Card number 2'), 'Offer');

    expect(await screen.findByRole('alert')).toHaveTextContent('Not moved — try again.');
    await waitFor(() => {
      expect(statusOf('Card number 2')).toHaveValue('to_apply');
    });
    await waitFor(() => {
      expect(statusOf('Card number 2')).toHaveFocus();
    });
    expect(screen.getByRole('tab', { name: 'To apply (2)' })).toBeInTheDocument();
  });
});

describe('F-11: the last card on the last page moved away', () => {
  it('the board falls back to the last page that still has cards — replaced in the URL, never an empty page', async () => {
    const { release } = serveGated([
      ...manyCards(51, 'applied'),
      datedCard(60, { stage: 'offer' }),
    ]);
    const user = userEvent.setup();
    const { router } = renderBoard('user-a', undefined, '/board?tab=applied&page=2');
    await screen.findByText('Card number 51');
    expect(rowsOfPanel()).toHaveLength(1);

    await user.selectOptions(statusOf('Card number 51'), 'Offer');
    release();

    await waitFor(() => {
      expect(rowsOfPanel()).toHaveLength(50);
    });
    expect(screen.getByRole('tab', { name: 'Applied (50)' })).toBeInTheDocument();
    expect(screen.queryByText('Page 1 of 2')).not.toBeInTheDocument();
    expect(router.state.location.search).toBe('?tab=applied');
    expect(router.state.historyAction).toBe('REPLACE');
    expect(screen.queryByText('No applications with this status.')).not.toBeInTheDocument();
  });
});

describe('Overlapping changes: one refusal never disturbs the other row (AC-10, T-39)', () => {
  const OTHER = 'Card number 2';

  /** Two cards, each change held on its own gate, so the order of settling is the test's. */
  function serveOverlap(refuseA: () => Response) {
    const gateA = deferred<null>();
    const gateB = deferred<null>();
    const server = boardServer({ 'user-a': [makeCard(), otherCard(2)] });
    const fetch = stubAccountFetch({
      ...server.routes(),
      [STAGE_PATH]: async (call, n) => {
        if (call.path === `${APPLICATIONS_PATH}/app-1/stage`) {
          await gateA.promise;
          return refuseA();
        }
        await gateB.promise;
        return server.move(call, n);
      },
    });
    return {
      fetch,
      releaseA: () => {
        gateA.resolve(null);
      },
      releaseB: () => {
        gateB.resolve(null);
      },
    };
  }

  it.each([
    [
      '409 version conflict',
      () => apiError(409, 'tracked_application_version_conflict', { current_version: 9 }),
      'This application changed in another tab — your board is up to date.',
    ],
    [
      '503 service_unavailable',
      () => apiError(503, 'service_unavailable'),
      'Not moved — try again.',
    ],
  ])(
    "%s on row A while row B's change is pending: A goes back with its message, B stays changed, and no board GET goes out until B settles",
    async (_name, refuseA, copy) => {
      const { fetch, releaseA, releaseB } = serveOverlap(refuseA);
      const user = userEvent.setup();
      renderBoard();
      await screen.findByText(TITLE);
      expect(callsTo(fetch, 'GET', BOARD_PATH)).toHaveLength(1);

      await user.selectOptions(statusOf(TITLE), 'Interviewing');
      await user.selectOptions(statusOf(OTHER), 'Offer');
      await waitFor(() => {
        expect(statusOf(OTHER)).toHaveValue('offer');
      });
      expect(statusOf(TITLE)).toHaveValue('interviewing');

      releaseA();

      expect(await screen.findByRole('alert')).toHaveTextContent(copy);
      await waitFor(() => {
        expect(statusOf(TITLE)).toHaveValue('to_apply');
      });
      expect(statusOf(OTHER)).toHaveValue('offer');
      await settle();
      expect(callsTo(fetch, 'GET', BOARD_PATH)).toHaveLength(1);
      expect(statusOf(OTHER)).toHaveValue('offer');

      releaseB();

      await waitFor(() => {
        expect(callsTo(fetch, 'GET', BOARD_PATH)).toHaveLength(2);
      });
      await settle();
      expect(callsTo(fetch, 'GET', BOARD_PATH)).toHaveLength(2);
      expect(statusOf(OTHER)).toHaveValue('offer');
      expect(statusOf(TITLE)).toHaveValue('to_apply');
    },
  );
});

describe('A 401 mid-change is refreshed once and retried (T-42)', () => {
  it('the optimistic status survives the refresh and the retry lands', async () => {
    const server = boardServer({ 'user-a': [makeCard()] });
    let attempt = 0;
    const fetch = stubAccountFetch({
      ...server.routes(),
      [STAGE_PATH]: (call, n) => {
        attempt += 1;
        return attempt === 1 ? apiError(401, 'invalid_access_token') : server.move(call, n);
      },
      'POST /api/auth/refresh': ok({
        access_token: `${tokenFor(USER_A)}-refreshed`,
        token_type: 'Bearer',
        expires_in: 900,
        user: USER_A,
      }),
    });
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(TITLE);

    await user.selectOptions(statusOf(TITLE), 'Interviewing');

    await waitFor(() => {
      expect(stagePuts(fetch)).toHaveLength(2);
    });
    expect(callsTo(fetch, 'POST', '/api/auth/refresh')).toHaveLength(1);
    expect(statusOf(TITLE)).toHaveValue('interviewing');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
