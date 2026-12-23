"""DuckDB over the checked-in parquet files.

Every table the model may name is listed here; nothing else is reachable.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb

from .scope import Scope


@dataclass(frozen=True, slots=True)
class TableInfo:
    name: str
    scope_column: str | None
    description: str
    columns: dict[str, str]


TABLES: dict[str, TableInfo] = {
    "trips": TableInfo(
        "trips",
        "start_borough",
        "A 200,000-row reservoir sample of the 14.2 million completed BIXI trips of 2025. Use it for distributions, "
        "durations and station pairs; use daily_borough for exact counts.",
        {
            "start_station": "text",
            "start_borough": "text",
            "end_station": "text",
            "end_borough": "text",
            "started_at": "timestamp (Montréal local time)",
            "ended_at": "timestamp (Montréal local time)",
            "duration_s": "integer seconds",
        },
    ),
    "daily_borough": TableInfo(
        "daily_borough",
        "borough",
        "Exact daily trip counts per start borough for all of 2025, computed from every completed trip.",
        {
            "day": "date (Montréal local)",
            "borough": "text",
            "trips": "integer",
            "avg_duration_s": "integer seconds, for that day and borough; to combine rows use "
            "sum(avg_duration_s * trips) / sum(trips), never avg",
            "median_duration_s": "integer seconds, for that day and borough; cannot be combined, use trips instead",
        },
    ),
    "stations": TableInfo(
        "stations",
        "borough",
        "One row per start station with its borough, coordinates and total 2025 departures.",
        {"station": "text", "borough": "text", "lat": "double", "lon": "double", "departures_2025": "integer"},
    ),
}


PRE_AVERAGED = frozenset({"avg_duration_s", "median_duration_s"})


def find_data_root(start: Path | None = None) -> Path:
    here = (start or Path(__file__)).resolve()
    for parent in [here, *here.parents]:
        candidate = parent / "data" / "stations.parquet"
        if candidate.exists():
            return candidate.parent
    raise FileNotFoundError("data/stations.parquet not found above the package")


def connect(data_root: Path | None = None, *, scope: Scope | None = None) -> duckdb.DuckDBPyConnection:
    """With a borough scope, only that borough's rows are loaded: no SQL can reach rows that are not there."""
    borough = scope.borough if scope else None
    root = data_root or find_data_root()
    con = duckdb.connect(database=":memory:")
    for name, table in TABLES.items():
        path = (root / f"{'trips_sample' if name == 'trips' else name}.parquet").as_posix()
        load = f"create table {name} as select * from read_parquet('{path}')"
        if borough is None or table.scope_column is None:
            con.execute(load)
        else:
            con.execute(f"{load} where {table.scope_column} = ?", [borough])
    con.execute("set enable_external_access = false")
    return con


def boroughs(con: duckdb.DuckDBPyConnection) -> list[str]:
    return [
        row[0]
        for row in con.execute("select distinct borough from stations where borough is not null order by 1").fetchall()
    ]


def schema_text() -> str:
    lines: list[str] = []
    for table in TABLES.values():
        lines.append(f"table {table.name}: {table.description}")
        for column, kind in table.columns.items():
            lines.append(f"  {column} {kind}")
    return "\n".join(lines)
