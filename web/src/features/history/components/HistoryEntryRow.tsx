import { useId } from 'react';
import { Link } from 'react-router';

import { formatStoredUntil } from '@/features/intake/format';
import { postingDisplayName } from '@/features/posting/postingCopy';
import { runLink } from '@/features/scope/scopeMap';
import { useScopeMap, useWorkspaceScope } from '@/features/scope/useWorkspaceScope';
import { isActiveTailoringRunStatus } from '@/features/tailoring/types';
import { TrackButton } from '@/features/tracking/components/TrackButton';

import {
  CV_DELETED_NOTE,
  DELETE_ENTRY_FAILED_NOTE,
  DELETE_ENTRY_IN_PROGRESS_NOTE,
  DELETE_ENTRY_LABEL,
  DELETE_ENTRY_PENDING_LABEL,
  EDITED_BADGE,
  HISTORY_COLUMN_LABELS,
  OPEN_ENTRY_LABEL,
  POSTING_MISSING_NOTE,
  historyStatusCopy,
} from '../historyCopy';

import type { HistoryEntry } from '../types';

/**
 * Where one row's deletion stands — owned by the page (it owns the mutation and the dialog), shown
 * by the row. A union rather than two booleans, so "deleting" and "failed" cannot both be true.
 *
 * `in_progress` is the 409 `tailoring_run_in_progress`; `unavailable` a 503 or no answer (kept).
 */
export type HistoryEntryDeletion =
  | { readonly kind: 'idle' }
  | { readonly kind: 'deleting' }
  | { readonly kind: 'failed'; readonly reason: 'in_progress' | 'unavailable' };

export interface HistoryEntryRowProps {
  readonly entry: HistoryEntry;
  readonly deletion: HistoryEntryDeletion;
  /** Opens the confirmation — the row never deletes anything itself. */
  readonly onDelete: () => void;
}

/**
 * The ≥ md columns, shared by the header row and every `HistoryEntryRow` so they line up:
 * role/title · CV · requested · actions (plan §5).
 */
export const HISTORY_GRID_CLASS =
  'md:grid md:grid-cols-[minmax(0,1fr)_12rem_8rem_auto] md:items-start md:gap-4';

const LINK_CLASS =
  'inline-flex min-h-11 items-center rounded-sm px-1 font-semibold text-brand-700 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 md:min-h-0';

/**
 * One history entry (AC-44) — **presentational**: the posting's title, else its preview; the CV's
 * label, else its filename, else *"CV deleted"*; the status in words (incl. `base_cv_deleted`); the
 * requested date; the *Edited* badge; **Open** (a link to `/history/{id}`), **Add to board** on a
 * succeeded entry (slice 3.1 — or *"On your board · {stage}"* when it is there) and **Delete**.
 *
 * Open is built by `runLink` from the scope's map, never by hand: a hand-built path bypasses the
 * scope, which is how `DocumentTabs` once sent a history run's tab to the guest route (T32).
 *
 * Delete is disabled on a `queued`/`running` entry with the reason beside it (AC-45): there is no
 * cancellation, and the server would answer 409 anyway — the client does not decide *whether* an
 * entry may go, it only avoids offering a request it has just been told will be refused. Every
 * string from the entry is user or model-adjacent text, rendered as text.
 */
export function HistoryEntryRow({
  entry,
  deletion,
  onDelete,
}: HistoryEntryRowProps): React.JSX.Element {
  const reasonId = useId();
  const scope = useScopeMap();
  const workspace = useWorkspaceScope();
  const stillRunning = isActiveTailoringRunStatus(entry.status);
  const note =
    stillRunning || (deletion.kind === 'failed' && deletion.reason === 'in_progress')
      ? DELETE_ENTRY_IN_PROGRESS_NOTE
      : deletion.kind === 'failed'
        ? DELETE_ENTRY_FAILED_NOTE
        : null;
  const posting = entry.posting === null ? POSTING_MISSING_NOTE : postingDisplayName(entry.posting);
  const cv =
    entry.base_cv === null
      ? CV_DELETED_NOTE
      : (entry.base_cv.label ?? entry.base_cv.original_filename);

  return (
    <li className={`space-y-1.5 px-4 py-4 md:space-y-0 md:px-5 ${HISTORY_GRID_CLASS}`}>
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <p className="font-semibold break-words text-slate-900">{posting}</p>
          {entry.edited && (
            <span className="rounded-full bg-highlight-100 px-2 py-0.5 text-xs font-semibold text-slate-900">
              {EDITED_BADGE}
            </span>
          )}
        </div>
        <p className="text-sm text-slate-700">{historyStatusCopy(entry)}</p>
      </div>
      {/* The words before each value are hidden visually from md, where the header row names the
          column, and kept for assistive technology, which never sees that header. */}
      <p className="text-sm break-words text-slate-600">
        <span className="md:sr-only">{`${HISTORY_COLUMN_LABELS[1]}: `}</span>
        <span>{cv}</span>
      </p>
      <p className="text-sm text-slate-600">
        <span className="md:sr-only">Requested </span>
        <time dateTime={entry.requested_at}>{formatStoredUntil(entry.requested_at)}</time>
      </p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm md:justify-end">
        <Link to={runLink(scope, entry.id)} className={LINK_CLASS}>
          {OPEN_ENTRY_LABEL}
        </Link>
        {/* Slice 3.1 (AC-38): only a finished run can go on the board, and only an account has one. */}
        {workspace.kind === 'account' && entry.status === 'succeeded' && (
          <TrackButton userId={workspace.userId} runId={entry.id} />
        )}
        <button
          type="button"
          onClick={onDelete}
          disabled={stillRunning || deletion.kind === 'deleting'}
          aria-describedby={note === null ? undefined : reasonId}
          className="min-h-11 rounded-sm px-1 font-semibold text-danger-600 hover:underline disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 md:min-h-0"
        >
          {deletion.kind === 'deleting' ? DELETE_ENTRY_PENDING_LABEL : DELETE_ENTRY_LABEL}
        </button>
      </div>
      {note !== null && (
        <p
          id={reasonId}
          role={deletion.kind === 'failed' ? 'alert' : undefined}
          className="text-sm text-slate-600 md:col-span-4 md:mt-2 md:text-right"
        >
          {note}
        </p>
      )}
    </li>
  );
}
