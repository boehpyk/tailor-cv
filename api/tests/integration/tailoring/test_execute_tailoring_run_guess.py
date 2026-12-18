"""`ExecuteTailoringRun` and the posting guess (posting-company-name T8 RED, ADR-0045, TR-12, OQ-2,
F-6 to F-8). In-memory fakes plus `FakeLlm`, like the sibling tests of this use case; the real-database
round trip of the guess columns and their CHECK is `persistence/test_company_name_persistence.py`.
"""

from __future__ import annotations

import dataclasses
from uuid import uuid4

import pytest

from tailorcraft.application.billing.refund_credit_for_run import RefundCreditForRun
from tailorcraft.application.tailoring.execute_tailoring_run import (
    ExecuteTailoringRun,
    ExecuteTailoringRunCommand,
    ExecuteTailoringRunOutcome,
)
from tailorcraft.application.tailoring.record_run_failure import RecordRunFailure
from tailorcraft.domain.identity.ownership import GuestOwner
from tailorcraft.domain.identity.value_objects import GuestSessionId
from tailorcraft.domain.posting.job_posting import JobPosting
from tailorcraft.domain.posting.value_objects import (
    CompanyName,
    JobPostingId,
    JobPostingText,
    PostingTitle,
)
from tailorcraft.domain.tailoring.errors import LlmRateLimited, LlmRefused, LlmTimedOut
from tailorcraft.domain.tailoring.tailoring_run import TailoringRun
from tailorcraft.domain.tailoring.value_objects import (
    PostingGuess,
    TailoredDraft,
    TailoringFailureReason,
    TailoringRunId,
    TailoringRunStatus,
)
from tailorcraft.infrastructure.clock import FixedClock
from tests.integration.fakes import (
    FakeBaseCvRepository,
    FakeCreditAccountRepository,
    FakeJobPostingRepository,
    FakeLlm,
    FakeTailoringRunRepository,
    RecordingDailyCounter,
    RecordingEventPublisher,
)
from tests.integration.owners import a_draft, extracted_cv

_TYPED = CompanyName("Typed Co")
_GUESSED = CompanyName("Guessed Co")
_TITLE = PostingTitle("Data Engineer")
_GUESS = PostingGuess(company=_GUESSED, job_title=_TITLE)


async def _worker(
    clock: FixedClock, llm: FakeLlm, *, typed: CompanyName | None
) -> tuple[ExecuteTailoringRun, FakeTailoringRunRepository, TailoringRun]:
    owner = GuestOwner(GuestSessionId(value=uuid4()))
    cvs = FakeBaseCvRepository()
    cv = extracted_cv(owner, clock.now())
    await cvs.add(cv)
    postings = FakeJobPostingRepository()
    posting = JobPosting.from_pasted_text(
        id=JobPostingId(value=uuid4()),
        owner=owner,
        text=JobPostingText("p" * 150),
        created_at=clock.now(),
        company=typed,
    )
    posting.release_events()
    await postings.add(posting)
    runs = FakeTailoringRunRepository()
    run = TailoringRun.request(
        id=TailoringRunId(value=uuid4()),
        owner=owner,
        base_cv_id=cv.id,
        job_posting_id=posting.id,
        requested_at=clock.now(),
    )
    await runs.add(run)
    events = RecordingEventPublisher()
    use_case = ExecuteTailoringRun(
        runs,
        cvs,
        postings,
        llm,
        events,
        clock,
        record_failure=RecordRunFailure(
            runs, RefundCreditForRun(FakeCreditAccountRepository()), RecordingDailyCounter(), events
        ),
        counters=RecordingDailyCounter(),
    )
    return use_case, runs, run


def _draft(guess: PostingGuess) -> TailoredDraft:
    return dataclasses.replace(a_draft(), guess=guess)


async def test_a_guess_is_stored_on_the_run_when_no_company_was_typed(clock: FixedClock) -> None:
    llm = FakeLlm(_draft(_GUESS))
    use_case, runs, run = await _worker(clock, llm, typed=None)

    outcome = await use_case(ExecuteTailoringRunCommand(tailoring_run_id=run.id))

    assert outcome is ExecuteTailoringRunOutcome.SUCCEEDED
    assert llm.companies == [None]
    assert (await runs.get(run.id)).guess == _GUESS


async def test_a_typed_company_is_passed_to_the_model_and_nothing_is_stored_as_a_guess(
    clock: FixedClock,
) -> None:
    """OQ-2: even though the fake returned a guess, the run stores none."""
    llm = FakeLlm(_draft(_GUESS))
    use_case, runs, run = await _worker(clock, llm, typed=_TYPED)

    outcome = await use_case(ExecuteTailoringRunCommand(tailoring_run_id=run.id))

    assert outcome is ExecuteTailoringRunOutcome.SUCCEEDED
    assert llm.companies == [_TYPED]
    assert (await runs.get(run.id)).guess == PostingGuess()


async def test_an_empty_guess_still_succeeds_and_stores_nothing(clock: FixedClock) -> None:
    llm = FakeLlm(_draft(PostingGuess()))
    use_case, runs, run = await _worker(clock, llm, typed=None)

    outcome = await use_case(ExecuteTailoringRunCommand(tailoring_run_id=run.id))

    stored = await runs.get(run.id)
    assert outcome is ExecuteTailoringRunOutcome.SUCCEEDED
    assert stored.status is TailoringRunStatus.SUCCEEDED
    assert stored.guess == PostingGuess()


async def test_a_half_guess_is_stored_as_given(clock: FixedClock) -> None:
    half = PostingGuess(job_title=_TITLE)
    use_case, runs, run = await _worker(clock, FakeLlm(_draft(half)), typed=None)

    await use_case(ExecuteTailoringRunCommand(tailoring_run_id=run.id))

    assert (await runs.get(run.id)).guess == half


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        pytest.param(LlmTimedOut(), TailoringFailureReason.LLM_TIMED_OUT, id="F-6-timeout"),
        pytest.param(LlmRateLimited(), TailoringFailureReason.LLM_RATE_LIMITED, id="F-7-rate"),
        pytest.param(LlmRefused(), TailoringFailureReason.LLM_REFUSED, id="F-8-refused"),
    ],
)
async def test_a_failed_run_carries_no_guess(
    error: Exception, reason: TailoringFailureReason, clock: FixedClock
) -> None:
    use_case, runs, run = await _worker(clock, FakeLlm(error), typed=None)  # type: ignore[arg-type]

    outcome = await use_case(ExecuteTailoringRunCommand(tailoring_run_id=run.id))

    stored = await runs.get(run.id)
    assert outcome is ExecuteTailoringRunOutcome.FAILED
    assert (stored.status, stored.failure_reason) == (TailoringRunStatus.FAILED, reason)
    assert stored.guess == PostingGuess()


async def test_a_redelivery_after_success_does_not_change_the_guess(clock: FixedClock) -> None:
    llm = FakeLlm(_draft(_GUESS))
    use_case, runs, run = await _worker(clock, llm, typed=None)
    command = ExecuteTailoringRunCommand(tailoring_run_id=run.id)
    await use_case(command)

    again = await use_case(command)

    assert again is ExecuteTailoringRunOutcome.SKIPPED
    assert len(llm.calls) == 1
    assert (await runs.get(run.id)).guess == _GUESS
