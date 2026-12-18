"""`company` on the capture routes (posting-company-name T15 RED; AC-1 to AC-4, F-1 to F-4).

Both twins, `POST /api/job-postings` (guest) and `POST /api/me/job-postings` (account), both arms.
Written from the spec. Against the T14 skeleton the handler ignores `company`, so every value row is
red on its assertion (`None != 'Acme Corp'`, `201 == 422`); the rows that only assert an absent or
blank company is `null`, a non-string is refused, or that a fetch failure keeps its code, pass on
arrival.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from tailorcraft.domain.posting.errors import JobPostingFetchFailed, SourceTimedOut
from tailorcraft.domain.posting.value_objects import (
    FetchedPosting,
    JobPostingText,
    PostingTitle,
    SourceUrl,
)
from tailorcraft.infrastructure.api.deps import get_job_posting_fetcher
from tailorcraft.infrastructure.settings import Settings
from tests.api.me_support import (
    ME_POSTINGS,
    count_rows,
    error_body,
    error_code,
    mint_guest,
    new_client,
    override_settings,
    register,
)

_GUEST_POSTINGS = "/api/job-postings"
_PASTE: dict[str, object] = {"source": "pasted", "text": "We are hiring a platform engineer. " * 8}
_FETCH: dict[str, object] = {"source": "fetched", "url": "https://jobs.example.com/postings/1234"}
_ARMS = [pytest.param(_PASTE, id="pasted"), pytest.param(_FETCH, id="fetched")]


@dataclass
class _Fetcher:
    failure: JobPostingFetchFailed | None = None

    async def fetch(self, url: SourceUrl) -> FetchedPosting:
        if self.failure is not None:
            raise self.failure
        return FetchedPosting(
            text=JobPostingText("Senior platform engineer, remote. " * 8),
            title=PostingTitle("Senior Platform Engineer"),
        )


@dataclass
class _Twin:
    client: AsyncClient
    url: str
    headers: dict[str, str]
    session: AsyncSession
    app: FastAPI

    async def post(self, body: dict[str, object], **extra: object) -> Response:
        return await self.client.post(self.url, json={**body, **extra}, headers=self.headers)

    async def rows(self, **where: object) -> int:
        return await count_rows(self.session, "posting_job_posting", **where)


@pytest.fixture(autouse=True)
def _reset_redis(clear_redis: None) -> None:
    """The limiters live in Redis, which the rollback never reaches."""


@pytest_asyncio.fixture(params=["guest", "account"])
async def twin(
    request: pytest.FixtureRequest, app: FastAPI, settings: Settings, session: AsyncSession
) -> AsyncIterator[_Twin]:
    app.dependency_overrides[get_job_posting_fetcher] = lambda: _Fetcher()
    async with new_client(app) as client:
        if request.param == "guest":
            await mint_guest(client, session)
            yield _Twin(client, _GUEST_POSTINGS, {}, session, app)
        else:
            account = await register(client, settings)
            yield _Twin(client, ME_POSTINGS, account.headers, session, app)


# --- AC-1 / AC-2 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("arm", _ARMS)
async def test_a_typed_company_is_stored_normalized_and_echoed(
    twin: _Twin, arm: dict[str, object]
) -> None:
    response = await twin.post(arm, company="  Acme   Corp ")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["company"] == "Acme Corp"
    assert await twin.rows(company="Acme Corp") == 1


@pytest.mark.parametrize("arm", _ARMS)
@pytest.mark.parametrize(
    "blank", [None, "", "   ", "\u00a0 "], ids=["null", "empty", "blank", "nbsp"]
)
async def test_a_null_or_blank_company_means_no_company(
    twin: _Twin,
    arm: dict[str, object],
    blank: str | None,
) -> None:
    """F-3 / AC-2: not an error. Passes on arrival (the skeleton stores nothing)."""
    response = await twin.post(arm, company=blank)

    assert response.status_code == 201, response.text
    assert response.json()["company"] is None


@pytest.mark.parametrize("arm", _ARMS)
async def test_an_absent_company_means_no_company(twin: _Twin, arm: dict[str, object]) -> None:
    response = await twin.post(arm)

    assert response.status_code == 201, response.text
    assert response.json()["company"] is None


async def test_the_company_is_listed_on_the_account_summary(
    app: FastAPI, settings: Settings
) -> None:
    app.dependency_overrides[get_job_posting_fetcher] = lambda: _Fetcher()
    async with new_client(app) as client:
        account = await register(client, settings)
        created = await client.post(
            ME_POSTINGS, json={**_PASTE, "company": "Acme Corp"}, headers=account.headers
        )
        assert created.status_code == 201, created.text

        listed = await client.get(ME_POSTINGS, headers=account.headers)

    assert listed.json()["items"][0]["company"] == "Acme Corp"


# --- AC-3 / F-1 / F-2 -------------------------------------------------------------------------------


@pytest.mark.parametrize("arm", _ARMS)
@pytest.mark.parametrize(
    "company",
    ["c" * 121, "c" * 1000, "A\tB", "A\nB", "A\x00B", "A\x7fB", "A\x85B"],
    ids=["121", "1000", "tab", "lf", "nul", "del", "c1"],
)
async def test_an_unusable_company_is_422_invalid_company_name_and_no_row(
    twin: _Twin,
    arm: dict[str, object],
    company: str,
) -> None:
    before = await twin.rows()

    response = await twin.post(arm, company=company)

    assert response.status_code == 422, response.text
    assert error_code(response) == "invalid_company_name"
    assert await twin.rows() == before


async def test_the_invalid_company_message_never_quotes_the_value(twin: _Twin) -> None:
    secret = "Sekrit\x00Holdings"

    response = await twin.post(_PASTE, company=secret)

    assert error_code(response) == "invalid_company_name"
    assert "Sekrit" not in response.text
    assert "Holdings" not in str(error_body(response))


async def test_a_company_of_exactly_120_characters_is_accepted(twin: _Twin) -> None:
    response = await twin.post(_PASTE, company="c" * 120)

    assert response.status_code == 201, response.text
    assert response.json()["company"] == "c" * 120


@pytest.mark.parametrize("arm", _ARMS)
@pytest.mark.parametrize(
    "company", ["c" * 1001, 5, ["x"], {"a": 1}, True], ids=["1001", "int", "list", "object", "bool"]
)
async def test_a_company_past_the_schema_bound_or_not_a_string_is_422_validation_error(
    twin: _Twin,
    arm: dict[str, object],
    company: object,
) -> None:
    """Passes on arrival: the skeleton's schema already carries `max_length=1000`."""
    before = await twin.rows()

    response = await twin.post(arm, company=company)

    assert response.status_code == 422, response.text
    assert error_code(response) == "validation_error"
    assert await twin.rows() == before


# --- AC-4 / F-4 -------------------------------------------------------------------------------------


async def test_a_failed_fetch_with_a_company_answers_as_without_one_and_writes_no_row(
    twin: _Twin,
) -> None:
    """Passes on arrival: the failure is decided before the company matters."""
    twin.app.dependency_overrides[get_job_posting_fetcher] = lambda: _Fetcher(SourceTimedOut())
    before = await twin.rows()

    without = await twin.post(_FETCH)
    with_company = await twin.post(_FETCH, company="Acme Corp")

    assert with_company.status_code == without.status_code
    assert error_code(with_company) == error_code(without)
    assert await twin.rows() == before


async def test_an_invalid_company_still_spends_one_unit_of_the_create_budget(
    twin: _Twin, settings: Settings
) -> None:
    """F-1: "the create budget is spent, as for invalid text today". At a budget of one, the 422
    uses it up and the next valid request is limited."""
    override_settings(twin.app, settings, posting_rate_limit_per_hour=1)

    refused = await twin.post(_PASTE, company="c" * 121)
    next_valid = await twin.post(_PASTE)

    assert refused.status_code == 422, refused.text
    assert error_code(refused) == "invalid_company_name"
    assert next_valid.status_code == 429, next_valid.text
    assert error_code(next_valid) == "rate_limited"
