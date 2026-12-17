# ADR-0004: The LLM lives behind a port; Gemini is the first adapter

- **Status:** Accepted
- **Date:** 2026-09-04

## Context

The LLM call *is* the product (FR-3). It is also the single most awkward dependency this codebase
will ever have:

- **Non-deterministic.** The same input gives different output. No assertion on exact text is stable.
- **Slow and variable.** The end-to-end budget is 15 seconds (PRD §8) and the provider decides most
  of it.
- **Fallible in unusual ways.** Not just "down": rate-limited, truncated mid-object, refusing,
  returning JSON that parses but is missing a field, returning prose where a schema was demanded.
- **Costly per call**, so tests must never touch it, and an unauthenticated endpoint that reaches it
  is a funded denial-of-wallet.
- **A privacy boundary.** The whole CV goes over this wire (Constitution §8).

Two adjacent dependencies have the same shape at a smaller scale: CV text extraction (a "PDF" is
whatever bytes the user uploaded) and job-posting fetching (a URL is an SSRF vector and job boards
actively block scrapers — PRD §9).

## Decision

**Every one of these crosses a domain-defined port.** Named, in `domain/<context>/ports.py`:

| Port | First adapter | Substitute in tests |
|---|---|---|
| `LlmPort` | Google Gemini API | a fake returning fixture documents, and one that raises each failure mode |
| `CvTextExtractorPort` | `pypdf` / `python-docx` / plain read | a fake, plus real extraction tests over a committed corpus |
| `JobPostingFetcherPort` | `httpx` + `trafilatura` | a fake; the SSRF guard is tested directly |
| `DocumentRendererPort` | WeasyPrint / `python-docx` | a fake for flow tests; real renders in a slow-marked test |

The `LlmPort` interface speaks the **domain's** language, not Gemini's. It takes a base CV's extracted
text and a job posting, and returns a tailored CV and cover letter — or raises a domain-level error
(`LlmUnavailable`, `LlmRefused`, `LlmOutputInvalid`). No `GenerateContentResponse`, no `safety_ratings`
and no provider enum crosses into `application/`.

**Structured output is requested from the model and re-validated on receipt.** "The model was asked
for JSON" is not the same claim as "this is valid JSON with the fields we need", and the gap between
those two claims is where the 2 a.m. bug lives.

**Every call has a timeout and a bounded retry with backoff.** A failed run is a *recorded state* of
`TailoringRun`, never an unhandled exception and never a 500 with nothing on disk. The user must be
able to tell the difference between "still working" and "this failed, try again".

## Alternatives

- **Call the SDK directly from the route.** Fastest to write, and it welds a vendor's response shape,
  retry semantics and exception types into the use case. Rejected — and note that with the port, the
  fake adapter makes the entire failure contract testable, which is the concrete payoff, not the
  theoretical one.
- **LangChain (or a similar framework) as the abstraction.** Rejected: it is someone else's
  abstraction over a boundary we understand well enough to own in fifty lines, and it would import a
  large dependency tree into the layer we most want to keep legible. Revisit only if multi-step
  agentic flows appear.
- **Multiple providers behind the port from day one.** Rejected as speculative (Constitution §5). The
  port makes the second provider cheap *when there is a reason*; building it now is paying for
  flexibility we cannot yet aim.
- **Recording real API responses as fixtures (VCR-style).** Attractive and worth revisiting for a
  small number of golden-path tests. Not the default, because a recorded cassette silently becomes a
  claim about a model version that no longer exists.

## Consequences

- **The suite never calls the real API.** CI has no `GEMINI_API_KEY`. Prompt quality is therefore
  *not* covered by tests — it is evaluated by hand against a committed corpus of real postings
  (PRD §10 validation 2, `make eval`). Be honest about this: green tests mean the plumbing works.
- The prompt is a first-class artifact — versioned, in one place, reviewed like code. A prompt edit is
  a behaviour change and gets a commit message that says so.
- Latency instrumentation belongs in the adapter: record the call duration and token counts on every
  run. Without it, the 15-second budget cannot be defended and every complaint is anecdote.
- **Never log prompt or completion bodies.** They contain the user's CV (Constitution §8). Log ids,
  durations, token counts, outcome.
- Swapping providers is one adapter and one binding. That claim is only true if nothing outside the
  adapter ever imports the SDK — which import-linter checks for `domain`, and code review must check
  for `application`.

## Amendment: 2026-10-30, from the plan of slice 5.1 (`fit-score`)

Slice 5.1 adds a fit score (ADR-0040). Everything above stands, and two sentences need a reader's note.

- **A second port and a second model, not a second provider.** `FitScorerPort` sits beside `LlmPort`,
  with its own method, because the two say different things in the domain's language. Its adapter,
  `GeminiFitScorer`, uses a cheaper Gemini model configured apart from `gemini_model`, and the tailoring
  model, prompt and behaviour do not change. Constitution §5's *no second LLM provider* holds, so
  *"swapping providers is one adapter and one binding"* now reads **two adapters and two bindings**, and
  it stays true only if nothing outside `infrastructure/llm/` imports the SDK.
- **A failed score is an answer and a ledger figure, not a recorded state.** *"A failed run is a recorded
  state of `TailoringRun`"* stays about `TailoringRun`. A score is not a run: it follows ADR-0013's
  no-row shape, the user is on the socket to be told, and the money is in the ledger (ADR-0041,
  ADR-0014 (e)). *Never an unhandled exception* and *"still working" versus "this failed"* both still
  apply to it.

The rest applies unchanged: a timeout and a bounded retry on every call, no prompt or completion body in
a log, a defined behaviour for each failure, and structured output re-validated on receipt. There, the
parser also refuses a gap that does not quote the posting. The suite still never calls the API, and
score stability is measured by hand, like prompt quality.

## Amendment: 2026-11-10, from the plan of slice `tailoring-preserve-cv-formatting`

The slice keeps a base CV's lines (ADR-0044). Everything above stands, and one more answer that
**parses but is wrong** gets a defined behaviour.

- **A flat tailored CV is refused on receipt.** On 2026-11-10 a production run (prompt v4) succeeded
  with a 3,708-character tailored CV holding no newline at all: one paragraph, charged a credit. Showing
  soft breaks as line breaks (ADR-0015 §2, ADR-0017 §2, as amended) cannot help a document that has no
  breaks. So `parse_tailoring_response` raises `LlmOutputInvalid` with a new closed label,
  **`document_flat`**, when the tailored CV, as `TailoredCv` holds it, contains no `\n`.
- **In the parser, not in `TailoredCv`.** Stored flat runs must still load, and a domain invariant would
  refuse them on every read. The rule is about what this product accepts from the model, which is the
  parser's job, as with the fit score's gap-quoting rule above. It runs **after** both value objects are
  built, so a too-short or invalid document keeps its existing label. The cover letter is not checked.
- **No new mechanism.** `LlmOutputInvalid` is already retryable, so the existing bounded retry runs
  (`llm_max_attempts` is 2: one more call), and a flat last attempt is a failed run, refunded
  (ADR-0042), like any malformed answer. The cost is a retry of about 7 s against the 15 s budget on the
  runs that hit it, accepted because a flat CV charged a credit is worse. The log line carries the label,
  never text.

Why here and not in ADR-0044: that ADR decides what the model is **given**. This decides what is
**accepted back**, which is this ADR's re-validation clause. A tailored CV with one newline is not
flat by this rule; "almost flat" is measured by `make eval` (`is_flat`), not refused.

## Amendment: 2026-12-17, from the plan of slice `posting-company-name`

The slice names each application by its company (ADR-0045). Everything above stands, and the
structured output gains a second kind of field.

- **An optional field never decides the outcome.** The tailoring output gains `company` and
  `job_title`, both nullable and absent from the schema's `required` list. `tailored_cv` and
  `cover_letter` stay required, and only they can produce `LlmOutputInvalid`. A run succeeds or fails on
  its two documents exactly as before.
- **Re-validated on receipt, degraded to `None`.** Each optional value goes through its value object
  (`CompanyName`, `PostingTitle`). A missing key, `null`, a non-string, a blank, an over-long value or a
  control character makes **that** field `None`. Nothing is raised, and nothing is logged: not a label,
  not a value. The documents are checked first, so a good guess beside a bad document is discarded
  with it.
- **The port widens by one parameter and one return field.** `LlmPort.tailor` takes the posting's typed
  company, or `None`, and `TailoredDraft` carries a `PostingGuess`. Both stay in the domain's language;
  no schema, key name or vendor type crosses the port.

"Re-validated on receipt" now has two outcomes: required fields refuse, optional fields degrade. A
future optional field follows this rule, or says in its own ADR why it does not.
