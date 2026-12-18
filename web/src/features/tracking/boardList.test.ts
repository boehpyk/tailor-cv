import { describe, expect, it } from 'vitest';

import { BOARD_PAGE_SIZE, boardListView, parseBoardView } from './boardList';
import { STAGES, type BoardCard, type Stage } from './types';

/** Whole-second UTC instant, `n` seconds after a fixed epoch (no `Date.now()`). */
function at(n: number): string {
  return new Date(Date.UTC(2026, 0, 1, 0, 0, 0) + n * 1000).toISOString();
}

function card(id: string, stage: Stage, changedAt: string): BoardCard {
  return {
    id,
    tailoring_run_id: `run-${id}`,
    stage,
    title: null,
    tracked_at: changedAt,
    stage_changed_at: changedAt,
    version: 1,
    run: null,
    posting: null,
    base_cv: null,
  };
}

/** `n` cards of one stage; card `i` changed at second `i`, id `c0001`… so newest = highest `i`. */
function many(n: number, stage: Stage = 'applied'): BoardCard[] {
  return Array.from({ length: n }, (_, i) =>
    card(`c${String(i + 1).padStart(4, '0')}`, stage, at(i + 1)),
  );
}

const ids = (rows: readonly BoardCard[]): string[] => rows.map((r) => r.id);
const parse = (qs: string) => parseBoardView(new URLSearchParams(qs));

describe('BOARD_PAGE_SIZE', () => {
  it('is 50', () => {
    expect(BOARD_PAGE_SIZE).toBe(50);
  });
});

describe('parseBoardView', () => {
  it('reads no query as All, page 1', () => {
    expect(parse('')).toEqual({ tab: 'all', page: 1 });
  });

  it.each(STAGES)('accepts the stage %s as a tab', (stage) => {
    expect(parse(`tab=${stage}`).tab).toBe(stage);
  });

  it('accepts tab=all explicitly', () => {
    expect(parse('tab=all').tab).toBe('all');
  });

  it.each(['<script>', 'APPLIED', 'applied ', 'nope', ''])(
    'reads the unknown tab %j as All',
    (tab) => {
      expect(parse(`tab=${encodeURIComponent(tab)}`).tab).toBe('all');
    },
  );

  it.each(['2', '9', '10', '50', '9999'])('accepts page %s', (page) => {
    expect(parse(`page=${page}`).page).toBe(Number(page));
  });

  it.each(['0', '-1', '1e9', 'abc', '1.5', '01', '+2', ' 2', '2 ', '', '10000', '99999999999'])(
    'reads the bad page %j as page 1',
    (page) => {
      expect(parse(`page=${encodeURIComponent(page)}`).page).toBe(1);
    },
  );

  it('parses tab and page independently', () => {
    expect(parse('tab=offer&page=3')).toEqual({ tab: 'offer', page: 3 });
    expect(parse('tab=bogus&page=3')).toEqual({ tab: 'all', page: 3 });
    expect(parse('tab=offer&page=bogus')).toEqual({ tab: 'offer', page: 1 });
  });

  it('ignores other parameters', () => {
    expect(parse('q=secret&tab=applied')).toEqual({ tab: 'applied', page: 1 });
  });
});

describe('boardListView: sort (AC-3)', () => {
  it('orders by stage_changed_at descending whatever order it was given', () => {
    const shuffled = [
      card('b', 'applied', at(30)),
      card('d', 'offer', at(10)),
      card('a', 'to_apply', at(50)),
      card('c', 'rejected', at(20)),
      card('e', 'withdrawn', at(40)),
    ];
    expect(ids(boardListView(shuffled, 'all', 1).rows)).toEqual(['a', 'e', 'b', 'c', 'd']);
  });

  it('breaks a tie on stage_changed_at by id descending', () => {
    const tied = [
      card('b', 'applied', at(5)),
      card('c', 'applied', at(5)),
      card('a', 'applied', at(5)),
      card('z', 'applied', at(1)),
    ];
    expect(ids(boardListView(tied, 'all', 1).rows)).toEqual(['c', 'b', 'a', 'z']);
  });

  it('sorts a stage tab the same way', () => {
    const cards = [
      card('a', 'applied', at(1)),
      card('b', 'applied', at(3)),
      card('c', 'applied', at(2)),
    ];
    expect(ids(boardListView(cards, 'applied', 1).rows)).toEqual(['b', 'c', 'a']);
  });

  it('does not mutate the input array', () => {
    const cards = [
      card('a', 'applied', at(1)),
      card('b', 'applied', at(3)),
      card('c', 'offer', at(2)),
    ];
    const before = [...cards];
    Object.freeze(cards);
    boardListView(cards, 'all', 1);
    boardListView(cards, 'applied', 1);
    expect(cards).toEqual(before);
    expect(ids(cards)).toEqual(['a', 'b', 'c']);
  });
});

describe('boardListView: filter and counts', () => {
  const cards = [
    card('a', 'applied', at(1)),
    card('b', 'applied', at(2)),
    card('c', 'offer', at(3)),
    card('d', 'to_apply', at(4)),
  ];

  it('All holds every card', () => {
    expect(boardListView(cards, 'all', 1).rows).toHaveLength(4);
  });

  it('a stage tab holds only that stage', () => {
    expect(ids(boardListView(cards, 'applied', 1).rows)).toEqual(['b', 'a']);
    expect(ids(boardListView(cards, 'offer', 1).rows)).toEqual(['c']);
  });

  it('a stage with no cards gives no rows', () => {
    expect(boardListView(cards, 'withdrawn', 1).rows).toEqual([]);
  });

  it('counts every tab, including All, whichever tab is shown', () => {
    const expected = {
      all: 4,
      to_apply: 1,
      applied: 2,
      interviewing: 0,
      offer: 1,
      rejected: 0,
      withdrawn: 0,
    };
    expect(boardListView(cards, 'all', 1).counts).toEqual(expected);
    expect(boardListView(cards, 'offer', 1).counts).toEqual(expected);
  });

  it('an empty board has all-zero counts and no rows', () => {
    const view = boardListView([], 'all', 1);
    expect(view.rows).toEqual([]);
    expect(view.page).toBe(1);
    expect(view.counts).toEqual({
      all: 0,
      to_apply: 0,
      applied: 0,
      interviewing: 0,
      offer: 0,
      rejected: 0,
      withdrawn: 0,
    });
  });
});

describe('boardListView: pagination (AC-4, F-11)', () => {
  it.each([
    [0, 1],
    [1, 1],
    [50, 1],
    [51, 2],
    [100, 2],
    [101, 3],
  ])('%i cards make %i page(s)', (n, pages) => {
    const view = boardListView(many(n), 'all', 1);
    expect(Math.max(1, view.pageCount)).toBe(pages);
    expect(view.rows).toHaveLength(Math.min(n, 50));
  });

  it('puts the newest 50 on page 1 and the remainder on page 2 (51 cards)', () => {
    const cards = many(51); // newest is c0051
    const p1 = boardListView(cards, 'all', 1);
    const p2 = boardListView(cards, 'all', 2);
    expect(p1.rows[0]?.id).toBe('c0051');
    expect(p1.rows[49]?.id).toBe('c0002');
    expect(ids(p2.rows)).toEqual(['c0001']);
    expect(p2.page).toBe(2);
  });

  it('fills pages 1 and 2 and leaves one card on page 3 (101 cards)', () => {
    const cards = many(101);
    expect(boardListView(cards, 'all', 2).rows).toHaveLength(50);
    expect(boardListView(cards, 'all', 3).rows).toHaveLength(1);
  });

  it('paginates a stage tab by that tab only', () => {
    const cards = [...many(51, 'applied'), card('x', 'offer', at(999))];
    const view = boardListView(cards, 'applied', 2);
    expect(view.rows).toHaveLength(1);
    expect(view.pageCount).toBe(2);
    expect(view.counts.all).toBe(52);
  });

  it('clamps a page beyond the last to the last, never an empty page', () => {
    const view = boardListView(many(51), 'all', 9);
    expect(view.page).toBe(2);
    expect(view.rows).toHaveLength(1);
  });

  it('clamps page 0 or negative to 1', () => {
    expect(boardListView(many(51), 'all', 0).page).toBe(1);
    expect(boardListView(many(51), 'all', -3).page).toBe(1);
  });

  it('reports page 1 for an empty tab however far the request', () => {
    const view = boardListView(many(3), 'offer', 7);
    expect(view.page).toBe(1);
    expect(view.rows).toEqual([]);
  });

  it('honours an explicit page size', () => {
    const view = boardListView(many(5), 'all', 2, 2);
    expect(view.pageCount).toBe(3);
    expect(ids(view.rows)).toEqual(['c0003', 'c0002']);
  });
});
