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

Chunk 293 was published as `0be97b7773af062b13bb44a3b30cfacc11d054ff` with direct lightweight tag `chunk-293`, tree `2cb31e7eff7194d5bd33cd368b3444e26f9295b5`, sole parent `134bd53724914d9ac5aa49e809e538017676c888` and subject `feat: forecast a full UTC day of consumer load from a local CSV`. The standalone Windows command below forecasts one consumer's next UTC day using previous-day persistence. Its output is an offline baseline. Forecast accuracy on real data and operational DAM eligibility remain unverified.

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

### Benchmark a consumer's historical load

Chunk 294 is local, unpublished and pending AramArch10 review.

Use [the historical benchmark](scripts/run_consumer_load_benchmark.py) to measure previous-day persistence on one pseudonymous consumer. It reports every intended UTC hour, including missing forecasts and missing actuals. It assumes hypothetical availability and finality. It cannot establish receipt history, operational replay, production accuracy, market eligibility or profitability.

From the repository root in Windows PowerShell, use the locked Python environment with the project installed. This example creates two invented files in a fresh directory under TEMP. Use a trusted local Windows parent outside every registered worktree. If TEMP is redirected, set `$inputs` to a new directory under such a parent before creating it. Keep the directory and files stable during both calls. The command reads a single regular file and creates no directories or output files.

```powershell
$inputs = Join-Path $env:TEMP ("AramHistory-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $inputs | Out-Null
$rows = @("consumer_id,timestamp,value_mw")
$dates = @("2026-09-30", "2026-10-01", "2026-10-02")
$loads = @(10, 12, 11)
foreach ($i in 0..2) {
    foreach ($hour in 0..23) {
        $rows += "C001,{0}T{1:D2}:00:00Z,{2}" -f $dates[$i],$hour,$loads[$i]
    }
}
$rows | Set-Content -LiteralPath (Join-Path $inputs "C001-history.csv") -Encoding ASCII
$rows[0..($rows.Count - 2)] | Set-Content -LiteralPath (Join-Path $inputs "C001-partial.csv") -Encoding ASCII
foreach ($file in "C001-history.csv", "C001-partial.csv") {
    .\.venv\Scripts\python.exe -B scripts\run_consumer_load_benchmark.py `
      --input-directory $inputs `
      --instantaneous-mw-csv $file `
      --consumer-id "C001" `
      --from-day 2026-10-01 `
      --through-day 2026-10-02 `
      --first-issue-at 2026-09-30T23:30:00Z `
      --assume-final-after-minutes 10 `
      --run-prefix "benchmark-C001"
    if ($LASTEXITCODE -ne 0) { throw "Benchmark failed with exit $LASTEXITCODE" }
}
```

The complete file contains 24 readings at each of 10, 12 and 11 MW. The partial file omits only the last actual. The model still has its lag, so the second report retains the forecast of 12 MW for October 2 at 23:00 UTC and marks `missing_actual`. Both commands exit 0.

| Population | Produced | Scored | MAE (MW) | Mean signed error (MW) | Max absolute error (MW) |
| --- | ---: | ---: | ---: | ---: | ---: |
| October 1, complete | 24 | 24 | 2 | −2 | 2 |
| October 2, complete | 24 | 24 | 1 | +1 | 1 |
| Complete, pooled | 48 | 48 | 1.5 | −0.5 | 2 |
| Partial, pooled | 48 | 47 | 71/47 | −25/47 | 2 |

Signed error is forecast minus actual. Positive values mean overforecasting, negative values underforecasting. Each scored hour contributes equally to pooled metrics. Coverage always uses every intended hour. The second report has 100% input and forecast coverage and 97.92% truth and scoring coverage. Daily metrics show `N/A` if no hours score.

For your own file, supply all eight options once. Use an absolute local directory and a plain CSV filename, without redirection, traversal or network paths. The [input contract](DATA_CONTRACTS.md#chunk-294--file-driven-retrospective-consumer-load-persistence-evaluation) requires a UTF-8 CSV (optional BOM) of at most 131,072 bytes with the exact header shown above. Each present UTC hour must have one immutable instantaneous active-power measurement in finite nonnegative MW with an explicit timestamp offset. No averaging, conversion, resampling or filling occurs. Invalid rows, duplicates and unexplained diagnostics reject the file.

Choose 1–31 inclusive UTC evaluation dates. Only the preceding day and those evaluation days may appear. The first issue must fall within that preceding UTC day. Issues repeat every 24 hours. Each reading is assumed final and available after the declared 0–1,440 minutes. A lag must be final strictly before issue. Actuals may finalize through the next midnight inclusive. With the same 23:30 issue and a 30-minute delay the 23:00 lag arrives exactly at issue, so at most 23 forecasts per day are possible.

Exit 0 includes partial coverage with at least one score. Exit 1 means acquisition, validation, inference, arithmetic or an empty overall cohort prevented a report. Exit 2 indicates invalid syntax or unsupported format. Errors go to stderr without a partial numerical report.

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
