import { memo, useCallback, useId } from 'react';
import { Link } from 'react-router';

import { runLink } from '@/features/scope/scopeMap';
import { useScopeMap } from '@/features/scope/useWorkspaceScope';

import { CardTitleEditor } from './CardTitleEditor';
import { StageSelect } from './StageSelect';
import {
  OPEN_DOCUMENTS_LABEL,
  OPEN_POSTING_LABEL,
  REMOVE_FAILED_NOTE,
  REMOVE_LABEL,
  REMOVE_PENDING_LABEL,
  cardCvLine,
  cardDisplayTitle,
  sinceCopy,
  trackedCopy,
} from '../trackingCopy';

import type { BoardCard as BoardCardData, Stage } from '../types';

/**
 * Where the card's removal stands — the page derives it from the untrack mutation, never a copy of
 * it (AC-37).
 */
export type CardRemoval =
  { readonly kind: 'idle' } | { readonly kind: 'removing' } | { readonly kind: 'failed' };

/** The three removals as constants: a page hands these, never a fresh literal, so `memo` holds. */
export const CARD_REMOVAL = {
  idle: { kind: 'idle' },
  removing: { kind: 'removing' },
  failed: { kind: 'failed' },
} as const satisfies Record<CardRemoval['kind'], CardRemoval>;

export interface BoardCardProps {
  /** The signed-in user — `CardTitleEditor`'s mutation key is rooted on it. */
  readonly userId: string;
  readonly card: BoardCardData;
  /** The card's move is on the wire: the Status select is disabled (T-39). */
  readonly movePending: boolean;
  /**
   * Move a card to `stage` — the page's optimistic mutation (AC-33). Takes the card's id, so the
   * page hands every card the **same** function and `memo` can skip the cards a move did not touch.
   */
  readonly onMove: (cardId: string, stage: Stage) => void;
  /** `useMoveAnnouncer().moveControlRef(card.id)` — so focus can follow the card (AC-33). */
  readonly moveControlRef: React.RefCallback<HTMLSelectElement>;
  /** One of `CARD_REMOVAL`'s constants, so an unchanged removal is the same object (`memo`). */
  readonly removal: CardRemoval;
  /** Remove a card from the board — one function for every card, like `onMove`. */
  readonly onRemove: (cardId: string) => void;
}

const LINK_CLASS =
  'inline-flex min-h-11 items-center rounded-sm font-semibold text-brand-700 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 sm:min-h-0';

/**
 * The posting's own page, only when it is `http://` or `https://` (AC-40). The server validated it
 * on capture (`PostingUrl`); this is the second lock, because a `javascript:` URL in an `href` is a
 * script, and React 19 only *warns* about one.
 */
function safePostingUrl(card: BoardCardData): string | null {
  const url = card.posting?.source_url ?? null;
  return url !== null && /^https?:\/\//i.test(url) ? url : null;
}

/**
 * One card — **presentational** (AC-32): the display title (title → posting title → preview), the CV
 * line (label → filename → *"CV deleted"*), *"since {date}"*, a link to `/history/{runId}/cv`
 * (built with `runLink`, never by hand), the posting URL as an external link (`rel="noopener
 * noreferrer"`, `target="_blank"`, `http(s)` only), then the **Status** select (`StageSelect`), `CardTitleEditor` and
 * **Remove from board** (*"Removing…"* while pending, *"Not removed — try again."* on failure).
 *
 * Every string from a user or the posting is a text node: React escapes it, and nothing here builds
 * markup from it. Each control is described by the card's title, so a screen reader hears *which*
 * card's "Status" it is on.
 *
 * A card whose run row is missing (T-36) has no documents to open, so it gets no link; it can still
 * be moved, retitled and removed.
 *
 * **Memoized** (AC-44: an optimistic move commits in ≤ 50 ms at 500 cards). A move rewrites one
 * card in the cache entry and keeps every other card object as it was, and every other prop here is
 * stable per card (the page's callbacks take the card id; the ref is cached per id),
 * so a move re-renders the moved card and nothing else — not all 500.
 */
export const BoardCard = memo(function BoardCard({
  userId,
  card,
  movePending,
  onMove,
  moveControlRef,
  removal,
  onRemove,
}: BoardCardProps): React.JSX.Element {
  const titleId = useId();
  const removeNoteId = useId();
  const scope = useScopeMap();
  const postingUrl = safePostingUrl(card);
  const cardId = card.id;
  const moveThis = useCallback(
    (stage: Stage) => {
      onMove(cardId, stage);
    },
    [onMove, cardId],
  );
  const removeThis = useCallback(() => {
    onRemove(cardId);
  }, [onRemove, cardId]);

  return (
    <li
      // Where focus-after-move looks for "still inside this card" and for the rows beside it
      // (`useMoveAnnouncer`).
      data-board-card={card.id}
      // A row: the details, then Status and the actions — side by side from `md`, stacked below it
      // (one DOM; only the layout moves).
      className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm md:flex-row md:items-start md:justify-between"
    >
      <div className="min-w-0 space-y-1.5">
        <p id={titleId} className="font-semibold break-words text-slate-900">
          {cardDisplayTitle(card)}
        </p>
        <p className="text-sm break-words text-slate-600">
          <span>CV: </span>
          <span>{cardCvLine(card)}</span>
        </p>
        <p className="text-xs text-slate-600">
          <time dateTime={card.tracked_at}>{trackedCopy(card.tracked_at)}</time>
          <span aria-hidden="true"> · </span>
          <time dateTime={card.stage_changed_at}>{sinceCopy(card.stage_changed_at)}</time>
        </p>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {card.run !== null && (
            <Link to={runLink(scope, card.tailoring_run_id, 'cv')} className={LINK_CLASS}>
              {OPEN_DOCUMENTS_LABEL}
            </Link>
          )}
          {postingUrl !== null && (
            <a href={postingUrl} target="_blank" rel="noopener noreferrer" className={LINK_CLASS}>
              {OPEN_POSTING_LABEL}
            </a>
          )}
        </div>
      </div>
      <div className="flex flex-col gap-2 md:items-end">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <StageSelect
            stage={card.stage}
            pending={movePending}
            onMove={moveThis}
            ref={moveControlRef}
            describedBy={titleId}
          />
          <CardTitleEditor
            userId={userId}
            applicationId={card.id}
            title={card.title}
            version={card.version}
            movePending={movePending}
            describedBy={titleId}
          />
        </div>
        <div className="text-sm">
          <button
            type="button"
            onClick={removeThis}
            disabled={removal.kind === 'removing'}
            aria-describedby={removal.kind === 'failed' ? `${titleId} ${removeNoteId}` : titleId}
            className="min-h-11 rounded-sm px-1 font-semibold text-danger-600 hover:underline disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 sm:min-h-0"
          >
            {removal.kind === 'removing' ? REMOVE_PENDING_LABEL : REMOVE_LABEL}
          </button>
          {removal.kind === 'failed' && (
            <p id={removeNoteId} role="alert" className="mt-1 font-medium text-danger-600">
              {REMOVE_FAILED_NOTE}
            </p>
          )}
        </div>
      </div>
    </li>
  );
});
