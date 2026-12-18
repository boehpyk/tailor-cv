import { useRef } from 'react';

import { boardTabId } from '../boardList';
import { STAGE_LABELS } from '../trackingCopy';
import { STAGES } from '../types';

import type { BoardTab } from '../boardList';

const TABS: readonly BoardTab[] = ['all', ...STAGES];

function tabLabel(tab: BoardTab): string {
  return tab === 'all' ? 'All' : STAGE_LABELS[tab];
}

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
 * Roving tabindex: only the selected tab is a Tab stop. ←/→ wrap (as the document tabs do), Home and
 * End jump; each selects and focuses (automatic activation). The strip wraps onto a second line
 * rather than scrolling sideways (AC-12).
 */
export function BoardTabs({
  selected,
  counts,
  onSelect,
  panelId,
}: BoardTabsProps): React.JSX.Element {
  const tabRefs = useRef(new Map<BoardTab, HTMLButtonElement>());

  function handleKeyDown(event: React.KeyboardEvent, from: BoardTab): void {
    const at = TABS.indexOf(from);
    const last = TABS.length - 1;
    const index =
      event.key === 'ArrowRight'
        ? (at + 1) % TABS.length
        : event.key === 'ArrowLeft'
          ? (at + last) % TABS.length
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? last
              : null;
    const next = index === null ? undefined : TABS[index];
    if (next === undefined) {
      return;
    }
    event.preventDefault();
    if (next !== selected) {
      onSelect(next);
    }
    tabRefs.current.get(next)?.focus();
  }

  return (
    <div role="tablist" aria-label="Filter by status" className="flex flex-wrap gap-1">
      {TABS.map((tab) => {
        const isSelected = tab === selected;
        return (
          <button
            key={tab}
            ref={(element) => {
              if (element !== null) {
                tabRefs.current.set(tab, element);
              }
            }}
            type="button"
            role="tab"
            id={boardTabId(panelId, tab)}
            aria-selected={isSelected}
            aria-controls={panelId}
            tabIndex={isSelected ? 0 : -1}
            onClick={() => {
              if (!isSelected) {
                onSelect(tab);
              }
            }}
            onKeyDown={(event) => {
              handleKeyDown(event, tab);
            }}
            className={`min-h-11 rounded-full px-4 text-sm font-semibold sm:min-h-9 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 ${
              isSelected
                ? 'bg-brand-600 text-white'
                : 'bg-surface-sunk text-slate-700 hover:text-slate-900'
            }`}
          >
            {`${tabLabel(tab)} (${String(counts[tab])})`}
          </button>
        );
      })}
    </div>
  );
}
