"""Slice `posting-company-name` (ADR-0045), test-after: the three new columns round-trip through the
real repositories, and TR-12's CHECK refuses a guess on a row that is not `succeeded`."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tailorcraft.domain.identity.guest_session import GuestSession
from tailorcraft.domain.identity.ownership import GuestOwner
from tailorcraft.domain.intake.value_objects import BaseCvId
from tailorcraft.domain.posting.job_posting import JobPosting
from tailorcraft.domain.posting.value_objects import (
    CompanyName,
    FetchedPosting,
    JobPostingText,
    PostingTitle,
    SourceUrl,
)
from tailorcraft.domain.tailoring.tailoring_run import TailoringRun
from tailorcraft.domain.tailoring.value_objects import (
    CoverLetter,
    LlmCallMetrics,
    ModelName,
    PostingGuess,
    PromptVersion,
    TailoredCv,
    TailoredDocuments,
)
from tailorcraft.infrastructure.clock import FixedClock
from tailorcraft.infrastructure.persistence.database import violated_constraint
from tailorcraft.infrastructure.persistence.mapping.posting.job_posting import (
    job_posting_table,  # noqa: F401  (importing maps the aggregate)
)
from tailorcraft.infrastructure.persistence.mapping.tailoring.tailoring_run import (
    tailoring_run_table,  # noqa: F401
)
from tailorcraft.infrastructure.persistence.repositories.identity.guest_session import (
    SqlAlchemyGuestSessionRepository,
)
from tailorcraft.infrastructure.persistence.repositories.posting.job_posting import (
    SqlAlchemyJobPostingRepository,
)
from tailorcraft.infrastructure.persistence.repositories.tailoring.tailoring_run import (
    SqlAlchemyTailoringRunRepository,
)

_ACME = CompanyName("Acme Corp")
_TITLE = PostingTitle("Data Engineer")


async def _owner(session: AsyncSession, clock: FixedClock) -> GuestOwner:
    repo = SqlAlchemyGuestSessionRepository(session)
    guest = GuestSession.start(
        id=repo.next_identity(), token_hash="c" * 64, at=clock.now(), ttl_hours=24
    )
    await repo.add(guest)
    return GuestOwner(guest.id)


async def _posting(
    session: AsyncSession, clock: FixedClock, owner: GuestOwner, company: CompanyName | None
) -> JobPosting:
    postings = SqlAlchemyJobPostingRepository(session)
    posting = JobPosting.from_pasted_text(
        id=postings.next_identity(),
        owner=owner,
        text=JobPostingText("posting " * 40),
        created_at=clock.now(),
        company=company,
    )
    posting.release_events()
    await postings.add(posting)
    return posting


async def _run(
    session: AsyncSession, clock: FixedClock, *, guess: PostingGuess | None
) -> TailoringRun:
    """A persisted run: `succeeded` carrying `guess`, or `queued` when `guess` is None."""
    owner = await _owner(session, clock)
    posting = await _posting(session, clock, owner, None)
    runs = SqlAlchemyTailoringRunRepository(session)
    run = TailoringRun.request(
        id=runs.next_identity(),
        owner=owner,
        base_cv_id=BaseCvId(value=uuid4()),
        job_posting_id=posting.id,
        requested_at=clock.now(),
    )
    if guess is not None:
        run.mark_started(clock.now())
        run.mark_succeeded(
            TailoredDocuments(cv=TailoredCv("a" * 450), cover_letter=CoverLetter("b" * 250)),
            LlmCallMetrics(
                model=ModelName("gemini-test"),
                prompt_version=PromptVersion("1"),
                prompt_tokens=1,
                completion_tokens=2,
                duration_ms=3,
            ),
            clock.now(),
            guess=guess,
        )
    await runs.add(run)
    return run


# --- posting_job_posting.company ------------------------------------------------------------------


async def test_a_posting_with_a_company_round_trips_it(
    session: AsyncSession, clock: FixedClock
) -> None:
    owner = await _owner(session, clock)
    posting = await _posting(session, clock, owner, _ACME)

    session.expunge_all()
    reloaded = await SqlAlchemyJobPostingRepository(session).get(posting.id)

    assert reloaded.company == _ACME


async def test_a_posting_without_a_company_round_trips_none(
    session: AsyncSession, clock: FixedClock
) -> None:
    owner = await _owner(session, clock)
    posting = await _posting(session, clock, owner, None)

    session.expunge_all()
    reloaded = await SqlAlchemyJobPostingRepository(session).get(posting.id)

    assert reloaded.company is None


async def test_a_fetched_posting_round_trips_its_company_next_to_its_title(
    session: AsyncSession, clock: FixedClock
) -> None:
    owner = await _owner(session, clock)
    postings = SqlAlchemyJobPostingRepository(session)
    posting = JobPosting.from_fetched_url(
        id=postings.next_identity(),
        owner=owner,
        url=SourceUrl("https://jobs.example.com/postings/1"),
        fetched=FetchedPosting(text=JobPostingText("f" * 150), title=_TITLE),
        created_at=clock.now(),
        company=_ACME,
    )
    posting.release_events()
    await postings.add(posting)

    session.expunge_all()
    reloaded = await postings.get(posting.id)

    assert (reloaded.company, reloaded.title) == (_ACME, _TITLE)


# --- tailoring_run.guessed_company / guessed_job_title ---------------------------------------------


@pytest.mark.parametrize(
    "guess",
    [
        pytest.param(PostingGuess(company=_ACME, job_title=_TITLE), id="full"),
        pytest.param(PostingGuess(company=_ACME), id="company-only"),
        pytest.param(PostingGuess(job_title=_TITLE), id="title-only"),
        pytest.param(PostingGuess(), id="none"),
    ],
)
async def test_a_succeeded_run_round_trips_its_guess(
    session: AsyncSession, clock: FixedClock, guess: PostingGuess
) -> None:
    run = await _run(session, clock, guess=guess)

    session.expunge_all()
    reloaded = await SqlAlchemyTailoringRunRepository(session).get(run.id)

    assert reloaded.guess == guess


async def test_a_queued_run_round_trips_an_empty_guess(
    session: AsyncSession, clock: FixedClock
) -> None:
    run = await _run(session, clock, guess=None)

    session.expunge_all()
    reloaded = await SqlAlchemyTailoringRunRepository(session).get(run.id)

    assert reloaded.guess == PostingGuess()


# --- ck_tailoring_run_guesses_only_when_succeeded (TR-12) ------------------------------------------


@pytest.mark.parametrize("column", ["guessed_company", "guessed_job_title"])
async def test_the_database_refuses_a_guess_on_a_run_that_is_not_succeeded(
    session: AsyncSession, clock: FixedClock, column: str
) -> None:
    run = await _run(session, clock, guess=None)
    run_id = run.id.value

    with pytest.raises(IntegrityError) as excinfo:
        await session.execute(
            text(f"UPDATE tailoring_run SET {column} = 'Acme' WHERE id = :i"),  # noqa: S608
            {"i": run_id},
        )

    assert violated_constraint(excinfo.value) == "ck_tailoring_run_guesses_only_when_succeeded"
