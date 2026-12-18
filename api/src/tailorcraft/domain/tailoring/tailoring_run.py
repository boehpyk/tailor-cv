"""The `TailoringRun` aggregate: one attempt to turn a base CV and a job posting into two documents.

Composes `RecordsEvents` (`domain/shared/events.py`) rather than inheriting a shared aggregate base
class, and shares **no** base class with `BaseCv` or `JobPosting` — CLAUDE.md is explicit that two
aggregates with the same shape do not get one. The shape is again similar (an id, an owner session, a
created-at, a status, a failure reason) and the similarity is again the trap: `BaseCv` has one
decision point and a two-way outcome; `JobPosting` cannot exist unless it succeeded; this one is a
four-state machine whose whole behaviour is the table below. No supertype could hold all three, and a
base class would have to guess which set of rules it enforces.

**This is the aggregate the slice exists to demonstrate.** The lesson is not that a run has a status
column — it is that the status is written **only** by three methods that say what happened
(`mark_started`, `mark_succeeded`, `mark_failed`) rather than by a settable field. A settable
`status` makes every caller responsible for the transition table; named transitions make the
aggregate responsible for it, once, where it can be tested exhaustively.

This module was written in two steps (docs/sdlc.md §2): a T4 skeleton of real signatures with
`NotImplementedError` bodies, so that `qa`'s T5 tests failed on their *assertions* rather than on an
`ImportError`, and then this — the T6 GREEN filling in `request` and the three transitions against
those recorded reds. Nothing else moved between the two steps, and nothing in the tests was touched
to get here.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import assert_never

from tailorcraft.domain.identity.ownership import GuestOwner, Owner, UserOwner
from tailorcraft.domain.identity.value_objects import GuestSessionId, UserId
from tailorcraft.domain.intake.value_objects import BaseCvId
from tailorcraft.domain.posting.value_objects import CompanyName, JobPostingId, PostingTitle
from tailorcraft.domain.shared.errors import InvariantViolated
from tailorcraft.domain.shared.events import RecordsEvents
from tailorcraft.domain.tailoring.errors import (
    TailoredDocumentVersionConflict,
    TailoringAlreadyDecided,
    TailoringAlreadyStarted,
    TailoringNotRunning,
    TailoringRunNotEditable,
)
from tailorcraft.domain.tailoring.events import (
    TailoredDocumentRevised,
    TailoringRunFailed,
    TailoringRunRequested,
    TailoringRunStarted,
    TailoringRunSucceeded,
)
from tailorcraft.domain.tailoring.value_objects import (
    CoverLetter,
    LlmCallMetrics,
    ModelName,
    PostingGuess,
    PromptVersion,
    TailoredCv,
    TailoredDocumentKind,
    TailoredDocuments,
    TailoringFailureReason,
    TailoringRunId,
    TailoringRunStatus,
)


# NOT `slots=True`: this aggregate is later mapped by SQLAlchemy's *imperative* mapping
# (`registry.map_imperatively`), which instruments attributes on the instance `__dict__` — a
# `__slots__` class has none, so mapping would fail at wiring time rather than at import time, which
# is a much worse place to discover it. This is a deliberate departure from the value objects one
# module over, which are all `slots=True` because nothing ever maps them directly: a reader who has
# just written `slots=True` on ten value objects in `value_objects.py` and arrives here should find
# the reason rather than "fix" the inconsistency. `BaseCv` and `JobPosting` carry the same comment
# for the same reason, and the duplication is on purpose — a reader lands on one class, not on all
# three. The private-attribute names below are exactly what
# `infrastructure/persistence/mapping/tailoring/tailoring_run.py` will target, so renaming one here
# is a breaking change to that module too (ADR-0007).
class TailoringRun(RecordsEvents):
    """One attempt to tailor a base CV to a job posting: who asked, from which two inputs, where it
    stands, and — once decided — the two documents and what the call cost, or the reason it failed.

    **The legal-transition table.** This is the aggregate's whole behaviour. 1.3's AC-3 tests the
    twelve cells of the first three columns; 1.4's AC-5 and AC-6 test the eight of the last two
    (ADR-0015 §1):

    | From \\ call | `mark_started` | `mark_succeeded` | `mark_failed` | `revise_cv` | `revise_cover_letter` |
    |---|---|---|---|---|---|
    | `queued` | → `running` | `TailoringNotRunning` | → `failed` | `TailoringRunNotEditable` | `TailoringRunNotEditable` |
    | `running` | `TailoringAlreadyStarted` | → `succeeded` | → `failed` | `TailoringRunNotEditable` | `TailoringRunNotEditable` |
    | `succeeded` | `TailoringAlreadyDecided` | `TailoringAlreadyDecided` | `TailoringAlreadyDecided` | → `succeeded`, `version + 1` | → `succeeded`, `version + 1` |
    | `failed` | `TailoringAlreadyDecided` | `TailoringAlreadyDecided` | `TailoringAlreadyDecided` | `TailoringRunNotEditable` | `TailoringRunNotEditable` |

    The two revision columns are the only cells that leave the status where it was: a revision is a
    state change (it bumps `version`, TR-8) that is not a status change. `succeeded` is a terminal
    *outcome* and stays one (TR-3); it is simply the one outcome with something to edit.

    **The one cell a reader will question is `mark_failed` from `queued`, and it is legal on
    purpose.** A run can fail before it ever starts: the row is committed and *then* the task is
    published, so a broker that refuses the publish leaves a committed run that can never run — the
    router records it `failed`/`not_queued` and answers 503 (G-14), because leaving it `queued`
    forever is a run the client polls until it gives up. That failure may not be recorded by first
    pretending the run started: `started_at` means *a worker began a call*, and a `started_at`
    invented to satisfy a state machine is a timestamp that lies to every latency measurement built
    on it.

    `abandoned` is **not** a second example of this cell, although it too is recorded without any
    call failing. It is recorded from `running`, on a run whose `started_at` is real, once
    `is_stale` says no worker can still be on it — by a redelivered task past the stale window
    (G-25), or by the beat sweep that exists because redelivery alone does not bring a lost run back
    (G-25').

    Invariants (technical-plan.md):

    - **TR-1** — A run always has exactly one owner (`GuestOwner` or `UserOwner`, since slice 2.3 —
      ADR-0022; `_assign_owner` is the only writer), one base CV id and one job posting id.
      `request` requires all three; there is no other constructor and no setter. The three ids are
      typed rather than bare `UUID`s precisely because this aggregate holds three of them and
      transposing two would produce a run tailoring the wrong person's CV with no error anywhere.
    - **TR-2** — `status == SUCCEEDED` **iff** `documents is not None`; `status == FAILED` **iff**
      `failure_reason is not None`. Never both, never neither. `mark_succeeded` and `mark_failed` are
      the only writers of either field, and the table above forbids a second decision. Mirrored as
      **two database `CHECK` constraints** (AC-4), because two methods do not bind a hand-written
      `UPDATE` or a `psql` session at 2 a.m.
    - **TR-3** — The outcome is decided **once**. Enforced by the bottom two rows of the table and
      `TailoringAlreadyDecided`. **This is what makes the Celery task idempotent under
      `task_acks_late`** (AC-10, ADR-0014 §6): a redelivered task calls `mark_started` on a run that
      is no longer `queued` and is refused, so no second call to Gemini is ever made, and a
      redelivery that arrives after an outcome cannot overwrite it. Idempotency here is a **domain**
      property, not a flag in a task — which is the reason the task declares no retry and needs no
      "already processed" bookkeeping. Anyone reaching for a retry flag on the task should read this
      row first: a second mechanism would not add safety, it would multiply attempts.
    - **TR-4** — `started_at >= requested_at`, and `completed_at >= started_at` when both are set.
      Guarded in each transition; raises `InvariantViolated` (`domain/shared/errors.py`), the same
      error `BaseCv`'s I-4 raises for the same class of mistake. Time that runs backwards inside one
      row is not a rounding problem; it is a duration that comes out negative in a percentile three
      weeks later, and the aggregate is the cheapest place to refuse it.
    - **TR-5** — A succeeded run has **both** documents. Half a result is a failure. Enforced by
      `TailoredDocuments` requiring both fields, so "succeeded with no cover letter" is
      **unconstructable rather than checked** — `mark_succeeded` takes the pair, never two optionals,
      so there is no branch anywhere that could admit one of them.
    - **TR-6** — The three references and `requested_at` are **immutable after creation**. There is
      no setter, and — the part worth recording — **there is no `retry()` and no `rerun()`**. Their
      absence is a decision, not an omission: "Try again" creates a *new* run, so that what a run
      cost, when it ran, which model wrote it and what it produced stay one immutable fact. A
      `rerun()` would silently overwrite a document the user may already have edited and would make
      the token spend of a run unanswerable. This row exists so that whoever is tempted to add one in
      slice 1.4 finds the reason here instead of an empty space that looks like an oversight.
    - **TR-7** — A succeeded run always carries `LlmCallMetrics`. `mark_succeeded` requires it, as a
      parameter rather than as a check. Without it, ADR-0004's "record duration and token counts on
      every run" is a promise the schema does not keep and Constitution §7's 15-second budget has no
      evidence behind it — a budget you cannot measure is a budget you no longer have.
    - **TR-8** — `version` is 1 at request and **every** state change increments it by exactly one;
      nothing else writes it. Each transition's `+= 1`; no setter; the table-driven walk (AC-4). The
      database default `1` exists for the deploy window and hand-written `INSERT`s only. **This is
      the invariant the concurrency control rests on** (ADR-0015 §3): the mapping declares the
      column as `version_id_col` with `version_id_generator=False`, so SQLAlchemy's `WHERE version
      = :loaded` only *detects* a race the application bumped past — a transition that forgets to
      bump has no concurrency protection at all. That is why every transition carries the same
      one-line comment and why this row has a test rather than a convention.
    - **TR-9** — A revision is legal only from `succeeded` and only against the current version.
      `_guard_revisable` and the explicit compare (AC-5, AC-6). Mirrored by the `CHECK`
      `edited_* IS NULL OR status = 'succeeded'`.
    - **TR-10** — A document's revision and its instant are set together or not at all. Written in
      one statement; mirrored by two `CHECK`s (AC-21).
    - **TR-11** — The draft is never overwritten by a revision. `_tailored_cv` / `_cover_letter` are
      written by `mark_succeeded` only; the revision has its own attributes (`_edited_cv`,
      `_edited_cover_letter`). A test asserts `documents` is unchanged after a `revise_*`.
    - **TR-12** — A guess (`guessed_company` / `guessed_job_title`) is non-null only on a
      `SUCCEEDED` run (ADR-0045). `mark_succeeded` is its only writer, `revise_*` never touches it
      (TR-11's rule extends to it), and the CHECK `guesses_only_when_succeeded` mirrors it.

    **Deliberately not invariants of `TailoringRun`:**

    - The autosave debounce and the per-session save rate limit (slice 1.4). The first is a fact
      about the client; the second spans every save a session makes, which — as with the run cap
      below — no single instance can see. The aggregate accepts every legal revision it is handed,
      however many arrive.
    - The Markdown grammar (ADR-0015 §2). It is a fact about the editor and the bridge, not about
      the text: `TailoredCv` and `CoverLetter` accept any Markdown the model could have written,
      including none, and the user's revision is held to exactly those bounds and no others.
    - The concurrent-modification race. Two processes that each loaded this run at the same
      `version` both pass the compare in `_guard_revisable`, because the aggregate cannot see
      another process. The **repository** reports that race as `TailoringRunConcurrentlyModified`
      (ADR-0015 §3); this class's whole contribution is TR-8's bump, which is what makes the
      database's check able to detect it.

    - The per-session run cap and the "at most one active run per session" rule (G-9, G-10). Both
      span every run a session owns, which is a fact no single instance has access to — reaching for
      either from inside a constructor would mean a repository call in a constructor. They live in
      `RequestTailoringRun` with a comment there saying why, exactly as `TooManyBaseCvs` and
      `TooManyJobPostings` do, and both are **soft**: two concurrent requests may overshoot by one,
      and that is accepted rather than locked.
    - The per-attempt timeout, the retry count, the token budget and the model name. All four are
      configuration read by an adapter, and the domain must not read settings (CLAUDE.md: `os.environ`
      is read in exactly one place). This aggregate has no opinion about how its documents were
      obtained beyond the `ModelName` and `PromptVersion` recorded as *provenance* after the fact.
    - The 15-second budget itself. It is a target measured at the boundary — `make eval`'s p95 of
      `llm_duration_ms` plus the plumbing — not a rule an aggregate could enforce. An aggregate that
      refused a slow-but-successful run would throw away two documents the user already paid for.
    """

    # Class-level annotations only (no assignment): the `__init__` below sets nothing, so this is how
    # `mypy --strict` learns the types of the attributes `request` and the three transitions set
    # directly on the instance and the properties below read back. SQLAlchemy's imperative mapping
    # targets these exact names — twenty-one mapped attributes (sixteen from 1.3, five from 1.4's
    # revision and version), and `_recorded_events` deliberately not among them (it is an in-memory
    # outbox, not a persisted fact).
    _id: TailoringRunId
    # Two attributes, one fact: the owner (ADR-0022 and its amendment (a); slice 2.3 technical plan
    # §1). This contradicts the model on purpose, and the contradiction lives here and nowhere else.
    # The domain's `Owner` is a sum type — `GuestOwner | UserOwner`, exactly one — but a foreign key
    # has exactly one target table, so the database stores a *product* of two nullable ids and
    # restores "exactly one" with a CHECK. These two private fields are that product, mirrored so
    # the imperative mapping can target them. `_assign_owner` is their only writer (a `match` with
    # `assert_never`, so exactly one is set by construction) and `owner` their only reader.
    #
    # `BaseCv` and `JobPosting` carry the same two fields, writer and reader, and **they are written
    # out again here on purpose rather than lifted into a shared base or mixin**: aggregates sharing a
    # shape do not share a rule (CLAUDE.md). What a run's owner decides — the cap (20 per session,
    # 500 per user), how long the row lives, whether its exports are purged — differs by variant
    # and by aggregate, and a base class would have to guess which rules it carries.
    _owner_guest_session_id: GuestSessionId | None
    _owner_user_id: UserId | None
    _base_cv_id: BaseCvId
    _job_posting_id: JobPostingId
    _status: TailoringRunStatus
    _failure_reason: TailoringFailureReason | None
    _tailored_cv: TailoredCv | None
    _cover_letter: CoverLetter | None
    _model_name: ModelName | None
    _prompt_version: PromptVersion | None
    _prompt_tokens: int | None
    _completion_tokens: int | None
    _llm_duration_ms: int | None
    # TR-12 (ADR-0045): what the model read off the posting, written only by `mark_succeeded` and
    # read back through `guess`, assembled on read like `metrics`.
    _guessed_company: CompanyName | None
    _guessed_job_title: PostingTitle | None
    _requested_at: datetime
    _started_at: datetime | None
    _completed_at: datetime | None
    # Slice 1.4 (ADR-0015). `_version` is the optimistic-concurrency counter the mapping declares as
    # `version_id_col` (TR-8); the four below hold the user's revision of each document and the
    # instant it was made, beside — never over — the model's draft in `_tailored_cv` and
    # `_cover_letter` (TR-11).
    _version: int
    _edited_cv: TailoredCv | None
    _edited_cover_letter: CoverLetter | None
    _cv_edited_at: datetime | None
    _cover_letter_edited_at: datetime | None

    def __init__(self) -> None:
        """Takes nothing and does nothing. Build a `TailoringRun` with `request`.

        **An empty constructor looks like something to delete, so here is why it must stay.** The
        obvious design defines no `__init__` at all and relies on `object.__init__` rejecting keyword
        arguments — that absence would be the entire mechanism behind "`request` is the only
        constructor", which TR-1, TR-2 and TR-6 all rest on.

        The absence stops working the moment the class is mapped, which this one will be at T19.
        `registry.map_imperatively` installs a default constructor on a mapped class *that does not
        define one*, and that constructor accepts the **mapped attribute names**. So with the mapping
        registered and no `__init__` here, this would be perfectly legal:

            TailoringRun(_status=TailoringRunStatus.SUCCEEDED)

        — a second way to build one, setting the status directly and holding no documents, which is
        precisely the state TR-2 exists to make unrepresentable. It would also skip `request`
        entirely, leaving a run with no owner session and no inputs. The identical hole was caught in
        `JobPosting` the hour its mapping was registered, by a test whose docstring had already named
        SQLAlchemy as a way someone might dismantle the rule quietly; `domain/posting/job_posting.py`
        carries the full account. AC-5 tests both halves of it here.

        Defining a **no-argument** `__init__` restores the guarantee exactly, and is the smallest
        thing that does. `map_imperatively` leaves a user-defined constructor alone, so the mapper's
        kwargs-accepting one is never installed, and any argument — public property name or private
        mapped name — is now a `TypeError` from Python's own signature check. The body stays empty
        because there is genuinely nothing to initialise: `request` assigns all twenty-one attributes
        itself, and `RecordsEvents.record` creates its buffer lazily.

        Three things this deliberately does **not** do, each rejected for a reason:

        - It does not `raise`. A raising `__init__` would also break `request`, because a mapped
          class must be instantiated through `cls()` — SQLAlchemy's instrumentation wraps `__init__`
          and that wrapper is what attaches `_sa_instance_state`. Bypassing it with
          `cls.__new__(cls)` produces `AttributeError: 'NoneType' object has no attribute 'set'` on
          the first attribute assignment. Verified in 1.2, not guessed.
        - It does not take a private sentinel to distinguish "called by `request`" from "called by a
          stranger". That would work, and it would be persistence leaking into the domain: a
          parameter existing solely to defeat a constructor that an ORM installs.
        - It does not make this class the only line of defence. `tailoring_run` carries three CHECK
          constraints enforcing TR-2 and the completed-at rule, so even a malformed in-memory
          instance cannot be stored (AC-4). Two independent mechanisms, which is what TR-2 deserves.
        """

    # SQLAlchemy's imperative mapping does not need a constructor at all: it rehydrates a mapped
    # instance through `__new__`, instrumenting `__dict__` directly, and never calls `__init__` on
    # the load path (ADR-0007). The constructor above is for *application* code only.

    @classmethod
    def request(
        cls,
        *,
        id: TailoringRunId,
        owner: Owner,
        base_cv_id: BaseCvId,
        job_posting_id: JobPostingId,
        requested_at: datetime,
    ) -> TailoringRun:
        """The only constructor. Sets `status = QUEUED`, every optional attribute to `None`, and
        records exactly one `TailoringRunRequested`.

        Keyword-only, because four of its five parameters are ids and three of those four are UUIDs
        of different things. The typed value objects already make a transposition a `mypy` error;
        keyword-only makes the call site say which is which to a human reading a diff, which is the
        other half of the same defence.

        Named `request` rather than `create` or `start`: the ubiquitous language for what happens at
        this moment is that a visitor *requested* a run. Nothing has started — a worker starts it,
        later, with `mark_started` — and calling this `start` would make `started_at` and the
        `RUNNING` status mean two different things in two places.

        There is no validation here and the absence is deliberate rather than an omission: every
        invariant available at this moment is structural. TR-1 is the signature (all three references
        required, no defaults); TR-6 is the absence of a setter; TR-2 and TR-5 have nothing to say
        about a run with no outcome; TR-4's comparisons need a second timestamp that does not exist
        yet. `requested_at` is not compared against anything because there is nothing to compare it
        with — a run's own request time is the origin of its timeline. This constructor takes no bare
        primitive, so there is no `size_bytes > 0`-shaped check for it to grow (`BaseCv.upload` needs
        one because `int` has no rules of its own).
        """
        run = cls()
        run._id = id
        run._assign_owner(owner)
        run._base_cv_id = base_cv_id
        run._job_posting_id = job_posting_id
        run._status = TailoringRunStatus.QUEUED
        run._failure_reason = None
        run._tailored_cv = None
        run._cover_letter = None
        run._model_name = None
        run._prompt_version = None
        run._prompt_tokens = None
        run._completion_tokens = None
        run._llm_duration_ms = None
        run._guessed_company = None
        run._guessed_job_title = None
        run._requested_at = requested_at
        run._started_at = None
        run._completed_at = None
        # TR-8: `version` is 1 at request; every transition after this bumps it by exactly one.
        run._version = 1
        run._edited_cv = None
        run._edited_cover_letter = None
        run._cv_edited_at = None
        run._cover_letter_edited_at = None

        run.record(
            TailoringRunRequested(
                tailoring_run_id=id,
                owner=owner,
                base_cv_id=base_cv_id,
                job_posting_id=job_posting_id,
                occurred_at=requested_at,
            )
        )
        return run

    def _guard_outcome_not_yet_decided(self) -> None:
        """The bottom two rows of the transition table, written once rather than three times: from
        `SUCCEEDED` or `FAILED`, every one of the three transitions raises `TailoringAlreadyDecided`
        (TR-3). Two copies of an invariant is one copy that gets fixed and one that does not, which
        is the same call `BaseCv._guard_extraction_not_yet_decided` makes.

        Deliberately checked *before* each method's own status rule, so that a redelivered task
        calling `mark_started` on a run that already succeeded is told the outcome is decided rather
        than that the run is merely already started — the first is the fact the caller needs.
        """
        if self._status in (TailoringRunStatus.SUCCEEDED, TailoringRunStatus.FAILED):
            raise TailoringAlreadyDecided(
                f"the outcome of {self._id!r} was already decided as {self._status!r}"
            )

    def _guard_completed_at(self, at: datetime) -> None:
        """TR-4's second half, shared by `mark_succeeded` and `mark_failed`: an outcome may not be
        recorded as happening before the run started, or — when the run never started — before it
        was requested.

        The `None` branch is reachable only from `mark_failed`, because `mark_succeeded` is legal
        only from `RUNNING` and `RUNNING` always carries a `started_at`. It is written as a fallback
        rather than as an assertion precisely so that the one caller that *can* be in that state gets
        the honest floor instead of no check at all: a `not_queued` or `abandoned` failure recorded
        before its own run was requested is the same negative duration TR-4 exists to refuse.
        """
        floor = self._requested_at if self._started_at is None else self._started_at
        if at < floor:
            raise InvariantViolated(
                "completed_at must be >= started_at, or >= requested_at when the run never "
                "started (TR-4)"
            )

    def mark_started(self, at: datetime) -> None:
        """Record that a worker picked the run up and is about to call the model: sets
        `status = RUNNING`, `started_at = at`, and records `TailoringRunStarted`.

        Legal **only** from `QUEUED`. Raises `TailoringAlreadyStarted` from `RUNNING` and
        `TailoringAlreadyDecided` from either terminal status, and `InvariantViolated` if
        `at < requested_at` (TR-4).

        The refusal from `RUNNING` is not a defence against a caller bug. It is the redelivery case
        (TR-3): a message that the broker restores after its worker's *main* process was lost
        (`visibility_timeout`) finds its own run already started. A task that raises, or whose pool
        child dies, is acked and never comes back; the stale-run sweep records that run (G-25').
        Refusing here stops a second paid call for one button press when the redelivery is
        **sequential** (AC-10). It does not stop two deliveries in flight at the same time, because
        both read `queued` (ADR-0014's amendment).
        """
        self._guard_outcome_not_yet_decided()
        if self._status is TailoringRunStatus.RUNNING:
            raise TailoringAlreadyStarted(f"{self._id!r} is already running")
        if at < self._requested_at:
            raise InvariantViolated("started_at must be >= requested_at (TR-4)")

        self._status = TailoringRunStatus.RUNNING
        self._started_at = at
        # TR-8: with the generator off, the row's version check only detects a race this bump moved
        # past — a transition that forgets this line has no concurrency protection (ADR-0015 §3).
        self._version += 1

        self.record(TailoringRunStarted(tailoring_run_id=self._id, occurred_at=at))

    def mark_succeeded(
        self,
        documents: TailoredDocuments,
        metrics: LlmCallMetrics,
        at: datetime,
        *,
        guess: PostingGuess = PostingGuess(),  # noqa: B008 - frozen, hashable: never shared mutably
    ) -> None:
        """Record that the call returned two usable documents: sets `status = SUCCEEDED`, writes the
        two documents and the five metric values through to their private scalars, sets
        `completed_at = at`, and records `TailoringRunSucceeded`.

        Legal **only** from `RUNNING`. Raises `TailoringNotRunning` from `QUEUED` — there is no path
        from "queued" straight to two documents, because documents come from a call and a call is
        what `RUNNING` records — `TailoringAlreadyDecided` from either terminal status, and
        `InvariantViolated` if `at < started_at` (TR-4).

        Both parameters are required and neither is optional, which is how TR-5 and TR-7 are enforced
        as *signatures* rather than as checks: a caller with only a CV, or with two documents and no
        metrics, has nothing to pass.

        The event it records carries the metrics and the two character counts and **not** the
        documents (AC-22) — see `domain/tailoring/events.py` for why an event's field set is a log
        field set.
        """
        self._guard_outcome_not_yet_decided()
        if self._status is not TailoringRunStatus.RUNNING:
            raise TailoringNotRunning(f"{self._id!r} is {self._status!r}, not running")
        self._guard_completed_at(at)

        # Written through to the seven scalars rather than stored as the two composites: ADR-0007
        # maps value objects one per column, so `documents` and `metrics` are assembled on read (see
        # those two properties for the full reasoning behind the asymmetry, OQ-5).
        self._tailored_cv = documents.cv
        self._cover_letter = documents.cover_letter
        self._model_name = metrics.model
        self._prompt_version = metrics.prompt_version
        self._prompt_tokens = metrics.prompt_tokens
        self._completion_tokens = metrics.completion_tokens
        self._llm_duration_ms = metrics.duration_ms
        # TR-12: the only writer of the guess, so a guess exists only on a succeeded run.
        self._guessed_company = guess.company
        self._guessed_job_title = guess.job_title
        self._status = TailoringRunStatus.SUCCEEDED
        self._completed_at = at
        # TR-8: with the generator off, the row's version check only detects a race this bump moved
        # past — a transition that forgets this line has no concurrency protection (ADR-0015 §3).
        self._version += 1

        self.record(
            TailoringRunSucceeded(
                tailoring_run_id=self._id,
                model=metrics.model,
                prompt_version=metrics.prompt_version,
                prompt_tokens=metrics.prompt_tokens,
                completion_tokens=metrics.completion_tokens,
                duration_ms=metrics.duration_ms,
                cv_character_count=documents.cv.character_count,
                cover_letter_character_count=documents.cover_letter.character_count,
                occurred_at=at,
            )
        )

    def mark_failed(self, reason: TailoringFailureReason, at: datetime) -> None:
        """Record that the run ended without documents: sets `status = FAILED`,
        `failure_reason = reason`, `completed_at = at`, and records `TailoringRunFailed`.

        Legal from **`QUEUED` as well as `RUNNING`** — see the class docstring for how a run fails
        before it starts (a refused enqueue, G-14), why that may not be recorded by pretending it
        started, and why `abandoned` belongs to the `RUNNING` cell instead. Raises `TailoringAlreadyDecided` from either
        terminal status, and `InvariantViolated` if `at < started_at` when `started_at` is set, or
        `at < requested_at` when it is not (TR-4).

        The five metric attributes stay `None` here, on every path. On most failures there is no
        successful call to describe, and a partially-filled metrics row would be worse than an absent
        one: it would show up in a token-spend total as a real number that nothing was paid for.

        This is the ADR-0004 shape and the deliberate contrast with `CaptureJobPosting`: a failed run
        is a **recorded state of the aggregate**, never an exception that escapes to a 500 with
        nothing on disk. `ExecuteTailoringRun` catches `TailoringFailed` and calls this; an
        application test asserts the recording rather than the propagation, so "fixing" it into a
        propagating error turns a test red.
        """
        self._guard_outcome_not_yet_decided()
        self._guard_completed_at(at)

        # No status check beyond the terminal guard above, and the absence is the `queued` cell of
        # the table: both non-terminal statuses may fail. `_started_at` is left exactly as it is —
        # `None` on the `queued` path — because a `started_at` invented to satisfy a state machine is
        # a timestamp that lies to every latency measurement built on it. The five metric scalars
        # stay `None` on every path for the reason in the docstring above.
        self._status = TailoringRunStatus.FAILED
        self._failure_reason = reason
        self._completed_at = at
        # TR-8: with the generator off, the row's version check only detects a race this bump moved
        # past — a transition that forgets this line has no concurrency protection (ADR-0015 §3).
        self._version += 1

        self.record(TailoringRunFailed(tailoring_run_id=self._id, reason=reason, occurred_at=at))

    # Slice 1.4's two transitions (ADR-0015 §1): the user revises one of a succeeded run's two
    # documents. Written in two steps like the three above: a T1 skeleton of real signatures with
    # `NotImplementedError` bodies, so that `qa`'s T2 tests failed on their assertions and not on an
    # `ImportError`, and then T3 GREEN — these bodies — against those recorded reds. Nothing in the
    # tests was touched to get here.

    def _guard_revisable(self, expected_version: int, at: datetime) -> None:
        """The three checks both revisions share, in the one order that matters, written once
        rather than twice (the same call `_guard_outcome_not_yet_decided` makes for TR-3):

        1. **Editable** — `status is SUCCEEDED`, else `TailoringRunNotEditable(status)` (TR-9).
           Checked **before** the version, so a client that is both stale and wrong about the
           status learns the more fundamental fact: a version conflict on a run that is not even
           editable would send it off to re-fetch and retry an edit that can never be accepted.
        2. **Version** — `expected_version == version`, else `TailoredDocumentVersionConflict`
           carrying both numbers (TR-9, AC-6). Either direction of mismatch is a conflict: a client
           *ahead* of the run is as wrong about what it was shown as one behind it.
        3. **Instant** — `at >= completed_at`, else `InvariantViolated` (TR-4, extended to the
           revision instants). A revision recorded before the run that produced its draft completed
           is the same backwards timeline TR-4 refuses for `started_at` and `completed_at`.

        `completed_at` cannot be `None` while the status is `SUCCEEDED` — `mark_succeeded` writes
        both in one breath — but the type cannot say so, and a hand-written `UPDATE` can make it
        true. The fold lands on the refusing side, as `is_stale`'s does: a run that claims to have
        succeeded and cannot say when has no floor to measure a revision against, and refusing the
        edit is cheaper than recording an instant nothing can be compared with.

        Only step 1 is a status rule; the other two would hold a stale or backwards call on any
        status. They live together because a revision that passes one and fails another must leave
        the run exactly as it found it (AC-5, AC-6), which is easiest to guarantee when every check
        runs before any write.
        """
        if self._status is not TailoringRunStatus.SUCCEEDED:
            raise TailoringRunNotEditable(self._status)
        if expected_version != self._version:
            raise TailoredDocumentVersionConflict(expected_version, self._version)
        if self._completed_at is None or at < self._completed_at:
            raise InvariantViolated("a revision instant must be >= completed_at (TR-4)")

    def revise_cv(self, cv: TailoredCv, *, expected_version: int, at: datetime) -> None:
        """Replace the current CV with the user's revision: writes `_edited_cv` and `_cv_edited_at`
        together (TR-10), bumps `version` (TR-8), and records `TailoredDocumentRevised(kind=CV)`.

        Legal **only** from `SUCCEEDED` (TR-9), and only when `expected_version` is the version the
        client was shown — `_guard_revisable` holds the three checks and their order. Takes a
        `TailoredCv` and not a `str`, and the type is the whole point of the two-method shape: the
        signature refuses a letter where a CV was meant, and this method constructs nothing — the
        value object arrives already valid from the boundary, held to the same bounds as the model's
        draft (ADR-0015 §2).

        **A revision whose content equals the current document is still a revision**: it bumps the
        version and sets the instant like any other. The honest client never sends one (dirty
        tracking, AC-29), but the aggregate does not get to assume the caller is honest, and
        treating "same text" as a no-op would make the version check lie about what the client was
        shown — a second tab that read the un-bumped number would then overwrite an edit the first
        tab believed it had saved.

        The draft in `_tailored_cv` is untouched, on this path and every other (TR-11): the
        revision has its own attribute, and `documents` keeps answering with what the model wrote.
        """
        self._guard_revisable(expected_version, at)

        # TR-10: the revision and its instant, in one place, after every guard has passed.
        self._edited_cv = cv
        self._cv_edited_at = at
        # TR-8: with the generator off, the row's version check only detects a race this bump moved
        # past — a transition that forgets this line has no concurrency protection (ADR-0015 §3).
        self._version += 1

        self.record(
            TailoredDocumentRevised(
                tailoring_run_id=self._id,
                kind=TailoredDocumentKind.CV,
                version=self._version,
                character_count=cv.character_count,
                occurred_at=at,
            )
        )

    def revise_cover_letter(
        self, letter: CoverLetter, *, expected_version: int, at: datetime
    ) -> None:
        """Replace the current cover letter with the user's revision: writes `_edited_cover_letter`
        and `_cover_letter_edited_at` together (TR-10), bumps `version` (TR-8), and records
        `TailoredDocumentRevised(kind=COVER_LETTER)`.

        Legal **only** from `SUCCEEDED` (TR-9), and only when `expected_version` is the version the
        client was shown. See `revise_cv` for why there are two methods rather than one
        `revise(kind, text)`, and for why a same-content revision still bumps the version.
        """
        self._guard_revisable(expected_version, at)

        # TR-10: the revision and its instant, in one place, after every guard has passed.
        self._edited_cover_letter = letter
        self._cover_letter_edited_at = at
        # TR-8: with the generator off, the row's version check only detects a race this bump moved
        # past — a transition that forgets this line has no concurrency protection (ADR-0015 §3).
        self._version += 1

        self.record(
            TailoredDocumentRevised(
                tailoring_run_id=self._id,
                kind=TailoredDocumentKind.COVER_LETTER,
                version=self._version,
                character_count=letter.character_count,
                occurred_at=at,
            )
        )

    def is_stale(self, now: datetime, stale_after: timedelta) -> bool:
        """Whether this run claims to be `RUNNING` but no worker can still be working on it — a
        pure query that changes nothing and records no event.

        **This is the one home for the staleness rule.** Two callers ask it and neither holds a copy:
        `ExecuteTailoringRun` step 3, when a redelivered task finds its run already `RUNNING`, and
        `AbandonStaleTailoringRuns`, the beat sweep that exists because redelivery alone does not
        bring a lost run back (G-25'). They do different things with the answer — the worker returns
        `SKIPPED` on a `False`, the sweep counts it — which is why this is a query and not an
        `abandon_if_stale` command: the part they share is the judgement, not what follows it.

        The rule, cell by cell:

        - `QUEUED` → `False`. A queued run has no worker to have lost. How long it waits for one is
          the broker's concern, and abandoning it here would fail a run that is merely behind a
          backlog.
        - `SUCCEEDED` / `FAILED` → `False`. Decided once (TR-3); a decided run is not stale, it is
          over.
        - `RUNNING` → `True` when `started_at is None`, or when `now - started_at > stale_after`.

        **Strict `>`.** A run exactly `stale_after` old is still fresh; it goes stale the second
        after. The clock is whole-second by contract (`domain/shared/clock.py`), so that edge is a
        single, testable instant rather than a race.

        **The `None` fold, and why it lands on the stale side.** `started_at` cannot be `None` while
        the status is `RUNNING` — `mark_started` writes both in one breath and nothing else writes
        either — but the type cannot say so, and a hand-written `UPDATE` can make it true. A run that
        claims to be running and cannot say since when is precisely "nobody is coming back for it".
        Folding it to fresh instead would leave it `RUNNING` for ever, which is the one outcome this
        rule exists to prevent. The repository's stale-run query expresses the same fold as
        `started_at IS NULL`.

        `now` is an argument because the domain has no clock, exactly as `at` is for the three
        transitions. `stale_after` is an argument rather than a constant because it is configuration
        (`tailoring_stale_after_seconds`), and the domain does not read settings — see "Deliberately
        not invariants" above. Its one hard constraint lives outside this method, where it can be
        seen: the window must sit above the task's hard time limit, so that a call still in flight
        can never be judged stale (G-36). This method cannot know that limit and does not pretend to.
        """
        if self._status is not TailoringRunStatus.RUNNING:
            return False
        # The fold, on the stale side for the reason in the docstring above.
        if self._started_at is None:
            return True
        return now - self._started_at > stale_after

    def is_lost_in_queue(self, now: datetime, after: timedelta) -> bool:
        """Whether this run is still `QUEUED` so long after it was requested that no delivery is coming
        (slice 5.2, plan §0.5): a pure query, no event. `is_stale`'s twin for the other live status.

        - `QUEUED` → `True` when `now - requested_at > after`. **Strict `>`**, like `is_stale`: a run
          exactly `after` old is still waiting.
        - `RUNNING`, `SUCCEEDED`, `FAILED` → `False`. A running run is `is_stale`'s question, and a
          decided one is over (TR-3).

        `after` is configuration (`tailoring_queued_lost_after_seconds`), held above the broker's
        visibility timeout at startup so a redelivery always gets its chance first.
        """
        return self._status is TailoringRunStatus.QUEUED and now - self._requested_at > after

    @property
    def id(self) -> TailoringRunId:
        return self._id

    def _assign_owner(self, owner: Owner) -> None:
        """The only writer of the two owner attributes (TR-1): exactly one is set, by construction."""
        match owner:
            case GuestOwner(guest_session_id=guest_session_id):
                self._owner_guest_session_id = guest_session_id
                self._owner_user_id = None
            case UserOwner(user_id=user_id):
                self._owner_guest_session_id = None
                self._owner_user_id = user_id
            case _:
                assert_never(owner)

    @property
    def owner(self) -> Owner:
        """Rebuilds the variant from the two private attributes (ADR-0022 §3).

        The product type has four states and the sum type two; the other two (both set, neither
        set) cannot come from `_assign_owner` and are refused by the database's CHECK, so reaching
        the last arm means a row was written around both locks — loud, never a guess at a variant.
        """
        match (self._owner_guest_session_id, self._owner_user_id):
            case (GuestSessionId() as guest_session_id, None):
                return GuestOwner(guest_session_id)
            case (None, UserId() as user_id):
                return UserOwner(user_id)
            case _:
                raise InvariantViolated(f"{self._id!r} must have exactly one owner (TR-1)")

    @property
    def base_cv_id(self) -> BaseCvId:
        return self._base_cv_id

    @property
    def job_posting_id(self) -> JobPostingId:
        return self._job_posting_id

    @property
    def status(self) -> TailoringRunStatus:
        return self._status

    @property
    def failure_reason(self) -> TailoringFailureReason | None:
        return self._failure_reason

    @property
    def version(self) -> int:
        """The optimistic-concurrency counter: 1 at request, plus one per state change (TR-8).

        Read by the response schema so the client can send it back as `expected_version`, and by
        the mapping as `version_id_col`. There is no setter; nothing outside the transitions writes
        it.
        """
        return self._version

    @property
    def documents(self) -> TailoredDocuments | None:
        """The pair the model produced, assembled from the two private scalars — `None` until the run
        succeeds.

        **This is the draft, and it stays the draft after the user edits (TR-11).** Since slice 1.4
        there are two pairs on a succeeded run, and this property keeps its 1.3 meaning — what the
        model wrote — because `mark_succeeded`, the four 1.3 events and `make eval` all speak about
        what the model produced, and an eval that measured the user's edits would be measuring the
        wrong author. What the user currently sees is `current_documents`, the next property down;
        the response schema serializes that one and 1.5 exports it. A reader tempted to rename
        either should find the two docstrings pointing at each other.

        **This property assembles rather than returns, and so does `metrics`. That is the one
        asymmetry in this aggregate and it is deliberate (OQ-5).** SQLAlchemy's obvious answer for a
        multi-column value object is `composite()`, and ADR-0007 forbids it: value objects map
        through `TypeDecorator`s, one per column. So `TailoredDocuments` is **not a mapped attribute
        at all**. The storage is seven scalars — two documents here, five metrics next door — the
        mapping (T19) targets those seven private names, and the domain still deals in two composite
        value objects because these two properties put them back together on read and
        `mark_succeeded` writes through to the scalars.

        The rejected alternative was to expose the seven optional value objects on the aggregate
        directly and drop the composites. It costs more than it saves: TR-5 becomes a two-part
        invariant and TR-7 a five-part one — each of them a rule that has to be re-checked rather
        than made unconstructable — and **every read site becomes a multi-part narrowing**
        (`if run.tailored_cv is not None and run.cover_letter is not None`) where today it is one
        `if run.documents is not None`. Seven optionals is also seven chances to set six of them.

        A reader arriving from the mapping module will see seven columns and one property and may
        want to tidy it into a composite; the seam is documented in both places for that reason.
        """
        if self._tailored_cv is None or self._cover_letter is None:
            return None
        return TailoredDocuments(cv=self._tailored_cv, cover_letter=self._cover_letter)

    @property
    def current_documents(self) -> TailoredDocuments | None:
        """Each document's revision if it has one, else its draft; `None` until succeeded.

        This is the pair the response schema serializes and the one 1.5 exports. `documents`, one
        property up, keeps its 1.3 meaning — the model's draft, never overwritten (TR-11) — because
        `mark_succeeded`, the events and the eval all speak about what the model produced.

        Assembled per document rather than per pair: a run with one revision serves that revision
        beside the other document's draft, so the two choices below are independent. Like
        `documents`, this is assembled on read and is not a mapped attribute (OQ-5, ADR-0007) — the
        mapping targets `_edited_cv` and `_edited_cover_letter` as two more nullable scalars.
        """
        draft = self.documents
        if draft is None:
            return None
        return TailoredDocuments(
            cv=draft.cv if self._edited_cv is None else self._edited_cv,
            cover_letter=(
                draft.cover_letter
                if self._edited_cover_letter is None
                else self._edited_cover_letter
            ),
        )

    @property
    def guess(self) -> PostingGuess:
        """What the model read off the posting, assembled from the two private attributes. Empty
        unless the run succeeded and the model guessed (TR-12, ADR-0045)."""
        return PostingGuess(company=self._guessed_company, job_title=self._guessed_job_title)

    @property
    def metrics(self) -> LlmCallMetrics | None:
        """What the call cost, assembled from the five private scalars — `None` until the run
        succeeds. See `documents` for why this is assembled rather than mapped (OQ-5, ADR-0007).

        All five are written together by `mark_succeeded` and are `NULL` together on every other
        path, so the `None` check below is a narrowing for `mypy` rather than a real branch: TR-7
        guarantees that a succeeded run has all five. It is written as an all-or-nothing test anyway,
        because the alternative — asserting the invariant with five `assert` statements — would trade
        a `None` return for an `AssertionError` in a read path, and a read path is the worst place to
        discover that a hand-written `UPDATE` broke a rule.
        """
        if (
            self._model_name is None
            or self._prompt_version is None
            or self._prompt_tokens is None
            or self._completion_tokens is None
            or self._llm_duration_ms is None
        ):
            return None
        return LlmCallMetrics(
            model=self._model_name,
            prompt_version=self._prompt_version,
            prompt_tokens=self._prompt_tokens,
            completion_tokens=self._completion_tokens,
            duration_ms=self._llm_duration_ms,
        )

    @property
    def requested_at(self) -> datetime:
        return self._requested_at

    @property
    def started_at(self) -> datetime | None:
        return self._started_at

    @property
    def completed_at(self) -> datetime | None:
        return self._completed_at

    # The two revision instants, read by the response schema as `tailored_cv_edited_at` and
    # `cover_letter_edited_at` (AC-10, AC-11). `None` until that document is revised; set only by
    # its `revise_*`, together with the revision itself (TR-10), so "edited at X" and "edited" are
    # never two different facts.

    @property
    def cv_edited_at(self) -> datetime | None:
        return self._cv_edited_at

    @property
    def cover_letter_edited_at(self) -> datetime | None:
        return self._cover_letter_edited_at
