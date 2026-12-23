"""Numbers are references, not text: the model names a cell and code reads, formats and cites it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import sqlglot
from sqlglot import exp

from .catalog import PRE_AVERAGED, TABLES
from .tools import StoredResult

_REFERENCE = re.compile(
    r"\{+\s*(?P<result>R\d+)\.(?:(?:r?(?P<row>\d+)|(?P<pick>max|min)\((?P<by>[^{}]+?)\))\.)?"
    r"(?P<column>[^{}:]+?)\s*(?::\s*(?P<format>\w+)\s*)?\}+"
)
_ORDINALS = {"second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}
_HIGHEST = "busiest|most|highest|largest|biggest|longest|leading|peak|top"
_LOWEST = "quietest|least|lowest|smallest|fewest|shortest"
_RANK = re.compile(
    rf"(?<!at )(?<!\d )\b(?:(?P<ordinal>{'|'.join(_ORDINALS)})[ -])?"
    rf"(?:(?P<high>{_HIGHEST})|(?P<low>{_LOWEST}))\b(?!\s+\d)",
    re.IGNORECASE,
)


_MONTHS = [
    ("january", "janvier"),
    ("february", "février"),
    ("march", "mars"),
    ("april", "avril"),
    ("may", "mai"),
    ("june", "juin"),
    ("july", "juillet"),
    ("august", "août"),
    ("september", "septembre"),
    ("october", "octobre"),
    ("november", "novembre"),
    ("december", "décembre"),
]


class ReferenceRejectedError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Reference:
    start: int
    end: int
    result: StoredResult
    row: int
    column: int
    text: str

    @property
    def value(self) -> Any:
        return self.result.rows[self.row][self.column]


def format_value(value: Any, column: str, style: str | None = None) -> str:
    if value is None:
        raise ReferenceRejectedError(f"{column} is empty in that row")
    if isinstance(value, bool) or not isinstance(value, int | float):
        if style:
            raise ReferenceRejectedError(f"{column} is not a number, so :{style} does not apply")
        return str(value).removesuffix("T00:00:00")
    if style is None:
        if isinstance(value, int):
            return str(value) if re.search(r"(^|_)year$", column, re.IGNORECASE) else f"{value:,}"
        return f"{value:.3g}" if 0 < abs(value) < 1 else _trim(f"{value:,.2f}")
    if style == "pct":
        if abs(value) > 1:
            raise ReferenceRejectedError(f":pct needs a fraction, but {column} is {value}")
        return _trim(f"{value * 100:.1f}") + "%"
    if style == "million":
        return _trim(f"{value / 1e6:.1f}") + " million"
    if style == "minutes":
        return _trim(f"{value / 60:.1f}") + " minutes"
    raise ReferenceRejectedError(f"unknown format :{style}")


def _trim(number: str) -> str:
    return number.rstrip("0").rstrip(".") if "." in number else number


def resolve(text: str, results: dict[str, StoredResult]) -> list[Reference]:
    return [_resolve(match, results) for match in _REFERENCE.finditer(text)]


def _resolve(match: re.Match[str], results: dict[str, StoredResult]) -> Reference:
    result = results.get(match["result"])
    if result is None:
        raise ReferenceRejectedError(f"{match['result']} is not a result of this run")
    column = _column(result, match["column"])
    if match["pick"]:
        by = _column(result, match["by"])
        ranked = [(row[by], i) for i, row in enumerate(result.rows) if _is_number(row[by])]
        if not ranked:
            raise ReferenceRejectedError(f"{match['by']} has no numbers in {result.id}")
        extreme = (max if match["pick"] == "max" else min)(value for value, _ in ranked)
        row = next(i for value, i in ranked if value == extreme)
    elif match["row"] is None and len(result.rows) != 1:
        example = f"{{{result.id}.r1.{result.columns[column]}}}"
        raise ReferenceRejectedError(f"{result.id} has {len(result.rows)} rows, so name one, for example {example}")
    else:
        row = int(match["row"] or 1) - 1
        if not 0 <= row < len(result.rows):
            raise ReferenceRejectedError(f"{result.id} has no row r{row + 1}")
    if why := _unusable_columns(result.sql_requested, len(result.columns)).get(column):
        raise ReferenceRejectedError(f"{result.columns[column]} {why}")
    shown = format_value(result.rows[row][column], result.columns[column], match["format"])
    return Reference(match.start(), match.end(), result, row, column, shown)


def _column(result: StoredResult, name: str) -> int:
    names = [c.lower() for c in result.columns]
    if name.strip().lower() not in names:
        raise ReferenceRejectedError(f"{result.id} has no column {name.strip()}")
    return names.index(name.strip().lower())


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


@lru_cache(maxsize=256)
def _parse(sql: str) -> exp.Expression | None:
    try:
        return sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None


def _unusable_columns(sql: str, width: int) -> dict[int, str]:
    constant = "is a constant in the SQL, not data"
    tree = _parse(sql)
    if tree is not None and not any(t.name in TABLES for t in tree.find_all(exp.Table)):
        return dict.fromkeys(range(width), constant)
    if not isinstance(tree, exp.Select) or len(tree.expressions) != width:
        return {}
    unusable = {}
    for i, expression in enumerate(tree.expressions):
        if not expression.find(exp.Column, exp.Star, exp.Count, exp.Subquery):
            unusable[i] = constant
        elif any(
            _averages_averages(e) for e in expression.find_all(exp.Avg, exp.Median, exp.Quantile, exp.PercentileCont)
        ):
            unusable[i] = "averages figures that are already averages; weight them by trips or use the trips table"
    return unusable


def _averages_averages(aggregate: exp.Expression) -> bool:
    return any(column.name.lower() in PRE_AVERAGED for column in aggregate.find_all(exp.Column))


def mask(text: str, references: list[Reference], results: list[StoredResult]) -> str:
    """The sentence without references and without names from the data, so what is left is the model's own words."""
    for r in references:
        text = text[: r.start] + "\0" * (r.end - r.start) + text[r.end :]
    names = {cell for result in results for row in result.rows for cell in row if isinstance(cell, str) and cell}
    if pattern := _any_of(names):
        text = pattern.sub(lambda m: "\0" * len(m.group(0)), text)
    return text


def _any_of(names: set[str]) -> re.Pattern[str] | None:
    if not names:
        return None
    longest_first = sorted(names, key=len, reverse=True)
    return re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, longest_first))})s?(?!\w)", re.IGNORECASE)


def _label_columns(result: StoredResult) -> list[int]:
    text = [c for c in range(len(result.columns)) if any(isinstance(row[c], str) for row in result.rows)]
    if len(result.rows) == 1:
        return [c for i, c in enumerate(text) if c == i]
    return text or [0]


_NAME_FOLLOWS = re.compile(
    r"\s*(?:(?!(?:more|fewer|less|than)\b)\w+\s+){0,3}(?:in|for|on|at|during|from)\s+(?:the\s+)?", re.I
)


def _named_after(
    text: str, references: list[Reference], column: int, mentions: list[tuple[int, Any]]
) -> dict[int, Any]:
    """The names when every value is directly followed by one, as in "5 in summer and 3 in winter"; otherwise none."""
    names: dict[int, Any] = {}
    for r in references:
        following = min((m for m in mentions if m[0] >= r.end), default=None, key=lambda m: m[0])
        if any(m[0] < references[0].start for m in mentions) or following is None:
            return {}
        if not _NAME_FOLLOWS.fullmatch(text[r.end : following[0]]):
            return {}
        names[r.start] = following[1]
    return names


def check_labels(text: str, references: list[Reference]) -> None:
    """A value belongs to the nearest name before it: the right number next to the wrong name is a wrong number."""
    for reference in references:
        result, labels = reference.result, _label_columns(reference.result)
        if not labels or reference.column in labels:
            continue
        named = False
        for column in labels:
            mentions = [
                (r.start, r.value) for r in references if r.result.id == result.id and r.column == column
            ] + _literal_mentions(text, result, column)
            if not mentions:
                continue
            named = True
            values = [r for r in references if r.result.id == result.id and r.column not in labels]
            before = [m for m in mentions if m[0] < reference.start]
            nearest = max(before, key=lambda m: m[0]) if before else min(mentions, key=lambda m: m[0])
            name = _named_after(text, values, column, mentions).get(reference.start, nearest[1])
            own = result.rows[reference.row][column]
            if name != own:
                raise ReferenceRejectedError(f"{reference.text} belongs to {own}, not {name}")
        if not named:
            raise ReferenceRejectedError(f"does not say what {reference.text} is about ({result.columns[labels[0]]})")


def _literal_mentions(text: str, result: StoredResult, column: int) -> list[tuple[int, Any]]:
    cells = {row[column].lower(): row[column] for row in result.rows if isinstance(row[column], str) and row[column]}
    cells |= _month_names(result, column)
    pattern = _any_of(set(cells))
    if pattern is None:
        return []
    found = [(m.start(), m.group(0).lower()) for m in pattern.finditer(text)]
    return [(at, cells[name] if name in cells else cells[name.removesuffix("s")]) for at, name in found]


def _month_names(result: StoredResult, column: int) -> dict[str, Any]:
    """Models write July for 2025-07. Only a column with one row per month can be named that way."""
    months: dict[int, Any] = {}
    for row in result.rows:
        number = _month_number(row[column], result.columns[column])
        if number is None or number in months:
            return {}
        months[number] = row[column]
    return {name: cell for number, cell in months.items() for name in _MONTHS[number - 1]}


def _month_number(cell: Any, column: str) -> int | None:
    if isinstance(cell, str) and (match := re.fullmatch(r"\d{4}-(\d{2})(?:-01(?:T00:00:00)?)?", cell)):
        number = int(match[1])
    elif isinstance(cell, int) and re.search(r"month|mois", column, re.IGNORECASE):
        number = cell
    else:
        return None
    return number if 1 <= number <= 12 else None


def check_ranks(own_words: str, references: list[Reference]) -> None:
    for claim in _RANK.finditer(own_words):
        rank = _ORDINALS[claim["ordinal"].lower()] if claim["ordinal"] else 1
        if not any(_has_rank(r, rank, highest=bool(claim["high"]), among=references) for r in references):
            raise ReferenceRejectedError(f'"{claim.group(0)}" is not backed by a row that ranks there')


def _has_rank(reference: Reference, rank: int, *, highest: bool, among: list[Reference]) -> bool:
    result, tree = reference.result, _parse(reference.result.sql_requested)
    if tree is None:
        return False
    limit = tree.args.get("limit")
    cut = result.truncated or (limit is not None and len(result.rows) >= _limit(limit))
    if cut and (tree.args.get("order") is None or reference.row != rank - 1):
        return False
    if len(result.rows) == 1 and not tree.find(exp.Order, exp.Max, exp.Min, exp.ArgMax, exp.ArgMin):
        return False
    shown = {r.column for r in among if r.result.id == result.id and r.row == reference.row and _is_number(r.value)}
    figures = {c for c, value in enumerate(result.rows[reference.row]) if _is_number(value)}
    figures -= set(_label_columns(result))
    for column in (shown & figures) or figures:
        own = result.rows[reference.row][column]
        others = [row[column] for row in result.rows if _is_number(row[column])]
        if sum(1 for o in others if (o > own if highest else o < own)) == rank - 1:
            return True
    return False


def _limit(limit: exp.Expression) -> int:
    try:
        return int(limit.expression.name)
    except (AttributeError, ValueError):
        return 0
