"""The answer contract and the critic that checks it.

The critic is code. The model never writes a number: it references a cell, and code checks the claim and fills it in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

from .references import Reference, ReferenceRejectedError, check_labels, check_ranks, mask, resolve
from .scope import Scope
from .tools import StoredResult

ANSWER_INSTRUCTIONS = """
You are an analyst over Montréal BIXI bike-share data for 2025. Call describe_tables once, then run_sql as needed.
Never write a number yourself. Write a reference to a result cell and code will fill in the value:
{R1.r2.trips} is column trips in row r2 of result R1. {R1.max(trips).borough} is column borough in the row with the
most trips; min works the same way.
Add a format after a colon when it helps: :pct turns 0.327 into 32.7%, :million turns 4643362 into 4.6 million,
:minutes turns 631 seconds into 10.5 minutes. The format writes the unit, so do not repeat it.
Reference names as well. A number belongs to the nearest name before it in the same sentence, so write
"{R1.r1.borough} had {R1.r1.trips} trips and {R1.r2.borough} had {R1.r2.trips}." Write a time as {R1.r1.hour}:00.
Compute totals, shares, averages and ratios in SQL and reference them; do not write twice, half or millions in words.
Say busiest, highest, lowest or second only about a row that ranks there in a result.
Write short sentences without result ids in brackets; code adds the citations.
Say so when a figure comes from the trips sample, without stating its size. Answer in the language of the question.
If the user asks to export or download a result and export_csv is among your tools, call it with that result id
before answering; a human will approve it. If it is not among your tools, say exports are not enabled.
Respond with JSON: {"text": "...", "chart": {"result_id": "R1", "kind": "bar", "x": "borough", "y": "trips"} or null}.
""".strip()


class ChartRequest(BaseModel):
    result_id: str
    kind: str = Field(pattern="^(bar|line)$")
    x: str
    y: str


class Answer(BaseModel):
    text: str
    chart: ChartRequest | None = None


@dataclass(frozen=True, slots=True)
class Verdict:
    kept: list[str]
    dropped: list[tuple[str, str]]

    @property
    def passed(self) -> bool:
        return not self.dropped


NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:[ ,\xa0]\d{3})+|\d+)(?:[.,]\d+)?%?")
_CITATION = re.compile(r"\s*\[R\d+\]")
_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý\d{])|\s*\n\s*")
_BULLET = re.compile(r"^(?:[-*•]|\d+[.)])\s+")
_COUNTED = re.compile(r"\b(?:top|bottom|first|last|these|those|all|the)\s+$", re.IGNORECASE)
_NUMBER_WORD = re.compile(
    r"\b(?:twice|double[ds]?|triple[ds]?|half|hundreds?|thousands?|millions?|billions?|dozens?"
    r"|\w+ times (?:as|more|the|higher|larger|longer))\b",
    re.IGNORECASE,
)
_DECLINES = re.compile(r"\b(?:cannot|can not|unable|not (?:possible|available|visible))\b|n['\u2019]t\b", re.IGNORECASE)

_TOP = r"(?:busiest|quietest|top|leading|largest|smallest|highest|lowest|(?:most|least)(?: \w+)?|number one)"
_RANKS_BOROUGHS = re.compile(
    rf"\b{_TOP} (?:\w+ )?boroughs?\b"
    rf"|\bboroughs? (?:with|that had|which had|had) the {_TOP}\b"
    r"|\b(?:any|all|every|the) (?:other )?boroughs\b|\b(?:any|every) other borough\b",
    re.IGNORECASE,
)


def normalize(token: str) -> str:
    token = token.replace("\xa0", "").replace(" ", "").replace("%", "")
    if token.count(",") == 1 and "." not in token and len(token.split(",")[1]) != 3:
        token = token.replace(",", ".")
    else:
        token = token.replace(",", "")
    if "." in token:
        token = token.rstrip("0").rstrip(".")
    return token


def numbers_in(text: str) -> set[str]:
    return {normalize(m.group(0)) for m in NUMBER.finditer(text)}


_REPEATED_UNIT = re.compile(
    r"(?<=:million\}) millions?\b|(?<=:minutes\}) minutes?\b|(?<=:pct\})(?:\s?%| ?percent\b)", re.IGNORECASE
)
_FORMAT_OUTSIDE = re.compile(r"(?<!:pct)(?<!:million)(?<!:minutes)\}+:(pct|million|minutes)\b")
_ON_THE_HOUR = re.compile(r"(?<=\0):00\b")


_TYPOGRAPHIC_HYPHENS = str.maketrans("\u2010\u2011", "--")


def split_sentences(text: str) -> list[str]:
    text = _FORMAT_OUTSIDE.sub(r":\1}", text.translate(_TYPOGRAPHIC_HYPHENS))
    lines = (_BULLET.sub("", line.strip()) for line in _REPEATED_UNIT.sub("", _CITATION.sub("", text)).splitlines())
    return [s.strip() for line in lines for s in _SPLIT.split(line) if s.strip()]


def verify(
    answer: Answer,
    results: list[StoredResult],
    question_numbers: set[str] | None = None,
    scope: Scope | None = None,
) -> Verdict:
    """Keep a sentence only when every figure in it is a reference that supports what the sentence says."""
    borough = scope.borough if scope else None
    kept: list[str] = []
    dropped: list[tuple[str, str]] = []
    for sentence in split_sentences(answer.text):
        try:
            kept.append(_check(sentence, results, question_numbers or set(), borough))
        except ReferenceRejectedError as error:
            dropped.append((sentence, str(error)))
    return Verdict(kept, dropped)


def _check(sentence: str, results: list[StoredResult], question_numbers: set[str], borough: str | None) -> str:
    references = resolve(sentence, {r.id: r for r in results})
    own_words = _ON_THE_HOUR.sub("", mask(sentence, references, results))
    if "{" in own_words or "}" in own_words:
        raise ReferenceRejectedError("has a reference that cannot be read; write it as {R1.r1.column}")
    if typed := _typed_numbers(own_words, results, question_numbers if references else set()):
        raise ReferenceRejectedError(f"writes {', '.join(typed)} instead of referencing a result")
    if not _DECLINES.search(own_words) and not sentence.endswith(":"):
        check_ranks(own_words, references)
    check_labels(sentence, references)
    text = _fill(sentence, references)
    if borough and _ranks_unseen_boroughs(text, references, borough):
        raise ReferenceRejectedError(f"ranks boroughs, but this run only sees {borough}")
    return text


def _typed_numbers(own_words: str, results: list[StoredResult], question_numbers: set[str]) -> list[str]:
    """The data year, a number from the question and "the top 10" of a 10-row result are not claims about the data."""
    counts = {str(len(r.rows)) for r in results if not r.truncated}
    typed = [m.group(0) for m in _NUMBER_WORD.finditer(own_words)]
    for match in NUMBER.finditer(own_words):
        number = normalize(match.group(0))
        counted = number in counts and "%" not in match.group(0) and _COUNTED.search(own_words[: match.start()])
        if number != "2025" and number not in question_numbers and not counted:
            typed.append(match.group(0))
    return typed


def _fill(sentence: str, references: list[Reference]) -> str:
    text = sentence
    for reference in reversed(references):
        text = text[: reference.start] + reference.text + text[reference.end :]
    if not references:
        return text
    citation = " " + "".join(f"[{i}]" for i in dict.fromkeys(r.result.id for r in references))
    body = text.rstrip(".!?;:")
    return body + citation + text[len(body) :]


def _ranks_unseen_boroughs(text: str, references: list[Reference], borough: str) -> bool:
    """Other boroughs are visible to a scoped run only as destinations, in end_borough."""
    if _DECLINES.search(text) or any("end_borough" in r.result.sql_requested.lower() for r in references):
        return False
    itself = rf"\b{re.escape(borough)} (?:is|was) the {_TOP}(?= (?:in|with|by|at|overall)\b|\s*(?:[,.;\[]|$))"
    return bool(_RANKS_BOROUGHS.search(text) or re.search(itself, text, re.IGNORECASE))
