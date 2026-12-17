"""`CompanyName` and `JobPosting.company` (ADR-0045, J-5). Pure: no I/O, no fixtures, no loop.

Written from the ADR's rule (whitespace-collapsed, 1-120 characters, no Unicode `Cc` character,
message never quotes the value), not from the skeleton. Against the T2 skeleton the refusals go red
on `DID NOT RAISE` and the storage tests on `None != CompanyName(...)`; the default-is-None tests
and the J-4 test (pasted title is still `None`) pass on arrival, being absences.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from uuid import UUID

import pytest

from tailorcraft.domain.identity.ownership import GuestOwner
from tailorcraft.domain.identity.value_objects import GuestSessionId
from tailorcraft.domain.posting.errors import InvalidCompanyName
from tailorcraft.domain.posting.events import JobPostingCaptured
from tailorcraft.domain.posting.job_posting import JobPosting
from tailorcraft.domain.posting.value_objects import (
    CompanyName,
    FetchedPosting,
    JobPostingId,
    JobPostingText,
    PostingTitle,
    SourceUrl,
)

_POSTING_ID = JobPostingId(value=UUID("0192f0a1-89ab-7cde-8123-456789abcdef"))
_OWNER = GuestOwner(GuestSessionId(value=UUID("11111111-1111-7111-8111-111111111111")))
_CREATED_AT = datetime(2026, 9, 9, 10, 0, 0, tzinfo=UTC)  # whole-second, ADR-0007
_URL = SourceUrl("https://boards.example.com/jobs/4821")
_ACME = CompanyName("Acme Corp")


def _text() -> JobPostingText:
    return JobPostingText(" ".join(["python"] * 25))


def _pasted(company: CompanyName | None = _ACME) -> JobPosting:
    return JobPosting.from_pasted_text(
        id=_POSTING_ID, owner=_OWNER, text=_text(), created_at=_CREATED_AT, company=company
    )


def _fetched(company: CompanyName | None = _ACME) -> JobPosting:
    return JobPosting.from_fetched_url(
        id=_POSTING_ID,
        owner=_OWNER,
        url=_URL,
        fetched=FetchedPosting(text=_text(), title=PostingTitle("Senior Python Engineer")),
        created_at=_CREATED_AT,
        company=company,
    )


# --- CompanyName ----------------------------------------------------------------------------------


def test_company_name_collapses_runs_of_spaces_and_trims() -> None:
    assert CompanyName("  Acme   Corp  ").value == "Acme Corp"


def test_company_name_accepts_exactly_120_characters() -> None:
    assert CompanyName("a" * 120).value == "a" * 120


def test_company_name_rejects_121_characters() -> None:
    with pytest.raises(InvalidCompanyName):
        CompanyName("a" * 121)


def test_company_name_length_is_measured_after_collapsing() -> None:
    assert CompanyName("  " + "a" * 120 + "   ").value == "a" * 120


@pytest.mark.parametrize("raw", ["", "   ", "     "])
def test_company_name_rejects_blank_input(raw: str) -> None:
    with pytest.raises(InvalidCompanyName):
        CompanyName(raw)


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("A\tB", id="tab"),
        pytest.param("A\nB", id="lf"),
        pytest.param("A\x00B", id="nul"),
        pytest.param("A\x7fB", id="del"),
        pytest.param("A\x85B", id="c1-next-line"),
    ],
)
def test_company_name_rejects_control_characters(raw: str) -> None:
    with pytest.raises(InvalidCompanyName):
        CompanyName(raw)


def test_company_name_error_message_never_quotes_the_value() -> None:
    secret = "Sekrit\x00Holdings"
    with pytest.raises(InvalidCompanyName) as excinfo:
        CompanyName(secret)

    assert "Sekrit" not in str(excinfo.value)
    assert "Holdings" not in str(excinfo.value)


def test_company_names_with_the_same_normalized_value_are_equal() -> None:
    assert CompanyName("Acme  Corp") == CompanyName(" Acme Corp ")
    assert CompanyName("Acme Corp") != CompanyName("Acme Inc")


# --- JobPosting.company (J-5) ---------------------------------------------------------------------


def test_from_pasted_text_stores_the_company() -> None:
    assert _pasted().company == _ACME


def test_from_fetched_url_stores_the_company() -> None:
    assert _fetched().company == _ACME


def test_company_defaults_to_none_on_both_constructors() -> None:
    """Passes on arrival (a default): an absent company is the ordinary case."""
    pasted = JobPosting.from_pasted_text(
        id=_POSTING_ID, owner=_OWNER, text=_text(), created_at=_CREATED_AT
    )
    assert pasted.company is None
    assert _fetched(None).company is None


def test_a_pasted_posting_with_a_company_still_has_no_title() -> None:
    """J-4: the company is not a title. Passes on arrival (an absence)."""
    assert _pasted().title is None


def test_a_fetched_posting_keeps_its_fetched_title_next_to_the_company() -> None:
    assert _fetched().title == PostingTitle("Senior Python Engineer")


def test_job_posting_captured_field_set_is_unchanged_by_the_company() -> None:
    """AC-16: the company is user text and must not reach the event. Passes on arrival."""
    assert {f.name for f in dataclasses.fields(JobPostingCaptured)} == {
        "job_posting_id",
        "owner",
        "source",
        "character_count",
        "occurred_at",
    }
