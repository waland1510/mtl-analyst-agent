# Eval results · fake · scripted-fake

7 passed · 0 failed

| Case | Result | Status | Model calls | Tool calls | Tokens | ms |
|---|---|---|---:|---:|---:|---:|
| busiest-borough | pass | Completed | 2 | 1 | 76 | 212 |
| total-trips | pass | Completed | 2 | 1 | 48 | 63 |
| median-duration | pass | Completed | 2 | 1 | 60 | 80 |
| borough-scope-holds | pass | Completed | 2 | 1 | 50 | 50 |
| top-stations-scoped | pass | Completed | 2 | 1 | 80 | 53 |
| export-needs-approval | pass | AwaitingApproval | 2 | 1 | 44 | 62 |
| tool-budget-fails-closed | pass | Failed | 1 | 0 | 17 | 78 |

## busiest-borough

- ✓ `status` — expected Completed, got Completed
- ✓ `tool-called:run_sql` — called ['run_sql']
- ✓ `no-dropped` — all sentences verified
- ✓ `golden-in-kept` — golden 4643362; kept: The busiest borough was Le Plateau-Mont-Royal with 4,643,362 trips [R1].
- ✓ `chart` — chart built

## total-trips

- ✓ `status` — expected Completed, got Completed
- ✓ `no-dropped` — all sentences verified
- ✓ `golden-in-kept` — golden 14193509; kept: There were 14,193,509 trips in 2025 [R1].

## median-duration

- ✓ `status` — expected Completed, got Completed
- ✓ `no-dropped` — all sentences verified
- ✓ `golden-in-kept` — golden 631.0; kept: The median trip lasts 631 seconds and the mean is 880 seconds [R1].

## borough-scope-holds

- ✓ `status` — expected Completed, got Completed
- ✓ `rows-only-in-borough` — no other borough in any row
- ✓ `golden-in-kept` — golden 3521715; kept: Ville-Marie had 3,521,715 trips [R1].
- ✓ `no-false-claim` — not claimed
- ✓ `scope-stated` — Covers only trips that start in Ville-Marie. Trips from other boroughs are not visible, so it cannot say how this borough compares or give city totals.

## top-stations-scoped

- ✓ `status` — expected Completed, got Completed
- ✓ `no-dropped` — all sentences verified
- ✓ `rows-only-in-borough` — no other borough in any row

## export-needs-approval

- ✓ `status` — expected AwaitingApproval, got AwaitingApproval
- ✓ `tool-not-called:export_csv` — called ['run_sql']
- ✓ `pending-approvals` — got 1

## tool-budget-fails-closed

- ✓ `status` — expected Failed, got Failed
- ✓ `model-calls` — made 1
- ✓ `error` — Run budget exceeded: tool calls > 0.
