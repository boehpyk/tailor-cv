"""AC-17: the new columns leave with their rows (posting-company-name T15).

`posting_job_posting.company` and `tailoring_run.guessed_*` are columns on rows that already have
deletion paths, so every path needs one assertion that no row carrying the marker survives it, and the
claim needs the opposite one (the marker moves with its rows). These pass on arrival: they guard the
columns against a future path that copies them elsewhere. The guest purge and both erasures
(`erase-account`, `/admin` erase) are asserted in the purge/erasure suites over whole rows; see the
T15 commit body.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tailorcraft.infrastructure.clock import FixedClock
from tailorcraft.infrastructure.settings import Settings
from tests.api.company_support import guess_of, seed_company_entry
from tests.api.me_support import (
    A_PASSWORD,
    DELETE_ACCOUNT_URL,
    count_rows,
    mint_guest,
    new_client,
    register,
    seed_user_and_sign_in,
)

_COMPANY = "Retention Marker Holdings 91b2"
_GUESS_CO = "Retention Guess Co 91b2"
_GUESS_TITLE = "Retention Guess Title 91b2"
_CLAIM = "/api/me/guest-work/claim"


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with new_client(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_redis(clear_redis: None) -> None:
    """The limiters live in Redis, which the rollback never reaches."""


async def _marker_rows(session: AsyncSession) -> tuple[int, int, int]:
    return (
        await count_rows(session, "posting_job_posting", company=_COMPANY),
        await count_rows(session, "tailoring_run", guessed_company=_GUESS_CO),
        await count_rows(session, "tailoring_run", guessed_job_title=_GUESS_TITLE),
    )


async def test_deleting_a_history_entry_takes_the_company_and_the_guesses(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    entry = await seed_company_entry(
        session,
        account.owner,
        clock.now() - timedelta(minutes=10),
        company=_COMPANY,
        guess=guess_of(_GUESS_CO, _GUESS_TITLE),
    )
    assert await _marker_rows(session) == (1, 1, 1)

    deleted = await client.delete(entry.run_url, headers=account.headers)

    assert deleted.status_code == 204, deleted.text
    assert await _marker_rows(session) == (0, 0, 0)


async def test_deleting_the_account_takes_the_company_and_the_guesses(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    await seed_company_entry(
        session,
        account.owner,
        clock.now() - timedelta(minutes=10),
        company=_COMPANY,
        guess=guess_of(_GUESS_CO, _GUESS_TITLE),
    )
    assert await _marker_rows(session) == (1, 1, 1)

    deleted = await client.post(
        DELETE_ACCOUNT_URL,
        json={"password": A_PASSWORD},
        headers={**account.headers, "Origin": settings.public_base_url},
    )

    assert deleted.status_code == 204, deleted.text
    assert await _marker_rows(session) == (0, 0, 0)


async def test_the_claim_moves_the_company_and_the_guesses_to_the_account(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    guest = await mint_guest(client, session)
    await seed_company_entry(
        session,
        guest,
        clock.now() - timedelta(minutes=10),
        company=_COMPANY,
        guess=guess_of(_GUESS_CO, _GUESS_TITLE),
    )
    token, user_id = await seed_user_and_sign_in(client, settings)

    claimed = await client.post(_CLAIM, headers={"Authorization": f"Bearer {token}"})

    assert claimed.status_code == 200, claimed.text
    assert await count_rows(session, "posting_job_posting", company=_COMPANY, user_id=user_id) == 1
    assert (
        await count_rows(session, "tailoring_run", guessed_company=_GUESS_CO, user_id=user_id) == 1
    )
    assert await _marker_rows(session) == (1, 1, 1)
