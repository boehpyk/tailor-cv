export interface BoardPaginationProps {
  /** The page shown (already clamped). */
  readonly page: number;
  readonly pageCount: number;
  /** Called with the page Previous / Next moves to. */
  readonly onPage: (page: number) => void;
}

/**
 * `<nav aria-label="Board pages">`: Previous / Next and *"Page n of m"*; nothing when
 * `pageCount <= 1`.
 *
 * SKELETON (T3): renders nothing until T8.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- SKELETON (T3), implemented in T8
export function BoardPagination(_props: BoardPaginationProps): React.JSX.Element | null {
  return null;
}
