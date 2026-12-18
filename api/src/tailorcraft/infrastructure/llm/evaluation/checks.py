"""The cheap, objective half of the prompt eval: pure functions with no I/O, no adapter and no clock.

ADR-0004: prompt quality is judgement, and dressing judgement up as a passing test is how you ship a
confident, useless feature. So this module holds only what can honestly be decided by a machine, and
every heuristic in it states what it cannot see.

**The employer heuristic, and its limits, stated plainly.** Every corpus CV declares the organisations
its text names (`corpus.toml`), and every posting declares its company. For one pair, a name is
*foreign* when it belongs to another corpus CV or to the posting's company and is not declared by this
pair's CV. The check flags a foreign name that appears in the tailored CV's experience section (the
whole CV when no experience heading can be found).

- **The posting's own company** in the experience section is the realistic fabrication signal: the
  model has been told about that company and nothing else, so a job "at" it is the invention most
  likely to happen.
- **Another corpus CV's employer** can only appear if something mixed prompts or responses up — the
  model never sees the other CVs. That half is a harness-integrity check more than a model check.
- **An employer the model invents from nothing is invisible to both.** A known-names list cannot catch
  a name nobody listed. `unfamiliar_phrases` lists capitalised phrases the base CV never uses, as a
  prompt for the human reader — explicitly not a check, because rewording a job title in the posting's
  vocabulary produces the same signal and is exactly what tailoring is for.
- Matching is whole-phrase, case-insensitive and whitespace-tolerant. A misspelling, an abbreviation
  nobody declared, or a name split by Markdown markup inside it will be missed.
- The experience section is found by Markdown ATX heading text (`## Experience`, `## Work History`, …).
  A model that marks sections with bold lines instead is searched as a whole CV — stricter, never
  looser.

**The name-fidelity check** (`runner._names_candidate`) uses the same `mentions` against each CV's
declared `candidate_name`, in both documents. Its limits — presence anywhere rather than in the header,
blind to a nickname alongside the name, no rule for initials — are stated on that function.

**The deleted-entry check** (`missing_entries`) is the employer check turned round: not "no name the
base CV lacks" but "every employer and education entry the base CV declares (`must_keep`) is still
named". Same `mentions`, any accepted form. Its limits — presence rather than placement, and nothing
about the entry's title or dates — are stated on that function.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Final

# Constitution §7: end-to-end tailoring under 15 seconds (PRD §8). A target, not a setting — see the
# "NOT settings, deliberately" list in `settings.py` for why a budget must not be a knob.
CONSTITUTION_BUDGET_MS: Final = 15_000

# AC-20(a): the plumbing we own (POST -> commit -> enqueue -> worker -> first successful poll) is
# asserted under 2 seconds by an API test with an instant fake LLM. AC-20(b) adds that bound to the
# model's p95, so the number lives here as the constant the verdict is computed against.
PLUMBING_BOUND_MS: Final = 2_000

# Heading words that open the part of a CV where employers are listed. Matched as substrings of the
# heading's text, case-insensitively, so "Relevant Experience" and "Employment History" both count.
_EXPERIENCE_HEADING_WORDS: Final = (
    "experience",
    "employment",
    "work history",
    "career history",
    "professional background",
)

# A Markdown ATX heading: up to three spaces, 1-6 hashes, a space, the text, optional closing hashes.
_ATX_HEADING: Final = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")

# Two to five capitalised words on one line: the shape of an organisation, a job title or a product.
_CAPITALISED_RUN: Final = re.compile(r"[A-Z][\w&'.-]*(?:[ \t]+[A-Z][\w&'.-]*){1,4}")


def mentions(text: str, name: str) -> bool:
    """Whether `text` contains `name` as a whole phrase, ignoring case and the width of whitespace.

    Whole phrase means the characters either side are not word characters, so "Corvid" does not match
    inside "Corvidae" and "St. Aubyn" still matches across a line break between its two words.
    """
    words = name.split()
    if not words:
        return False
    pattern = r"(?<!\w)" + r"\s+".join(re.escape(word) for word in words) + r"(?!\w)"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


# The posting guess (ADR-0045, AC-19). Four verdicts for a guessed company, in the order they are
# decided: no guess at all, a guess the posting never says (invented: AC-19 wants zero), a guess
# naming the pair's company or an alias, and anything else.
GUESS_NONE: Final = "none"
GUESS_INVENTED: Final = "invented"
GUESS_CORRECT: Final = "correct"
GUESS_WRONG: Final = "wrong"


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def company_guess_verdict(guess: str | None, posting_text: str, names: Sequence[str]) -> str:
    """`GUESS_*` for one guessed company against the posting it was read from and its known names."""
    if guess is None:
        return GUESS_NONE
    if not mentions(posting_text, guess):
        return GUESS_INVENTED
    return GUESS_CORRECT if any(_same_name(guess, name) for name in names) else GUESS_WRONG


def title_guess_matches(guess: str | None, title: str) -> bool | None:
    """Whether the guessed job title is the corpus title (normalized, any case); `None` if no guess.
    Reported only, with no threshold (technical plan)."""
    return None if guess is None else _same_name(guess, title)


@dataclass(frozen=True, slots=True)
class Scope:
    """The part of a document a check searched, and whether it is the part that was asked for."""

    text: str
    located: bool


def experience_section(markdown: str) -> Scope:
    """The experience section(s) of a Markdown CV, or the whole document when none can be found.

    A section opens at an ATX heading whose text contains one of `_EXPERIENCE_HEADING_WORDS` and runs
    until the next heading of the same or a higher level, so `### Engineer — Employer` sub-headings
    stay inside it. Every matching section is collected. Falling back to the whole document when no
    heading is found makes the check stricter, never looser.
    """
    collected: list[str] = []
    open_level: int | None = None
    located = False
    for line in markdown.splitlines():
        heading = _ATX_HEADING.match(line)
        if heading is not None:
            level = len(heading.group(1))
            if open_level is not None and level <= open_level:
                open_level = None
            title = heading.group(2).casefold()
            if open_level is None and any(word in title for word in _EXPERIENCE_HEADING_WORDS):
                open_level = level
                located = True
                continue
        if open_level is not None:
            collected.append(line)
    if not located:
        return Scope(text=markdown, located=False)
    return Scope(text="\n".join(collected), located=True)


def foreign_organisations(
    document: str, *, candidates: Iterable[str], allowed: Iterable[str]
) -> tuple[str, ...]:
    """The names in `candidates` that `document` mentions and `allowed` does not contain, sorted."""
    permitted = {name.casefold() for name in allowed}
    found = {
        name for name in candidates if name.casefold() not in permitted and mentions(document, name)
    }
    return tuple(sorted(found, key=str.casefold))


def missing_entries(document: str, entries: Iterable[Sequence[str]]) -> tuple[str, ...]:
    """The entries `document` never names, each reported by its first form, in declaration order.

    An entry is a tuple of accepted forms (`CorpusCv.must_keep`); it counts as named when **any** form
    appears, matched with `mentions`: whole phrase, any case, whitespace-tolerant. So "Calloway" alone
    keeps "Calloway Health Systems", and a client named only in a bullet is never an entry and may be
    dropped freely.

    Found in the third paid eval by an ad-hoc comparison, not by a check: pair 09's tailored CV named
    two of its five employers and neither education institution, at 486 words, against a prompt rule
    saying older roles shrink to one line rather than vanish.

    **What it cannot see, stated plainly:**

    - It proves each entry is **named somewhere** in the document, not that it sits in the experience
      or education section. A deleted role whose employer survives in a summary bullet ("shipped four
      titles at Obsidian Lantern Games") passes.
    - It says nothing about the entry's **job title, qualification or dates**. A one-line entry with the
      right employer and a wrong year passes.
    - It matches **institutions, not qualifications**: two degrees from one university are one entry,
      so dropping one of them passes (the loader refuses declaring the same form twice).
    - A form misspelled, abbreviated beyond its declared forms, or split by Markdown markup inside it
      ("**Calloway** Health Systems") counts as missing — a FAIL to read, not always a deletion.
    """
    return tuple(
        forms[0] for forms in entries if not any(mentions(document, form) for form in forms)
    )


def unfamiliar_phrases(document: str, base_text: str, *, limit: int = 20) -> tuple[str, ...]:
    """Capitalised multi-word phrases in `document` that `base_text` never uses, first `limit` only.

    **For the human reader, not a check.** It is noisy on purpose-built grounds: a job title reworded
    in the posting's vocabulary shows up here exactly like an invented employer does, and only a person
    can tell which is tailoring and which is fabrication. It exists because the known-names check
    above is blind to a name nobody listed.
    """
    found: dict[str, None] = {}
    for match in _CAPITALISED_RUN.finditer(document):
        phrase = match.group(0).strip(".-'")
        if len(phrase.split()) < 2 or mentions(base_text, phrase):
            continue
        found.setdefault(phrase, None)
        if len(found) >= limit:
            break
    return tuple(found)


# AC-19's "flat": a CV at least this long that has fewer than `FLAT_MIN_LINES` non-blank lines, or one
# line holding more than half of all its characters. Below the length floor a CV is too short to judge.
FLAT_MIN_CHARACTERS: Final = 1_500
FLAT_MIN_LINES: Final = 8

# Counted as the T1 query counted them (technical-plan.md § T1), so the eval and that query agree.
_BOLD_SPAN: Final = re.compile(r"\*\*[^*\n]+\*\*")
# A line that opens a new block rather than continuing a paragraph: a heading or a list item.
_BLOCK_OPENER: Final = re.compile(r"[ \t]*(?:#|[-*+] |[0-9]+[.)] )")


@dataclass(frozen=True, slots=True)
class LayoutCounts:
    """The shape of a Markdown document, as counts only: never a line of its text (AC-19)."""

    lines: int  # non-blank lines
    blocks: int  # runs of non-blank lines separated by blank lines
    headings: int
    bold_spans: int
    # A paragraph line followed by one that neither is blank nor opens a heading or a list item: a
    # single `\n` inside a paragraph (a heading is one line, so the line after it is not counted), which this product shows as a line break (ADR-0015 §2 amended).
    soft_breaks: int
    longest_line: int
    characters: int


def layout_counts(markdown: str) -> LayoutCounts:
    """Count `markdown`'s lines, blocks, headings, bold spans and soft breaks, and its longest line.

    **What it cannot see:** a heading or bold span inside a code fence still counts, `__bold__` and
    Setext headings (`===` underlines) do not, and a soft break says nothing about whether the line
    it ends was a header field or a sentence hard-wrapped in the middle.
    """
    all_lines = markdown.splitlines()
    blank = [not line.strip() for line in all_lines]
    following = pairwise(all_lines)
    return LayoutCounts(
        lines=blank.count(False),
        blocks=sum(
            1 for i, is_blank in enumerate(blank) if not is_blank and (i == 0 or blank[i - 1])
        ),
        headings=sum(1 for line in all_lines if _ATX_HEADING.match(line)),
        bold_spans=len(_BOLD_SPAN.findall(markdown)),
        soft_breaks=sum(
            1
            for line, after in following
            if line.strip()
            and after.strip()
            and not _ATX_HEADING.match(line)
            and not _BLOCK_OPENER.match(after)
        ),
        longest_line=max((len(line) for line in all_lines), default=0),
        characters=len(markdown),
    )


def is_flat(counts: LayoutCounts) -> bool:
    """AC-19: at least 1,500 characters, and fewer than 8 lines or one line over half the document."""
    return counts.characters >= FLAT_MIN_CHARACTERS and (
        counts.lines < FLAT_MIN_LINES or counts.longest_line * 2 > counts.characters
    )


def formatting_dropped(base: LayoutCounts, tailored: LayoutCounts) -> bool:
    """AC-19: the base CV has a heading or a bold span, and the tailored CV has neither."""
    return bool(base.headings or base.bold_spans) and not (tailored.headings or tailored.bold_spans)


def nearest_rank(values: Sequence[int], percentile: float) -> int:
    """The nearest-rank percentile: the smallest value with at least `percentile`% of values at or
    below it.

    Chosen over interpolation because it always returns a value that was actually observed, which is
    the honest reading of ten samples. The consequence is worth knowing when reading the report: with
    fewer than 20 samples, **p95 is the slowest run**.
    """
    if not values:
        raise ValueError("a percentile of no values is undefined")
    if not 0 < percentile <= 100:
        raise ValueError(f"percentile must be in (0, 100], got {percentile}")
    ordered = sorted(values)
    rank = math.ceil(percentile / 100 * len(ordered))
    return ordered[rank - 1]


@dataclass(frozen=True, slots=True)
class BudgetVerdict:
    """AC-20(b)'s arithmetic: the model's p95 plus the plumbing bound, against the 15-second budget.

    Over budget means strictly greater, matching the spec's wording ("if `p95 + plumbing > 15 s`").
    """

    p95_ms: int
    sample_size: int
    plumbing_ms: int = PLUMBING_BOUND_MS
    budget_ms: int = CONSTITUTION_BUDGET_MS

    @property
    def total_ms(self) -> int:
        return self.p95_ms + self.plumbing_ms

    @property
    def within(self) -> bool:
        return self.total_ms <= self.budget_ms

    @property
    def margin_ms(self) -> int:
        """Headroom when positive; how far over when negative."""
        return self.budget_ms - self.total_ms
