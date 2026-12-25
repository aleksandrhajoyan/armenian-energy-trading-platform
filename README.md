# AI Energy Trading Platform (Armenian Day-Ahead Market)

Multi-agent decision-support system for participation in Armenia’s electricity Day-Ahead Market (DAM). The long-term design is a 13-agent workflow: regulatory and commercial constraints, parallel market-intelligence ingestion, ML-based load and price forecasts, portfolio risk, bid strategy, clearing, and settlement.

## Architectural philosophy

- **Clean Architecture.** Domain is innermost. Application depends on domain and owns ports. Infrastructure and `ml` are outer implementation layers wired by the API / composition root. Domain rules do not depend on frameworks, databases, or vendors.
- **Anti-Corruption Layer (ACL).** External data never reaches agents, ML models, or domain services directly. Infrastructure adapters normalize every source into canonical Pydantic contracts.
- **ML ≠ LLM.** Numerical forecasts are produced by ML components behind application ports. Language models reason over documents and news; they do not invent megawatts or prices. Agents never import concrete ML libraries.
- **Thin orchestration.** LangGraph (planned) routes work and owns retries/fallback. Nodes depend on application abstractions. Business formulas live in domain, application services, or ML — not in graph nodes.

## Technology direction

Python 3.12, uv, FastAPI, asyncio, Pydantic, LangGraph (planned), PostgreSQL/TimescaleDB, Qdrant, Redis, XGBoost, LightGBM, optional Prophet baseline, n8n/Python scrapers, Docker Compose. Development target: Windows 11 + WSL2 under tight local RAM/VRAM budgets.

The repository includes structured CSV and Excel adapters, application agents, forecasting baselines and standalone offline demonstrations. Individual commands support specific subsets of these capabilities.

## Current status

Chunk 293 is local, unpublished and pending AramArch10 review. The standalone Windows command below forecasts one consumer's next UTC day using previous-day persistence. Its output is an offline baseline. Forecast accuracy on real data and operational DAM eligibility remain unverified.

### Forecast one UTC day from a local CSV

From the repository root in PowerShell, use the locked Python 3.12 environment with the project installed. This example creates a new temporary directory and writes 24 invented instantaneous MW observations. Use a trusted, stable local Windows directory outside every checkout and registered worktree. If TEMP is redirected, choose a local parent instead. Keep the directory and file under operator control throughout the run. The checks assume no concurrent replacement.

```powershell
$inputs = Join-Path $env:TEMP ("AramLoad-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $inputs | Out-Null
$rows = @("consumer_id,timestamp,value_mw")
foreach ($hour in 0..23) {
    $mw = if ($hour -eq 16) { "3.000" } else { "$hour.125" }
    $rows += "C001,2026-09-30T{0:D2}:00:00Z,{1}" -f $hour,$mw
}
$rows | Set-Content -LiteralPath (Join-Path $inputs "C001-history.csv") -Encoding ASCII

.\.venv\Scripts\python.exe -B scripts\run_consumer_load_forecast.py `
  --input-directory $inputs `
  --instantaneous-mw-csv "C001-history.csv" `
  --consumer-id "C001" `
  --forecast-day 2026-10-01 `
  --issue-at 2026-09-30T23:30:00Z `
  --declare-available-at 2026-09-30T23:10:00Z `
  --run-id "offline-C001-20261001-01"
```

The example accepts 24 of 24 observations. The row for `2026-10-01T16:00:00Z` uses `2026-09-30T16:00:00Z` and reports `3.0` MW. The command reads the file once and writes only to the terminal. Use `--help` for the options.

Supply one plain CSV filename, at most 4,096 bytes, with the exact header shown above. Supply all preceding UTC hours exactly once, in any order. Use instantaneous active power in MW only. Enter the time the complete snapshot was available and a later issue time before UTC midnight. These declarations cannot establish actual receipt, revision history or eligibility to trade. See the [daily input contract](DATA_CONTRACTS.md#chunk-293--file-driven-24-hour-consumer-load-forecasting).

Exit 0 gives a complete report. Exit 1 indicates an acquisition, evidence or forecast failure. Exit 2 indicates invalid command syntax or an unsupported format such as XLSX. Failures leave standard output empty.

See [`CURRENT_STATE.md`](CURRENT_STATE.md) and [`ROADMAP.md`](ROADMAP.md).

## Development bootstrap

Requires [uv](https://docs.astral.sh/uv/) on the PATH. The project pins CPython 3.12 via `.python-version`. uv will provision that interpreter; do not point the project at a machine-specific Python path.

```text
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

Run the HTTP app (process health only):

```text
uv run uvicorn energy_trading.api.app:app --reload
```

Then `GET /api/v1/health`. A 200 response means this process is serving; it does not mean PostgreSQL, Redis, Qdrant, or models are available.

Copy [`.env.example`](.env.example) to `.env` locally if you want to override settings. `.env` is gitignored and is not required for startup.

## Documentation

| Document | Role |
| --- | --- |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Architecture source of truth |
| [`AGENTS.md`](AGENTS.md) | 13-agent specifications |
| [`DATA_CONTRACTS.md`](DATA_CONTRACTS.md) | Canonical data contracts (implemented) |
| [`API_CONTRACTS.md`](API_CONTRACTS.md) | API contracts (`GET /api/v1/health` and the standard error envelope implemented) |
| [`TESTING_STRATEGY.md`](TESTING_STRATEGY.md) | Test boundaries and quality toolchain |
| [`DECISIONS.md`](DECISIONS.md) | Architecture Decision Records |
| [`ROADMAP.md`](ROADMAP.md) | Implementation chunks |
| [`CURRENT_STATE.md`](CURRENT_STATE.md) | What exists vs what does not |
| [`EXPERIMENT_LOG.md`](EXPERIMENT_LOG.md) | ML experiment notebook |
| [`PRESENTATION_NOTES.md`](PRESENTATION_NOTES.md) | Demo and presentation tracking |
| [`.cursorrules`](.cursorrules) | Mandatory implementation rules |

## Warning

This is not a working trading platform. Do not add Docker, databases, or ML stacks until their implementation chunks.
