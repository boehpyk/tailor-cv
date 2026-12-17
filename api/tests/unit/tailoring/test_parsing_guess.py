"""`parse_tailoring_response` and the posting guess (posting-company-name T11 RED; F-9, F-10, ADR-0045,
ADR-0004 as amended).

The guess is read off an already-accepted payload and **never fails a run**: a `company` or `job_title`
that is absent, `null`, the wrong type, blank, too long or carrying a control character is `None` for
that field only. The other field and both documents are unaffected. A bad document with a good guess
still fails as before. Nothing the model said about the company reaches a log record.

Red/soft split (recorded in the T11 commit): a row asserting a *value* comes back goes red against the
skeleton, which returns an empty guess. A row asserting `None` alone passes on arrival; those are
named `..._alone_...` / `..._never_logged` and are hardened after T12 by mutation.
"""

from __future__ import annotations

import json
import logging

import pytest

from tailorcraft.domain.posting.value_objects import CompanyName, PostingTitle
from tailorcraft.domain.tailoring.errors import LlmOutputInvalid
from tailorcraft.domain.tailoring.value_objects import (
    CoverLetter,
    PostingGuess,
    TailoredCv,
    TailoredDocuments,
)
from tailorcraft.infrastructure.llm.parsing import parse_tailoring_response

_CV = "Jordan Example\n" + "x" * 500
_LETTER = "Dear team " + "y" * 300
_DOCS = TailoredDocuments(cv=TailoredCv(_CV), cover_letter=CoverLetter(_LETTER))
_COMPANY_SENTINEL = "Quokka Dynamics 5f3a91c2"
_TITLE_SENTINEL = "Principal Quokka Wrangler 5f3a91c2"
_ABSENT = object()

_BAD_VALUES = [
    pytest.param(_ABSENT, id="absent"),
    pytest.param(None, id="null"),
    pytest.param(5, id="number"),
    pytest.param(["x"], id="list"),
    pytest.param({"a": 1}, id="object"),
    pytest.param(True, id="bool"),
    pytest.param("", id="empty"),
    pytest.param("   ", id="blank"),
    pytest.param("a" * 201, id="too-long-for-both"),
    pytest.param("A\x00B", id="nul"),
]
# `CompanyName` refuses every `Cc` character. `PostingTitle` collapses whitespace *before* its control
# check (long-standing behaviour for fetched `<title>` tags), and `str.split()` treats TAB and `\x85`
# as whitespace, so a title containing them is accepted as "A B": they are bad for a company only.
_COMPANY_ONLY_BAD = [
    pytest.param("A\tB", id="tab"),
    pytest.param("A\x85B", id="c1"),
]


def _raw(**extra: object) -> str:
    payload: dict[str, object] = {"tailored_cv": _CV, "cover_letter": _LETTER}
    payload.update({k: v for k, v in extra.items() if v is not _ABSENT})
    return json.dumps(payload)


# --- valid values -----------------------------------------------------------------------------------


def test_a_valid_company_and_job_title_come_back_as_value_objects() -> None:
    result = parse_tailoring_response(_raw(company="Acme Corp", job_title="Data Engineer"))

    assert result.guess == PostingGuess(
        company=CompanyName("Acme Corp"), job_title=PostingTitle("Data Engineer")
    )
    assert result.documents == _DOCS


def test_a_valid_company_alone_is_a_half_guess() -> None:
    assert parse_tailoring_response(_raw(company="Acme Corp")).guess == PostingGuess(
        company=CompanyName("Acme Corp")
    )


def test_a_valid_job_title_alone_is_a_half_guess() -> None:
    assert parse_tailoring_response(_raw(job_title="Data Engineer")).guess == PostingGuess(
        job_title=PostingTitle("Data Engineer")
    )


def test_values_are_normalized_by_their_value_objects() -> None:
    result = parse_tailoring_response(_raw(company="  Acme   Corp ", job_title=" Data  Engineer "))

    assert result.guess.company == CompanyName("Acme Corp")
    assert result.guess.job_title == PostingTitle("Data Engineer")


def test_a_company_of_exactly_120_characters_and_a_title_of_exactly_200_are_kept() -> None:
    result = parse_tailoring_response(_raw(company="c" * 120, job_title="t" * 200))

    assert result.guess == PostingGuess(
        company=CompanyName("c" * 120), job_title=PostingTitle("t" * 200)
    )


def test_a_company_of_121_characters_is_dropped_and_the_title_survives() -> None:
    result = parse_tailoring_response(_raw(company="c" * 121, job_title="Data Engineer"))

    assert result.guess == PostingGuess(job_title=PostingTitle("Data Engineer"))


def test_a_title_of_201_characters_is_dropped_and_the_company_survives() -> None:
    result = parse_tailoring_response(_raw(company="Acme Corp", job_title="t" * 201))

    assert result.guess == PostingGuess(company=CompanyName("Acme Corp"))


# --- F-9 / F-10: a bad field is None for that field only --------------------------------------------


@pytest.mark.parametrize("bad", [*_BAD_VALUES, *_COMPANY_ONLY_BAD])
def test_a_bad_company_is_none_while_the_title_and_documents_survive(bad: object) -> None:
    result = parse_tailoring_response(_raw(company=bad, job_title="Data Engineer"))

    assert result.guess.company is None
    assert result.guess.job_title == PostingTitle("Data Engineer")
    assert result.documents == _DOCS


@pytest.mark.parametrize("bad", _BAD_VALUES)
def test_a_bad_job_title_is_none_while_the_company_and_documents_survive(bad: object) -> None:
    result = parse_tailoring_response(_raw(company="Acme Corp", job_title=bad))

    assert result.guess.job_title is None
    assert result.guess.company == CompanyName("Acme Corp")
    assert result.documents == _DOCS


def test_a_title_with_a_tab_or_c1_whitespace_is_accepted_and_collapsed() -> None:
    """`PostingTitle` normalizes whitespace before its control check, so these are not bad titles."""
    for raw in ("A\tB", "A\x85B"):
        result = parse_tailoring_response(_raw(company="Acme Corp", job_title=raw))

        assert result.guess.job_title == PostingTitle("A B")
        assert result.guess.company == CompanyName("Acme Corp")


@pytest.mark.parametrize("bad", _BAD_VALUES)
def test_two_bad_fields_alone_give_an_empty_guess_and_untouched_documents(bad: object) -> None:
    """Passes on arrival (soft): the skeleton always answers empty."""
    result = parse_tailoring_response(_raw(company=bad, job_title=bad))

    assert result.guess == PostingGuess()
    assert result.documents == _DOCS


# --- a bad document with a good guess still fails ----------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"tailored_cv": "short", "cover_letter": _LETTER}, id="cv-too-short"),
        pytest.param({"tailored_cv": _CV, "cover_letter": "short"}, id="letter-too-short"),
        pytest.param({"tailored_cv": _CV}, id="letter-missing"),
        pytest.param({"tailored_cv": "x" * 500, "cover_letter": _LETTER}, id="cv-flat"),
    ],
)
def test_a_bad_document_with_a_good_guess_still_raises_llm_output_invalid(
    payload: dict[str, object],
) -> None:
    """Passes on arrival (soft): the guess must not rescue a bad document."""
    raw = json.dumps({**payload, "company": "Acme Corp", "job_title": "Data Engineer"})

    with pytest.raises(LlmOutputInvalid):
        parse_tailoring_response(raw)


# --- privacy: nothing the model said about the company is logged ------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param({"company": _COMPANY_SENTINEL, "job_title": _TITLE_SENTINEL}, id="valid"),
        pytest.param({"company": _COMPANY_SENTINEL + "\x00", "job_title": 5}, id="bad"),
        pytest.param({"company": "c" * 200 + _COMPANY_SENTINEL, "job_title": None}, id="too-long"),
    ],
)
def test_no_company_or_title_text_is_ever_logged(
    extra: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        result = parse_tailoring_response(_raw(**extra))

    assert caplog.records == []
    assert "Quokka" not in caplog.text
    if extra["job_title"] == _TITLE_SENTINEL:  # the valid row must really have been read
        assert result.guess.company == CompanyName(_COMPANY_SENTINEL)
