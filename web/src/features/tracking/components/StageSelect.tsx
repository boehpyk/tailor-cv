import { useId } from 'react';

import { STAGE_LABELS } from '../trackingCopy';
import { STAGES, isStage } from '../types';

import type { Stage } from '../types';

export interface StageSelectProps {
  /** The card's current stage — the select's value (a field, not a command; ADR-0029 decision 7). */
  readonly stage: Stage;
  /** A move is on the wire: disabled. */
  readonly pending: boolean;
  /** Called with the chosen stage, only when it differs from `stage`. */
  readonly onMove: (stage: Stage) => void;
  /** React 19's ref-as-prop, onto the `<select>` — where focus lands after a move (AC-9). */
  readonly ref?: React.Ref<HTMLSelectElement>;
  /** The card title's id, so "Status" says *which* card. */
  readonly describedBy?: string;
}

/**
 * **Status** — a native `<select>` of all six stages, valued at the card's stage.
 *
 * **A field, not a command** (ADR-0029 decision 7): the select shows the card's stage, read from the
 * cache, which the optimistic move rewrites — so it is controlled by `stage` and keeps no copy.
 */
export function StageSelect({
  stage,
  pending,
  onMove,
  ref,
  describedBy,
}: StageSelectProps): React.JSX.Element {
  const id = useId();
  return (
    <span className="inline-flex items-center gap-2">
      <label htmlFor={id} className="text-sm font-semibold text-slate-700">
        Status
      </label>
      <select
        id={id}
        ref={ref}
        aria-describedby={describedBy}
        value={stage}
        disabled={pending}
        onChange={(event) => {
          const chosen = event.target.value;
          if (isStage(chosen) && chosen !== stage) {
            onMove(chosen);
          }
        }}
        className="min-h-11 cursor-pointer rounded-full border border-slate-300 bg-white px-3.5 text-sm font-semibold text-slate-700 hover:bg-surface-sunk disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 sm:min-h-8"
      >
        {STAGES.map((option) => (
          <option key={option} value={option}>
            {STAGE_LABELS[option]}
          </option>
        ))}
      </select>
    </span>
  );
}
