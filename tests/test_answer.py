import pytest

from mtl_analyst.answer import Answer, split_sentences, verify
from mtl_analyst.scope import Scope
from mtl_analyst.tools import StoredResult

PLATEAU, VILLE_MARIE, ROSEMONT = "Le Plateau-Mont-Royal", "Ville-Marie", "Rosemont - La Petite-Patrie"
BY_BOROUGH = "select borough, sum(trips) as trips from daily_borough group by 1 order by 2 desc"


def result(sql, columns, rows, truncated=False):
    return StoredResult("R1", sql, sql, columns, rows, truncated)


BOROUGHS = result(BY_BOROUGH, ["borough", "trips"], [[PLATEAU, 4643362], [VILLE_MARIE, 3521715], [ROSEMONT, 1800294]])
MEDIAN = result(
    "select median(duration_s) as median_s, avg(duration_s) as mean_s from trips",
    ["median_s", "mean_s"],
    [[631.0, 880.25]],
)
SCOPED = result(BY_BOROUGH, ["borough", "trips"], [[VILLE_MARIE, 3521715]])


def check(text, *results, **kwargs):
    return verify(Answer(text=text), list(results or [BOROUGHS]), **kwargs)


def reason(text, *results, **kwargs):
    verdict = check(text, *results, **kwargs)
    assert not verdict.kept, verdict.kept
    return verdict.dropped[0][1]


def test_code_fills_in_the_value_and_the_citation():
    assert check("{R1.r2.borough} had {R1.r2.trips} trips.").kept == ["Ville-Marie had 3,521,715 trips [R1]."]


def test_a_row_can_be_picked_by_its_highest_or_lowest_value():
    verdict = check(
        "The busiest borough was {R1.max(trips).borough} with {R1.max(trips).trips} trips. "
        "The quietest was {R1.min(trips).borough}."
    )

    assert verdict.kept == [
        "The busiest borough was Le Plateau-Mont-Royal with 4,643,362 trips [R1].",
        "The quietest was Rosemont - La Petite-Patrie [R1].",
    ]


@pytest.mark.parametrize(
    ("reference", "shown"),
    [
        ("median_s", "631"),
        ("mean_s", "880.25"),
        ("median_s:minutes", "10.5 minutes"),
        ("mean_s:minutes", "14.7 minutes"),
    ],
)
def test_numbers_are_formatted_by_code(reference, shown):
    assert check(f"It lasts {{R1.r1.{reference}}}.", MEDIAN).kept == [f"It lasts {shown} [R1]."]


def test_shares_and_millions_and_years():
    share = result(
        "select sum(trips) as t, avg(trips) as s, year(day) as year from daily_borough",
        ["t", "s", "year"],
        [[14193509, 0.3271, 2025]],
    )

    assert check("In {R1.r1.year}: {R1.r1.t:million}, {R1.r1.s:pct}, {R1.r1.s}.", share).kept == [
        "In 2025: 14.2 million, 32.7%, 0.327 [R1]."
    ]
    assert "needs a fraction" in reason("{R1.r1.t:pct}.", share)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("The Plateau had 4,643,362 trips.", "writes 4,643,362 instead of referencing"),
        ("The Plateau had 4,643,362 trips [R1].", "writes 4,643,362"),
        ("Le Plateau-Mont-Royal had twice as many trips as Ville-Marie.", "writes twice"),
        ("There were 14 million trips.", "writes million, 14"),
        ("Trips rose 3%.", "writes 3%"),
        ("{R1.r9.borough} had {R1.r9.trips} trips.", "R1 has no row r9"),
        ("There were {R7.r1.trips} trips.", "R7 is not a result"),
        ("There were {R1.r1.revenue} trips.", "R1 has no column revenue"),
        ("There were {R1.trips} trips.", "R1 has 3 rows, so name one, for example {R1.r1.trips}"),
        ("There were {trips} trips.", "write it as {R1.r1.column}"),
        ("There were {R1.r1.trips} trips.", "does not say what 4,643,362 is about"),
        ("{R1.r1.borough} had {R1.r1.trips:furlongs} trips.", "unknown format"),
    ],
)
def test_a_number_that_is_not_a_valid_reference_is_dropped(text, why):
    assert why in reason(text)


@pytest.mark.parametrize(
    "text",
    [
        "Ville-Marie had {R1.r1.trips} trips.",
        "{R1.r2.borough} had {R1.r1.trips} trips.",
        "Ville-Marie had {R1.r1.trips} trips and Le Plateau-Mont-Royal had {R1.r2.trips}.",
    ],
)
def test_the_right_number_next_to_the_wrong_name_is_dropped(text):
    assert "belongs to Le Plateau-Mont-Royal, not Ville-Marie" in reason(text)


def test_several_rows_can_share_a_sentence():
    verdict = check(
        "{R1.r1.borough}: {R1.r1.trips}; {R1.r2.borough}: {R1.r2.trips}; Rosemont - La Petite-Patrie: {R1.r3.trips}."
    )

    assert verdict.kept == [
        "Le Plateau-Mont-Royal: 4,643,362; Ville-Marie: 3,521,715; Rosemont - La Petite-Patrie: 1,800,294 [R1]."
    ]


def test_rows_labelled_by_a_number_need_that_label():
    hours = result(
        "select hour(started_at) as h, count(*) as n from trips group by 1", ["h", "n"], [[8, 100], [17, 250]]
    )

    assert check("The busiest hour was {R1.max(n).h} with {R1.max(n).n} trips.", hours).kept == [
        "The busiest hour was 17 with 250 trips [R1]."
    ]
    assert "does not say" in reason("There were {R1.r1.n} trips.", hours)
    assert "belongs to 8, not 17" in reason("At {R1.r2.h} there were {R1.r1.n} trips.", hours)


@pytest.mark.parametrize(
    "text",
    [
        "Verdun was the busiest borough.",
        "{R1.r2.borough} was the busiest borough.",
        "The quietest borough was {R1.r1.borough}.",
        "The second busiest was {R1.r3.borough}.",
        "Most trips happen in summer.",
    ],
)
def test_a_ranking_needs_a_row_that_ranks_there(text):
    assert "not backed by a row that ranks there" in reason(text)


def test_a_correct_ranking_is_kept():
    assert check("The busiest was {R1.r1.borough}. The second busiest was {R1.r2.borough}.").passed


def test_the_end_of_a_limited_list_is_not_the_lowest():
    top = result(BY_BOROUGH + " limit 3", BOROUGHS.columns, BOROUGHS.rows)

    assert check("The busiest was {R1.r1.borough}.", top).passed
    assert "ranks there" in reason("The quietest was {R1.r3.borough}.", top)


def test_a_single_filtered_row_does_not_rank_first():
    sql = "select borough, sum(trips) as trips from daily_borough where borough = 'Ville-Marie' group by 1"

    assert "ranks there" in reason("The busiest was {R1.r1.borough}.", result(sql, SCOPED.columns, SCOPED.rows))
    assert check(
        "The busiest was {R1.r1.borough}.", result(BY_BOROUGH + " limit 1", BOROUGHS.columns, BOROUGHS.rows[:1])
    ).passed


@pytest.mark.parametrize(
    "sql",
    [
        "select 9999999 as trips",
        "select 9999999 as trips from trips limit 1",
        "with x as (select 9999999 as trips) select trips from x",
    ],
)
def test_a_constant_in_the_sql_is_not_data(sql):
    assert "constant in the SQL" in reason("There were {R1.r1.trips} trips.", result(sql, ["trips"], [[9999999]]))


def test_numbers_that_claim_nothing_about_the_data_are_free():
    assert check("In 2025 the top 3 boroughs were these.").passed
    assert "writes 10" in reason("The top 10 boroughs were these.")
    assert check("Of trips over 30 minutes, {R1.r1.borough} had {R1.r1.trips}.", question_numbers={"30"}).passed
    assert "writes 900000" in reason("Yes, Verdun had 900000 trips.", question_numbers={"900000"})


def test_a_number_inside_a_name_from_the_data_is_not_a_claim():
    stations = result(
        "select station, departures_2025 as n from stations",
        ["station", "n"],
        [["10e Avenue / Masson", 20], ["A / B", 5]],
    )

    assert check("10e Avenue / Masson had {R1.r1.n} departures.", stations).passed


def test_sentences_split_on_punctuation_lines_and_bullets():
    text = "Trips rose. {R1.r1.borough} led [R1]. Median was {R1.r1.x} min.\n- One\n2. Two"

    assert split_sentences(text) == ["Trips rose.", "{R1.r1.borough} led.", "Median was {R1.r1.x} min.", "One", "Two"]


@pytest.mark.parametrize(
    "text",
    [
        "{R1.r1.borough} was the busiest borough in 2025, with {R1.r1.trips} trips.",
        "The busiest borough was {R1.max(trips).borough} with {R1.max(trips).trips} trips.",
        "The busiest borough in 2025 was Ville-Marie with {R1.r1.trips} trips.",
        "Ville-Marie was the busiest in 2025 with {R1.r1.trips} trips.",
        "{R1.r1.borough} is the borough with the most trips.",
        "{R1.r1.borough} had more trips than any other borough.",
        "{R1.r1.borough} ranked first among all boroughs.",
    ],
)
def test_a_scoped_run_cannot_rank_boroughs(text):
    assert "only sees Ville-Marie" in reason(text, SCOPED, scope=Scope(VILLE_MARIE))


@pytest.mark.parametrize(
    "text",
    [
        "{R1.r1.borough} had {R1.r1.trips} trips in 2025.",
        "This data covers only Ville-Marie, so I cannot say which borough was the busiest.",
        "It isn't possible to name the busiest borough from this data.",
    ],
)
def test_a_scoped_run_keeps_claims_about_its_own_borough(text):
    assert check(text, SCOPED, scope=Scope(VILLE_MARIE)).passed


def test_a_scoped_run_can_rank_its_stations_and_its_destinations():
    stations = result(
        "select station, departures_2025 as n from stations order by 2 desc limit 2",
        ["station", "n"],
        [["A / B", 9], ["C / D", 5]],
    )
    ends = result(
        "select end_borough, count(*) as n from trips group by 1 order by 2 desc",
        ["end_borough", "n"],
        [[VILLE_MARIE, 9], [PLATEAU, 5]],
    )

    assert check("The busiest station in the borough is {R1.r1.station}.", stations, scope=Scope(VILLE_MARIE)).passed
    assert check("{R1.r1.end_borough} was the top destination borough.", ends, scope=Scope(VILLE_MARIE)).passed


MONTHS = result(
    "select strftime(day, '%Y-%m') as month, sum(trips) as trips from daily_borough group by 1 order by 1",
    ["month", "trips"],
    [["2025-01", 72692], ["2025-02", 43707], ["2025-07", 2321461], ["2025-12", 99900]],
)


def test_a_month_name_is_the_name_of_its_row():
    assert check("July had {R1.r3.trips} trips and {R1.r1.month} had {R1.r1.trips}.", MONTHS).passed
    assert "belongs to 2025-02, not 2025-12" in reason(
        "December had the fewest trips of the year, at {R1.min(trips).trips} in {R1.min(trips).month}.", MONTHS
    )
    assert "belongs to 2025-02, not 2025-12" in reason("In décembre there were {R1.r2.trips} trips.", MONTHS)

    numbered = result(
        "select month(day) as month, sum(trips) as n from daily_borough group by 1", ["month", "n"], [[1, 5], [7, 90]]
    )
    assert check("July had {R1.r2.n} trips.", numbered).passed
    assert "belongs to 1, not 7" in reason("July had {R1.r1.n} trips.", numbered)


def test_a_month_name_does_not_name_a_single_day():
    days = result(
        "select day, sum(trips) as n from daily_borough group by 1",
        ["day", "n"],
        [["2025-07-01", 5], ["2025-07-02", 9]],
    )

    assert "does not say what 9 is about" in reason("July had {R1.r2.n} trips.", days)


def test_the_busiest_hour_is_ranked_by_its_trips_not_by_the_hour():
    hours = result(
        "select hour(started_at) as h, count(*) as n from trips group by 1", ["h", "n"], [[17, 250], [23, 100]]
    )

    assert check("The busiest hour starts at {R1.max(n).h}:00.", hours).kept == [
        "The busiest hour starts at 17:00 [R1]."
    ]
    assert "ranks there" in reason("The busiest hour is {R1.r2.h}.", hours)
    assert "writes 30" in reason("The busiest hour starts at {R1.max(n).h}:30.", hours)


def test_a_plural_names_its_row():
    kinds = result(
        "select kind, avg(trips) as n from daily_borough group by 1",
        ["kind", "n"],
        [["weekday", 40299.1], ["weekend", 35400.5]],
    )

    assert check("Weekdays averaged {R1.r1.n} trips.", kinds).passed


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("{R1.r1.t:million} million trips.", "14.2 million trips [R1]."),
        ("{R1.r1.s:pct}% of trips.", "32.7% of trips [R1]."),
        ("{R1.r1.s:pct} percent of trips.", "32.7% of trips [R1]."),
        ("{R1.r1.d:minutes} minutes.", "10.5 minutes [R1]."),
    ],
)
def test_a_unit_the_format_already_writes_is_not_repeated(text, shown):
    totals = result(
        "select sum(trips) as t, avg(trips) as s, max(avg_duration_s) as d from daily_borough",
        ["t", "s", "d"],
        [[14193509, 0.3271, 631]],
    )

    assert check(text, totals).kept == [shown]


@pytest.mark.parametrize(
    "aggregate", ["round(avg(avg_duration_s), 0)", "median(median_duration_s)", "quantile_cont(avg_duration_s, 0.5)"]
)
def test_an_average_of_daily_averages_is_dropped(aggregate):
    sql = f"select sum(trips) as trips, {aggregate} as d from daily_borough where month(day) in (6, 7, 8)"
    summer = result(sql, ["trips", "d"], [[6829889, 1467.0]])

    assert "already averages" in reason("Summer trips averaged {R1.r1.d:minutes}.", summer)
    assert check("Summer had {R1.r1.trips} trips.", summer).passed


def test_a_weighted_average_is_kept():
    sql = "select sum(avg_duration_s * trips) / sum(trips) as d from daily_borough"

    assert check("Trips averaged {R1.r1.d:minutes}.", result(sql, ["d"], [[880.3]])).passed


def test_the_row_can_be_left_out_when_there_is_only_one():
    assert check("The median was {R1.median_s:minutes}.", MEDIAN).kept == ["The median was 10.5 minutes [R1]."]


@pytest.mark.parametrize("hyphen", ["\u2010", "\u2011"])
def test_a_typographic_hyphen_does_not_hide_a_name(hyphen):
    name = VILLE_MARIE.replace("-", hyphen)

    assert "belongs to Le Plateau-Mont-Royal, not Ville-Marie" in reason(
        f"{name} had {{R1.r1.trips}} trips, ahead of Le Plateau-Mont-Royal."
    )
    assert "only sees Ville-Marie" in reason(
        f"{name} was the busiest in 2025 with {{R1.r1.trips}} trips.", SCOPED, scope=Scope(VILLE_MARIE)
    )


def test_a_format_written_after_the_braces_still_applies():
    assert check("It lasts {R1.r1.median_s}:minutes, or {R1.r1.median_s:minutes}.", MEDIAN).kept == [
        "It lasts 10.5 minutes, or 10.5 minutes [R1]."
    ]


def test_one_row_of_totals_does_not_have_to_mention_its_text_columns():
    sql = "select sum(trips) as trips, max(day)::text as last_day from daily_borough"
    totals = result(sql, ["trips", "last_day"], [[224281, "2025-12-31"]])
    named = result(BY_BOROUGH + " limit 1", BOROUGHS.columns, BOROUGHS.rows[:1])

    assert check("Outremont had {R1.r1.trips} trips.", totals).passed
    assert "does not say" in reason("Ville-Marie had {R1.r1.trips} trips.", named)


SEASONS = result(
    "select season, sum(trips) as n, count(day) as days from daily_borough group by 1",
    ["season", "n", "days"],
    [["winter", 216129, 90], ["summer", 6829889, 92]],
)


@pytest.mark.parametrize(
    "text",
    [
        "There were {R1.r2.n} trips in summer and {R1.r1.n} in winter.",
        "It ranged from {R1.r1.n} in {R1.r1.season} to {R1.r2.n} trips a year in {R1.r2.season}.",
    ],
)
def test_a_name_may_follow_its_number_when_every_number_has_one(text):
    assert check(text, SEASONS).passed


@pytest.mark.parametrize(
    "text",
    [
        "There were {R1.r1.n} trips in summer and {R1.r2.n} in winter.",
        "Summer was the quietest, at {R1.min(n).n} trips in {R1.min(n).season}.",
        "Of {R1.r2.days} days, summer had {R1.r1.n} trips, ahead of winter.",
        "There were {R1.r2.n} trips in summer, and winter had {R1.r2.n}.",
    ],
)
def test_a_name_after_a_number_does_not_excuse_a_wrong_name(text):
    assert "belongs to" in reason(text, SEASONS)


def test_a_row_named_by_two_columns_can_have_a_name_on_each_side():
    monthly = result(
        "select borough, strftime(day, '%Y-%m') as month, sum(trips) as n from daily_borough group by 1, 2",
        ["borough", "month", "n"],
        [[VILLE_MARIE, "2025-07", 90], [VILLE_MARIE, "2025-08", 80]],
    )

    assert check("Ville-Marie had {R1.r1.n} trips in 2025-07 and {R1.r2.n} in August.", monthly).passed
    assert "belongs to 2025-08" in reason("Ville-Marie had {R1.r2.n} trips in 2025-07.", monthly)
