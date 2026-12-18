import type { BoardTab } from '../boardList';

export interface BoardTabsProps {
  /** The tab the URL names. */
  readonly selected: BoardTab;
  /** Each tab's card count, shown as *"{Label} ({count})"*. */
  readonly counts: Readonly<Record<BoardTab, number>>;
  /** Called with the tab a click or ←/→/Home/End selects (automatic activation). */
  readonly onSelect: (tab: BoardTab) => void;
  /** The id of the `role="tabpanel"` every tab controls. */
  readonly panelId: string;
}

/**
 * The board's status filter — presentational: `role="tablist"` *"Filter by status"*, seven tabs
 * (All + six stages). A small component of its own, not `editor/DocumentTabs`: those tabs are
 * `<Link>`s to a run's document paths and would need new props to serve here (OQ-4).
 *
 * SKELETON (T3): renders nothing until T8.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- SKELETON (T3), implemented in T8
export function BoardTabs(_props: BoardTabsProps): React.JSX.Element | null {
  return null;
}
