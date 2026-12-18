"""AC-17: the `/admin` erase takes a posting's typed company and a run's guesses with the account
(posting-company-name T15). Same marker, read back from the tables after the erase."""

from __future__ import annotations

from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from tailorcraft.domain.identity.ownership import UserOwner
from tailorcraft.domain.identity.value_objects import UserId
from tests.api.company_support import guess_of, seed_company_entry
from tests.api.test_admin_users import (  # noqa: F401 - fixtures
    USERS,
    MakeAccount,
    _reset_redis_between_tests,
    http,
    make_account,
    seeded_ids,
    world_app,
)

_COMPANY = "Admin Erase Marker Holdings 3e7a"
_GUESS_CO = "Admin Erase Guess Co 3e7a"
_GUESS_TITLE = "Admin Erase Guess Title 3e7a"


async def _marker_rows(engine: AsyncEngine) -> tuple[int, int, int]:
    counts: list[int] = []
    async with engine.connect() as conn:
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


async def test_the_admin_erase_removes_a_posting_company_and_a_runs_guesses(
    http: AsyncClient,  # noqa: F811
    make_account: MakeAccount,  # noqa: F811
    engine: AsyncEngine,
) -> None:
    admin = await make_account(admin=True)
    target = await make_account()
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        await seed_company_entry(
            session,
            UserOwner(UserId(target.id)),
            datetime.now(UTC).replace(microsecond=0),
            company=_COMPANY,
            guess=guess_of(_GUESS_CO, _GUESS_TITLE),
        )
    assert await _marker_rows(engine) == (1, 1, 1)

    erased = await http.delete(f"{USERS}/{target.id}", headers=admin.headers)

    assert erased.status_code == 200, erased.text
    assert await _marker_rows(engine) == (0, 0, 0)
