import { useRef, useState } from 'react';
import { flushSync } from 'react-dom';

import { ApiError } from '@/api/client';
import { HoldNote } from '@/features/retry/components/HoldNote';
import { useErrorHold } from '@/features/retry/useHold';
import { useScopeMap } from '@/features/scope/useWorkspaceScope';

import { FetchFailureNotice } from './FetchFailureNotice';
import { JobPostingCard } from './JobPostingCard';
import { JobPostingInput } from './JobPostingInput';
import { useCreateJobPosting } from '../hooks/useCreateJobPosting';
import { useJobPostings } from '../hooks/useJobPostings';
import { latestPosting } from '../latestPosting';
import { postingRejectionMessage } from '../postingCopy';
import { isFetchFailureCode } from '../types';

import type { PostingSource } from '../types';

/**
 * UX-only mirror of the API's 30,000-character ceiling. It enforces nothing: the API measures the
 * real thing and is the only authority (Constitution §4.5). It exists so the counter has a
 * denominator and an obviously-too-long paste does not cost a round trip.
 *
 * Measured in the same unit the server measures it in — the length of the text as typed, which is
 * what `character_count` reports. Two units would put "35,999 / 30,000" on screen for text the
 * server just accepted.
 */
const MAX_POSTING_CHARACTERS = 30_000;

/**
 * The job-posting surface — a **container**, wired to `useJobPostings` and `useCreateJobPosting`.
 *
 * It owns which of loading / empty / submitting / success is showing, the input mode, and which of
 * the three textually-distinct error kinds applies. The markup for each piece lives in
 * `JobPostingInput`, `JobPostingCard` and `FetchFailureNotice`.
 *
 * **No `useEffect`.** There is nothing outside React to synchronize with: the postings are server
 * state and live entirely in TanStack Query. Local state is exactly four things, all transient and
 * single-owner — the input mode, the two drafts, and the client-side pre-check message.
 */
export function JobPostingPanel(): React.JSX.Element {
  const {
    data,
    isPending: listIsPending,
    isError: listIsError,
    error: listError,
  } = useJobPostings();
  const create = useCreateJobPosting();
  const map = useScopeMap();

  const [mode, setMode] = useState<PostingSource>('pasted');
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  const [company, setCompany] = useState('');
  const [preCheckError, setPreCheckError] = useState<string | null>(null);
  const [isReplacing, setIsReplacing] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  // Slice 3.3 (AC-13, F-5b): a 429 holds the source it refused. A paste spends the create budget,
  // so it holds both sources; a fetch spends the fetch budget too, so it holds *Fetch* only and a
  // paste stays sendable — FR-2's fallback must survive the limit.
  const createHold = useErrorHold(create.error);
  const refusedSource = create.variables?.source ?? null;
  const submitHeld = createHold.held && (refusedSource === 'pasted' || mode === 'fetched');

  /**
   * Error A — rejected before the request. UX only: its entire job is to avoid a round trip for
   * something the API was always going to refuse, by never issuing the request at all.
   *
   * Deliberately permissive. It rejects only what is *certainly* wrong — a blank field, a URL with
   * no http(s) scheme — and lets everything else through to the API, which owns the real rules. A
   * pre-check that duplicated the server's 100-character floor would be a second copy of a business
   * rule in TypeScript, and the copy that goes stale.
   */
  function preCheck(): string | null {
    if (mode === 'pasted') {
      return text.trim() === '' ? 'Paste the job description first.' : null;
    }
    const trimmed = url.trim();
    if (trimmed === '') {
      return 'Paste a link to the job posting first.';
    }
    if (!/^https?:\/\//i.test(trimmed)) {
      return 'That link needs to start with http:// or https://.';
    }
    return null;
  }

  function handleSubmit(): void {
    const problem = preCheck();
    if (problem !== null) {
      setPreCheckError(problem);
      return;
    }
    setPreCheckError(null);
    // Blank means none: the API would read it so too, and `null` says it without a round trip.
    const companyValue = company.trim() === '' ? null : company.trim();
    create.mutate(
      mode === 'pasted'
        ? { source: 'pasted', text, company: companyValue }
        : { source: 'fetched', url: url.trim(), company: companyValue },
      {
        onSuccess: () => {
          setIsReplacing(false);
          setText('');
          setUrl('');
          setCompany('');
        },
      },
    );
  }

  /** FR-2's fallback, performed rather than suggested: switch to paste mode and put the cursor in
   * the textarea. The URL is left in state so `FetchFailureNotice` can keep showing it. */
  function handlePasteInstead(): void {
    // `flushSync` rather than a `useEffect` or a `requestAnimationFrame`, and this is the one place
    // in the feature that reaches for it. The problem: the textarea does not exist until the mode
    // change has rendered, so `textareaRef.current` is null on the line after `setMode`.
    //
    // The three ways to solve it are not equally good. A `useEffect` keyed on `mode` would fire on
    // EVERY mode change, including a user simply clicking the radio — stealing focus from the radio
    // they just chose, which is worse than not focusing at all. `requestAnimationFrame` defers to a
    // frame that may not have run when the next line executes, so the focus is real but untestable
    // and, worse, racy against a user who starts typing.
    //
    // `flushSync` says exactly what is meant: render this state change now, synchronously, because
    // the next statement depends on the DOM it produces. React warns against it in hot paths for
    // good reason — it defeats batching — and a once-per-failed-fetch button is not a hot path.
    flushSync(() => {
      setMode('pasted');
    });
    textareaRef.current?.focus();
    // NOTE what is deliberately NOT done here: `create.reset()`. Clearing the mutation error would
    // unmount `FetchFailureNotice` — and the notice is where the URL is still on screen. Taking it
    // away at the exact moment the user needs to open it in a tab and copy from it would undo the
    // point of the button. The notice clears itself on the next successful submit.
  }

  // loading — no input control yet. An interactive control that is about to be replaced reads to a
  // user as a flicker, not as loading.
  if (listIsPending) {
    return (
      <p role="status" className="text-sm text-slate-600">
        Loading your job posting…
      </p>
    );
  }

  if (listIsError) {
    // The list itself failing to load is a different fact from anything about a specific posting,
    // so it gets its own message rather than being folded into one of the three error kinds.
    return (
      <p role="alert" className="text-sm font-medium text-danger-600">
        Could not load your job postings: {listError.message}
      </p>
    );
  }

  const items = data.items;
  const latest = latestPosting(items);
  const showCard = latest !== null && !isReplacing && !create.isPending;

  // Error C is a fetch failure; error B is everything else the API refused. Only one of the two is
  // fixed by changing the input, which is why they are told apart here rather than rendered alike.
  const apiError = create.error instanceof ApiError ? create.error : null;
  const isFetchFailure = apiError !== null && isFetchFailureCode(apiError.code);
  // A refused company is the field's own problem, so it is told at the field, not as error B.
  const companyError = apiError?.code === 'invalid_company_name' ? apiError.message : null;

  return (
    <div className="space-y-4">
      {showCard ? (
        <JobPostingCard
          posting={latest}
          onReplace={() => {
            setIsReplacing(true);
          }}
        />
      ) : (
        <>
          <JobPostingInput
            mode={mode}
            text={text}
            url={url}
            disabled={create.isPending}
            maxCharacters={MAX_POSTING_CHARACTERS}
            textareaRef={textareaRef}
            onModeChange={(next) => {
              setMode(next);
              setPreCheckError(null);
            }}
            onTextChange={setText}
            onUrlChange={setUrl}
            company={company}
            onCompanyChange={setCompany}
            companyError={companyError}
          />

          <button
            type="button"
            onClick={handleSubmit}
            disabled={create.isPending || submitHeld}
            className="min-h-11 rounded-lg bg-brand-600 px-5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 sm:min-h-10"
          >
            {/* Two different verbs, because only one of them is waiting on someone else's server.
                A user told "Saving…" for eight seconds concludes we are broken; "Reading the job
                posting…" says where the time is going and that it is not our fault. */}
            {create.isPending
              ? mode === 'fetched'
                ? 'Reading the job posting…'
                : 'Saving…'
              : 'Add job posting'}
          </button>
        </>
      )}

      {items.length === 0 && !create.isPending && (
        // AC-23: the retention promise, stated before the user commits anything (ADR-0006 §5).
        <p className="text-sm text-slate-500">
          {map.kind === 'account'
            ? 'Job postings you add are saved with your history.'
            : 'We delete guest job postings after 24 hours.'}
        </p>
      )}

      {preCheckError !== null && (
        // Error A. Inline text, not a boxed notice: nothing was sent, so this reads closer to form
        // validation than to an incident.
        <p role="alert" className="text-sm font-medium text-danger-600">
          {preCheckError}
        </p>
      )}

      {create.isError && isFetchFailure && (
        // Error C — the link could not be read.
        <FetchFailureNotice
          message={create.error.message}
          url={url}
          onPasteInstead={handlePasteInstead}
        />
      )}

      {create.isError && !isFetchFailure && companyError === null && (
        // Error B — the API refused the request itself. Worded by `code` (AC-13), never the
        // server's `message`. A fetch held by a 429 still offers FR-2's paste fallback (F-5b).
        <div
          role="alert"
          className="space-y-2 rounded-lg border border-danger-200 bg-danger-50 px-4 py-3"
        >
          <p className="text-sm font-medium text-danger-600">
            {postingRejectionMessage(create.error, createHold.phrase)}
          </p>
          {createHold.deadlineMs !== null && refusedSource === 'fetched' && mode === 'fetched' && (
            <button
              type="button"
              onClick={handlePasteInstead}
              className="min-h-11 rounded-lg border border-danger-200 bg-white px-3 text-sm font-semibold text-danger-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 sm:min-h-9"
            >
              Paste the description instead
            </button>
          )}
          <HoldNote
            held={submitHeld}
            remainingSeconds={createHold.remainingSeconds}
            released={createHold.released}
          />
        </div>
      )}
    </div>
  );
}
