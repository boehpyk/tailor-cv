"""`GeminiLlm.tailor` hands the posting guess in the model's response to `TailoredDraft.guess`
(posting-company-name T11 RED, ADR-0045). Driven through the `generate=` seam, below the adapter and
above the SDK, like `test_gemini_llm.py`; no network."""

from __future__ import annotations

import json

from tailorcraft.domain.intake.value_objects import ExtractedText
from tailorcraft.domain.posting.value_objects import CompanyName, JobPostingText, PostingTitle
from tailorcraft.domain.tailoring.value_objects import PostingGuess
from tailorcraft.infrastructure.llm.gemini import GeminiLlm, RawCompletion
from tailorcraft.infrastructure.settings import Settings

_PLACEHOLDER = "placeholder-test-key-never-real"


def _adapter(settings: Settings, extra: dict[str, object]) -> GeminiLlm:
    body = json.dumps(
        {"tailored_cv": "a" * 200 + "\n" + "a" * 250, "cover_letter": "b" * 250, **extra}
    )

    async def generate(prompt: str) -> RawCompletion:
        return RawCompletion(text=body, prompt_tokens=1, completion_tokens=2)

    return GeminiLlm(
        settings.model_copy(update={"gemini_api_key": _PLACEHOLDER}),
        generate=generate,
    )


async def test_a_guess_in_the_response_reaches_the_draft(settings: Settings) -> None:
    adapter = _adapter(settings, {"company": "Acme Corp", "job_title": "Data Engineer"})

    draft = await adapter.tailor(ExtractedText("word " * 200), JobPostingText("x" * 150), None)

    assert draft.guess == PostingGuess(
        company=CompanyName("Acme Corp"), job_title=PostingTitle("Data Engineer")
    )


async def test_a_response_without_a_guess_gives_an_empty_one(settings: Settings) -> None:
    """Passes on arrival (soft)."""
    draft = await _adapter(settings, {}).tailor(
        ExtractedText("word " * 200), JobPostingText("x" * 150), None
    )

    assert draft.guess == PostingGuess()
