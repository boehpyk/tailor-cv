"""`PostingGuess`, `TailoredDraft.guess` and `TailoringRun.guess` (TR-11, TR-12, ADR-0045).

Pure: no I/O, no fixtures, no loop. Against the T2 skeleton `mark_succeeded(guess=)` discards the
guess, so the storage test goes red on `PostingGuess(...) != PostingGuess(None, None)`. The empty
and failed-run tests pass on arrival (the absence of a guess is the default).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from tailorcraft.domain.identity.ownership import GuestOwner
from tailorcraft.domain.identity.value_objects import GuestSessionId
from tailorcraft.domain.intake.value_objects import BaseCvId
from tailorcraft.domain.posting.value_objects import CompanyName, JobPostingId, PostingTitle
from tailorcraft.domain.tailoring.tailoring_run import TailoringRun
from tailorcraft.domain.tailoring.value_objects import (
    CoverLetter,
    LlmCallMetrics,
    ModelName,
    PostingGuess,
    PromptVersion,
    TailoredCv,
    TailoredDocuments,
    TailoredDraft,
    TailoringFailureReason,
    TailoringRunId,
)

_REQUESTED_AT = datetime(2026, 9, 10, 10, 0, 0, tzinfo=UTC)  # whole-second, ADR-0007
_STARTED_AT = _REQUESTED_AT + timedelta(seconds=5)
_COMPLETED_AT = _STARTED_AT + timedelta(seconds=20)
_GUESS = PostingGuess(company=CompanyName("Acme Corp"), job_title=PostingTitle("Data Engineer"))
_DOCS = TailoredDocuments(cv=TailoredCv("a" * 400), cover_letter=CoverLetter("a" * 200))
_METRICS = LlmCallMetrics(
    model=ModelName("gemini-2.5-flash"),
    prompt_version=PromptVersion("v1"),
    prompt_tokens=1_200,
    completion_tokens=800,
    duration_ms=4_300,
)


def _running() -> TailoringRun:
    run = TailoringRun.request(
        id=TailoringRunId(value=UUID("0192f0a1-89ab-7cde-8123-456789abcde0")),
        owner=GuestOwner(GuestSessionId(value=UUID("11111111-1111-7111-8111-111111111111"))),
        base_cv_id=BaseCvId(value=UUID("22222222-2222-7222-8222-222222222222")),
        job_posting_id=JobPostingId(value=UUID("33333333-3333-7333-8333-333333333333")),
        requested_at=_REQUESTED_AT,
    )
    run.mark_started(_STARTED_AT)
    return run


def test_posting_guess_defaults_to_empty() -> None:
    guess = PostingGuess()

    assert guess.company is None
    assert guess.job_title is None


def test_tailored_draft_without_a_guess_carries_an_empty_one() -> None:
    assert TailoredDraft(documents=_DOCS, metrics=_METRICS).guess == PostingGuess()


def test_tailored_draft_carries_the_guess_it_was_given() -> None:
    assert TailoredDraft(documents=_DOCS, metrics=_METRICS, guess=_GUESS).guess == _GUESS


def test_a_new_run_has_an_empty_guess() -> None:
    assert _running().guess == PostingGuess()


def test_mark_succeeded_stores_the_guess() -> None:
    run = _running()

    run.mark_succeeded(_DOCS, _METRICS, _COMPLETED_AT, guess=_GUESS)

    assert run.guess == _GUESS


def test_mark_succeeded_stores_a_half_guess() -> None:
    run = _running()
    half = PostingGuess(company=CompanyName("Acme Corp"))

    run.mark_succeeded(_DOCS, _METRICS, _COMPLETED_AT, guess=half)

    assert run.guess == half


def test_mark_succeeded_without_a_guess_leaves_it_empty() -> None:
    run = _running()

    run.mark_succeeded(_DOCS, _METRICS, _COMPLETED_AT)

    assert run.guess == PostingGuess()


def test_mark_failed_from_running_leaves_the_guess_empty() -> None:
    run = _running()

    run.mark_failed(TailoringFailureReason.LLM_ERROR, _COMPLETED_AT)

    assert run.guess == PostingGuess()


def test_abandoning_a_run_leaves_the_guess_empty() -> None:
    run = _running()

    run.mark_failed(TailoringFailureReason.ABANDONED, _COMPLETED_AT)

    assert run.guess == PostingGuess()


def test_revising_the_cv_leaves_the_guess_unchanged() -> None:
    run = _running()
    run.mark_succeeded(_DOCS, _METRICS, _COMPLETED_AT, guess=_GUESS)

    run.revise_cv(
        TailoredCv("b" * 400),
        expected_version=run.version,
        at=_COMPLETED_AT + timedelta(seconds=1),
    )

    assert run.guess == _GUESS


def test_revising_the_cover_letter_leaves_the_guess_unchanged() -> None:
    run = _running()
    run.mark_succeeded(_DOCS, _METRICS, _COMPLETED_AT, guess=_GUESS)

    run.revise_cover_letter(
        CoverLetter("b" * 200),
        expected_version=run.version,
        at=_COMPLETED_AT + timedelta(seconds=1),
    )

    assert run.guess == _GUESS
