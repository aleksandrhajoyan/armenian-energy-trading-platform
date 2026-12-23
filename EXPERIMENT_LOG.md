# Experiment Log

Engineering notebook for ML and related empirical work.

**Status.** One synthetic engineering experiment has been verified. The repository contains its versioned generation rule. No trained weights have been stored.

Use a new heading per run. Copy the template below.

---

## Template

```markdown
### Date
YYYY-MM-DD

### Experiment ID
EXP-YYYYMMDD-NN

### Objective
One paragraph: hypothesis or question.

### Dataset / version
Name, grain (interval), date range, row counts, fixture or storage path. Do not commit large raw dumps.

### Features
Canonical contracts used (e.g. ConsumptionRecord, WeatherRecord) and derived features.

### Model
Family and library (XGBoost / LightGBM / Prophet / other). Not an LLM.

### Hyperparameters
Explicit list or reference to a committed config file.

### Train / validation strategy
Walk-forward, holdout dates, purge/embargo. Timezone of splits.

### Metrics
Named metrics with units (MW error, price error in stated currency). Include baseline.

### Result
Pass/fail vs objective. Numbers.

### Failure / lesson
What broke or misled. Include data-quality issues routed via ACL/DLQ.

### Artifact location
Path or URI. Trained weights should remain gitignored unless a chunk explicitly versions a tiny fixture model.
```

---

## Runs

## EXP-20261223-01

Chunk 288 is local, unpublished and pending AramArch9 review.

### Date
2026-12-23

### Experiment ID
EXP-20261223-01

### Objective
Check that the offline pipeline can reproduce a three-way comparison for one synthetic consumer, preserving input availability, eligible training rows and aligned evaluation evidence.

### Dataset / version
[synthetic-consumer-load-hourly v1](DATA_CONTRACTS.md#chunk-288--synthetic-consumer-load-experiment) contains 360 hourly instantaneous MW observations for `synthetic-load` from January 1–15, 2026 UTC. The [generator](scripts/run_synthetic_consumer_load_experiment.py) declares each value final five minutes later. The 35,281-byte observation encoding has SHA-256 `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c`.

### Features
Each `ConsumptionRecord` supplies instantaneous MW. Use the exact 24-hour lag for persistence and daily OLS. Two-feature OLS also uses the exact 168-hour lag. No imputation or resampling.

### Model
Previous-day persistence copies the daily lag. The two existing Consumer Load ordinary least squares implementations fit an intercept using Python binary64 arithmetic.

### Hyperparameters
Fixed lags and intercepts. No tuning, scaling, regularization or random sampling.

### Train / validation strategy
January 1–7 provide 168 context hours. Each candidate used its own 168 eligible January 8–14 training rows. The fit cutoff was January 14 at 23:20 UTC. Lags had to precede the prior day's 23:30 issue and all training inputs and labels had to precede fit. The single holdout day was January 15, issued January 14 at 23:30. Truth closed January 16 at 00:00 inclusive. No additional purge or embargo. All 192 intended targets were retained with zero exclusions.

### Metrics
ADR-158 delegated mean absolute error in MW on the 24 predeclared common hours. Each method had 24 eligible inputs, 24 eligible actuals and 24 produced cases out of 24 intended.

| Method | MAE (MW) | Maximum absolute error (MW) |
| --- | ---: | ---: |
| Previous-day persistence | 0.6302083333333334 | 0.75 |
| Lag-24h OLS | 0.602935417047164 | 0.8211848588027584 |
| Lag-24h + lag-168h OLS | 0.08331764432242043 | 0.18725870987866555 |

### Result
The reproducibility objective passed. Two separate executions returned identical 54,603-byte JSON outputs with SHA-256 `b4b5fa710f0acf00517c82575156b89b16cd54c4f024a2b46e30bce891e11adb`.

| Fit | Daily coefficient | Weekly coefficient | Intercept (MW) |
| --- | ---: | ---: | ---: |
| Lag-24h OLS | 0.8868030370235082 | — | 0.3824765069881111 |
| Lag-24h + lag-168h OLS | 0.09844606712598938 | 0.9314802880961279 | 0.01616350506229214 |

An independent standard-library rational calculation used raw sums for daily OLS and elimination on the uncentered three-column normal equations for two-feature OLS. Maximum absolute differences were `1.705797981368427e-15` for the five parameters, `1.52331814647888e-15` MW for both the 72 predictions and 72 absolute errors, and `3.580358748601231e-16` MW for the three MAEs. The verification tolerance of `1e-12` allows binary64 rounding across 168-row sums, products and subtractions, including cancellation near zero. It never applies to cohort alignment.

### Failure / lesson
The generated daily and weekly shapes repeat by construction. This complete day exercises the engineering path but offers no evidence of Armenian market accuracy, partner-data performance, seasonal generalization, commercial profitability or production readiness. No model was selected. Missing and late data were tested separately.

### Artifact location
The [runner](scripts/run_synthetic_consumer_load_experiment.py) and [offline operation](src/energy_trading/ml/consumer_load/synthetic_experiment.py) are local Chunk 288 sources over published Chunk 287 `a5088687dfe37c0ec03176b91cd8aff6d5e871d1`. Reproduce from the repository root with the existing locked environment.

```powershell
.\.venv\Scripts\python.exe -B scripts/run_synthetic_consumer_load_experiment.py
```

Recorded on Windows 11 AMD64 with CPython 3.12.14, Pydantic 2.13.5 and uv 0.12.5. The working `uv.lock` SHA-256 was `2d7c97d1f18cd9130cfeea60919e452a865c7cf802b01f33f83a90eeff9b2440`. The external `Aram-Chunk288-review.zip` contains both raw outputs, `Aram-Chunk288-experiment-results.json`, source hashes and independent calculations. No trained weights or generated output files are stored in the checkout.
