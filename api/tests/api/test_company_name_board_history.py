"""`company` and `job_title` on the board and the history (posting-company-name T15 RED; AC-11, AC-13,
AC-14, AC-15). Rows are seeded through the domain and the real repositories (`company_support.py`).

`company = COALESCE(typed company, this run's guessed company)` and
`job_title = COALESCE(this run's guessed title, the posting's fetched title)`. Against the T14
skeleton both are always `null`, so every row asserting a value is red on `None == ...`. The rows
asserting `null` for a run with nothing to show (a pasted posting, no guess) pass on arrival.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tailorcraft.infrastructure.clock import FixedClock
from tailorcraft.infrastructure.settings import Settings
from tests.api.company_support import guess_of, seed_company_entry, seed_posting, seed_run_on
from tests.api.me_support import ME_RUNS, Account, Entry, new_client, register
from tests.api.tracking_support import ME_BOARD, seed_card


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with new_client(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_redis(clear_redis: None) -> None:
    """The limiters live in Redis, which the rollback never reaches."""


def _at(clock: FixedClock, minutes: int = 10) -> datetime:
    return clock.now() - timedelta(minutes=minutes)


async def _both(
    client: AsyncClient, session: AsyncSession, settings: Settings, account: Account, entry: Entry
) -> tuple[dict[str, object], dict[str, object]]:
    """The board card's and the history entry's `posting` objects for `entry`'s run."""
    await seed_card(session, settings, account, at=entry.run.requested_at, entry=entry)
    board = await client.get(ME_BOARD, headers=account.headers)
    history = await client.get(ME_RUNS, headers=account.headers)
    assert board.status_code == 200, board.text
    assert history.status_code == 200, history.text
    (card,) = [i for i in board.json()["items"] if i["tailoring_run_id"] == str(entry.run_id.value)]
    (item,) = [i for i in history.json()["items"] if i["id"] == str(entry.run_id.value)]
    return card["posting"], item["posting"]


# --- AC-11: the coalesce -----------------------------------------------------------------------------


async def test_a_typed_company_beats_the_runs_guess_on_both_surfaces(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    entry = await seed_company_entry(
        session,
        account.owner,
        _at(clock),
        company="Typed Co",
        guess=guess_of("Guessed Co", "Data Engineer"),
    )

    for posting in await _both(client, session, settings, account, entry):
        assert posting["company"] == "Typed Co"
        assert posting["job_title"] == "Data Engineer"


async def test_the_runs_guess_names_the_company_when_none_was_typed(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    entry = await seed_company_entry(
        session, account.owner, _at(clock), guess=guess_of("Guessed Co", "Data Engineer")
    )

    for posting in await _both(client, session, settings, account, entry):
        assert posting["company"] == "Guessed Co"
        assert posting["job_title"] == "Data Engineer"


async def test_a_guessed_title_beats_the_fetched_title(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    entry = await seed_company_entry(
        session,
        account.owner,
        _at(clock),
        fetched_title="Page Title | Jobs",
        guess=guess_of(job_title="Data Engineer"),
    )

    for posting in await _both(client, session, settings, account, entry):
        assert posting["job_title"] == "Data Engineer"
        assert posting["title"] == "Page Title | Jobs"


async def test_the_fetched_title_is_the_job_title_when_the_run_guessed_none(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    """AC-14: a row from before the slice (all three columns null) falls back to the fetched title."""
    account = await register(client, settings)
    entry = await seed_company_entry(
        session, account.owner, _at(clock), fetched_title="Page Title | Jobs"
    )

    for posting in await _both(client, session, settings, account, entry):
        assert posting["company"] is None
        assert posting["job_title"] == "Page Title | Jobs"


async def test_a_pasted_posting_with_nothing_typed_or_guessed_has_neither(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    """AC-14. Passes on arrival."""
    account = await register(client, settings)
    entry = await seed_company_entry(session, account.owner, _at(clock))

    for posting in await _both(client, session, settings, account, entry):
        assert posting["company"] is None
        assert posting["job_title"] is None
        assert posting["title"] is None


# --- AC-13: two runs on one posting ------------------------------------------------------------------


async def test_two_runs_on_one_posting_each_show_their_own_guess(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    posting = await seed_posting(session, account.owner, _at(clock, 30))
    first = await seed_run_on(
        session, account.owner, posting, _at(clock, 20), guess=guess_of("First Co", "Title One")
    )
    second = await seed_run_on(
        session,
        account.owner,
        posting,
        _at(clock, 10),
        guess=guess_of("Second Co", "Title Two"),
        cv_id=first.cv_id,
    )
    await seed_card(session, settings, account, at=_at(clock, 20), entry=first)
    await seed_card(session, settings, account, at=_at(clock, 10), entry=second)

    board = await client.get(ME_BOARD, headers=account.headers)
    history = await client.get(ME_RUNS, headers=account.headers)

    by_run = {i["tailoring_run_id"]: i["posting"] for i in board.json()["items"]}
    assert (
        by_run[str(first.run_id.value)]["company"],
        by_run[str(second.run_id.value)]["company"],
    ) == (
        "First Co",
        "Second Co",
    )
    entries = {i["id"]: i["posting"] for i in history.json()["items"]}
    assert (
        entries[str(first.run_id.value)]["job_title"],
        entries[str(second.run_id.value)]["job_title"],
    ) == (
        "Title One",
        "Title Two",
    )


async def test_a_typed_company_shows_on_both_runs_of_its_posting(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    account = await register(client, settings)
    posting = await seed_posting(session, account.owner, _at(clock, 30), company="Typed Co")
    first = await seed_run_on(session, account.owner, posting, _at(clock, 20))
    second = await seed_run_on(session, account.owner, posting, _at(clock, 10), cv_id=first.cv_id)

    history = await client.get(ME_RUNS, headers=account.headers)

    entries = {i["id"]: i["posting"] for i in history.json()["items"]}
    assert entries[str(first.run_id.value)]["company"] == "Typed Co"
    assert entries[str(second.run_id.value)]["company"] == "Typed Co"


# --- AC-15: ownership ---------------------------------------------------------------------------------


async def test_one_users_company_and_guesses_never_reach_another_users_surfaces(
    client: AsyncClient, settings: Settings, session: AsyncSession, clock: FixedClock
) -> None:
    alice = await register(client, settings)
    bob = await register(client, settings)
    entry = await seed_company_entry(
        session,
        alice.owner,
        _at(clock),
        company="Alices Secret Employer",
        guess=guess_of(job_title="Alices Secret Title"),
    )
    await seed_card(session, settings, alice, at=_at(clock), entry=entry)
    bobs_entry = await seed_company_entry(session, bob.owner, _at(clock), company="Bobs Co")
    await seed_card(session, settings, bob, at=_at(clock), entry=bobs_entry)

    for url in (ME_BOARD, ME_RUNS):
        alices = await client.get(url, headers=alice.headers)
        bobs = await client.get(url, headers=bob.headers)

        assert "Alices Secret Employer" in alices.text  # the control: the data is really there
        assert "Alices Secret" not in bobs.text
        assert "Bobs Co" in bobs.text
        assert "Bobs Co" not in alices.text
