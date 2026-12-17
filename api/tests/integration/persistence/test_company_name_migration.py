"""Migration `077e6e5d52e8` (slice `posting-company-name`, test-after): the three columns and the
CHECK exist at head, go on downgrade and come back on upgrade. Plain `def`: Alembic's `env.py` runs
its own `asyncio.run`. "At head" is `get_current_head()`, never a pinned revision."""

from __future__ import annotations

import asyncio
from typing import Any, Final

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tailorcraft.infrastructure.settings import Settings

_REVISION: Final = "077e6e5d52e8"
_DOWN_REVISION: Final = "9d2cb5b8ec5f"
_CHECK: Final = "ck_tailoring_run_guesses_only_when_succeeded"
_COLUMNS: Final = [
    ("posting_job_posting", "company", 120),
    ("tailoring_run", "guessed_company", 120),
    ("tailoring_run", "guessed_job_title", 200),
]


def _test_url(settings: Settings) -> str:
    url = settings.test_database_url
    assert "_test" in url, f"refusing to migrate {url!r}"
    return url


def _config(url: str) -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    return config


async def _rows(url: str, sql: str, **params: object) -> list[Any]:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            return list((await conn.execute(text(sql), params)).all())
    finally:
        await engine.dispose()


def _columns(url: str) -> list[tuple[str, str, int | None, str]]:
    rows = asyncio.run(
        _rows(
            url,
            "SELECT table_name, column_name, character_maximum_length, is_nullable "
            "FROM information_schema.columns WHERE (table_name, column_name) IN "
            "(('posting_job_posting','company'),('tailoring_run','guessed_company'),"
            "('tailoring_run','guessed_job_title')) ORDER BY table_name, column_name",
        )
    )
    return [tuple(r) for r in rows]


def _check_exists(url: str) -> bool:
    return bool(asyncio.run(_rows(url, "SELECT 1 FROM pg_constraint WHERE conname = :n", n=_CHECK)))


@pytest.mark.usefixtures("_migrated")
def test_the_database_is_at_head_with_the_three_nullable_columns_and_the_check(
    settings: Settings,
) -> None:
    url = _test_url(settings)
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()

    assert asyncio.run(_rows(url, "SELECT version_num FROM alembic_version"))[0][0] == head
    assert _columns(url) == sorted(
        (table, column, length, "YES") for table, column, length in _COLUMNS
    )
    assert _check_exists(url)


@pytest.mark.usefixtures("_migrated")
def test_the_downgrade_drops_the_columns_and_the_check_and_the_upgrade_restores_them(
    settings: Settings,
) -> None:
    url = _test_url(settings)
    config = _config(url)
    try:
        command.downgrade(config, _DOWN_REVISION)
        assert _columns(url) == []
        assert not _check_exists(url)

        command.upgrade(config, _REVISION)
        assert len(_columns(url)) == 3
        assert _check_exists(url)
    finally:
        command.upgrade(config, "head")
