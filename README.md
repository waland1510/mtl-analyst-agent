# mtl-analyst-agent

[![ci](https://github.com/waland1510/mtl-analyst-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/waland1510/mtl-analyst-agent/actions/workflows/ci.yml)

An analyst agent over Montréal open data (BIXI bike-share trips, 2025),
in Python on the Microsoft Agent Framework. The model writes SQL; it never
runs it. Every query goes through a sandbox that rewrites the AST to
inject the caller's row-level scope, allows only catalog reads, and
enforces a query count and a timeout. A scoped run's database holds only
its own rows, and its answer says what it covers. The model never
writes a number either: it references a cell, and code checks the claim,
fills in the value and cites it.

Sibling of [condo-agents](https://github.com/waland1510/condo-agents)
(.NET, retrieval over documents). Same posture, different question: there
the model drives control flow; here it writes code.

Status: steps 1 to 8 of the [plan](docs/plan.md) are done. The same seven
eval cases run on the scripted fake in CI and against Foundry `gpt-5-mini`
([ADR 5](docs/adr/0005-azure-mode-through-the-python-agent-framework.md));
both result files are committed. The Azure file is from October and predates
ADRs 6 and 7. The optional LangGraph adapter (step 9) is not started.

```mermaid
flowchart LR
    Q[Question + scope] --> A[Analyst agent<br/>gpt-5-mini or scripted fake]
    A -- run_sql --> S{Sandbox<br/>parse · allowlist · rewrite scope · limit}
    S --> D[(DuckDB<br/>BIXI 2025)]
    D --> R[Result Rn]
    R --> A
    A -- "text with cell references + chart request" --> C[Critic in code<br/>checks each claim, writes the numbers]
    C -. rejected once, with reasons .-> A
    C --> K[Kept sentences]
    C --> X[Dropped, with reason]
    R --> G[Chart built from rows]
    A -. export_csv .-> H[Human approval<br/>run paused on disk]
```

## Run

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                   # 143 tests, no network: the data is checked in
python -m mtl_analyst evals                 # 7 cases, writes evals/results/latest.md
python -m mtl_analyst ask "Which borough was the busiest in 2025?"
python -m mtl_analyst ask --borough "Ville-Marie" "Which borough was the busiest?"   # sees only itself
python -m mtl_analyst serve                 # http://127.0.0.1:8000 — ask, watch SQL and rows, approve

# Azure mode: the same commands with
export MTL_MODE=azure MTL_FOUNDRY_ENDPOINT=https://<account>.services.ai.azure.com \
       MTL_CHAT_DEPLOYMENT=gpt-5-mini MTL_AZURE_CLI_SUBSCRIPTION="<subscription in the owning tenant>"
```

## Reading guide

1. [ADR 7](docs/adr/0007-the-model-references-cells-and-code-writes-the-numbers.md),
   [answer.py](src/mtl_analyst/answer.py) and
   [references.py](src/mtl_analyst/references.py): the model points at
   cells, code writes the numbers, and a sentence survives only if its
   references support it. [ADR 3](docs/adr/0003-numbers-are-verified-by-code-against-returned-rows.md)
   is where this started and what it missed.
2. [ADR 2](docs/adr/0002-scope-is-rewritten-into-the-sql-ast.md) and
   [sandbox.py](src/mtl_analyst/sandbox.py): the boundary is the rewritten
   AST. [test_sandbox.py](tests/test_sandbox.py) asks for other boroughs by
   name and gets nothing.
   [ADR 6](docs/adr/0006-a-scoped-run-holds-only-its-own-rows-and-says-so.md)
   is how that boundary leaked, and the second layer that closed it.
3. [ADR 4](docs/adr/0004-sandbox-rejections-and-budgets-end-the-run.md)
   and [runtime.py](src/mtl_analyst/runtime.py): budgets in middleware,
   and why a rejected statement ends the run instead of being retried.
4. [orchestrator.py](src/mtl_analyst/orchestrator.py): one agent, the
   critic, the chart, the approval pause and the file-backed run.
5. [evals/results/latest.md](evals/results/latest.md) and
   [evals/results/azure-20261020.md](evals/results/azure-20261020.md):
   cases graded on status, tools, scope leakage and whether the golden
   SQL's value appears in a kept sentence, on the fake and on `gpt-5-mini`.
6. [catalog.py](src/mtl_analyst/catalog.py): the only three tables the model
   can name, and the text it is told about them.
7. [data/README.md](data/README.md): where the data comes from and how the
   three small files were derived from the 2.8 GB export.
