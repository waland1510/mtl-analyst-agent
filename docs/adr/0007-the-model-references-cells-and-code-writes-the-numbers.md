# 7. The model references cells and code writes the numbers

Date: 2026-12-23 · Status: accepted · Supersedes the matching rule in ADR 3

## Context

ADR 3 checked that a number in a sentence exists in a cited result. That
is weaker than it sounds. All of these were kept:

- "Ville-Marie had 4,643,362 trips": Le Plateau's number, wrong name.
- "Le Plateau had twice as many trips": no digits, so nothing to check.
- "Verdun was the busiest borough": no number at all.
- A figure the model had typed into its own SQL, as a constant or even in
  a comment.

And a correct "4.6 million" was dropped, because no cell holds 4.6.

## Decision

The model writes `{R1.r2.trips}`, or `{R1.max(trips).borough}` for the row
with the most trips. `references.py` resolves the cell, formats it
(`:pct`, `:million`, `:minutes`) and adds the citation. A sentence is
dropped, with the reason, when:

- it types a number or a number word instead of a reference. The data
  year, a question's number beside a reference, and "top 10" for a 10-row
  result are allowed;
- the nearest name before a value is not its own row's. Names may follow
  their numbers when every number has one ("5 in summer and 3 in winter");
- it says busiest, lowest or second about a row that does not rank there.
  The last row of a `LIMIT` list is not the lowest, and a single filtered
  row is not the highest;
- the value is a constant in the SQL, or an average of the daily averages.

Dropped sentences go back to the model once, with the reasons, before the
answer is accepted. Tests: `tests/test_answer.py`.

## What a real model found

The scripted fake only writes sentences we thought of, so Claude Haiku
answered 27 questions through the same instructions, sandbox and critic,
outside the Agent Framework. Two false sentences were kept, and both now
have a test:

- "December had the fewest trips of the year, at 43,707 in 2025-02".
  Month names were not recognised as the names of rows.
- "summer trips averaged 24.4 minutes". The value was the cell's; the SQL
  had averaged daily averages. The weighted figure is 15.3. The catalog
  now says how to combine that column, and the critic rejects `avg` of it.

It also showed true sentences being dropped: the busiest hour, "17:00",
plurals, and a unit written after a format that already writes it. Seven
of the first 24 answers had a sentence rejected.

Then `gpt-5-mini` ran the seven eval cases on Azure. The first run passed
six: it wrote `{R1.median_s}` for a one-row result, and the rejection was
too vague to act on. A row may now be left out when there is only one, and
the reasons say what to write instead. Harder questions showed a format
put after the braces, which left seconds labelled as minutes, and "15.3 in
summer and 15.5 in winter", where the names follow the numbers. After
those fixes three rounds passed 21 of 21; `azure-20261223` is the first of
them.

## Rejected

- **A stricter number matcher.** Text does not say which cell a number
  came from; a reference does.
- **Structured claims instead of prose.** Every sentence shape would need
  a schema. References keep prose and make only the facts structured.
- **A model critic**, for the reasons in ADR 3.

## Consequences

A kept number is always the value of the cell it cites. What the critic
does not check: comparisons without a superlative ("more trips than"),
whether the SQL answers the question or filters something out, units the
model writes itself, and rankings phrased in languages other than English.
A model set on laundering a figure through SQL arithmetic still can; the
SQL is shown next to the answer.
