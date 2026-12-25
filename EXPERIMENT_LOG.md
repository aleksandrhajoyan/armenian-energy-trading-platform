# Experiment Log

Engineering notebook for ML and related empirical work.

**Status.** Five synthetic engineering experiments have been verified across v1, v2, v3 and two derived stress histories. No trained weights have been stored.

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

### Publication reconciliation for EXP-20261223-03

Chunk 290 was published as `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` with direct lightweight tag `chunk-290`, tree `060a764f9010e82cb94824136bebbbaf4501d9d4`, sole parent `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` and subject `feat: evaluate synthetic consumer load over seven rolling origins`. The original local status and source description above preserve the circumstances of the December 23 execution. On December 24 both fresh executions of the published runner reproduced 784,175 bytes with SHA-256 `2c90473c7ae3b3250badbb3f41eef9a34b362b58e8b9006e43cb22f1d0b76054`.

## EXP-20261224-01

Chunk 291 is local, unpublished and pending AramArch9 review.

### Date
2026-12-24

### Experiment ID
EXP-20261224-01

### Objective
Measure the initial response of each existing method to a persistent 0.5 MW increase. Pair every hour with the same underlying unmodified observation series under [ADR-280](DECISIONS.md#adr-280--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load). No outcome direction or ranking is required.

### Dataset / version
The [level-shift runner](scripts/run_synthetic_consumer_load_level_shift.py) independently constructs `synthetic-consumer-load-hourly` for `synthetic-load`. Both histories contain 528 hourly instantaneous MW observations from January 1 through January 22, 2026 UTC. Values become final five minutes after observation. The stress history derives from v2. It preserves the first 432 observations and changes only indices 432–527, from January 19 at 00:00 through January 22 at 23:00 inclusive. See the [paired report contract](DATA_CONTRACTS.md#chunk-291--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load).

| Fingerprint input | Observations | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| Both v1 prefixes, separately encoded | 360 | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| Control v2 | 528 | 51,745 | `bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a` |
| Stress v2-level-shift-0p5mw-20260119 | 528 | 51,745 | `e43c54b9b384557107b820d65605db7a2ef22b6c6202036887e2efbb71870083` |

### Features
Weekly persistence uses the exact 168-hour lag. OLS uses the exact 24-hour and 168-hour lags. Every input must be available strictly before its target day's issue. Training labels and inputs must also precede fitting.

### Model
The weekly baseline copies its source. Each scenario independently fits a two-feature ordinary least squares regression with a signed intercept at each origin. Both use the published operations. The table displays nine decimal places. The JSON preserves the original binary64 values.

| Jan | Control intercept MW | Control 24h | Control 168h | Stress intercept MW | Stress 24h | Stress 168h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 0.014363907 | 0.094283660 | 0.936188460 | 0.014363907 | 0.094283660 | 0.936188460 |
| 17 | -0.004409857 | 0.096601245 | 0.939573008 | -0.004409857 | 0.096601245 | 0.939573008 |
| 18 | -0.022138673 | 0.098894571 | 0.942592176 | -0.022138673 | 0.098894571 | 0.942592176 |
| 19 | -0.037938843 | 0.101052339 | 0.945090388 | -0.037938843 | 0.101052339 | 0.945090388 |
| 20 | -0.051105097 | 0.102975593 | 0.946960588 | -0.086370280 | 0.015663460 | 1.070297165 |
| 21 | -0.061211442 | 0.104592299 | 0.948158840 | -0.300754136 | 0.199818959 | 0.963956034 |
| 22 | -0.068143582 | 0.105864923 | 0.948704124 | -0.469142129 | 0.216456730 | 1.014704999 |

### Hyperparameters
Fixed lags and intercept with a 168-hour training window, 24-hour stride and 24-hour evaluation. No tuning, imputation, rescaling or regularization.

### Train / validation strategy
Use the same seven [January 16–22 schedules](#exp-20261223-03). For each evaluation midnight T, context starts 336 hours earlier and training covers [T − 168h, T). Fit at 23:20 and issue at 23:30 UTC the prior day. Evaluate [T, T + 24h) with inclusive truth cutoff at T + 24h. January 15 is historical input only. Each fold requalifies its own original history.

| January | Shifted training labels | Shifted training daily inputs | Shifted evaluation daily inputs | Shifted evaluation labels |
| --- | ---: | ---: | ---: | ---: |
| 16–18 each | 0 | 0 | 0 | 0 |
| 19 | 0 | 0 | 0 | 24 |
| 20 | 24 | 0 | 24 | 24 |
| 21 | 48 | 24 | 24 | 24 |
| 22 | 72 | 48 | 24 | 24 |

All weekly inputs remained unchanged. The last January 19 observation was available at 23:05 UTC, before the next fit. The paired evaluation has 168 distinct timestamps. Both methods in both scenarios had complete intended, eligible input, eligible truth, scoreable, produced and common counts. There were 24 hours per day and zero exclusions. The 72 pre-intervention, 24 onset and 72 subsequent hours partition the comparison. The intervention includes onset and subsequent hours once.

### Metrics
All errors and movements are in MW. Signed error equals prediction minus actual. Negative values indicate underprediction. Movement equals stress prediction minus control prediction. Δ MAE subtracts control MAE from stress MAE, so positive values indicate greater absolute error. Each maximum is the largest absolute error. Daily and pooled MAEs come from the published evaluators. The independent reference computes the remaining period statistics from hourly evidence. Rows for overlapping periods summarize the same hours.

#### Previous-week persistence

| January UTC | Hours | Control MAE | Stress MAE | Δ MAE | Mean movement | Control signed mean | Stress signed mean | Control max | Stress max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.000000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 |
| 17 | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.000000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 |
| 18 | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.000000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 |
| 19 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| 20 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| 21 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| 22 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| Jan 16–18 | 72 | 0.119791667 | 0.119791667 | 0.000000000 | 0.000000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 |
| Jan 19 onset | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| Jan 20–22 | 72 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| Jan 19–22 | 96 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 |
| Jan 16–22 | 168 | 0.119791667 | 0.405505952 | 0.285714286 | 0.000000000 | -0.119791667 | -0.405505952 | 0.250000000 | 0.750000000 |

#### Lag-24h + lag-168h OLS

| January UTC | Hours | Control MAE | Stress MAE | Δ MAE | Mean movement | Control signed mean | Stress signed mean | Control max | Stress max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 24 | 0.066373789 | 0.066373789 | 0.000000000 | 0.000000000 | -0.014661169 | -0.014661169 | 0.136243290 | 0.136243290 |
| 17 | 24 | 0.065729342 | 0.065729342 | 0.000000000 | 0.000000000 | -0.011848524 | -0.011848524 | 0.133811944 | 0.133811944 |
| 18 | 24 | 0.065002552 | 0.065002552 | 0.000000000 | 0.000000000 | -0.007829563 | -0.007829563 | 0.130130765 | 0.130130765 |
| 19 | 24 | 0.064226248 | 0.502765449 | 0.438539200 | 0.000000000 | -0.002765449 | -0.502765449 | 0.125343439 | 0.625343439 |
| 20 | 24 | 0.064256987 | 0.397997320 | 0.333740332 | 0.098919228 | 0.003083452 | -0.397997320 | 0.129525653 | 0.536463507 |
| 21 | 24 | 0.064608783 | 0.228845690 | 0.164236907 | 0.261754037 | 0.009400273 | -0.228845690 | 0.136719076 | 0.374295053 |
| 22 | 24 | 0.078770184 | 0.141268438 | 0.062498254 | 0.318112212 | 0.054602158 | -0.127285631 | 0.188604514 | 0.308166894 |
| Jan 16–18 | 72 | 0.065701894 | 0.065701894 | 0.000000000 | 0.000000000 | -0.011446418 | -0.011446418 | 0.136243290 | 0.136243290 |
| Jan 19 onset | 24 | 0.064226248 | 0.502765449 | 0.438539200 | 0.000000000 | -0.002765449 | -0.502765449 | 0.125343439 | 0.625343439 |
| Jan 20–22 | 72 | 0.069211985 | 0.256037149 | 0.186825165 | 0.226261826 | 0.022361961 | -0.251376213 | 0.188604514 | 0.536463507 |
| Jan 19–22 | 96 | 0.067965551 | 0.317719224 | 0.249753673 | 0.169696369 | 0.016080109 | -0.314223522 | 0.188604514 | 0.625343439 |
| Jan 16–22 | 168 | 0.066995412 | 0.209711797 | 0.142716385 | 0.096969354 | 0.004283026 | -0.184461906 | 0.188604514 | 0.625343439 |

### Result
The January 16–18 evidence matched exactly. Both forecasts were unchanged on January 19 because the increase began after issue. OLS mean forecast movement reached +0.098919 MW on January 20, +0.261754 MW on January 21 and +0.318112 MW on January 22. Across those 72 hours OLS underpredicted by 0.251376 MW on average under stress. The weekly copy never changed. Its mean signed error over the 96 affected hours was −0.619792 MW under stress.

The two walk-forward calls produced fourteen independent weekly comparisons. Observed calls confirmed fourteen qualifications, splits, fits and prediction operations. Each evaluator received fourteen daily cohorts and two pooled cohorts in exact artifact order. The [independent reference](tests/unit/ml/consumer_load/test_synthetic_level_shift_reference.py) verified positive Gram determinants and solved the uncentered normal systems by rational elimination. It checked 1,056 observations, 2,688 evidence records, 2,352 training occurrences, 336 scenario evaluation hours, 42 parameters, 672 predictions with signed and absolute errors, 28 daily MAEs and four pooled MAEs.

Identity, labels, availability, weekly copies, order, membership, unchanged results and bytes matched exactly. The following values are the largest absolute numerical discrepancies per fold against rational calculations. The maximum across all checks was 5.51580836544311e-15, below the independent binary64 comparison tolerance of `1e-12`. Maximum discrepancies were 2.8290375478292295e-15 MW for predictions and errors, 1.2041945744692216e-15 MW for MAE, 1.2744307484739937e-15 MW for paired MAE changes and 4.325694511540044e-15 MW for movement.

| Jan | Largest control difference | Largest stress difference | Largest paired difference |
| --- | ---: | ---: | ---: |
| 16 | 2.95623e-15 | 2.95623e-15 | 0 |
| 17 | 9.97324e-16 | 9.97324e-16 | 0 |
| 18 | 4.3043e-15 | 4.3043e-15 | 0 |
| 19 | 4.62254e-15 | 4.62254e-15 | 2.01363e-16 |
| 20 | 3.32408e-15 | 1.13662e-15 | 1.79974e-15 |
| 21 | 5.51581e-15 | 4.14376e-15 | 4.32569e-15 |
| 22 | 1.08982e-15 | 1.77816e-15 | 1.27443e-15 |

### Failure / lesson
The pooled seven-day score includes 72 unaffected hours. The 96-hour and subsequent 72-hour summaries make the initial response visible. One synthetic series and a deterministic increase have no empirical Armenian market calibration. Adjacent training windows overlap by 144 hours. Pairing accounts for the shared January 22 generator transition when `d // 7` changes from 2 to 3, but cannot establish independence from that transition. Only three evaluation days use shifted daily inputs. January 26 would be the earliest affected weekly evaluation lag, beyond this horizon. These measurements establish no steady-state recovery, long-term adaptation, operational readiness, market validation or profitability. No production model was selected.

### Artifact location
The local Chunk 291 candidate is based on published Chunk 290. Run the following commands from the repository root in the guarded locked environment.

```powershell
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_experiment.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_weekly_experiment.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_walk_forward.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_level_shift.py
```

Two fresh executions per runner exited zero with empty stderr and identical raw Windows bytes. The control projection matched all historical Chunk 290 training evidence, evaluation artifacts, fits and scores.

| Chunk | Raw bytes | SHA-256 |
| --- | ---: | ---: |
| 288 | 54,603 | `b4b5fa710f0acf00517c82575156b89b16cd54c4f024a2b46e30bce891e11adb` |
| 289 | 94,677 | `db47e4b0696a1fc7c3111ba3d06ad5fa89b2b6abd647b310f3482b44c7704f84` |
| 290 | 784,175 | `2c90473c7ae3b3250badbb3f41eef9a34b362b58e8b9006e43cb22f1d0b76054` |
| 291 | 1,733,738 | `0087c5b59e4fc36621e8a1c280794ec0ef56a235448d5ee043982e68e873251c` |

Windows 11 AMD64, CPython 3.12.14, Pydantic 2.13.5 and uv 0.12.5. The working `uv.lock` SHA-256 was `2d7c97d1f18cd9130cfeea60919e452a865c7cf802b01f33f83a90eeff9b2440`. The external `Aram-Chunk291-review.zip` includes the capture pairs, call traces, exact rational calculations and `Aram-Chunk291-experiment-results.json`. Generated reports and fitted weights remain outside the checkout.

### Publication reconciliation for EXP-20261224-01

Chunk 291 was published as `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` with direct lightweight tag `chunk-291`, tree `c6860afa543db64b287d729b00fef8168709f6af`, sole parent `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` and subject `feat: measure synthetic consumer load response to a persistent level shift`. The original local status and artifact description above retain the context of the first execution. On December 24, 2026 both fresh executions of the published runner reproduced 1,733,738 bytes with SHA-256 `0087c5b59e4fc36621e8a1c280794ec0ef56a235448d5ee043982e68e873251c`.

## EXP-20261224-02

Chunk 292 is local, unpublished and pending AramArch9 review.

### Date
2026-12-24

### Experiment ID
EXP-20261224-02

### Objective
When does previous-week persistence first respond to a persistent increase? How much does two-feature OLS move relative to control when shifted weekly inputs reach evaluation and later training? How often does movement exceed the imposed increase, and how often does the forecast exceed actual load? [ADR-281](DECISIONS.md#adr-281--shifted-weekly-lag-arrival-in-synthetic-consumer-load) sets no expected OLS direction or model ranking.

### Dataset / version
The [weekly lag arrival runner](scripts/run_synthetic_consumer_load_weekly_lag_arrival.py) extends `synthetic-consumer-load-hourly` for `synthetic-load` to 672 consecutive hourly observations per scenario from January 1 at 00:00 through January 28 at 23:00 UTC in 2026. Instantaneous MW becomes final five minutes later. The zero-based generator continues from v2 into v3. The derived `v3-level-shift-0p5mw-20260119` preserves the first 432 observations and adds exactly 0.5 MW to indices 432–671, beginning January 19 at 00:00. The 240 affected values retain their original keys and finality. The [paired report](DATA_CONTRACTS.md#chunk-292--shifted-weekly-lag-arrival-in-synthetic-consumer-load) uses these six standalone compact ASCII arrays.

| Array | Bytes | SHA-256 |
| --- | ---: | ---: |
| v1-control | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| v1-stress | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| v2-control | 51,745 | `bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a` |
| v2-stress | 51,745 | `e43c54b9b384557107b820d65605db7a2ef22b6c6202036887e2efbb71870083` |
| v3-control | 65,857 | `13e09d8829bd6dc80691059f670e746c5c8b978d95a85051d2a3c5b95fe0d4f2` |
| v3-stress | 65,857 | `e857a57243b7fad2f4afe986b5736433d36bb70ae6bde94020fcf4bb557d41dc` |

### Features
Weekly persistence copies the exact 168-hour source. OLS uses the exact 24-hour and 168-hour sources. Each lag must precede its target day's issue. Training roles must also precede fitting. The historical issue checks describe input availability.

### Model
The published weekly comparison makes a direct weekly copy and fits two-feature ordinary least squares with an intercept. Daily fits below show the intercept in MW and dimensionless coefficients. Tables round to nine decimal places. Comparisons use unrounded values.

| Jan | Control intercept MW | Control 24h | Control 168h | Stress intercept MW | Stress 24h | Stress 168h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 22 | -0.068143582 | 0.105864923 | 0.948704124 | -0.469142129 | 0.216456730 | 1.014704999 |
| 23 | -0.069629250 | 0.098042185 | 0.956942279 | -0.234897537 | 0.376354932 | 0.783402159 |
| 24 | -0.087943138 | 0.100007811 | 0.960213315 | -0.064144915 | 0.349712860 | 0.773877032 |
| 25 | -0.103761499 | 0.101856037 | 0.962793923 | 0.117908715 | 0.264095886 | 0.829655678 |
| 26 | -0.116410165 | 0.103507697 | 0.964574764 | 0.365885778 | 0.066346335 | 0.999649225 |
| 27 | -0.125500387 | 0.104902475 | 0.965516644 | 0.338133097 | 0.368269561 | 0.636018421 |
| 28 | -0.130960673 | 0.106005632 | 0.965650818 | 0.361221718 | 0.441813984 | 0.533133142 |

### Hyperparameters
Fixed 168-hour training window, 24-hour stride and 24-hour evaluation. No tuning, imputation, clipping or regularization.

### Train / validation strategy
Each scenario enters the [walk-forward coordinator](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) once. For each January 22–28 UTC midnight T, context starts at T − 336h, training spans [T − 168h, T), fitting occurs at T − 40 minutes and issue at T − 30 minutes. Evaluation spans [T, T + 24h) with truth through T + 24h inclusive. January 15 at 00:00 is the first training target, index 336. A day's last observation becomes available at 23:05, before the next 23:20 fit and 23:30 issue.

| Jan | Train labels | Train 24h | Train 168h | Eval labels | Eval 24h | Eval 168h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 22 | 72 | 48 | 0 | 24 | 24 | 0 |
| 23 | 96 | 72 | 0 | 24 | 24 | 0 |
| 24 | 120 | 96 | 0 | 24 | 24 | 0 |
| 25 | 144 | 120 | 0 | 24 | 24 | 0 |
| 26 | 168 | 144 | 0 | 24 | 24 | 24 |
| 27 | 168 | 168 | 24 | 24 | 24 | 24 |
| 28 | 168 | 168 | 48 | 24 | 24 | 24 |

All intended, eligible input, eligible truth, scoreable, produced and common counts equal 24 per day and 168 overall per method and scenario. There were no exclusions. The disjoint periods cover January 22–25 (96 hours), January 26 (24 hours) and January 27–28 (48 hours). The January 26 period repeats its daily row. Each aggregate includes each of its hours once.

The complete first paired fold and both observed splits exactly matched the last January 22 fold of [EXP-20261224-01](#exp-20261224-01), including the 168 training and 24 evaluation rows per scenario, fits, roles, timestamps, predictions, errors, movement and daily scores. Keep that day in each study's own aggregate. This extension adds 144 hours for a union of 312 unique hours across January 16–28.

### Metrics
All errors and movements are in MW. Movement m equals stress prediction minus control prediction for the same hour and method. Signed error e equals prediction minus actual. A positive signed error means overprediction. Maximum refers to the largest absolute error. Δ MAE equals stress MAE minus control MAE. The final three columns count hours satisfying each strict comparison and their intersection. The published evaluators own daily and pooled hourly MAEs. Independent calculations supply the remaining period statistics.

#### Previous-week persistence

| January UTC | Hours | Control MAE | Stress MAE | Δ MAE | Mean movement | Control signed mean | Stress signed mean | Control max | Stress max | m > 0.5 | Stress e > 0 | Both |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 22 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 | 0 | 0 | 0 |
| 23 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 | 0 | 0 | 0 |
| 24 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 | 0 | 0 | 0 |
| 25 | 24 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 | 0 | 0 | 0 |
| 26 | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.500000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 | 0 | 0 | 0 |
| 27 | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.500000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 | 0 | 0 | 0 |
| 28 | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.500000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 | 0 | 0 | 0 |
| Jan 22–25 | 96 | 0.119791667 | 0.619791667 | 0.500000000 | 0.000000000 | -0.119791667 | -0.619791667 | 0.250000000 | 0.750000000 | 0 | 0 | 0 |
| Jan 26 arrival | 24 | 0.119791667 | 0.119791667 | 0.000000000 | 0.500000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 | 0 | 0 | 0 |
| Jan 27–28 | 48 | 0.119791667 | 0.119791667 | 0.000000000 | 0.500000000 | -0.119791667 | -0.119791667 | 0.250000000 | 0.250000000 | 0 | 0 | 0 |
| Jan 22–28 | 168 | 0.119791667 | 0.405505952 | 0.285714286 | 0.214285714 | -0.119791667 | -0.405505952 | 0.250000000 | 0.750000000 | 0 | 0 | 0 |

#### Lag-24h + lag-168h OLS

| January UTC | Hours | Control MAE | Stress MAE | Δ MAE | Mean movement | Control signed mean | Stress signed mean | Control max | Stress max | m > 0.5 | Stress e > 0 | Both |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 22 | 24 | 0.078770184 | 0.141268438 | 0.062498254 | 0.318112212 | 0.054602158 | -0.127285631 | 0.188604514 | 0.308166894 | 0 | 4 | 0 |
| 23 | 24 | 0.062006753 | 0.170895145 | 0.108888392 | 0.347782712 | -0.018677858 | -0.170895145 | 0.135547527 | 0.291335523 | 0 | 0 | 0 |
| 24 | 24 | 0.060671201 | 0.110521819 | 0.049850618 | 0.402642505 | -0.013164325 | -0.110521819 | 0.129723504 | 0.215059229 | 0 | 0 | 0 |
| 25 | 24 | 0.059205960 | 0.068091314 | 0.008885354 | 0.450787931 | -0.006563489 | -0.055775558 | 0.122835880 | 0.151501602 | 0 | 4 | 0 |
| 26 | 24 | 0.058726370 | 0.509043346 | 0.450316975 | 1.008204858 | 0.000838488 | 0.509043346 | 0.125960602 | 0.638073618 | 24 | 24 | 24 |
| 27 | 24 | 0.059199784 | 0.234066617 | 0.174866833 | 0.725369262 | 0.008697355 | 0.234066617 | 0.134260891 | 0.310859321 | 24 | 24 | 24 |
| 28 | 24 | 0.060416774 | 0.132915190 | 0.072498417 | 0.616254378 | 0.016660813 | 0.132915190 | 0.142414422 | 0.224573130 | 24 | 24 | 24 |
| Jan 22–25 | 96 | 0.065163524 | 0.122694179 | 0.057530655 | 0.379831340 | 0.004049122 | -0.116119538 | 0.188604514 | 0.308166894 | 0 | 8 | 0 |
| Jan 26 arrival | 24 | 0.058726370 | 0.509043346 | 0.450316975 | 1.008204858 | 0.000838488 | 0.509043346 | 0.125960602 | 0.638073618 | 24 | 24 | 24 |
| Jan 27–28 | 48 | 0.059808279 | 0.183490904 | 0.123682625 | 0.670811820 | 0.012679084 | 0.183490904 | 0.142414422 | 0.310859321 | 48 | 48 | 48 |
| Jan 22–28 | 168 | 0.062713861 | 0.195257410 | 0.132543549 | 0.552736265 | 0.006056163 | 0.058792429 | 0.188604514 | 0.638073618 | 72 | 80 | 72 |

### Result
The weekly copy first moved on January 26, issued January 25 at 23:30 UTC. It moved by exactly the imposed 0.5 MW for the final 72 hours. Its stress MAE returned to the corresponding control MAE on those days.

Before weekly arrival, OLS overpredicted stress load in 8 of 96 hours with no movement above 0.5 MW. On January 26 every OLS movement exceeded 0.5 MW and every stress forecast exceeded actual load. Mean movement was +1.008205 MW and mean stress error was +0.509043 MW. The fit included 168 shifted labels, 144 shifted daily inputs and zero shifted weekly inputs. On January 27 and 28 the fit included 24 and 48 shifted weekly inputs. Mean movement fell to +0.725369 and +0.616254 MW respectively. Both strict conditions continued to hold in every hour of those two days.

The [independent reference](tests/unit/ml/consumer_load/test_synthetic_weekly_lag_arrival_reference.py) checked e_stress − e_control = m − 0.5 MW for all 336 paired movements. The largest observed residual was zero. Exact rational and observed classifications agreed. Weekly persistence had 72 exact movement ties at 1/2 MW and 15 exact stress-error ties at zero. These ties do not enter the strict counts. No OLS value fell within `1e-12` MW of either boundary. No rounding ambiguity changed a classification.

Independent integer-sixteenth fixtures and exact uncentered normal equations verified 1,344 observations, 2,688 qualification records, 2,352 training occurrences, 14 full-rank fits with positive Gram determinants, 42 parameters, 336 scenario evaluation hours, 672 predictions with signed and absolute errors, 28 daily MAEs and four pooled MAEs. The maximum absolute numerical discrepancy was 3.4693259673155732e-15. Absolute tolerance `1e-12` applies only to independent floating-point checks. Identities, order, timestamps, availability, membership, labels, weekly copies, overlap and bytes matched exactly.

| Jan | Largest control difference | Largest stress difference | Largest paired difference |
| --- | ---: | ---: | ---: |
| 22 | 1.08982e-15 | 1.77816e-15 | 1.27443e-15 |
| 23 | 1.32607e-15 | 1.92815e-15 | 1.55034e-15 |
| 24 | 1.90385e-15 | 8.71656e-16 | 1.1894e-15 |
| 25 | 1.01451e-15 | 3.04969e-15 | 1.59662e-15 |
| 26 | 1.66574e-15 | 3.46933e-15 | 2.80494e-15 |
| 27 | 1.68888e-15 | 2.1009e-15 | 1.18804e-15 |
| 28 | 2.75151e-15 | 1.17867e-15 | 1.32581e-15 |

### Failure / lesson
The January 22 generator transition advances `d // 7` from 2 to 3 in both scenarios. January 29 would advance it again and bring January 22 into weekly evaluation inputs. That midnight only closes truth here. Adjacent training windows overlap by 144 hours. The two scenarios share one deterministic series, and daily changes in fits and inputs occur together. The paired comparison cannot establish causality or independence from the generator. With only 48/168 shifted weekly training inputs in the last fit, steady-state adaptation remains unknown. These observations support no independent generalization, Armenian market validation, production selection, readiness or profitability claim.

### Artifact location
The local Chunk 292 candidate is based on published Chunk 291. From the repository root in the guarded locked Windows environment, the following commands each produced identical raw bytes twice in fresh processes with exit zero and empty stderr.

```powershell
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_experiment.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_weekly_experiment.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_walk_forward.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_level_shift.py
.\.venv\Scripts\python.exe -B scripts\run_synthetic_consumer_load_weekly_lag_arrival.py
```

| Chunk | Raw bytes | SHA-256 |
| --- | ---: | ---: |
| 288 | 54,603 | `b4b5fa710f0acf00517c82575156b89b16cd54c4f024a2b46e30bce891e11adb` |
| 289 | 94,677 | `db47e4b0696a1fc7c3111ba3d06ad5fa89b2b6abd647b310f3482b44c7704f84` |
| 290 | 784,175 | `2c90473c7ae3b3250badbb3f41eef9a34b362b58e8b9006e43cb22f1d0b76054` |
| 291 | 1,733,738 | `0087c5b59e4fc36621e8a1c280794ec0ef56a235448d5ee043982e68e873251c` |
| 292 | 1,734,682 | `a833170834890ac17f5b642f6afdc8c8b8ec11c78151d474531009bfe6ad9f20` |

Windows 11 AMD64, CPython 3.12.14, Pydantic 2.13.5 and uv 0.12.5. Working `uv.lock` SHA-256 `2d7c97d1f18cd9130cfeea60919e452a865c7cf802b01f33f83a90eeff9b2440`. External evidence in `Aram-Chunk292-review.zip` includes both captures per runner, the six fingerprint inputs, the split comparison, call trace, rational calculations and `Aram-Chunk292-experiment-results.json`. Generated reports and fitted weights stay outside the checkout.

### Publication reconciliation for EXP-20261224-02

Chunk 292 was published as `134bd53724914d9ac5aa49e809e538017676c888` with direct lightweight tag `chunk-292`, tree `cbc4e88ec9b4fba8d104f9e1fa1be0fa64257f55`, sole parent `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` and subject `feat: evaluate shifted weekly lags in synthetic consumer load forecasts`. The original local status and artifact description above retain the context of the first execution. Two fresh compatibility runs of the published runner each reproduced 1,734,682 bytes with SHA-256 `a833170834890ac17f5b642f6afdc8c8b8ec11c78151d474531009bfe6ad9f20`. Chunk 293 adds no ML experiment.
