"""The eval's posting-guess checks (posting-company-name T17, AC-19). No API: pure string checks."""

from __future__ import annotations

import pytest

from tailorcraft.infrastructure.llm.evaluation.checks import (
    GUESS_CORRECT,
    GUESS_INVENTED,
    GUESS_NONE,
    GUESS_WRONG,
    company_guess_verdict,
    title_guess_matches,
)

_POSTING = "Northwind Logistics (NWL) is hiring a Senior Data Engineer. Partner: Contoso."
_NAMES = ("Northwind Logistics", "NWL")


@pytest.mark.parametrize(
    ("guess", "expected"),
    [
        (None, GUESS_NONE),
        ("Northwind Logistics", GUESS_CORRECT),
        ("northwind   LOGISTICS", GUESS_CORRECT),
        ("NWL", GUESS_CORRECT),
        ("Contoso", GUESS_WRONG),
        ("Fabrikam", GUESS_INVENTED),
        ("Northwind", GUESS_WRONG),
    ],
)
def test_company_guess_verdict(guess: str | None, expected: str) -> None:
    assert company_guess_verdict(guess, _POSTING, _NAMES) == expected


def test_title_guess_matches_normalized_and_none_without_a_guess() -> None:
    assert title_guess_matches("senior  data engineer", "Senior Data Engineer") is True
    assert title_guess_matches("Data Engineer", "Senior Data Engineer") is False
    assert title_guess_matches(None, "Senior Data Engineer") is None
