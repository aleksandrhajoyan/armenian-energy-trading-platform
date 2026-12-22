# ARAM | Partner data request for an offline forecasting pilot

## Purpose and first conversation

Can we reconstruct what a forecaster knew when a forecast was due, then check it against the final result? We propose an authorized, offline study of historical electricity consumption and day-ahead market (DAM) prices. The initial discussion needs no live connection, credentials, order entry or execution.

**Start with one consumer or portfolio and one clearly defined DAM price series.** Please walk us through one delivery interval, from the first reading or price release to the final value. Which version could a forecaster actually see at the time?

For the [meeting worksheet](#meeting-worksheet), please tell us what you can provide, who can approve it and when. Field definitions or an invented sample are enough for the first conversation. Please omit personal information and secrets.

## Essential first-pilot package

| Can we obtain… | What would make it useful |
| --- | --- |
| Historical consumption and finalized actuals | Original readings and later versions, with a way to identify the final value used for scoring. A single versioned export can cover both. |
| Historical DAM prices | One market, area, product and price definition, including preliminary releases, corrections and the official result. |
| Stable pseudonyms and mapping | Consumer or portfolio codes, associated delivery points and the dates each relationship applied. Keep the identity key with the data owner. |
| Publication and availability history | When each version was published, received and first usable by the intended forecaster. |
| Market calendar and operating times | Delivery intervals, local clock rules, forecast deadlines, market gates and exceptions in force on each date. |
| Dictionary and quality codes | Field definitions, units, precision, missing values, estimates, corrections and changes in export layout. |

We prefer **12–24 overlapping months**, ideally 24 to compare seasons across years. An extra week at the start lets us compare the first day with the same day a week earlier. These are planning preferences. Shorter histories can support useful checks, and no duration guarantees forecast quality.

**If only part is available**, start with the series whose meaning and permissions are clearest. A single series can support its own study. A short sample can establish units and timing. Final-only exports can support an inventory of coverage and gaps. If availability times are missing, document that gap before drawing conclusions about past forecast decisions.

## Meeting worksheet

Meeting date ____________  Business lead (role) __________________  Technical lead (role) __________________

Scope or portfolio ____________________  Market / area / product ____________________  Period ____________________

Circle one status in each row. **A** available · **P** partially available · **U** unavailable · **T** to be confirmed. For partial coverage, note the missing periods, versions or fields.

| Item | Status | Responsible party | Expected delivery date | Notes / unresolved questions |
| --- | --- | --- | --- | --- |
| Consumption history | A / P / U / T | __________ | __________ | ____________________ |
| Final consumption actuals | A / P / U / T | __________ | __________ | ____________________ |
| DAM releases and results | A / P / U / T | __________ | __________ | ____________________ |
| Pseudonyms and point mapping | A / P / U / T | __________ | __________ | ____________________ |
| Publication, receipt and revisions | A / P / U / T | __________ | __________ | ____________________ |
| Calendar, deadlines and gates | A / P / U / T | __________ | __________ | ____________________ |
| Dictionary and quality codes | A / P / U / T | __________ | __________ | ____________________ |
| Sample, export or API guide | A / P / U / T | __________ | __________ | ____________________ |
| Use, storage and training permissions | A / P / U / T | __________ | __________ | ____________________ |
| Approved transfer and contacts | A / P / U / T | __________ | __________ | ____________________ |
| Other __________________ | A / P / U / T | __________ | __________ | ____________________ |

**Before closing**

- [ ] Record the first usable series, delivery interval, issue time, timezone and candidate date range.
- [ ] Identify the historical input version and the final scoring value, or assign someone to resolve the gap.
- [ ] Agree what may be shared, who approves it and how to transfer it. Leave unapproved uses pending.
- [ ] Agree on the next sample or dictionary, responsible roles, delivery date and follow-up date.

Next action __________________________________________  Owner __________________  Review date ______________

## Field guide for a sample export

Please keep your existing field names and explain how they correspond to the concepts below. **R** means required for the proposed use of that series. **C** means required when the stated condition applies. **O** means optional. Please identify the source system and owner for each export. Shared fields may be supplied once in a dictionary or linked table when they apply to every row. An unknown value is a question to resolve. Please do not invent it.

### Shared delivery and version history

Use these fields for consumption and prices. For mappings, calendars and dictionaries, use their effective dates in place of delivery boundaries and identify when each version became known.

| Proposed field | Meaning and type | Unit or example | Need |
| --- | --- | --- | --- |
| `interval_start`, `interval_end` | Two timestamps with offsets bounding delivery | UTC or local time with offset | R |
| `resolution` | Native measurement or product interval, duration | 15 minutes, 1 hour | R |
| `record_id` | Stable text key across versions, or documented combination of fields | L001 | R |
| `revision` | Ordered version or unique text with a defined ordering rule | 1, 2 | R |
| `published_at` | Timestamp of source release for this version | Offset timestamp | C if published |
| `received_at` | Timestamp of receipt by the relevant organization | Offset timestamp | C if delivered separately |
| `available_at` | Earliest time this version was usable by the intended forecaster | Offset timestamp | R for historical replay |
| `corrected_at`, `supersedes` | Correction timestamp and prior version key | Offset timestamp, L001 / 1 | C for corrections |
| `quality` | Source quality or missing-value code, text | observed, estimated, missing | R |
| `reason` | Explanation for an estimate, gap or change, text | meter check | O |

Which clock does each source use? Does a single timestamp mark the start or end? Are boundary instants included? How do you distinguish repeated or skipped local hours where daylight saving applies? Please explain how a late delivery, corrected release, withdrawal or duplicate is identified. If versions conflict, who identifies the authoritative one? A file export date alone cannot tell us when an earlier version was usable.

### Consumption and final actuals

| Proposed field | Meaning and type | Unit or example | Need |
| --- | --- | --- | --- |
| `consumer_id` or `portfolio_id` | Stable pseudonymous text key for the measured scope | C001 | R |
| `delivery_point_id` | Pseudonymous text identifying the measured point | P001 | C for point data |
| `value`, `unit` | Numeric reading and explicit unit code | 7.0 MW, 350 kWh | R for present readings |
| `measurement_basis` | Text describing what the meter measures | interval average, interval energy, cumulative register, instantaneous | R |
| `direction` | Flow convention, text | import, export, net | C for directional or net data |
| `register_event` | Reset, replacement or rollover code and effective time | replacement | C for affected cumulative readings |
| `status` | Version state, text | provisional, final, withdrawn | R |
| `finalized_at` | Timestamp when the stated final reading was confirmed | Offset timestamp | R for final actuals |
| `meter_id` | Stable pseudonym for a contributing meter | M001 | O |

MW and kW express **power**. MWh and kWh express **energy**. Is power averaged over the interval or sampled at an instant? Is energy a period total or a running register? What sampling resolution, rounding and aggregation apply? Preserve the native values until these conventions are confirmed.

Please distinguish a genuine zero from an absent reading. Can a final value still be estimated? Which specific version is accepted as the actual for evaluation? If final values arrive separately, how do they link to the original interval and point? Can a final value later be corrected?

### Day-ahead prices

| Proposed field | Meaning and type | Unit or example | Need |
| --- | --- | --- | --- |
| `market_id`, `product_id` | Stable text keys for the market and delivery product | MX, DA1 | R |
| `area_id` | Text key for a price area | Z1 | C if prices vary by area |
| `price_type` | Definition of the quoted series, text | auction clearing price | R |
| `price` | Decimal price at source precision | 42.00 | R for present prices |
| `currency`, `denominator` | Currency code and energy unit to which the price applies | AMD, MWh | R |
| `status` | Release state and agreed evaluation version, text | preliminary, final, withdrawn | R |
| `volume`, `volume_unit` | Numeric cleared volume and unit code | 120 MWh | O |

Which result is authoritative for this product? Does the quote include fees or adjustments? How are negative prices, zero prices, absent results, cancelled auctions and reissued results represented? Can we retrieve earlier releases as well as the latest one?

### Identifiers and delivery relationships

| Proposed field | Meaning and type | Unit or example | Need |
| --- | --- | --- | --- |
| `scope_id`, `scope_type` | Pseudonym and kind of entity, text | C001, consumer | R |
| `delivery_point_id`, `portfolio_id` | Text keys linking the scope to a point or parent portfolio | P001, PF01 | C for mapped records |
| `effective_from`, `effective_to` | Start and end of membership, dates or offset timestamps | Open end if still active | R |
| `previous_id` | Earlier pseudonym and documented change date | C000 | C for identifier changes |
| `aggregation_rule` | Description of how points contribute to a total, text | partner-supplied total | C for aggregates |

Which points belong to the same consumer, and when did assignments change? Are old identifiers ever reused? Do totals overlap component records? Please identify corrections to membership and when the revised mapping was available. A stable aggregate and its definition can suffice if individual points cannot be shared.

### Market calendar and timing

| Proposed field | Meaning and type | Unit or example | Need |
| --- | --- | --- | --- |
| `market_id`, `product_id`, `delivery_day` | Market and product text keys with local delivery date | MX, DA1, 2026-10-01 | R |
| `timezone`, `period_id` | Named clock zone and source interval label, text | UTC, H17 | R |
| `forecast_issue_at` | Historical or agreed simulated forecast issue, offset timestamp | UTC instant | R for replay |
| `gate_closes_at` | Applicable market deadline, offset timestamp | UTC instant | C for gate-based studies |
| `release_schedule` | Expected release timing, text or timetable | local time and day offset | R |
| `exception`, `rule_version` | Special schedule and applicable dated rule, text | revised timetable | C for exceptions or changes |

How do local delivery labels map to actual interval boundaries? Which deadline applies on each historical date? Are gate changes, delayed releases and exceptional days archived? Please distinguish a scheduled release from the time the information actually arrived.

### Dictionary and quality codes

| Proposed field | Meaning and type | Unit or example | Need |
| --- | --- | --- | --- |
| `dataset`, `schema_version` | Export name and layout version, text | load, v2 | R |
| `valid_from`, `valid_to` | Dates during which the layout or code list applied | Date range | R |
| `field_name`, `definition`, `type` | Column name, meaning and representation, text | value, average power, decimal | R |
| `unit`, `precision` | Unit and recorded precision, text and number | MW, 0.001 MW | C for quantities |
| `codes`, `null_convention` | Allowed states and missing markers, text list | E means estimated, blank means missing | R |
| `change_note` | Description of a layout or definition change, text | revised status codes | O |

Which quality codes permit use as an input or final actual? Have codes, decimal separators, precision, field names or units changed? Can the applicable dictionary be matched to each export?

## Illustrative exchange examples

These CSV excerpts are **entirely synthetic**. They illustrate the proposed exchange. The current demonstration cannot accept these files. All identifiers, deadlines and prices are invented. Both series use one-hour intervals in UTC with an inclusive start and exclusive end. Blank correction fields mark the first release. A blank finalization time means the reading is still provisional. Constant definitions can travel in the accompanying dictionary.

**Consumption** · Point P001 belongs to C001 throughout this example. Each reading is average import power.

```csv
record_id,revision,consumer_id,delivery_point_id,interval_start,interval_end,value,unit,measurement_basis,quality,status,published_at,received_at,available_at,corrected_at,supersedes,finalized_at
L001,1,C001,P001,2026-09-30T16:00Z,2026-09-30T17:00Z,7.0,MW,interval_average,observed,provisional,2026-09-30T17:10Z,2026-09-30T17:12Z,2026-09-30T17:15Z,,,
L001,2,C001,P001,2026-09-30T16:00Z,2026-09-30T17:00Z,6.9,MW,interval_average,validated,final,2026-10-02T09:05Z,2026-10-02T09:06Z,2026-10-02T09:08Z,2026-10-02T09:00Z,L001/1,2026-10-02T09:04Z
```

**DAM price** · One area, one auction result, quoted in AMD/MWh.

```csv
record_id,revision,market_id,product_id,area_id,interval_start,interval_end,price_type,price,currency,denominator,quality,status,published_at,received_at,available_at
D001,1,MX,DA1,Z1,2026-09-30T16:00Z,2026-09-30T17:00Z,clearing,42.00,AMD,MWh,validated,final,2026-09-29T12:00Z,2026-09-29T12:02Z,2026-09-29T12:03Z
```

**Which reading was usable?** For a forecast issued on 1 October at 10:00 UTC for that day's 16:00 interval, the previous day's reading was 7.0 MW. The correction to 6.9 MW arrived on 2 October. It can serve as final truth for **30 September**. Using it as an input on 1 October would give the forecaster knowledge of the future. Scoring the 1 October forecast requires a separate final reading for 1 October.

## Optional later datasets

These are possible follow-up requests. The first discussion can proceed without them. Please identify the applicable dates, versions, release times, units and usage permissions for any series of interest.

| Potential source | What we could investigate |
| --- | --- |
| Bilateral contracts and amendments | Relate purchase and sale obligations to the intervals they cover. |
| Generation and secured supply | Distinguish available capacity in MW from confirmed, deliverable entitlements in MWh. |
| Consumer classifications | Examine differences across comparable groups without identifying people. |
| Industrial operating schedules | Check whether shifts or planned shutdowns known in advance explain load changes. |
| Weather observations | Describe the conditions associated with historical demand. |
| Archived weather forecasts | Test the weather outlook actually issued and available before each forecast. |
| Renewable generation forecasts | Investigate expected wind and solar output by issue time and delivery period. |
| Hydro availability | Explore how dated resource constraints relate to available generation. |
| Generation outages | Separate advance notices from interruptions learned about later. |
| Market volumes | Explore the relationship between traded quantities and prices. |
| Historical bids and clearing results | Trace anonymized submissions, revisions, partial fills and published results. |
| Imbalance and settlement records | Understand departures from schedules and subsequent charges or adjustments. |
| Holidays and special operating days | Identify exceptions to usual weekly patterns. |
| Regulatory documents | Identify the authoritative source, scope and effective date of a rule. |
| Historical market-rule changes | Determine when product definitions, gates or release conventions changed. |

## Export and API discovery

- **Files.** Which CSV, Excel, JSON or database exports are available? Can you share an empty template with encoding, separators, headers, sheet names, date formats, formula handling and schema versions?
- **Interfaces.** Is there a REST or other API guide with endpoint purposes, sample responses and error codes? Which authentication method and approval process apply? Is a read-only sandbox available? Please describe the method only. Keep all passwords, tokens, keys and production credentials private.
- **History.** How far back can we retrieve data? What date filters, pagination, ordering, rate limits and backfill limits apply? How do we request previous versions, corrections and withdrawals?
- **Updates.** How frequently do records change? Are updates delivered by file, webhook or polling? What happens after a missed delivery, partial response, timeout or schema change?
- **Reliability and use.** What availability, delivery times or completeness do you guarantee? How are delays reported? Which exports and derived results may we store or redistribute?

## Permission and confidentiality

Please confirm these points with the appropriate owners before any transfer.

- [ ] Who owns each dataset and who can authorize its use for this particular historical study?
- [ ] May we process it offline? Does permission also cover model training, tuning and evaluation?
- [ ] Can you supply pseudonyms or aggregates and retain the identity key? Who may access the data?
- [ ] Which transfer method, storage location and processing environment are approved? Are there restrictions on third-party processing?
- [ ] How long may copies, backups and derived files be retained? When and how should we delete them or handle withdrawals?
- [ ] Who owns derived results and fitted models? May we retain parameters, share metrics, publish findings or redistribute extracts?
- [ ] Which business role approves scope and which technical role can explain delivery, corrections and quality issues?

---

## Internal ARAM engineering appendix

**Internal use only.** The partner discussion ends above. These are planning notes for a future authorized study. The field guide proposes exchange concepts. It creates no canonical input contract, ingestion path, training approval or trading authority.

### Mapping to the current implementation

| Partner evidence | Existing ARAM capability | Work still needed |
| --- | --- | --- |
| Interval consumption | [ConsumptionRecord](src/energy_trading/domain/models/observations.py) carries `consumer_id`, `timestamp` and `value_mw`. The [CSV](src/energy_trading/infrastructure/adapters/structured/csv/consumption.py) and [Excel](src/energy_trading/infrastructure/adapters/structured/excel/consumption.py) readers support normalized power. | Confirm the measurement basis, direction, interval and point mapping. Preserve source precision, versions, estimates and finality separately pending design. No general meter-energy conversion is approved. |
| DAM series | [MarketPriceRecord](src/energy_trading/domain/models/observations.py) carries `market_id`, `timestamp`, `price` and optional `volume_mwh`. [EnergyPrice](src/energy_trading/domain/value_objects/money.py) carries signed decimal `amount_per_mwh` and `currency`. A [price source port](src/energy_trading/application/ports/market_price_records.py) accepts canonical observations. | Qualify the area, product, denomination, timing and source adapter. The commercial demonstration supplies a fixture. |
| Pseudonyms, membership, calendar, revisions and receipt history | [Forecast requests](src/energy_trading/application/ports/consumer_load_forecast_model.py) identify the run, issue time and targets. The [price request](src/energy_trading/application/ports/dam_price_forecast_model.py) also checks market and currency. | Reconstruct membership and the visible version at each issue. The observation records alone cannot establish either. The [consumption writer](src/energy_trading/infrastructure/persistence/postgres/consumption_repository.py) treats different values at one identity and timestamp as a conflict. |
| Final actuals and official prices | Both [load](src/energy_trading/ml/consumer_load/) and [price](src/energy_trading/ml/dam_price/) modules support historical pairs and error evaluation. | Agree on final labels, revision cutoffs, omissions and a reproducible record of which source versions were used. |

Keep the [Anti-Corruption Layer](ARCHITECTURE.md#anti-corruption-layer) between external records and canonical Pydantic values. Require explicit semantics before normalization. The [synthetic CSV contract](DATA_CONTRACTS.md#operator-declared-synthetic-consumption-snapshot) stays restricted to its clean single observation, fixed identity, time and declaration. Never place partner files in the demonstration folder.

### Existing forecasting capabilities

The [one-hour walkthrough](scripts/run_proposal_walkthrough.py) and [independent reference day](scripts/run_full_day_forecast.py) both exercise previous-day persistence. The Consumer Load Forecast Agent and DAM Price Forecast Agent delegate to deterministic models that copy a unique observation exactly 24 hours before each target. Missing or duplicate required lags fail inference. The day has its own histories. The Chief Orchestrator Agent coordinates the commercial workflow through its immutable proposal handoff.

Both ML modules already support exact historical lag construction, supervised rows using the 24-hour lag alone or the 24-hour and 168-hour lags together, chronological train/evaluation separation, one-feature and two-feature ordinary least squares (OLS) fitting, evaluation predictions and mean absolute error (MAE). The [load comparison](src/energy_trading/ml/consumer_load/persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison.py) and [price comparison](src/energy_trading/ml/dam_price/persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison.py) align persistence and both candidates.

The [load](src/energy_trading/ml/consumer_load/lag_24h_168h_ols_forecast.py) and [price](src/energy_trading/ml/dam_price/lag_24h_168h_ols_forecast.py) two-feature candidate inference adapters require fitted parameters. The launcher and production application do not run the training, evaluation or comparison code. Neither selects these candidate adapters. No partner model has been selected or validated.

### Proposed experiment after authorization

1. Confirm permitted uses, population, market product, horizon and decision owner. Scope a single available series independently if needed.
2. Inventory schema versions, units, intervals, clock rules, identifiers and quality codes. Resolve ambiguous measurements with the owner.
3. Normalize through approved infrastructure adapters and the Anti-Corruption Layer. Hold unmapped inputs for review.
4. Preserve source provenance, versions and transformation settings. Account for accepted, rejected, duplicate and conflicting records.
5. For every forecast issue, reconstruct the information actually available under the historical calendar and gate rules. Flag unverifiable timestamps.
6. Define finalized evaluation truth for each target, including the applicable correction cutoff. Keep these labels separate from input versions.
7. Freeze chronological training and evaluation windows, enough prior context for lags, and the fit time. Retain only training labels known by that time.
8. Evaluate exact previous-day persistence for each series. Record the intended target population before dropping any incomplete pairs.
9. Fit the existing one- and two-feature OLS candidates on training rows only. Evaluate on later targets with the same issue-time rules and retain the fitted parameters.
10. Compare aligned common cohorts with identical targets, identities, actuals and currency where applicable. Report case counts and MAE in MW or the specified currency per MWh.
11. Report each model's coverage over all intended targets and exclusions by reason, including missing lags, late inputs and invalid predictions.
12. Assess operational feasibility, reproducibility and failure behavior at the required deadline. Record when a valid forecast could not be produced.
13. Consider other model families only after reproducing the baseline and agreeing on research priorities.

### Leakage and feasibility checks

- **Late arrivals and corrections.** Rebuild each historical input from the versions usable before issue. A later correction, final publication or retrospectively updated membership can leak future information.
- **Partial intervals and gates.** Check when an average became complete. A 23:00–00:00 average cannot be complete at 23:10. A market gate may precede availability of some previous-day lags. Synthetic UTC schedules provide no evidence of actual market rules.
- **Forecast vintages.** Use the weather or renewable outlook available at issue for the relevant valid time. Later reforecasts and realized weather can contaminate the inputs.
- **Training labels.** A chronological split alone cannot prevent future-label contamination if training actuals were finalized after fitting. Keep evaluation labels out of fitting, feature preparation and tuning.
- **Coverage.** Historical pair and feature builders can omit targets missing an exact lag. The weekly candidate can therefore have fewer cases. Report the common comparison and the original denominator for each model.
- **Inference constraints.** Offline evaluation can score finite negative load predictions. The load inference adapter rejects them. Count failures explicitly and preserve the separate signed-price semantics.

A lower MAE alone cannot establish deployment readiness. Availability, invalid outputs, stability, permissions and failure handling also matter. Root mean squared error (RMSE), segmented evaluation, rolling historical evaluation, gradient-boosted trees and sequence models are prospective research options subject to later decisions. No accuracy, profitability or operational market performance has been established.
