"""`CaptureJobPosting` and the company the user typed (posting-company-name T8 RED, ADR-0045, J-5).

In-memory fakes, like every other application test of this use case: the real-database round trip of
`posting_job_posting.company` is `persistence/test_company_name_persistence.py`.
"""

from __future__ import annotations

from tailorcraft.application.posting.capture_job_posting import (
    CaptureJobPosting,
    FetchJobPostingCommand,
    PasteJobPostingCommand,
)
from tailorcraft.domain.identity.ownership import GuestOwner
from tailorcraft.domain.posting.value_objects import (
    CompanyName,
    FetchedPosting,
    JobPostingText,
    PostingTitle,
    SourceUrl,
)
from tailorcraft.infrastructure.clock import FixedClock
from tests.integration.fakes import (
    FakeGuestSessionRepository,
    FakeJobPostingFetcher,
    FakeJobPostingRepository,
    FakeUserRepository,
    RecordingEventPublisher,
    create_active_session,
)

_ACME = CompanyName("Acme Corp")
_TEXT = JobPostingText("p" * 150)


async def _rig(
    clock: FixedClock, *, title: PostingTitle | None = None
) -> tuple[CaptureJobPosting, FakeJobPostingRepository, GuestOwner]:
    sessions = FakeGuestSessionRepository()
    session = await create_active_session(sessions, clock)
    postings = FakeJobPostingRepository()
    fetcher = FakeJobPostingFetcher(outcome=FetchedPosting(text=_TEXT, title=title))
    use_case = CaptureJobPosting(
        postings,
        sessions,
        FakeUserRepository(),
        fetcher,
        RecordingEventPublisher(repo=postings),
        clock,
    )
    return use_case, postings, GuestOwner(session.id)


async def test_pasting_with_a_company_stores_it_on_the_posting(clock: FixedClock) -> None:
    use_case, postings, owner = await _rig(clock)

    result = await use_case(PasteJobPostingCommand(owner=owner, text=_TEXT, company=_ACME))

    assert (await postings.get(result.job_posting_id)).company == _ACME


async def test_fetching_with_a_company_stores_it_on_the_posting(clock: FixedClock) -> None:
    use_case, postings, owner = await _rig(clock, title=PostingTitle("Data Engineer"))
    url = SourceUrl("https://jobs.example.com/postings/1234")

    result = await use_case(FetchJobPostingCommand(owner=owner, url=url, company=_ACME))

    stored = await postings.get(result.job_posting_id)
    assert stored.company == _ACME
    assert stored.title == PostingTitle("Data Engineer")


async def test_pasting_without_a_company_stores_none(clock: FixedClock) -> None:
    """Passes on arrival: the absence of a company is the default."""
    use_case, postings, owner = await _rig(clock)

    result = await use_case(PasteJobPostingCommand(owner=owner, text=_TEXT))

    assert (await postings.get(result.job_posting_id)).company is None
