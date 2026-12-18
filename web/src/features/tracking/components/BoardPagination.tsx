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
 */
export function BoardPagination({
  page,
  pageCount,
  onPage,
}: BoardPaginationProps): React.JSX.Element | null {
  if (pageCount <= 1) {
    return null;
  }
  return (
    <nav aria-label="Board pages" className="flex flex-wrap items-center gap-3 text-sm">
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => {
          onPage(page - 1);
        }}
        className={BUTTON_CLASS}
      >
        Previous
      </button>
      <span className="text-slate-700">{`Page ${String(page)} of ${String(pageCount)}`}</span>
      <button
        type="button"
        disabled={page >= pageCount}
        onClick={() => {
          onPage(page + 1);
        }}
        className={BUTTON_CLASS}
      >
        Next
      </button>
    </nav>
  );
}

const BUTTON_CLASS =
  'min-h-11 rounded-full border border-slate-300 bg-white px-4 font-semibold text-slate-700 hover:bg-surface-sunk disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 sm:min-h-9';
