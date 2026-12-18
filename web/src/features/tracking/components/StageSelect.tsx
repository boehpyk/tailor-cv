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
 * SKELETON (T3): renders nothing until T8, where it replaces `MoveToControl` in `BoardCard`.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- SKELETON (T3), implemented in T8
export function StageSelect(_props: StageSelectProps): React.JSX.Element | null {
  return null;
}
