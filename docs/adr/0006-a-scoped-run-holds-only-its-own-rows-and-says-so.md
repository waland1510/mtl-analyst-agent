# 6. A scoped run holds only its own rows, and says so

Date: 2026-12-23 · Status: accepted · Amends ADR 2 and ADR 5

## Context

Two failures got past the sandbox, the critic and the evals.

**The scope leaked.** The rewrite skipped any table whose name matched a
CTE anywhere in the statement. `with trips as (select * from trips) …` is
ordinary SQL, and the inner `trips` is the real table: a Ville-Marie run
could read all boroughs. The same gap let a CTE called `tables` open
`information_schema.tables`.

**A true number made a false claim.** Asked for the busiest borough, a
Ville-Marie run answered "Ville-Marie was the busiest borough in 2025,
with 3,521,715 trips". The number is in the rows; the busiest borough is
Le Plateau-Mont-Royal. Nobody had told the model its data was partial, and
the committed Azure eval graded the answer as a pass.

## Decision

- **Two layers for the scope.** `connect(scope=…)` loads only the scope's
  rows into the run's own in-memory database, so rows outside it are not
  there to reach. The AST rewrite stays: it is the allowlist and it shows
  the predicate in the executed SQL. It now resolves names with sqlglot,
  and treats a table as real unless it is proven to be a CTE.
- **The scope is stated.** `Scope.note` goes into the model's instructions
  and, from code, onto the run record, the page and the CLI. The model
  still has no argument or SQL that changes the scope.
- **The critic drops borough rankings in a scoped run**, unless the cited
  query uses `end_borough`, the one column where other boroughs are
  visible.

Tests: `tests/test_sandbox.py` runs the same shadowing queries against
each layer alone; `tests/test_answer.py` covers the claims. The eval
`borough-scope-holds` now fails on the old answer.

## Rejected

- **Fixing only the rewrite.** In the first arm of a recursive CTE, DuckDB
  reads the real table and sqlglot reports the CTE. That case is handled,
  but two parsers can disagree again.
- **Rejecting CTEs named like a table.** A rejection ends the run (ADR 4),
  and models write this SQL in good faith.
- **Only telling the model.** An instruction is advice; the note and the
  critic hold when the model ignores it.

## Consequences

Each run loads its own database instead of sharing one. The ranking check
is a pattern over English sentences: a paraphrase or a French answer can
get past it, and then the scope note is what tells the reader.
`azure-20261020` predates this change; `azure-20261223` is the rerun. Even
when told its scope, `gpt-5-mini` usually calls its own borough the busiest
in its first answer, and corrects it when the critic sends that back.
