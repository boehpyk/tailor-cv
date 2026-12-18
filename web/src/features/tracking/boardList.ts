import type { BoardCard, Stage } from './types';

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
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- SKELETON (T2), implemented in T5
export function parseBoardView(_params: URLSearchParams): BoardViewParams {
  throw new Error('not implemented');
}

/**
 * Filter by `tab`, sort by `stage_changed_at` desc then `id` desc (on a copy — `cards` is the query
 * cache's array), clamp `page` to `[1, max(1, pageCount)]`, slice one page.
 */
export function boardListView(
  _cards: readonly BoardCard[],
  _tab: BoardTab,
  _page: number,
  // eslint-disable-next-line @typescript-eslint/no-unused-vars -- SKELETON (T2), implemented in T5
  _pageSize: number = BOARD_PAGE_SIZE,
): BoardListView {
  throw new Error('not implemented');
}
