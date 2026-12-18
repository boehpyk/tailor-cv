# ADR-0045: A posting's company is typed or guessed in the tailoring call; a guess belongs to the run, never to the posting, and never fails it

- **Status:** Accepted
- **Date:** 2026-12-17
- **Relates to:** ADR-0004 (**amended** the same day: optional structured-output fields degrade to
  `None` and never decide the outcome), ADR-0013 (capture is one endpoint; the company is one more
  optional field on it, and a failed fetch still writes no row), ADR-0024 (a read model joins
  contexts; the board and history coalesce in SQL), ADR-0029 (`tracking` imports no sibling context;
  the card's own title still wins), ADR-0022 and ADR-0025 (the new columns travel with their rows),
  ADR-0042 (a failed run is still refunded; a guess cannot make a run fail). Supersedes nothing.

## Context

On the board and in history, an application is named by its card title, else the fetched page
`<title>`, else the first 140 characters of the posting. A pasted posting has no title, so most cards
read like *"About us: We are a fast-growing…"*. The owner asked for the company name: typed by the user
next to the posting, optional, and guessed from the posting when left empty, falling back to the job
title when the guess fails.

Three facts in the code shape the answer:

1. **J-4** (`domain/posting/job_posting.py`): a pasted `JobPosting` has `title is None`, written as a
   signature. Its rationale was that a guessed label, from the first line of a clipboard paste, is
   worse than none. J-4 lives in the aggregate's docstring and the 1.2 plan, not in any ADR, so there
   is nothing to amend. This ADR is where the change of mind is recorded.
2. **A posting is immutable (J-3) and can back several runs.** "Try again" makes a new run on the same
   posting, and history delete keeps a posting while any run still uses it.
3. **The tailoring call already reads the whole posting** and returns structured output that is
   re-validated on receipt (ADR-0004).

## Decision

**1. The typed company is the posting's.** `JobPosting` gains an optional `CompanyName`, set by either
named constructor and never changed afterwards (J-3 holds; no edit endpoint). `CompanyName` is
whitespace-collapsed, 1–120 characters, with no Unicode `Cc` character: the `ApplicationTitle` rule,
because both are names shown on the same card. Blank input means no company. Over-long input or input
with control characters is a 422 `invalid_company_name`. The value is never quoted in a message.

**2. The guess comes from the existing tailoring call: no second call and no heuristic.** The
structured output gains two optional, nullable keys, `company` and `job_title`. Each is re-validated
through its value object (`CompanyName`, `PostingTitle`), and anything else (missing, `null`, wrong
type, blank, too long, control characters) becomes `None`. **A guess never fails a run.** There is
no new `TailoringFailureReason`, and the two documents alone decide the outcome (ADR-0004, as amended).
The typed company is given to the model, inside the posting's untrusted block, so the cover letter
can name it.

**3. A guess belongs to the run that made it.** `TailoringRun` stores `guessed_company` and
`guessed_job_title`, written only by `mark_succeeded` and present only on a succeeded run (TR-12,
mirrored by a CHECK). The posting existed before the call, it is immutable, and two runs on one posting
may guess differently. Each board card and each history entry is one run, so each shows its own run's
guess and nothing reconciles them. **When a company was typed, the run stores no guess**: a stored
guess means "the guess we used", while the prompt and schema stay the same for every call.

**4. J-4's rule stands; its rationale is relaxed.** A pasted posting's `title` is still `None`: the
guessed job title is the run's, not the posting's. What changes is that a model's guess is now
**shown**, unmarked. There is no provenance flag and no "guessed" badge. The owner accepts a
plausible-but-wrong label as the price of a readable board. The correction path is the card's
existing retitle, and the rate is measured by `make eval` against the corpus's known companies.

**5. The display chain.** The server computes, in SQL, `company = COALESCE(typed, run's guess)` and
`job_title = COALESCE(run's guessed title, fetched page title)`. That puts typed-beats-guessed in one
place. The client owns only the display order:

- board: card title → `company` → `job_title` → `title` → preview → *"Untitled application"*;
- history: `company` → `job_title` → `title` → preview → *"Job posting unavailable"*.

**Amended at implementation (2026-12-18):** the fetched page `title` stays in the client chain as the
last fallback before the preview, although `job_title` already coalesces it. During the deploy window
an old API sends no `job_title`, and pre-slice rows must read exactly as before (no backfill, decision
6), so dropping `title` from the chain would have shown a preview where a title used to be.

**6. No backfill.** Existing postings and runs keep `NULL`, and their cards read exactly as before
(fetched title, else preview). The migration is expand-only: three nullable columns and one CHECK.

## Alternatives

- **Write the guess back onto the posting.** It needs a mutator on an immutable aggregate, a
  cross-aggregate write from the worker, and a rule for whose guess wins when a second run disagrees.
  Rejected.
- **A second, cheap LLM call at capture.** It would cost a call per posting, including guests who never
  tailor, and would add a new failure surface to capture. The tailoring call already reads the
  posting. Rejected (owner).
- **A heuristic** (first line, "at <X>", the page's `og:site_name`). It is confidently wrong in
  exactly the way J-4 warned about, and it has no way to be measured. Rejected.
- **Mark a guess as guessed in the UI.** More honest, but more noise on every card. Rejected by the owner.
- **Coalesce in TypeScript from raw fields.** It would put the typed-beats-guessed rule in the client
  (CLAUDE.md: no business rule in TS). Rejected.

## Consequences

- `LlmPort.tailor` takes a third parameter, `company: CompanyName | None`, with no default, so every
  implementor and stub is found by `mypy`. `TailoredDraft` carries a `PostingGuess`.
- The prompt goes to v6, and `make eval` is re-run on it, because a prompt change is a behaviour change.
  The cost is about 80 input tokens and 10–30 output tokens a call, well inside the 15 s budget.
- **A wrong guess is shown as if it were right** until the user retitles the card. A posting that
  injects a fake employer name can set the label, rendered as text. Both are accepted and measured, not
  prevented.
- **Privacy:** a company and a job title are posting-derived, not personal on their own, but *who
  applies where* is the sensitive pairing. They are kept out of every event, log line and Sentry
  payload. Sending the typed company to Gemini discloses nothing new, because the posting in the same
  prompt already names the employer. Deletion needs no new path: the columns sit on rows that the
  purge, erasure, history delete and the claim already remove or re-key.
- Admin JSON that reuses `JobPostingResponse` carries `company`. No admin screen renders it.
