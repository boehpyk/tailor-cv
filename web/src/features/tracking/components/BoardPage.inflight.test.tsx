import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { __resetForTests } from '@/features/auth/authStore';
import { USER_A, callsTo, signInAs, stubAccountFetch } from '@/test/accountFetch';

import {
  APPLICATIONS_PATH,
  BOARD_PATH,
  apiError,
  boardServer,
  cardWithText,
  deferred,
  makeCard,
  otherCard,
  renderBoard,
  statusSelectOf,
} from '../test/support';

import type { BoardCard } from '../types';
import type { RouteHandler } from '@/test/accountFetch';

/**
 * Slice 3.1 `/verify` r1 — four frontend defects the first suite let through, rewritten for the
 * list's Status select (tracking-board-list-tabs T7, RED): focus stolen by a settling change, focus
 * lost on a refused one, a write on row A disturbing row B's in-flight change, the Edit-title button
 * live during its own row's change. The drop-indication cases died with drag-and-drop (ADR-0029
 * decision 7, amended). Every held request is a deferred `PUT`, so "while it is in flight" is
 * observed. All rows sit on the default All tab; a stage change keeps the row listed there.
 */

const statusOf = (title: string): HTMLElement => statusSelectOf(cardWithText(title));

const STAGE_PATH = `PUT ${APPLICATIONS_PATH}/:id/stage`;
const A = 'Platform role at Acme';
const B = 'Card number 2';

function serveGated(cards: readonly BoardCard[], overrides: Record<string, RouteHandler> = {}) {
  const gate = deferred<null>();
  const server = boardServer({ 'user-a': cards });
  const fetch = stubAccountFetch({
    ...server.routes(),
    [STAGE_PATH]: async (call, n) => {
      await gate.promise;
      return server.move(call, n);
    },
    ...overrides,
  });
  return {
    server,
    fetch,
    release: () => {
      gate.resolve(null);
    },
  };
}

const boardReads = (fetch: Parameters<typeof callsTo>[0]) =>
  callsTo(fetch, 'GET', BOARD_PATH).length;

async function settle(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

beforeEach(() => {
  signInAs(USER_A);
});

afterEach(() => {
  vi.unstubAllGlobals();
  __resetForTests();
});

describe('Focus after a move settles', () => {
  it('does not take focus from where the user put it while the move was in flight', async () => {
    const { release } = serveGated([makeCard(), otherCard(2)]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(A);

    await user.selectOptions(statusOf(A), 'Interviewing');
    await waitFor(() => {
      expect(statusOf(A)).toHaveValue('interviewing');
    });
    await user.click(within(cardWithText(B)).getByRole('button', { name: /edit title/i }));
    const input = screen.getByRole('textbox', { name: 'Title' });
    expect(input).toHaveFocus();

    release();
    await waitFor(() => {
      expect(statusOf(A)).toBeEnabled();
    });
    await settle();

    expect(input).toHaveFocus();
  });

  it("positive: with focus left on the page body, it lands on the changed row's Status select", async () => {
    const { release } = serveGated([makeCard(), otherCard(2)]);
    renderBoard();
    await screen.findByText(A);

    // The select is disabled while pending (AC-8) and jsdom ignores blur() on a disabled focused
    // element, so the change is made without ever focusing the select: focus stays on the body.
    fireEvent.change(statusOf(A), { target: { value: 'interviewing' } });
    await waitFor(() => {
      expect(statusOf(A)).toHaveValue('interviewing');
    });
    expect(document.body).toHaveFocus();

    release();

    await waitFor(() => {
      expect(statusOf(A)).toHaveFocus();
    });
  });

  it("a refused change (409) returns focus to that row's Status select", async () => {
    const gate = deferred<null>();
    const server = boardServer({ 'user-a': [makeCard()] });
    stubAccountFetch({
      ...server.routes(),
      [STAGE_PATH]: async () => {
        await gate.promise;
        return apiError(409, 'tracked_application_version_conflict', { current_version: 9 });
      },
    });
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(A);

    await user.selectOptions(statusOf(A), 'Interviewing');
    // Held: the optimistic status is showing.
    await waitFor(() => {
      expect(statusOf(A)).toHaveValue('interviewing');
    });
    gate.resolve(null);

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    await waitFor(() => {
      expect(statusOf(A)).toHaveValue('to_apply');
    });
    await waitFor(() => {
      expect(statusOf(A)).toHaveFocus();
    });
  });
});

describe("A write on card A does not disturb card B's move in flight", () => {
  it('removing card A issues no board read until B settles, then exactly one; B never flickers back', async () => {
    const { fetch, release } = serveGated([makeCard(), otherCard(2)]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(A);
    await user.selectOptions(statusOf(B), 'Offer');
    await waitFor(() => {
      expect(statusOf(B)).toHaveValue('offer');
    });
    const before = boardReads(fetch);

    await user.click(within(cardWithText(A)).getByRole('button', { name: /remove from board/i }));
    await waitFor(() => {
      expect(screen.queryByText(A)).not.toBeInTheDocument();
    });
    await settle();

    expect(boardReads(fetch)).toBe(before);
    expect(statusOf(B)).toHaveValue('offer');

    release();
    await waitFor(() => {
      expect(boardReads(fetch)).toBe(before + 1);
    });
    await settle();
    expect(boardReads(fetch)).toBe(before + 1);
    expect(statusOf(B)).toHaveValue('offer');
  });

  it('retitling card A issues no board read until B settles, then exactly one; B never flickers back', async () => {
    const { fetch, release } = serveGated([makeCard(), otherCard(2)]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(A);
    await user.selectOptions(statusOf(B), 'Offer');
    await waitFor(() => {
      expect(statusOf(B)).toHaveValue('offer');
    });
    const before = boardReads(fetch);

    await user.click(within(cardWithText(A)).getByRole('button', { name: /edit title/i }));
    const input = screen.getByRole('textbox', { name: 'Title' });
    await user.clear(input);
    await user.type(input, 'Renamed role{Enter}');
    expect(await screen.findByText('Renamed role')).toBeInTheDocument();
    await settle();

    expect(boardReads(fetch)).toBe(before);
    expect(statusOf(B)).toHaveValue('offer');

    release();
    await waitFor(() => {
      expect(boardReads(fetch)).toBe(before + 1);
    });
    await settle();
    expect(boardReads(fetch)).toBe(before + 1);
    expect(statusOf(B)).toHaveValue('offer');
  });

  it("while a card's own move is pending its Edit title button is disabled; another card's is not; enabled once settled", async () => {
    const { release } = serveGated([makeCard(), otherCard(2)]);
    const user = userEvent.setup();
    renderBoard();
    await screen.findByText(A);

    await user.selectOptions(statusOf(A), 'Interviewing');

    await waitFor(() => {
      expect(within(cardWithText(A)).getByRole('button', { name: /edit title/i })).toBeDisabled();
    });
    expect(within(cardWithText(B)).getByRole('button', { name: /edit title/i })).toBeEnabled();

    release();
    await waitFor(() => {
      expect(within(cardWithText(A)).getByRole('button', { name: /edit title/i })).toBeEnabled();
    });
  });
});
