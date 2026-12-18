"""AC-16: a company typed at capture and the guesses a model returns reach no log record and no
domain event, across capture, run, board and history (posting-company-name T15 RED).

A planted-marker test, hard from the start: every step asserts its own status and the positive
controls prove the capture is live (the run's guess marker must really show on the history surface,
which is the red part against the T14 skeleton). The absence assertions pass on arrival and are
hardened by the implementation staying quiet. Sentry runs through `test_history_privacy_markers.py`'s capturing-transport harness, with a probe
proving the channel is live.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import AsyncIterator, Sequence
from datetime import timedelta
from uuid import UUID

import pytest
import pytest_asyncio
import sentry_sdk
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tailorcraft.application.billing.refund_credit_for_run import RefundCreditForRun
from tailorcraft.application.tailoring.execute_tailoring_run import (
    ExecuteTailoringRun,
    ExecuteTailoringRunCommand,
    ExecuteTailoringRunOutcome,
)
from tailorcraft.application.tailoring.record_run_failure import RecordRunFailure
from tailorcraft.domain.identity.ownership import Owner
from tailorcraft.domain.posting.value_objects import JobPostingId
from tailorcraft.domain.shared.events import DomainEvent
from tailorcraft.domain.tailoring.value_objects import TailoredDraft
from tailorcraft.infrastructure.api.deps import get_event_publisher
from tailorcraft.infrastructure.clock import FixedClock
from tailorcraft.infrastructure.events.logging_publisher import LoggingEventPublisher
from tailorcraft.infrastructure.persistence.repositories.billing.credit_account import (
    SqlAlchemyCreditAccountRepository,
)
from tailorcraft.infrastructure.persistence.repositories.intake.base_cv import (
    SqlAlchemyBaseCvRepository,
)
from tailorcraft.infrastructure.persistence.repositories.posting.job_posting import (
    SqlAlchemyJobPostingRepository,
)
from tailorcraft.infrastructure.persistence.repositories.tailoring.tailoring_run import (
    SqlAlchemyTailoringRunRepository,
)
from tailorcraft.infrastructure.settings import Settings
from tests.api.company_support import guess_of
from tests.api.me_support import ME_POSTINGS, ME_RUNS, new_client, register
from tests.api.test_history_privacy_markers import sentry_envelopes  # noqa: F401 - fixture
from tests.api.tracking_support import ME_BOARD
from tests.integration.fakes import FakeLlm, RecordingDailyCounter
from tests.integration.owners import a_draft, extracted_cv, queued_run

_TYPED = "Zorblax Typed Industries 7c41e9"
_GUESSED_COMPANY = "Quibble Guessed Holdings 7c41e9"
_GUESSED_TITLE = "Chief Marker Wrangler 7c41e9"
_MARKERS = {"typed": "Zorblax", "guessed company": "Quibble", "guessed title": "Wrangler"}
_PASTE = {"source": "pasted", "text": "We are hiring a platform engineer. " * 8}


class _Tee:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []
        self._inner = LoggingEventPublisher()

    async def publish(self, *events: DomainEvent) -> None:
        self.events.extend(events)
        await self._inner.publish(*events)


def _event_text(events: Sequence[DomainEvent]) -> str:
    return "\n".join(repr(dataclasses.asdict(e)) for e in events)


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with new_client(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_redis(clear_redis: None) -> None:
    """The limiters live in Redis, which the rollback never reaches."""


async def _execute(
    session: AsyncSession,
    owner: Owner,
    posting_id: JobPostingId,
    clock: FixedClock,
    draft: TailoredDraft,
    tee: _Tee,
) -> FakeLlm:
    at = clock.now() - timedelta(minutes=5)
    cv = extracted_cv(owner, at)
    await SqlAlchemyBaseCvRepository(session).add(cv)
    run = queued_run(owner, at, base_cv_id=cv.id, job_posting_id=posting_id)
    runs = SqlAlchemyTailoringRunRepository(session)
    await runs.add(run)
    await session.commit()
    llm = FakeLlm(draft)
    use_case = ExecuteTailoringRun(
        runs,
        SqlAlchemyBaseCvRepository(session),
        SqlAlchemyJobPostingRepository(session),
        llm,
        tee,
        clock,
        record_failure=RecordRunFailure(
            runs,
            RefundCreditForRun(SqlAlchemyCreditAccountRepository(session)),
            RecordingDailyCounter(),
            tee,
        ),
        counters=RecordingDailyCounter(),
    )
    outcome = await use_case(ExecuteTailoringRunCommand(tailoring_run_id=run.id))
    assert outcome is ExecuteTailoringRunOutcome.SUCCEEDED
    await session.commit()
    return llm


async def test_ac16_no_company_or_guess_marker_is_logged_or_published(
    client: AsyncClient,
    app: FastAPI,
    settings: Settings,
    session: AsyncSession,
    clock: FixedClock,
    caplog: pytest.LogCaptureFixture,
    sentry_envelopes: list[str],  # noqa: F811 - the fixture, imported above
) -> None:
    tee = _Tee()
    app.dependency_overrides[get_event_publisher] = lambda: tee
    account = await register(client, settings)
    guess = guess_of(_GUESSED_COMPANY, _GUESSED_TITLE)
    draft = TailoredDraft(documents=a_draft().documents, metrics=a_draft().metrics, guess=guess)

    with caplog.at_level(logging.DEBUG):
        typed = await client.post(
            ME_POSTINGS, json={**_PASTE, "company": _TYPED}, headers=account.headers
        )
        untyped = await client.post(ME_POSTINGS, json=_PASTE, headers=account.headers)
        assert typed.status_code == 201, typed.text
        assert untyped.status_code == 201, untyped.text
        typed_llm = await _execute(
            session, account.owner, JobPostingId(_uuid(typed.json()["id"])), clock, draft, tee
        )
        untyped_llm = await _execute(
            session, account.owner, JobPostingId(_uuid(untyped.json()["id"])), clock, draft, tee
        )
        board = await client.get(ME_BOARD, headers=account.headers)
        history = await client.get(ME_RUNS, headers=account.headers)

    assert board.status_code == 200
    assert history.status_code == 200
    assert [c.value for c in typed_llm.companies if c] == [_TYPED]  # the model sees the typed name
    assert untyped_llm.companies == [None]
    # positive control: the surfaces really carried the markers, so the quiet below means something
    assert _TYPED in history.text
    assert _GUESSED_COMPANY in history.text
    sentry_sdk.capture_message("T15-sentry-probe")
    sentry_sdk.flush()
    sentry_text = "\n".join(sentry_envelopes)
    assert "T15-sentry-probe" in sentry_text, "the Sentry capture is not live"
    logged = "\n".join(r.getMessage() for r in caplog.records)
    published = _event_text(tee.events)
    for what, marker in _MARKERS.items():
        assert marker not in logged, f"the {what} marker reached a log record"
        assert marker not in published, f"the {what} marker reached a domain event"
        assert marker not in sentry_text, f"the {what} marker reached a Sentry envelope"


def _uuid(raw: str) -> UUID:
    return UUID(raw)
