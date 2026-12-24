# Experiment Log

Engineering notebook for ML and related empirical work.

**Status.** Three synthetic engineering experiments have been verified across two versions of the same series. No trained weights have been stored.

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

### Publication reconciliation for EXP-20261223-01

Chunk 288 was published as `6728b46b10fce828db407f2c51fe1b7973ca8631` with direct lightweight tag `chunk-288`, tree `67c902c28b3627f6138dc1b1941ac9a31c6185ab`, sole parent `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` and subject `feat: run reproducible synthetic consumer load holdout comparison`. The local status and source description above record the original execution context. The published runner reproduced the same 54,603 bytes on December 23, 2026 with SHA-256 `b4b5fa710f0acf00517c82575156b89b16cd54c4f024a2b46e30bce891e11adb`.

## EXP-20261223-02

Chunk 289 is local, unpublished and pending AramArch9 review.

### Date
2026-12-23

### Experiment ID
EXP-20261223-02

### Objective
Measure previous-week persistence and the existing lag-24h + lag-168h OLS candidate on the same previously examined synthetic holdout under [ADR-278](DECISIONS.md#adr-278--independent-previous-week-persistence-and-aligned-two-feature-ols-evaluation-on-synthetic-consumer-load). This is a controlled retrospective engineering comparison.

### Dataset / version
[synthetic-consumer-load-hourly v1](DATA_CONTRACTS.md#chunk-288--synthetic-consumer-load-experiment) contains 360 hourly instantaneous MW observations for `synthetic-load`. Each observation becomes final five minutes later. The independent generator reproduces the original 35,281-byte fingerprint input with SHA-256 `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c`.

### Features
Weekly persistence copies the exact observation 168 elapsed UTC hours before the target. OLS uses that observation and the exact 24-hour lag. No interpolation, imputation or fallback.

### Model
The weekly baseline has no training step. The existing two-feature ordinary least squares implementation fits a signed intercept and two coefficients from 168 eligible training rows.

### Hyperparameters
Fixed lags and intercept. No scaling, tuning, regularization or random sampling.

### Train / validation strategy
All times are UTC in 2026. January 1 at 00:00 through January 7 at 23:00 provide context. Training covers [January 8 at 00:00, January 15 at 00:00). Fit occurred January 14 at 23:20. The 23:30 issue that day covers [January 15 at 00:00, January 16 at 00:00). Evaluation truth closes January 16 at 00:00 inclusive. Lags must precede issue. Training inputs and labels must also precede fit.

### Metrics
The qualification roster retained all 192 targets, including 168 training and 24 evaluation hours, with zero exclusions. The two methods produced 48 predictions. The delegated unweighted MAEs use the same 24 predeclared hours. Maxima come from the external verification.

| Method | Intended | Eligible inputs | Eligible truth | Scoreable | Produced | Common | MAE (MW) | Maximum absolute error (MW) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous-week persistence | 24 | 24 | 24 | 24 | 24 | 24 | 0.11979166666666667 | 0.25 |
| Lag-24h + lag-168h OLS | 24 | 24 | 24 | 24 | 24 | 24 | 0.08331764432242043 | 0.18725870987866555 |

### Result
The OLS daily coefficient was 0.09844606712598938, the weekly coefficient 0.9314802880961279 and the intercept 0.01616350506229214 MW. These parameters, 24 OLS predictions, 24 OLS absolute errors and the OLS MAE exactly matched EXP-20261223-01 in the same environment.

Two fresh executions exited zero with empty stderr and identical 94,677-byte JSON outputs. SHA-256 was `db47e4b0696a1fc7c3111ba3d06ad5fa89b2b6abd647b310f3482b44c7704f84`.

Independent standard-library rational arithmetic reconstructed the observations, availability, fingerprint, qualification, training design, weekly lookups and common roster. Elimination on the uncentered normal equations verified the fit. Identity, labels, timestamps, membership, counts and bytes matched exactly. The absolute tolerance of `1e-12` applied only to independent floating-point reference checks.

| Largest absolute discrepancy | Previous-week persistence | Lag-24h + lag-168h OLS |
| --- | ---: | ---: |
| Parameters | — | 1.705797981368427e-15 |
| Predictions (MW) | 0.0 | 1.52331814647888e-15 |
| Absolute errors (MW) | 0.0 | 1.52331814647888e-15 |
| MAE (MW) | 4.625929269271485e-18 | 3.580358748601231e-16 |
| Maximum absolute error (MW) | 0.0 | 1.0233161454603074e-15 |

### Failure / lesson
This single synthetic day was already examined in EXP-20261223-01. Daily and weekly patterns repeat by construction. The measurements establish reproducibility on this fixture only. They provide no evidence of generalization to real loads. No production model choice or commercial conclusion follows.

### Artifact location
The [weekly runner](scripts/run_synthetic_consumer_load_weekly_experiment.py) invokes the [weekly experiment](src/energy_trading/ml/consumer_load/synthetic_weekly_experiment.py) on the local Chunk 289 candidate based on published Chunk 288. Reproduce from the repository root with the locked environment.

```powershell
.\.venv\Scripts\python.exe -B scripts/run_synthetic_consumer_load_weekly_experiment.py
```

Windows 11 AMD64, CPython 3.12.14, Pydantic 2.13.5 and uv 0.12.5. The working `uv.lock` SHA-256 was `2d7c97d1f18cd9130cfeea60919e452a865c7cf802b01f33f83a90eeff9b2440`. The external `Aram-Chunk289-review.zip` contains the raw runs, `Aram-Chunk289-experiment-results.json`, historical reproduction, observed cohorts, independent calculations and source identities. No generated output or fitted weights are stored in the checkout.

### Publication reconciliation for EXP-20261223-02

Chunk 289 was published as `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` with direct lightweight tag `chunk-289`, tree `95425666c88e6e060535fb3cbc8c5ce53abf4cbf`, sole parent `6728b46b10fce828db407f2c51fe1b7973ca8631` and subject `feat: compare weekly persistence with two-feature consumer load OLS`. The local status above describes the original execution. Its evidence remains unchanged. Both published runners reproduced their recorded bytes during the following experiment.

## EXP-20261223-03

Chunk 290 is local, unpublished and pending AramArch9 review.

### Date
2026-12-23

### Experiment ID
EXP-20261223-03

### Objective
Measure previous-week persistence and the existing lag-24h + lag-168h OLS candidate on seven consecutive synthetic UTC days under [ADR-279](DECISIONS.md#adr-279--seven-rolling-origins-for-synthetic-consumer-load). Keep the January 15 control outside the aggregate.

### Dataset / version
[synthetic-consumer-load-hourly v2](DATA_CONTRACTS.md#chunk-290--seven-rolling-origins-for-synthetic-consumer-load) contains 528 hourly observations of instantaneous MW for `synthetic-load` from January 1 through January 22, 2026 UTC. Availability follows each timestamp by five minutes. Day and week indices continue across the original 360 rows. Reserializing those rows as a separate array reproduced v1. The original fixture and both historical generators matched exactly.

| Fingerprint input | Rows | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| v1 prefix | 360 | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| v2 | 528 | 51,745 | `bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a` |

### Features
The weekly case copies the exact 168-hour lag. OLS uses both the 24-hour and 168-hour lags. No imputation or interpolation.

### Model
Previous-week persistence has no fitted parameters. Each daily OLS fit used every eligible triple. Seven distinct fits produced 21 parameters.

### Hyperparameters
Fixed lags and intercept, 168-hour training window, 24-hour stride and 24-hour evaluation. No tuning, scaling, regularization or random sampling.

### Train / validation strategy
Each origin independently requalified the raw observations under ADR-275. Lags had to precede their target day's issue. Training inputs and labels also had to precede fit. Prior evaluation labels could become historical evidence in later windows. The original January 15 weekly comparison matched on v1, the v2 prefix and the full extension.

Each cell gives the January 2026 day and UTC time. Training ends at evaluation start. Both intervals are half-open. Truth availability includes the end instant.

| Earliest context | Train start | Fit | Issue | Evaluation start | End and truth cutoff |
| --- | ---: | ---: | ---: | ---: | ---: |
| 02 00:00 | 09 00:00 | 15 23:20 | 15 23:30 | 16 00:00 | 17 00:00 |
| 03 00:00 | 10 00:00 | 16 23:20 | 16 23:30 | 17 00:00 | 18 00:00 |
| 04 00:00 | 11 00:00 | 17 23:20 | 17 23:30 | 18 00:00 | 19 00:00 |
| 05 00:00 | 12 00:00 | 18 23:20 | 18 23:30 | 19 00:00 | 20 00:00 |
| 06 00:00 | 13 00:00 | 19 23:20 | 19 23:30 | 20 00:00 | 21 00:00 |
| 07 00:00 | 14 00:00 | 20 23:20 | 20 23:30 | 21 00:00 | 22 00:00 |
| 08 00:00 | 15 00:00 | 21 23:20 | 21 23:30 | 22 00:00 | 23 00:00 |

| January day | Training rows | Intercept (MW) | 24h coefficient | 168h coefficient |
| --- | ---: | ---: | ---: | ---: |
| 16 | 168 | 0.014363907213506888 | 0.0942836603897814 | 0.936188459802323 |
| 17 | 168 | -0.00440985722697107 | 0.09660124473236291 | 0.9395730078206241 |
| 18 | 168 | -0.022138672550293226 | 0.0988945713055768 | 0.9425921761920631 |
| 19 | 168 | -0.037938843215048035 | 0.10105233858800039 | 0.9450903880093622 |
| 20 | 168 | -0.05110509666060947 | 0.1029755927982295 | 0.9469605875275419 |
| 21 | 168 | -0.0612114417423153 | 0.10459229906418537 | 0.9481588398087547 |
| 22 | 168 | -0.06814358153147815 | 0.1058649227961572 | 0.9487041242647088 |

### Metrics
The 1,344 qualification records included 1,176 training target occurrences and 168 unique evaluation targets. Each fold had 168 training records and 24 evaluation records. Each method produced 168 predictions. All 336 predictions had corresponding absolute errors. Training and evaluation each had zero excluded targets and zero reason occurrences in every fold.

| Method and scope | Intended | Eligible inputs | Eligible truth | Scoreable | Produced | Common |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Weekly on each of Jan 16–22 | 24 | 24 | 24 | 24 | 24 | 24 |
| OLS on each of Jan 16–22 | 24 | 24 | 24 | 24 | 24 | 24 |
| Weekly overall | 168 | 168 | 168 | 168 | 168 | 168 |
| OLS overall | 168 | 168 | 168 | 168 | 168 | 168 |

Each daily MAE uses the same 24 predeclared hours for both methods. The pooled evaluators each received 168 original aligned artifacts in chronological order. Maxima are external measurements. All errors are in MW.

| January day | Weekly MAE | Weekly maximum | OLS MAE | OLS maximum |
| --- | ---: | ---: | ---: | ---: |
| 16 | 0.11979166666666667 | 0.25 | 0.06637378910608895 | 0.13624328968547017 |
| 17 | 0.11979166666666667 | 0.25 | 0.06572934188179795 | 0.13381194397646468 |
| 18 | 0.11979166666666667 | 0.25 | 0.06500255162848029 | 0.13013076520697142 |
| 19 | 0.11979166666666667 | 0.25 | 0.06422624844881396 | 0.1253434394501194 |
| 20 | 0.11979166666666667 | 0.25 | 0.06425698714164134 | 0.12952565300197616 |
| 21 | 0.11979166666666667 | 0.25 | 0.06460878252272455 | 0.1367190763664219 |
| 22 | 0.11979166666666667 | 0.25 | 0.07877018430669362 | 0.18860451351345464 |
| Pooled | 0.11979166666666667 | 0.25 | 0.06699541214803434 | 0.18860451351345464 |

### Result
Each evaluator ran seven times on daily cohorts and once over all common hours. An independent standard-library rational reference reconstructed the schedules, inputs, eligibility and exact training designs. Gaussian elimination solved seven uncentered normal equation systems. Bytes, identities, timestamps, availability, labels, membership, weekly copies and counts matched exactly. Only independently calculated numerical values used absolute tolerance `1e-12`.

The table gives maximum absolute discrepancies against the exact rational reference for OLS. Parameter discrepancies include both coefficients and the intercept. Predictions, errors and metrics are in MW.

| January day | Parameters | Predictions | Absolute errors | MAE | Maximum error |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16 | 2.9562253359294264e-15 | 1.3463747131953412e-15 | 1.3463747131953412e-15 | 2.037142423803657e-17 | 2.867088560202476e-16 |
| 17 | 9.97324137270354e-16 | 6.017064080956483e-16 | 6.017064080956483e-16 | 6.939611517303694e-17 | 1.6185876283645012e-16 |
| 18 | 4.3043017363950546e-15 | 9.69841614326498e-16 | 9.69841614326498e-16 | 2.791662739571957e-16 | 3.032384957922985e-16 |
| 19 | 4.6225387360362364e-15 | 1.4979953741880011e-15 | 1.4979953741880011e-15 | 2.9133768010604893e-16 | 1.7027510457619584e-16 |
| 20 | 3.3240802442729926e-15 | 1.1768379128318933e-15 | 1.1768379128318933e-15 | 3.1882918087278426e-16 | 1.497355382513446e-16 |
| 21 | 5.51580836544311e-15 | 1.9907271232681103e-15 | 1.9907271232681103e-15 | 4.734818156946637e-16 | 1.6234359901386158e-15 |
| 22 | 1.047066960201547e-15 | 1.0898150794879692e-15 | 1.0898150794879692e-15 | 2.9036114417626744e-16 | 3.572444263663109e-16 |

The pooled OLS MAE discrepancy was 1.9958302595516452e-16 MW and the overall maximum error discrepancy was 3.572444263663109e-16 MW. Weekly predictions, absolute errors and maxima had zero discrepancy. Each daily and pooled weekly MAE differed from the exact rational value by 4.625929269271485e-18 MW.

### Failure / lesson
Adjacent training windows overlap by 144 hours. These seven folds are not seven statistically independent experiments. The deterministic week-index structure is synthetic. January 22 crosses a generator regime boundary when the zero-based day reaches 21 and `d // 7` advances from 2 to 3. No real-world generalization, operational readiness, production superiority or profitability is established.

### Artifact location
The [walk-forward runner](scripts/run_synthetic_consumer_load_walk_forward.py) ran on the local Chunk 290 candidate based on published Chunk 289. Reproduce from the repository root in the locked environment.

```powershell
.\.venv\Scripts\python.exe -B scripts/run_synthetic_consumer_load_walk_forward.py
```

Each runner exited zero with empty stderr in two independent guarded processes. The two raw documents for each runner matched byte for byte.

| Chunk | Bytes per run | SHA-256 |
| --- | ---: | ---: |
| 288 | 54,603 | `b4b5fa710f0acf00517c82575156b89b16cd54c4f024a2b46e30bce891e11adb` |
| 289 | 94,677 | `db47e4b0696a1fc7c3111ba3d06ad5fa89b2b6abd647b310f3482b44c7704f84` |
| 290 | 784,175 | `2c90473c7ae3b3250badbb3f41eef9a34b362b58e8b9006e43cb22f1d0b76054` |

Windows 11 AMD64, CPython 3.12.14, Pydantic 2.13.5 and uv 0.12.5. The working `uv.lock` SHA-256 was `2d7c97d1f18cd9130cfeea60919e452a865c7cf802b01f33f83a90eeff9b2440`. The external `Aram-Chunk290-review.zip` contains the execution pairs, observed training and prediction artifacts, reference calculations and standalone `Aram-Chunk290-experiment-results.json`. No generated report or weights are stored in the checkout.
