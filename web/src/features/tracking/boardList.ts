import { STAGES, type BoardCard, type Stage } from './types';

/** Rows per board page — a constant, not a setting (technical plan). */
export const BOARD_PAGE_SIZE = 50;

/** The board's tab: one stage, or every card. */
export type BoardTab = Stage | 'all';

/** What the URL says the board shows; always valid (garbage parses to the defaults). */
export interface BoardViewParams {
  readonly tab: BoardTab;
  readonly page: number;
}

/** One page of one tab, plus every tab's count. `page` is the clamped page actually shown. */
export interface BoardListView {
  readonly rows: readonly BoardCard[];
  readonly page: number;
  readonly pageCount: number;
  readonly counts: Readonly<Record<BoardTab, number>>;
}

/**
 * `?tab=` / `?page=` → a valid view: an unknown tab is `'all'`; a page that is not
 * `/^[1-9]\d{0,3}$/` is 1.
 */
export function parseBoardView(params: URLSearchParams): BoardViewParams {
  const tabParam = params.get('tab');
  const tab = STAGES.find((s) => s === tabParam) ?? 'all';
  const pageParam = params.get('page') ?? '';
  const page = /^[1-9]\d{0,3}$/.test(pageParam) ? Number(pageParam) : 1;
  return { tab, page };
}

function newestFirst(a: BoardCard, b: BoardCard): number {
  if (a.stage_changed_at !== b.stage_changed_at) {
    return Date.parse(b.stage_changed_at) - Date.parse(a.stage_changed_at);
  }
  return a.id < b.id ? 1 : a.id > b.id ? -1 : 0;
}

/**
 * Filter by `tab`, sort by `stage_changed_at` desc then `id` desc (on a copy — `cards` is the query
 * cache's array), clamp `page` to `[1, max(1, pageCount)]`, slice one page.
 */
export function boardListView(
  cards: readonly BoardCard[],
  tab: BoardTab,
  page: number,
  pageSize: number = BOARD_PAGE_SIZE,
): BoardListView {
  const counts = Object.fromEntries([
    ['all', cards.length],
    ...STAGES.map((s) => [s, 0]),
  ]) as Record<BoardTab, number>;
  for (const c of cards) counts[c.stage] += 1;

  // filter() returns a fresh array, so sort() never touches the cache's.
  const shown = cards.filter((c) => tab === 'all' || c.stage === tab).sort(newestFirst);
  const pageCount = Math.ceil(shown.length / pageSize);
  const clamped = Math.min(Math.max(1, page), Math.max(1, pageCount));
  const start = (clamped - 1) * pageSize;
  return { rows: shown.slice(start, start + pageSize), page: clamped, pageCount, counts };
}

/** The id of a tab's button, so the panel can be named by the active one (`aria-labelledby`). */
export function boardTabId(panelId: string, tab: BoardTab): string {
  return `${panelId}-tab-${tab}`;
}
