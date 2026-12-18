"""Seeds for slice `posting-company-name`'s API tests: a succeeded run over a posting that carries a
typed company and/or a fetched title, with the run's guess. Written through the domain and the real
repositories, **committed**, and snapshotted as plain values (`me_support.Entry`)."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from tailorcraft.domain.identity.ownership import Owner
from tailorcraft.domain.intake.value_objects import BaseCvId
from tailorcraft.domain.posting.job_posting import JobPosting
from tailorcraft.domain.posting.value_objects import (
    CompanyName,
    FetchedPosting,
    JobPostingId,
    JobPostingText,
    PostingTitle,
    SourceUrl,
)
from tailorcraft.domain.tailoring.tailoring_run import TailoringRun
from tailorcraft.domain.tailoring.value_objects import PostingGuess, TailoringRunId
from tailorcraft.infrastructure.persistence.repositories.intake.base_cv import (
    SqlAlchemyBaseCvRepository,
)
from tailorcraft.infrastructure.persistence.repositories.posting.job_posting import (
    SqlAlchemyJobPostingRepository,
)
from tailorcraft.infrastructure.persistence.repositories.tailoring.tailoring_run import (
    SqlAlchemyTailoringRunRepository,
)
from tests.api.me_support import Entry
from tests.integration.owners import a_draft, extracted_cv


def guess_of(company: str | None = None, job_title: str | None = None) -> PostingGuess:
    return PostingGuess(
        company=CompanyName(company) if company else None,
        job_title=PostingTitle(job_title) if job_title else None,
    )


async def seed_posting(
    session: AsyncSession,
    owner: Owner,
    at: datetime,
    *,
    company: str | None = None,
    fetched_title: str | None = None,
) -> JobPosting:
    """A pasted posting, or a fetched one when `fetched_title` is given, with a typed company."""
    postings = SqlAlchemyJobPostingRepository(session)
    typed = CompanyName(company) if company else None
    if fetched_title is None:
        posting = JobPosting.from_pasted_text(
            id=JobPostingId(value=uuid4()),
            owner=owner,
            text=JobPostingText("post " * 40),
            created_at=at,
            company=typed,
        )
    else:
        posting = JobPosting.from_fetched_url(
            id=JobPostingId(value=uuid4()),
            owner=owner,
            url=SourceUrl("https://jobs.example.com/postings/1"),
            fetched=FetchedPosting(
                text=JobPostingText("post " * 40), title=PostingTitle(fetched_title)
            ),
            created_at=at,
            company=typed,
        )
    posting.release_events()
    await postings.add(posting)
    return posting


async def seed_run_on(
    session: AsyncSession,
    owner: Owner,
    posting: JobPosting,
    at: datetime,
    *,
    guess: PostingGuess = PostingGuess(),  # noqa: B008 - frozen
    cv_id: BaseCvId | None = None,
) -> Entry:
    """A succeeded run over `posting` (and over a fresh saved CV unless `cv_id` is given), carrying
    `guess`. Committed."""
    if cv_id is None:
        cv = extracted_cv(owner, at)
        await SqlAlchemyBaseCvRepository(session).add(cv)
        cv_id = cv.id
    run = TailoringRun.request(
        id=TailoringRunId(value=uuid4()),
        owner=owner,
        base_cv_id=cv_id,
        job_posting_id=posting.id,
        requested_at=at,
    )
    run.mark_started(at)
    draft = a_draft()
    run.mark_succeeded(draft.documents, draft.metrics, at, guess=guess)
    run.release_events()
    await SqlAlchemyTailoringRunRepository(session).add(run)
    await session.commit()
    return Entry(
        cv_id=cv_id,
        posting_id=posting.id,
        posting_preview=posting.text.value[:140],
        run_id=run.id,
        run_version=run.version,
        jobs=[],
        run=run,
    )


async def seed_company_entry(
    session: AsyncSession,
    owner: Owner,
    at: datetime,
    *,
    company: str | None = None,
    fetched_title: str | None = None,
    guess: PostingGuess = PostingGuess(),  # noqa: B008 - frozen
) -> Entry:
    posting = await seed_posting(session, owner, at, company=company, fetched_title=fetched_title)
    return await seed_run_on(session, owner, posting, at, guess=guess)
