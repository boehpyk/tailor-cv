"""AC-17, the paths the API suite cannot reach: the guest purge and the `erase-account` CLI
(posting-company-name T15). A posting's typed company and a run's guesses are columns on rows these
paths already delete, so each gets one assertion that **no row carrying the marker survives** (the
marker is read back from the tables, not from a count of rows the test itself named).

Rigs are the existing suites' own, imported rather than copied: `test_purge_database.py`'s committing
session and `_Rig`, and `test_erase_account_cli.py`'s `_AccountRig`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tailorcraft.domain.identity.ownership import GuestOwner, Owner, UserOwner
from tailorcraft.domain.intake.value_objects import BaseCvId
from tailorcraft.domain.posting.job_posting import JobPosting
from tailorcraft.domain.posting.value_objects import (
    CompanyName,
    JobPostingId,
    JobPostingText,
    PostingTitle,
)
from tailorcraft.domain.tailoring.tailoring_run import TailoringRun
from tailorcraft.domain.tailoring.value_objects import PostingGuess, TailoringRunId
from tailorcraft.infrastructure.clock import FixedClock
from tailorcraft.infrastructure.persistence.repositories.posting.job_posting import (
    SqlAlchemyJobPostingRepository,
)
from tailorcraft.infrastructure.persistence.repositories.tailoring.tailoring_run import (
    SqlAlchemyTailoringRunRepository,
)
from tailorcraft.infrastructure.retention import erase_account_command
from tailorcraft.infrastructure.settings import Settings
from tests.integration.owners import a_draft
from tests.integration.retention.test_erase_account_cli import (  # noqa: F401 - fixtures
    _AccountRig,
    _assert_test_database,
    _configured_logging,
    account_rig,
    files,
)
from tests.integration.retention.test_purge_database import (  # noqa: F401 - fixtures
    _Rig,
    _run_purge,
    committing_connection,
    committing_session,
    rig,
)

_COMPANY = "Purge Marker Holdings c5d1"
_GUESS_CO = "Purge Guess Co c5d1"
_GUESS_TITLE = "Purge Guess Title c5d1"


async def _seed(session: AsyncSession, owner: Owner, at: datetime) -> None:
    """A posting with a typed company and a succeeded run carrying a guess, committed."""
    postings = SqlAlchemyJobPostingRepository(session)
    posting = JobPosting.from_pasted_text(
        id=JobPostingId(value=uuid4()),
        owner=owner,
        text=JobPostingText("x" * 150),
        created_at=at,
        company=CompanyName(_COMPANY),
    )
    posting.release_events()
    await postings.add(posting)
    run = TailoringRun.request(
        id=TailoringRunId(value=uuid4()),
        owner=owner,
        base_cv_id=BaseCvId(value=uuid4()),
        job_posting_id=posting.id,
        requested_at=at,
    )
    run.mark_started(at)
    draft = a_draft()
    run.mark_succeeded(
        draft.documents,
        draft.metrics,
        at,
        guess=PostingGuess(company=CompanyName(_GUESS_CO), job_title=PostingTitle(_GUESS_TITLE)),
    )
    run.release_events()
    await SqlAlchemyTailoringRunRepository(session).add(run)
    await session.commit()


async def _marker_rows(engine: AsyncEngine) -> tuple[int, int, int]:
    async with engine.connect() as conn:
        counts = []
        for table, column, value in (
            ("posting_job_posting", "company", _COMPANY),
            ("tailoring_run", "guessed_company", _GUESS_CO),
            ("tailoring_run", "guessed_job_title", _GUESS_TITLE),
        ):
            result = await conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE {column} = :v"),  # noqa: S608 - test names
                {"v": value},
            )
            counts.append(int(result.scalar_one()))
    return counts[0], counts[1], counts[2]


async def test_the_guest_purge_removes_a_posting_company_and_a_runs_guesses(
    settings: Settings,
    engine: AsyncEngine,
    rig: _Rig,  # noqa: F811
    clock: FixedClock,
) -> None:
    _assert_test_database(settings)
    guest = await rig.new_guest_session(expires_at=clock.now() - timedelta(hours=1))
    await _seed(rig.session, GuestOwner(guest), clock.now())
    assert await _marker_rows(engine) == (1, 1, 1)

    await _run_purge(rig, batch_limit=10)

    assert await _marker_rows(engine) == (0, 0, 0)


async def test_erase_account_removes_a_posting_company_and_a_runs_guesses(
    settings: Settings,
    engine: AsyncEngine,
    account_rig: _AccountRig,  # noqa: F811
) -> None:
    _assert_test_database(settings)
    seeded = await account_rig.seed_account(
        email=f"company-erase-{uuid4().hex}@example.com", saved_cv_specs=[]
    )
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        await _seed(session, UserOwner(seeded.user_id), datetime.now(UTC).replace(microsecond=0))
    assert await _marker_rows(engine) == (1, 1, 1)

    exit_code = await erase_account_command.erase_account(
        settings, user_id=seeded.user_id, dry_run=False
    )

    assert exit_code == erase_account_command.EXIT_OK
    assert await _marker_rows(engine) == (0, 0, 0)
