# Data Contracts — Canonical Models (Implemented)

Canonical contracts are Pydantic models owned by the domain layer (`src/energy_trading/domain`). Application agents, ML components, and use cases speak these contracts only.

External column names, Armenian headers, vendor units, naive timestamps, and file-specific payload shapes stop at the Anti-Corruption Layer. **Source adapters**, not domain models, are responsible for resolving ambiguous or missing source units and timezones. Domain validation fails closed: it does not guess.

Python types live under `energy_trading.domain.models` and `energy_trading.domain.value_objects`.

Canonical domain contracts remain independent of SQLAlchemy. No ORM model is a canonical domain model. Chunk 14 maps `ConsumptionRecord` to infrastructure-owned table `energy_trading.consumption_observations`. That SQL table is not a new canonical contract. Other domain contracts still have no database tables.

## Cross-cutting canonical semantics

| Concern | Canonical rule |
| --- | --- |
| Power | **MW**. Types: `NonNegativeMW`, `PositiveMW`. |
| Energy | **MWh**. Existing canonical energy quantities use the float-backed `NonNegativeMWh`. `SyntheticSecuredSupplyEvidence.confirmed_mwh` uses strict, finite, nonnegative `Decimal` at its Python boundary. Power remains in MW. |
| Timestamp | Timezone-aware input, stored/normalized as **UTC** (`UtcDateTime`). Naive datetimes are invalid. |
| Money / price | **`Decimal`**, never `float`. Types: `MoneyAmount`, `EnergyPrice`. |
| Currency | Explicit ISO-style three-letter code (`CurrencyCode`, e.g. `AMD` is valid). Not hardcoded as the market currency. |
| Identifiers | Opaque non-empty strings (`EntityId`). Not vendor primary-key types. |
| Unknown fields | Forbidden on every `CanonicalModel`. |
| Mutability | Models are frozen. |
| Non-finite numbers | `NaN` and infinities are rejected. |

Interval length for Armenian DAM (hourly vs other) remains **TBD until verified**. Domain timestamps are instants, not an assumed market product duration.

Do **not** encode unverified regulator or DAM bid-format, lot-size, gate-closure, or imbalance-price rules in these models.

---

## Value objects and constrained types

| Type | Meaning | Validation |
| --- | --- | --- |
| `UtcDateTime` | Canonical timestamp | Aware datetime required; converted to UTC |
| `EntityId` | Opaque identifier | Non-empty; whitespace stripped |
| `NonEmptyString` | Required text | Non-empty; whitespace stripped |
| `CurrencyCode` | ISO-style currency | Exactly three uppercase letters `A-Z` |
| `NonNegativeMW` | Power in MW | `>= 0`, finite |
| `PositiveMW` | Power in MW | `> 0`, finite |
| `NonNegativeMWh` | Energy in MWh | `>= 0`, finite |
| `UnitInterval` | Score / probability | `0 <= x <= 1`, finite |
| `FiniteDecimal` | Monetary scalar | Finite `Decimal`; `float` rejected |
| `MoneyAmount` | `{amount, currency}` | Finite Decimal amount; explicit currency |
| `EnergyPrice` | `{amount_per_mwh, currency}` | Price per MWh; sign not constrained |

Money and prices do **not** assume non-negativity. Electricity market rules are not yet verified. No FX conversion is performed.

---

## ConsumptionRecord

- **Purpose:** Observed consumer load at one instant.
- **Fields:** `consumer_id` (`EntityId`); `timestamp` (`UtcDateTime`); `value_mw` (`NonNegativeMW`).
- **Units:** MW.
- **Invariants:** non-negative finite MW; UTC timestamp; no source column names.
- **Adapter path:** Consumption CSV/XLSX adapters may convert an explicitly configured source power unit (`MW` or `kW`) to canonical MW and may interpret naive timestamps with an explicit IANA timezone. Units and timezones are never inferred. Domain types are unchanged.
- **Persistence:** Canonical fields are unchanged. Infrastructure stores `(consumer_id, timestamp, value_mw)` under identity `(consumer_id, timestamp)`. An exact retry of the same canonical observation may be ignored idempotently. A different `value_mw` at an already persisted identity is a conflict. Adapters still do not query PostgreSQL for duplicates; in-batch duplicate detection remains the Chunk 9 ingest rule. The SQL table is not a new canonical contract and is not an ORM model.

## WeatherRecord

- **Purpose:** Weather observation or forecast point used as operational context and future ML features.
- **Fields:** `location_id` (`EntityId`); `timestamp` (`UtcDateTime`); `temperature_c` (finite °C, may be negative); optional `solar_irradiance_w_m2` (W/m², non-negative); optional `precipitation_mm` (mm, non-negative).
- **Invariants:** no weather-provider identity. Adapters convert foreign units before this contract.

## HydroRecord

- **Purpose:** Hydro storage/flow context and optional available generation.
- **Fields:** `resource_id` (`EntityId`); `timestamp` (`UtcDateTime`); optional `reservoir_level_m` (m, non-negative); optional `river_flow_m3_s` (m³/s, non-negative); optional `available_generation_mw` (`NonNegativeMW`).
- **Invariants:** no hydrological calculations; reservoir operating policy is not assumed.

## GenerationAvailabilityRecord

- **Purpose:** Available capacity of an unnamed asset at one instant.
- **Fields:** `asset_id` (`EntityId`); `timestamp` (`UtcDateTime`); `status` (`GenerationStatus`: `available` \| `maintenance` \| `outage` \| `unknown`); `available_capacity_mw` (`NonNegativeMW`); optional `total_capacity_mw` (`NonNegativeMW`).
- **Invariants:** if `total_capacity_mw` is present, `available_capacity_mw <= total_capacity_mw` (data consistency, not a market rule). No plant names are hardcoded.

## MarketPriceRecord

- **Purpose:** Observed market price (history / official publication), not a forecast.
- **Fields:** `market_id` (`EntityId`); `timestamp` (`UtcDateTime`); `price` (`EnergyPrice`); optional `volume_mwh` (`NonNegativeMWh`).
- **Invariants:** currency is explicit on `EnergyPrice`. Interval length is not assumed. AMD is not implied.

## NewsEvent

- **Purpose:** Qualitative public-information event. Not a substitute for ML forecasts.
- **Fields:** `event_id` (`EntityId`); `timestamp` (`UtcDateTime`); `headline` (`NonEmptyString`); `summary` (`NonEmptyString`); optional `category` (`NonEmptyString`); optional `severity` (`NewsSeverity`: `low` \| `medium` \| `high`).
- **Invariants:** no raw HTML, scrape blobs, or LLM runtime fields.

## RegulatoryConstraint

- **Purpose:** Generic structured constraint. Official PSRC/DAM rule tables are **not** encoded.
- **Fields:** `constraint_id` (`EntityId`); `constraint_type` (`NonEmptyString`); `description` (`NonEmptyString`); `effective_from` (`date`); optional `effective_to` (`date`); optional `minimum_value` / `maximum_value` (finite numbers); optional `unit` (`NonEmptyString`); optional `currency` (`CurrencyCode`); optional `source_document_id` (`EntityId`).
- **Invariants:** if both dates exist, `effective_to >= effective_from`; if both numeric bounds exist, `minimum_value <= maximum_value`. No tariff values, network costs, PSRC IDs, or effective dates are hardcoded.

## LoadForecastPoint

- **Purpose:** Output of a future load-forecast port/model for one target instant.
- **Fields:** `forecast_run_id` (`EntityId`); `consumer_id` (`EntityId`); `generated_at` (`UtcDateTime`); `target_timestamp` (`UtcDateTime`); `value_mw` (`NonNegativeMW`).
- **Invariants:** no XGBoost/LightGBM/Prophet objects. This model does not calculate a forecast.

## PriceForecastPoint

- **Purpose:** Output of a future price-forecast port/model for one target instant.
- **Fields:** `forecast_run_id` (`EntityId`); `market_id` (`EntityId`); `generated_at` (`UtcDateTime`); `target_timestamp` (`UtcDateTime`); `price` (`EnergyPrice`).
- **Invariants:** currency explicit; no ML library types; no forecast calculation.

## Synthetic one-hour market snapshot

[ADR-257](DECISIONS.md#adr-257--one-hour-synthetic-market-snapshot-availability-before-forecast-issue) defines the one-hour offline proposal fixture.

| Item | Fixture value |
| --- | --- |
| Market and currency | `fixture-market`, AMD |
| Market Monitoring observation horizon | 2026-09-30 15:00 through 17:00 UTC, with the end excluded by this fixture source |
| Exact-lag observation | 2026-09-30 16:00 UTC at 42.00 AMD/MWh |
| Complete market snapshot available | 2026-10-01 09:00 UTC |
| Forecast issue | 2026-10-01 10:00 UTC |
| Commercial evidence cutoff | 2026-10-01 10:30 UTC |
| Forecast target | 2026-10-01 16:00 UTC |

`MarketPriceRecord.timestamp` is an observation key. The script supplies availability separately for the exact workflow, market request scope and complete canonical tuple recorded by ingestion. It uses the readback tuple directly as DAM history only after confirming a matching declaration with an aware `available_at < generated_at`. The canonical record has no publication or receipt timestamp. The commercial cutoff applies to commercial evidence. The DAM request retains market and currency validation, and the model retains exact-lag validation, including missing and duplicate matches. Consumer Load keeps independent history. The full-day fixture has its own declared snapshots and issue time.

## Synthetic full-day forecast fixture

[ADR-251](DECISIONS.md#adr-251--synthetic-full-day-forecast-roster-and-issue-time) defines the roster for both existing forecast requests. Each target is the UTC start of a one-hour delivery interval on 2026-10-01. Both requests carry `generated_at = 2026-09-30 23:30 UTC`, which each returned forecast point preserves.

History record timestamps are exact-lag lookup keys. The complete load snapshot is declared available at 2026-09-30 23:10 UTC and the complete DAM-price snapshot at 2026-09-30 23:20 UTC. These fixture declarations describe when the complete series is available to the caller. The history records have no receipt-time field, and matching `T - 24 hours` alone establishes only lookup eligibility.

In the [offline Python interface](scripts/run_full_day_forecast.py), `build_full_day_forecast_fixture()` returns a `FullDayForecastFixture` containing the existing `ForecastingPlan` and the two snapshot availability times. For history hour `h` on September 30, stock load is `3.0 + (h - 16) / 8` MW and stock DAM price is `42.00 + 2.00 * (h - 16)` AMD/MWh using `Decimal` arithmetic. `await run_full_day_forecast()` uses the stock fixture. Passing `fixture=` supplies explicit inputs. The caller raises `InvalidRequestError` if either complete snapshot arrives at or after its request's `generated_at`. Otherwise it returns the executor's `ForecastingSuccess` with both ordered series. A missing or ambiguous lag reaches the executor's existing grouped agent-failure path.

## RiskAssessment

- **Purpose:** Portfolio risk snapshot for a future Portfolio & Risk Agent. Not a calculator.
- **Fields:** `assessment_id` (`EntityId`); `assessed_at` (`UtcDateTime`); `delivery_timestamp` (`UtcDateTime`); `risk_score` (`UnitInterval`); optional `expected_margin` (`MoneyAmount`); optional `price_volatility` (`FiniteDecimal`); optional `expected_balancing_penalty` (`MoneyAmount`); optional `value_at_risk` (`MoneyAmount`); optional `notes` (`NonEmptyString`).
- **Invariants:** `0 <= risk_score <= 1`. VaR, margin, and Armenian balancing penalties are not computed or invented here.

## MarketBid

- **Purpose:** Intention to buy or sell for one delivery instant.
- **Fields:** `bid_id` (`EntityId`); `created_at` (`UtcDateTime`); `delivery_timestamp` (`UtcDateTime`); `side` (`BidSide`: `buy` \| `sell`); `quantity_mw` (`PositiveMW`); `limit_price` (`EnergyPrice`).
- **Invariants:** `quantity_mw > 0`. Gate closure, lot size, and product rules are not encoded. Nothing is submitted externally.

## MarketClearingResult

- **Purpose:** Canonical internal clearing outcome for a bid. Not an external market-gateway schema.
- **Fields:** `bid_id` (`EntityId`); `delivery_timestamp` (`UtcDateTime`); `cleared_at` (`UtcDateTime`); `status` (`ClearingStatus`: `cleared` \| `partially_cleared` \| `rejected`); `cleared_quantity_mw` (`NonNegativeMW`); optional `clearing_price` (`EnergyPrice`).
- **Invariants:** `clearing_price` is required unless `status` is `rejected`. Clearing is not calculated here.

## SettlementResult

- **Purpose:** Validates a supplied settlement outcome. Does **not** produce one.
- **Fields:** `settlement_id` (`EntityId`); `period_start` / `period_end` (`UtcDateTime`); `delivered_energy_mwh` (`NonNegativeMWh`); `revenue`, `procurement_cost`, `balancing_cost`, `profit` (`MoneyAmount`).
- **Invariants:** `period_end > period_start`; all monetary fields share one currency. `profit` is **not** computed as `revenue - costs`.

## AdapterDiagnostic

- **Purpose:** Canonical diagnostic envelope for a future adapter. Not a Python exception.
- **Fields:** `code` (`NonEmptyString`); `message` (`NonEmptyString`); `severity` (`DiagnosticSeverity`: `info` \| `warning` \| `error`); optional `field_name` (`NonEmptyString`).
- **Invariants:** no stack traces or exception objects.

## DLQRecord

- **Purpose:** Metadata for an ingestion normalization failure.
- **Fields:** `record_id` (`EntityId`); `failed_at` (`UtcDateTime`); `source_name` (`NonEmptyString`); `adapter_name` (`NonEmptyString`); `diagnostics` (tuple of `AdapterDiagnostic`, min length 1); `payload_reference` (`NonEmptyString`); optional `correlation_id` (`EntityId`).
- **Invariants:** at least one diagnostic. **Raw external payloads are forbidden**; infrastructure may store the original bytes/file behind `payload_reference`.
- **Persistence:** The canonical contract is unchanged. An interim infrastructure adapter (`FilesystemDeadLetterQueue`) can persist this metadata as one JSON file per `record_id`. It stores the opaque `payload_reference` string only; it does not store or resolve the failed payload. PostgreSQL/TimescaleDB remains the planned system of record (ADR-004, ADR-023). Chunk 13 did not add a DLQ table or a PostgreSQL DLQ adapter. Replay, listing, and query APIs are not implemented. Ingestion adapters still return `DLQRecord` values on `StructuredIngestionResult`; they do not enqueue them.

---

## Application ingestion envelope (not a domain entity)

`StructuredIngestionResult[T]` is an **application orchestration contract** defined in `energy_trading.application.ports`. It is a frozen generic envelope, not a new persisted domain data entity and not a duplicate of the Pydantic models above.

It references only:

- canonical records (`tuple[T, ...]`, `T` bound to `CanonicalModel`)
- `AdapterDiagnostic`
- `DLQRecord`

It never embeds a raw source payload. Failed raw data stays outside the application and is referenced solely through `DLQRecord.payload_reference`.

Valid batch outcomes include complete success, partial success, complete normalization failure, and a valid empty source. Emptiness is not automatically treated as malformed data.

---

## Application extraction envelope (not a domain entity)

`ExtractedDocumentChunk` and `DocumentExtractionResult` are **application orchestration contracts** defined in `energy_trading.application.ports`. They are frozen dataclasses, not canonical business/domain entities and not a substitute for `RegulatoryConstraint`.

`ExtractedDocumentChunk` fields:

- `document_id` (non-empty opaque identifier; surrounding whitespace stripped)
- `chunk_id` (non-empty opaque identifier; surrounding whitespace stripped)
- `ordinal` (integer `>= 0`; not required to equal page number or be contiguous)
- `text` (non-empty after trimming)
- optional `page_number` (`>= 1` when present)

`DocumentExtractionResult` fields:

- `source_name` (non-empty; surrounding whitespace stripped)
- `document_id` (non-empty; surrounding whitespace stripped)
- `chunks` (`tuple[ExtractedDocumentChunk, ...]`)
- `diagnostics` (`tuple[AdapterDiagnostic, ...]`)
- `dlq_records` (`tuple[DLQRecord, ...]`)

Invariants:

- collection fields are immutable tuples
- every chunk's `document_id` equals the result `document_id`
- `chunk_id` values are unique within one result
- no raw document bytes, filesystem paths, URLs, OCR-provider schemas, embeddings, bounding boxes, or arbitrary metadata dictionaries
- failed raw data stays outside the application and is referenced solely through `DLQRecord.payload_reference`

Extracted text is **not** an authoritative regulatory constraint. Future retrieval/interpretation may later produce `RegulatoryConstraint` values, including optional `source_document_id` provenance.

Valid outcomes include complete success, partial extraction, complete extraction/normalization failure, and a document that yields no normalized text.

---

## Application document embedding contract (not a domain entity)

`DocumentChunkEmbedding` is an **application orchestration DTO** defined in `energy_trading.application.ports`. It is a frozen dataclass, not a canonical domain model and not a substitute for `RegulatoryConstraint`.

`DocumentChunkEmbedding` fields:

- `document_id` (non-empty opaque identifier; surrounding whitespace stripped)
- `chunk_id` (non-empty opaque identifier; surrounding whitespace stripped)
- `vector` (non-empty `tuple` of finite Python `float` values)

Vector invariants:

- the value must be a tuple
- at least one element
- each element is a finite `float` (zero and negatives are allowed)
- `NaN` and positive or negative infinity are rejected
- the vector is not automatically normalized
- no cosine/dot/Euclidean semantics are assumed
- no hardcoded dimension; dimension is `len(vector)` when needed
- no provider, model, collection, distance metric, metadata, or payload fields

The application owns `DocumentEmbeddingPort`. The public async operation is `embed(chunks: tuple[ExtractedDocumentChunk, ...]) -> tuple[DocumentChunkEmbedding, ...]`. Input chunks have already crossed the extraction ACL. An empty input tuple is valid and returns an empty tuple. One output embedding corresponds to each input chunk, in input order, with identical `document_id` and `chunk_id`. A successful batch uses one positive vector dimensionality. The port does not persist, search, retrieve, or produce `RegulatoryConstraint` values. Query embedding is deferred.

There is no concrete embedding implementation in this chunk.

---

## Application document vector indexing contract (not a domain entity)

`DocumentVectorIndexEntry` is an **application orchestration/storage-boundary DTO** defined in `energy_trading.application.ports`. It is a frozen dataclass, not a canonical domain model and not a substitute for `RegulatoryConstraint`.

`DocumentVectorIndexEntry` fields:

- `chunk` (`ExtractedDocumentChunk`)
- `embedding` (`DocumentChunkEmbedding`)

The entry does not duplicate nested fields. Normalized text and provenance remain on `chunk`. The numeric vector remains on `embedding`.

Identity-match invariant:

- `chunk.document_id` must equal `embedding.document_id`
- `chunk.chunk_id` must equal `embedding.chunk_id`
- a mismatch fails construction; neither side is rewritten
- both fields must be the existing application DTO types, not dicts or tuples-as-records

The application owns `DocumentVectorIndexPort`. The public async operation is `index(entries: tuple[DocumentVectorIndexEntry, ...]) -> None`.

`index()` semantics:

- `index(())` is a successful no-op and does not require backend I/O
- logical identity is `(document_id, chunk_id)`; the same `chunk_id` under different documents is distinct
- re-indexing the same identity with the exact same application entry (chunk + embedding, including ordinal, text, optional page number, and vector) is idempotent
- the same identity with different application content fails closed as `ConflictError` (no last-write-wins, no silent overwrite)
- exact in-call duplicates may be coalesced; in-call conflicting identities are `ConflictError`
- one non-empty call must use a single vector dimensionality (`len(embedding.vector)`); mixed dimensions are `InvalidRequestError`
- successful return means the supplied logical entries are indexed according to these semantics; cross-entry database transaction atomicity is not promised
- the port does not search, retrieve, delete, replace, or manage collections

There is no concrete vector-store implementation and no Qdrant schema in this chunk.

---

## Application document vector retrieval contract (not a domain entity)

`DocumentVectorSearchQuery` is an **application orchestration DTO** defined in `energy_trading.application.ports`. It is a frozen dataclass, not a canonical domain model, not a score DTO, not a Qdrant schema, and not a substitute for `RegulatoryConstraint`.

`DocumentVectorSearchQuery` fields:

- `vector` (non-empty `tuple` of finite Python `float` values)
- `limit` (strictly positive integer; `bool` is rejected)

Vector invariants:

- the value must be a tuple
- at least one element
- each element is a finite `float` (zero and negatives are allowed)
- `NaN` and positive or negative infinity are rejected
- the vector is not automatically normalized
- no hardcoded dimension; the DTO does not know the configured index dimension
- no query text, provider, model, collection, distance metric, score, filter, offset, or payload fields

Limit invariants:

- the value must be an actual integer (`bool` is not accepted)
- must be strictly greater than zero
- no default limit and no hardcoded business top-k

The application owns `DocumentVectorSearchPort`. The public async operation is `search(query: DocumentVectorSearchQuery) -> tuple[ExtractedDocumentChunk, ...]`.

`search()` semantics:

- input is an already-embedded numeric query; this port does not embed query text
- results are existing normalized `ExtractedDocumentChunk` values, not embeddings, scores, point IDs, or backend payloads
- tuple order is relevance ranking: most relevant to least relevant according to the concrete implementation
- the application contract does not expose cosine, dot-product, Euclidean, or raw backend scores
- `0 <= len(results) <= query.limit`; fewer than `limit` is valid; results are not fabricated to meet `limit`
- an empty result tuple is a valid search outcome and is not `ResourceNotFoundError`
- logical identity `(document_id, chunk_id)` appears at most once in one result; the same `chunk_id` under different documents remains distinct
- a query vector incompatible with a future configured index dimension may be sanitized `InvalidRequestError`
- unusable backend responses (duplicate identities, too many hits, malformed payloads, reconstructable-chunk failures) are sanitized `DependencyUnavailableError`

There is no concrete vector-store implementation, no Qdrant schema, and no text-query embedding in this chunk.

---

## Intentionally deferred contracts

Additional contracts (tariff tables, official bid-message envelopes, imbalance components, user/identity) will be added when a chunk has verified requirements. Do not pre-create parallel “shadow” schemas in application code.

## Planned Pricing & Sales commercial result

The broader Pricing & Sales result will carry commercial constraints or pricing intent for a specific `workflow_id`. The offline application caller uses the commercial result with the same workflow’s recorded regulatory result containing populated constraints and a separate, explicit positive phase-completion decision under [ADR-231](DECISIONS.md#adr-231--application-caller-owns-entry-into-ingestion). [ADR-242](DECISIONS.md#adr-242--minimum-pricing--sales-result-for-one-synthetic-sale) settles the field meanings, time basis, and energy unit for one synthetic sale. General commercial assessment criteria remain open.

Published Chunk 223 records the CONTRACT completion design. Published Chunk 222 uses prepared fixtures to enter ingestion. Chunk 224 records the pre-bid evidence requirements under [ADR-232](DECISIONS.md#adr-232--pricing--sales-uses-evidence-available-before-bidding).

### Minimum result for one synthetic sale

[ADR-242](DECISIONS.md#adr-242--minimum-pricing--sales-result-for-one-synthetic-sale), published in documentation-only Chunk 242 at `bf1addfbf6e91c68dda6451d6790246fc064e179` (tag `chunk-242`), approves these minimum contents for one explicitly synthetic, previously confirmed sale.

| Field | Synthetic example | Meaning |
| --- | --- | --- |
| Workflow ID | `fixture-proposal-workflow` | Associates the commercial result with this workflow. |
| Seller participant | `fixture-seller` | Identifies the participant that owes delivery under the synthetic sale. |
| Direction | `SELL` | The participant's side of the existing synthetic commercial commitment. |
| Committed energy | 2 MWh | Energy the seller has committed to deliver over the interval. |
| Delivery start (UTC) | 2026-10-01 16:00 UTC | Start of the committed delivery interval. |
| Delivery end (UTC) | 2026-10-01 17:00 UTC | End of the committed delivery interval. |
| Synthetic source reference | `fixture-sale-obligation` | Identifies the synthetic prior-confirmation record that supports the commitment. |
| First available (UTC) | 2026-10-01 10:30 UTC | Instant the synthetic source terms first became available for proposal preparation. |

The caller supplies the proposal-preparation cutoff separately as 2026-10-01 10:30 UTC. The evidence check includes that instant. A replay retains both the original cutoff and the time the evidence first became available.

The [downstream synthetic position](#synthetic-pre-bid-position) covers outstanding purchase energy, forecast margin, purchase ceilings, and returned `MarketBid` proposals. The Pricing & Sales result covers the committed sale energy and its source evidence. See the [two acceptance cases](TESTING_STRATEGY.md#chunk-242-future-acceptance-for-the-synthetic-commercial-result).

#### Offline Python interface

Chunk 243 (published at `a08afd43caaf5351c8e1deb45e76d11e453c233a`, tag `chunk-243`) defines two frozen canonical models in `energy_trading.domain.models.pricing_and_sales`. `PricingAndSalesResult` has exactly these fields:

| Field | Type |
| --- | --- |
| `workflow_id` | `NonEmptyString` |
| `seller_id` | `EntityId` |
| `direction` | `Literal["SELL"]` |
| `committed_mwh` | `NonNegativeMWh` |
| `delivery_start` | `UtcDateTime` |
| `delivery_end` | `UtcDateTime` |
| `source_reference` | `EntityId` |
| `first_available_at` | `UtcDateTime` |

`SyntheticSaleEvidence` carries the same fields and adds `source_kind`, which accepts `prior_confirmation` or `same_auction_clearing`. Both models require `delivery_end > delivery_start`. The caller supplies the original cutoff separately to `energy_trading.application.pricing_and_sales`:

```python
qualify_synthetic_sale(
    *, evidence: SyntheticSaleEvidence, proposal_cutoff: datetime
) -> PricingAndSalesResult | None
```

The function compares UTC instants and returns the eight-field result when the kind is `prior_confirmation` and `first_available_at <= proposal_cutoff`. A well-formed record that fails either check returns `None`. Model construction raises a validation error for invalid fields. The function raises `TypeError` for a wrong argument type or `ValueError` for a naive cutoff. The caller establishes source provenance, auction and workflow association, and first availability. This direct call supplies the commercial evidence required for ingestion entry under ADR-231.

### Offline CONTRACT-completion decision

[ADR-244](DECISIONS.md#adr-244--the-scenario-operator-issues-the-offline-contract-completion-decision), recorded in documentation-only Chunk 244 (published at `60fafddf6c339635acb5cb83cf8d3d52a2c0f654`, tag `chunk-244`), assigns issuance for the first offline workflow to the scenario operator. The decision carries its own `workflow_id` and an explicit positive or negative outcome. Automated acceptance uses a predetermined operator decision supplied by the fixture. Absence and an explicit negative outcome are distinct inputs, and both stop entry into ingestion.

For a target in `CONTRACT/RUNNING`, the application caller reads the regulatory result by the target `workflow_id` through `RegulatoryIntelligenceResultReadPort.get_result` and requires populated constraints. It checks the separately carried `workflow_id` on both the qualifying `PricingAndSalesResult` and the explicit positive operator decision against the target. Evidence qualification or a running status supplies no operator decision. A matching positive decision authorizes ingestion entry only, subject to both evidence checks.

Chunk 245 (published at `31df041ab55472eac7280a327ba1635f5c3eb708`, tag `chunk-245`) defines `ContractCompletionDecision` in `energy_trading.application.orchestration.contract_completion`. It is a frozen `CanonicalModel` with a required, whitespace-trimmed nonblank `workflow_id` (`NonEmptyString`) and a required `outcome: Literal["positive", "negative"]`. The continuation accepts `None` for an absent operator decision and separately accepts `None` for an absent qualifying commercial result.

The async `continue_to_ingestion` takes the target `WorkflowState` and keyword-only `regulatory_reader`, `commercial_result`, `decision`, and `run_ingestion`. It raises `InvalidRequestError` for a starting phase or status other than `CONTRACT/RUNNING`, before reading evidence. It propagates a regulatory read error unchanged, including `ResourceNotFoundError` for an absent key, and leaves the handler uncalled. A successful read of `constraints=()` and other ordinary stops return the original state object with zero handler calls. Upon permission it creates a new snapshot that changes only `phase` to `INGESTION`, awaits the injected handler once, and returns the handler's exact `WorkflowState`. Handler exceptions propagate as raised. Decision delivery, authentication, and production integration remain open. See the [offline validation](TESTING_STRATEGY.md#chunk-245-offline-contract-completion-validation).

Published Chunk 246 [validates the existing callable contract](TESTING_STRATEGY.md#chunk-246-offline-contract-to-ingestion-step-validation) with `ParallelIngestionWorkflowStep.run` passed directly as `run_ingestion`.

The test-only [Chunk 247 regression](TESTING_STRATEGY.md#chunk-247-offline-ingestion-executor-failure) is published at `6e7cddb8b39f3d4bdd66a2655828433a6248a522`, tag `chunk-247`. The direct handler propagates the executor's exact exception group and the public success read for the fresh target raises `ResourceNotFoundError`.

#### Graph delegation for the first decision-aware offline scenario

Published documentation-only Chunk 248 records [ADR-248](DECISIONS.md#adr-248--the-first-decision-aware-offline-caller-delegates-ingestion-to-the-graph). Published Chunk 249 (`9ee0f9c6dbabcc1d64f155eba347da0007324bce`, tag `chunk-249`) verifies the composition in tests. The caller binds `run_ingestion_graph(graph, state, /) -> WorkflowState` from `src/energy_trading/application/orchestration/graph.py` with `functools.partial(run_ingestion_graph, compiled_graph)`. The bound callable fits the existing `Callable[[WorkflowState], Awaitable[WorkflowState]]` contract. The continuation supplies the authorized `INGESTION/RUNNING` snapshot. The handler awaits the bound graph's `ainvoke(state)` once and reconstructs `WorkflowState` from the complete returned field dictionary. The continuation returns that snapshot, including `INGESTION/FAILED` for a supported grouped failure handled by the graph. Ordinary stops return the original snapshot with zero graph invocations. See [Chunk 249 validation](TESTING_STRATEGY.md#chunk-249-composed-offline-acceptance).

Published Chunk 250 uses the existing contracts in the one-hour offline CLI under [ADR-250](DECISIONS.md#adr-250--opt-in-operator-decision-for-the-offline-walkthrough). The CLI maps `positive` and `negative` to a separate `ContractCompletionDecision` for the fixture workflow and a bare flag to `None`. It qualifies the fixture's prior confirmation at the original cutoff and reads recorded regulatory evidence by workflow ID through the gate. The qualified sale gates entry. The private synthetic position supplies the downstream assessment and strategy fixtures.

### Synthetic pre-bid position

Published Chunk 227 records one caller-supplied Pricing & Sales fixture under [ADR-235](DECISIONS.md#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). The worked example uses the two DAM forecast amounts from published Chunk 226's exact-lag acceptance case.

| Item | Synthetic fixture and match |
| --- | --- |
| Workflow and seller | Workflow `fixture-proposal-workflow`. Seller `fixture-seller` is associated with `fixture-portfolio`, the portfolio being assessed. The position must belong to the same workflow, and its seller must be associated with the assessed portfolio. |
| Market and delivery | Market `fixture-market`, from 2026-10-01 16:00:00 UTC to 2026-10-01 17:00:00 UTC. For this fixture, exactly one DAM forecast point must match the interval start as its target timestamp and have the same market and sale-price currency (AMD). This use of the interval start applies only to the fixture. |
| Source and timing | The caller supplies synthetic obligation record `fixture-sale-obligation`. Its terms first became available at 2026-10-01 10:30:00 UTC, the proposal-preparation cutoff. Terms available at or before the cutoff qualify on timing. A later clearing result from the same auction cannot establish the pre-existing obligation under [ADR-232](DECISIONS.md#adr-232--pricing--sales-uses-evidence-available-before-bidding). |
| Fixed sale price | 45.00 AMD/MWh. |
| Committed energy | The seller owes delivery of 2 MWh in the interval. |
| Outstanding purchase energy | The seller still needs to purchase all 2 MWh in that interval. Partially covered positions are outside this decision. |

For this fixture, contractual revenue is committed energy × fixed sale price, or 2 MWh × 45.00 AMD/MWh = 90.00 AMD. Expected purchase cost is outstanding purchase energy × forecast purchase price. Expected gross margin is contractual revenue minus expected purchase cost. Because both quantities are 2 MWh, this is 2 MWh × (fixed sale price − forecast purchase price).

| DAM forecast purchase price | Contractual revenue | Expected purchase cost | Expected gross margin |
| --- | --- | --- | --- |
| 42.00 AMD/MWh | 90.00 AMD | 2 MWh × 42.00 AMD/MWh = 84.00 AMD | 90.00 AMD − 84.00 AMD = +6.00 AMD |
| 49.00 AMD/MWh | 90.00 AMD | 2 MWh × 49.00 AMD/MWh = 98.00 AMD | 90.00 AMD − 98.00 AMD = -8.00 AMD |

Only the forecast changes between the two calculations. The walkthrough's 46.00 AMD/MWh fixture bid limit plays no role. The existing optional `RiskAssessment.expected_margin` can represent both signed AMD amounts. The formula applies to this example only. Published Chunk 228 calculates these margins inside the walkthrough's assessment fixture from its privately held position. The current assessment request has no commercial position field.

Under [ADR-236](DECISIONS.md#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage), a future offline strategy may use explicitly supplied evidence that matches this position and cutoff to identify its purchase need. The assessment margin alone cannot establish that need. For this example, [ADR-237](DECISIONS.md#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval) sizes future full coverage from the position's explicit UTC start and end. The elapsed hour gives `2 MWh / 1 h = 2 MW` for `MarketBid.quantity_mw`. A `MarketBid.delivery_timestamp` alone supplies no duration.

#### Synthetic purchase price ceiling

Under [ADR-238](DECISIONS.md#adr-238--caller-supplies-the-synthetic-purchase-ceiling), the offline caller supplies a synthetic ceiling of 44.00 AMD/MWh for a future coverage proposal for `fixture-sale-obligation` over 2026-10-01 16:00–17:00 UTC. Apply it only if the obligation, both UTC delivery endpoints, and currency (AMD) match the position above and the evidence was first available by the 2026-10-01 10:30 UTC proposal-preparation cutoff, inclusive. With no applicable cap evidence, the maximum purchase price is undetermined. Matching position evidence still establishes the 2 MWh need and 2 MW sizing under ADR-236 and ADR-237.

At Chunk 234, the walkthrough had no purchase-cap input, and Python representation and transport remained open. Published Chunk 235 introduced the optional `purchase_cap` input and exposed the applicable `EnergyPrice` through the coverage callback. Chunk 236 (published at `defea3ceb7e11a3ad04305adf93525da3840e070`, tag `chunk-236`) displays that ceiling in the opt-in `--show-coverage` CLI, or `undetermined` for a present finding without an applicable ceiling. BUY-limit selection was open at that checkpoint.

#### Synthetic BUY limit

Under [ADR-239](DECISIONS.md#adr-239--use-the-applicable-purchase-ceiling-as-the-synthetic-buy-limit), documentation-only Chunk 237 (published at `fc0c12f5d6ef1c77652bae9bf28a8ee49aa427de`, tag `chunk-237`) selects a hypothetical BUY limit for the qualifying `fixture-sale-obligation` position over 2026-10-01 16:00–17:00 UTC. The limit takes the amount and currency of the caller-supplied ceiling that applies under ADR-238. Cap applicability requires the matching obligation, both UTC delivery endpoints, AMD currency, and first availability at or before 2026-10-01 10:30:00 UTC. If no cap applies, the hypothetical limit is undetermined. A qualifying position still establishes 2 MWh over one hour at 2 MW.

The contract sale rate is 45.00 AMD/MWh. The DAM forecast purchase rate used for expected cost is 42.00 or 49.00 AMD/MWh in the examples above. The matching caller evidence supplies the 44.00 AMD/MWh ceiling, so the hypothetical BUY limit is 44.00 AMD/MWh for both forecasts. The independent SELL fixture has a 46.00 AMD/MWh limit.

At the Chunk 237 checkpoint, the callback and opt-in CLI reported the applicable ceiling. Chunk 238 (published at `c05f9df9f6bc4ce7203f936c76b241f4bbf84c07`, tag `chunk-238`) appends the hypothetical cost of full coverage at the BUY limit to the existing opt-in line. The renderer multiplies outstanding energy in MWh by the ceiling's Decimal amount per MWh, then displays the result to two decimal places in the ceiling's currency. For the baseline, 2 MWh × 44.00 AMD/MWh gives 88.00 AMD. A present finding without an applicable ceiling has an undetermined cost. An absent finding displays coverage as unavailable.

Expected purchase cost and margin use the DAM forecast under ADR-235. Through published Chunk 239, the walkthrough returned only the independent SELL for both forecasts.

#### Synthetic coverage proposal creation

[ADR-240](DECISIONS.md#adr-240--append-the-offline-coverage-buy-in-both-approved-forecast-cases) records Alex's decision in documentation-only Chunk 239 (published at `fae39d410f833692b86d41c83e1a7aaa127b80c8`, tag `chunk-239`). Chunk 240 (published at `fd092be29307e5e2321e5a2898a0b6f7dda4400b`, tag `chunk-240`) implements it for `fixture-sale-obligation`, workflow `fixture-proposal-workflow`, seller `fixture-seller`, portfolio `fixture-portfolio`, and market `fixture-market` over 2026-10-01 16:00–17:00 UTC. The position has 2 MWh committed and outstanding at a fixed sale price of 45.00 AMD/MWh. Position and matching cap evidence available at or before the 10:30 UTC proposal cutoff qualify on timing.

At a matched DAM forecast of 42.00 or 49.00 AMD/MWh with an applicable 44.00 AMD/MWh cap, the strategy returns `fixture-bid-proposal` (SELL 5.0 MW at 46.00 AMD/MWh) followed by `fixture-coverage-buy-proposal` (BUY 2.0 MW at 44.00 AMD/MWh). Both use the 16:00 UTC delivery timestamp. The BUY covers the 2 MWh outstanding over one hour. The handoff carries the ordered tuple, and a registered observer separately receives one coverage observation.

Documentation-only Chunk 241 (published at `234e15776b71e4111b700283651f179020dfc20a`, tag `chunk-241`) records Alex's approval in [ADR-241](DECISIONS.md#adr-241--omit-the-offline-coverage-buy-without-an-applicable-purchase-ceiling). With a qualifying position and no applicable cap, the strategy omits the coverage BUY and returns only the independent `fixture-bid-proposal` SELL at 5.0 MW and 46.00 AMD/MWh. A registered observer receives one present finding with `purchase_ceiling=None`, 2 MWh outstanding over one hour, and 2 MW sizing. The hypothetical BUY limit and full-coverage cost are undetermined. This applies to an absent cap, a cap with the wrong obligation, start, end, or currency, and a cap first available after the inclusive cutoff. Absent or nonmatching position evidence instead yields no coverage finding under ADR-236.

An applicable 43.00 AMD/MWh cap produces a known 86.00 AMD full-coverage cost and a SELL-only tuple outside the ADR-240 examples. The applicable 44.00 AMD/MWh cap produces 88.00 AMD and the ordered `(SELL, BUY)` tuple in both ADR-240 cases. The coverage renderer can display an undetermined hypothetical cost while the assessment still reports +6.00 AMD at the stock 42.00 AMD/MWh forecast, using the forecast purchase cost of 84.00 AMD. These proposals are specific to the offline fixture.

### Planned synthetic secured supply and allocation evidence

Published Chunk 264 provides the existing one-hour demand comparison display under [ADR-260](DECISIONS.md#adr-260--one-hour-synthetic-forecast-energy-and-signed-demand-reconciliation). Published Chunk 265 defines the approved evidence semantics under [ADR-261](DECISIONS.md#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence). Published Chunk 266 provides standalone source qualification. Chunk 267 is published at `42147ec486a1fb3ddee66ed647944ef793455f1a` under direct lightweight tag `chunk-267`. It resolves assertions for one independently identified source under [ADR-262](DECISIONS.md#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source). Chunk 273 adds standalone resolution for a caller-declared roster. Chunk 275 adds individual allocation qualification. Chunk 276 adds single-allocation assertion resolution. Chunk 277 adds allocation roster resolution under ADR-267. ADR-268 defines future evidence policy for completeness and conservation. Executable evaluation remains deferred.

| Assertion | Required associations |
| --- | --- |
| Secured supply | Stable source identity and provenance or confirmation reference, supplier, portfolio, market, commercial entitlement, delivery applicability and ability to deliver, confirmed MWh, exact delivery start and end, and aware first availability. Evidence that cites physical observations must establish the relationship to the relevant asset or resource. |
| Allocation | Stable allocation identity, qualifying source reference, exact outgoing obligation reference, allocated MWh, matching supplier, portfolio, market and both endpoints, and its own aware first availability. |

The source and allocation each qualify against the original inclusive 2026-10-01 10:30 UTC cutoff for the exact [16:00 UTC, 17:00 UTC) fixture hour that day. Compare aware times in UTC. Partial quantities may qualify for the whole hour. Partial intervals are deferred. Referencing an allocation attributes its source's energy once. Within the complete relevant claim set, distinct eligible allocations must sum to at most the secured MWh for each source and the committed MWh for each obligation. Count identical repeats under the same stable identity once and disqualify conflicting uses of an identity pending resolution. Unresolved overlap or unknown competing claims prevent unsupported aggregation or remaining-availability assertions.

Keep unknown, explicit scoped zero, ineligible evidence and eligible positive supply distinguishable. Allocation has its own eligibility, so positive supply can coexist with explicit zero allocation to the sale. Missing allocation evidence with unknown completeness leaves the allocation undetermined. The approved examples leave the independently stipulated 2 MWh purchase requirement and CLI purchase-coverage observation in the [historical position](#synthetic-pre-bid-position) intact. [Future offline acceptance](TESTING_STRATEGY.md#chunk-265-future-offline-secured-supply-and-allocation-acceptance) describes the planned cases.

#### Chunk 266 standalone synthetic secured supply

The domain owns `SyntheticSecuredSupplyEvidence`. The application owns `SyntheticSecuredSupplyContext`, `SyntheticSecuredSupplyResult` and the synchronous, keyword-only `qualify_synthetic_secured_supply(evidence=..., context=...)` function. The caller can pass `None` for evidence and must always supply a validated context. Context is independent of the candidate. Workflow identity stays with the caller and consumer and obligation identity belong to later allocation.

```python
from datetime import UTC, datetime
from decimal import Decimal

from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyContext,
    SyntheticSecuredSupplyResult,
    qualify_synthetic_secured_supply,
)
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence

context = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
    delivery_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
    proposal_cutoff=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
)
evidence = SyntheticSecuredSupplyEvidence(
    source_id="fixture-supply-source",
    confirmation_reference="fixture-supply-confirmation",
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    confirmed_mwh=Decimal("1.5"),
    delivery_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
    delivery_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
    first_available_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
    source_kind="stipulated_synthetic_confirmation",
    entitlement_confirmed=True,
    delivery_applicable=True,
    deliverability_confirmed=True,
)
result: SyntheticSecuredSupplyResult = qualify_synthetic_secured_supply(
    evidence=evidence, context=context
)
assert result.status == "eligible_positive"
assert result.qualified_source is evidence
```

The evidence and context are frozen canonical models. Required identifiers are nonblank. Both model intervals require aware endpoints in increasing order and normalize to UTC. Evidence requires an aware `first_available_at` and context requires an aware `proposal_cutoff`. `confirmed_mwh` requires a finite nonnegative Python `Decimal`, preserves exact nonzero values and normalizes signed zero to `Decimal(0)`. Float, bool, int and numeric string inputs are rejected. The contract uses no Decimal arithmetic or context-dependent rounding. Existing float-backed `NonNegativeMWh` fields keep their meanings. This interface covers validated Python inputs.

`stipulated_synthetic_confirmation` is the qualifying kind. `same_auction_clearing`, `proposed_buy` and `submitted_buy` are recognized and always ineligible. An unrecognized kind fails model validation. Each of `entitlement_confirmed`, `delivery_applicable` and `deliverability_confirmed` accepts `True`, `False` or absence (`None`). Qualification requires all three to be explicitly `True`, exact commercial identities and delivery endpoints, and first availability at or before the independently supplied original cutoff. Replay uses that same cutoff. Structural input failures raise validation errors. Wrong function argument types raise `TypeError`, including a wrong context type with absent evidence.

| `status` | `qualified_source` |
| --- | --- |
| `unknown` | `None` because the caller supplies no assertion. |
| `ineligible` | `None` because the assertion fails a commercial check, including when it claims zero. |
| `explicit_zero` | The original eligible source, confirming exactly zero for its named scope. |
| `eligible_positive` | The original eligible source with its exact positive quantity. |

The frozen result validates status and payload consistency. Qualification establishes source facts only when returned by the qualifier. It runs without a graph, CLI, provider or agent. Qualified MWh alone supplies no remaining allocatable quantity or authority. See [Chunk 266 validation](TESTING_STRATEGY.md#chunk-266-standalone-secured-supply-qualification).

#### Chunk 267 one-source assertion resolution

Chunk 267 is published at `42147ec486a1fb3ddee66ed647944ef793455f1a` under direct lightweight tag `chunk-267`. The synchronous application resolver in `energy_trading.application.synthetic_secured_supply` has this Python signature.

```python
def resolve_synthetic_secured_supply(
    *,
    source_id: EntityId,
    assertions: tuple[SyntheticSecuredSupplyEvidence, ...],
    context: SyntheticSecuredSupplyContext,
) -> SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict: ...
```

The caller supplies the target `EntityId` and validated context independently. Identifiers use the canonical nonblank, whitespace-stripped form. The resolver requires a tuple of validated evidence values and validates the whole invocation before commercial evaluation. Wrong argument, container or member types raise `TypeError`. A blank identity raises a canonical validation error. A different assertion identity raises `ValueError`, including on a late assertion. The frozen, slotted, keyword-only `SyntheticSecuredSupplyConflict` record validates its sole field, `source_id`, on direct construction and carries no evidence or quantity.

Only assertions first available at or before the supplied original cutoff participate in comparison. Empty or late-only input yields `unknown` with no payload. Direct Chunk 266 qualification of an individual late assertion still yields `ineligible`. Visible disagreements in any canonical field produce a conflict before single-assertion eligibility is checked. Equivalent UTC instants and numerically equal finite Decimal quantities compare equal. Omitted and explicit `None` declarations compare equal. `False` and `None` differ. Identical assertions count once. If their Decimal representations differ, the resolver retains an original assertion with the smallest exponent. It delegates that original assertion to the published qualifier. The other single-source outcomes remain `ineligible`, `explicit_zero` and `eligible_positive`.

```python
from datetime import UTC, datetime
from decimal import Decimal

from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyConflict,
    SyntheticSecuredSupplyContext,
    SyntheticSecuredSupplyResult,
    resolve_synthetic_secured_supply,
)
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence

start = datetime(2026, 10, 1, 16, tzinfo=UTC)
end = datetime(2026, 10, 1, 17, tzinfo=UTC)
cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
context = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=start,
    delivery_end=end,
    proposal_cutoff=cutoff,
)
source = SyntheticSecuredSupplyEvidence(
    source_id="fixture-source",
    confirmation_reference="fixture-confirmation",
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=start,
    delivery_end=end,
    first_available_at=cutoff,
    source_kind="stipulated_synthetic_confirmation",
    confirmed_mwh=Decimal("1.5"),
    entitlement_confirmed=True,
    delivery_applicable=True,
    deliverability_confirmed=True,
)
repeat = SyntheticSecuredSupplyEvidence.model_validate(
    source.model_dump() | {"confirmed_mwh": Decimal("1.50")}
)
conflicting = SyntheticSecuredSupplyEvidence.model_validate(
    source.model_dump() | {"confirmed_mwh": Decimal(0)}
)
result = resolve_synthetic_secured_supply(
    source_id="fixture-source", assertions=(source, repeat), context=context
)
assert isinstance(result, SyntheticSecuredSupplyResult)
assert result.status == "eligible_positive"
assert result.qualified_source is repeat
assert resolve_synthetic_secured_supply(
    source_id="fixture-source", assertions=(source, conflicting), context=context
) == SyntheticSecuredSupplyConflict(source_id="fixture-source")
```

Replay with the original cutoff retains the original visibility boundary. A later explicitly supplied cutoff may expose additional evidence. Alias or physical overlap resolution, allocation, conservation and remaining availability are deferred. See [ADR-262](DECISIONS.md#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source) and [Chunk 267 validation](TESTING_STRATEGY.md#chunk-267-one-source-assertion-resolution).

#### Chunk 273 declared source roster resolution

Chunk 273 was published in the combined batch 272–281. [ADR-263](DECISIONS.md#adr-263--resolve-a-declared-roster-of-synthetic-secured-supply-sources-without-aggregation) defines the synchronous application operation and immutable wrapper.

```python
def resolve_synthetic_secured_supply_sources(
    *,
    source_ids: tuple[EntityId, ...],
    assertions: tuple[SyntheticSecuredSupplyEvidence, ...],
    context: SyntheticSecuredSupplyContext,
) -> tuple[SyntheticSecuredSupplySourceResolution, ...]: ...
```

Each record carries its canonical source ID and an existing `SyntheticSecuredSupplyResult` or `SyntheticSecuredSupplyConflict`. Direct construction validates the ID and outcome type and requires any conflict or qualified evidence ID to match it. Original outcome and evidence objects are preserved. The wrapper identifies unknown and ineligible outcomes that carry no qualified evidence.

Both tuples, their members and the shared context are validated before resolution. IDs strip surrounding whitespace, remain case-sensitive and preserve internal whitespace. Wrong argument, container, member or outcome types raise `TypeError`. Blank identities raise canonical `ValidationError`. Duplicate canonical roster IDs, assertions for undeclared IDs and inconsistent wrapper associations raise `ValueError`. Membership applies to late and ineligible assertions. An empty roster with empty assertions yields `()`. A declared ID without visible assertions receives `unknown`.

Using `source` and `context` from the preceding example:

```python
from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyResult,
    resolve_synthetic_secured_supply_sources,
)

present, missing = resolve_synthetic_secured_supply_sources(
    source_ids=("fixture-source", "expected-other"),
    assertions=(source,),
    context=context,
)
assert isinstance(present.outcome, SyntheticSecuredSupplyResult)
assert present.outcome.qualified_source is source
assert missing.source_id == "expected-other"
assert missing.outcome == SyntheticSecuredSupplyResult(status="unknown", qualified_source=None)
```

Results follow the roster order and inherit the published inclusive cutoff, UTC equivalence, conflict and Decimal representative rules. Conflicts remain source-local. The roster can be partial, and outcomes establish no population completeness or independence. Shared provenance can produce separate outcomes. The operation performs no quantity arithmetic or allocation.

#### Chunk 274 one-source-pair relationship evidence

Chunk 274 was published in the combined batch 272–281. [ADR-264](DECISIONS.md#adr-264--qualify-synthetic-commercial-overlap-and-physical-backing-evidence-for-one-secured-supply-source-pair) defines the domain model `SyntheticSecuredSupplyRelationshipEvidence` and standalone application qualifier.

```python
def qualify_synthetic_secured_supply_relationship(
    *,
    source_ids: tuple[EntityId, EntityId],
    assertions: tuple[SyntheticSecuredSupplyRelationshipEvidence, ...],
    context: SyntheticSecuredSupplyContext,
) -> SyntheticSecuredSupplyRelationshipResult: ...
```

The caller declares a target pair independently. Each assertion carries its own relationship reference, the pair, supplier, portfolio, market, delivery endpoints and first availability. The pair contains two distinct canonical IDs, sorted by case-sensitive string ordering after whitespace normalization. Evidence requires at least one axis. Commercial energy can be `disjoint`, `coextensive`, `partial_overlap`, or `overlap_unspecified`. Physical backing can be `separate_resources` or `shared_resource`. `None` leaves that axis unknown. Partial overlap includes proper containment without a quantity or direction.

The complete invocation is validated before visibility or scope. Wrong argument, container or member types raise `TypeError`. Invalid cardinality, canonical self-pairs and foreign assertions raise `ValueError`, including foreign assertions that are late or out of scope. Blank IDs raise canonical `ValidationError`. The original inclusive cutoff and exact commercial scope determine which assertions are compared. No visible evidence yields `unknown`, visible but entirely out-of-scope evidence yields `ineligible`, and differing visible applicable evidence yields `conflict`. Exact repeats retain an original applicable object for `qualified`. Different references or first-availability instants produce conflict even if the claims agree. Complementary declarations are not merged.

The frozen result stores the canonical pair, status and optional evidence. A directly constructed qualified result requires same-pair evidence, and all other statuses forbid evidence. Direct construction does not perform temporal or scope qualification.

Using `context` from the preceding examples:

```python
from energy_trading.application.synthetic_secured_supply import (
    qualify_synthetic_secured_supply_relationship,
)
from energy_trading.domain.models.synthetic_secured_supply import (
    SyntheticSecuredSupplyRelationshipEvidence,
)

overlap = SyntheticSecuredSupplyRelationshipEvidence(
    source_ids=("fixture-source", "expected-other"),
    relationship_reference="fixture-overlap-assertion",
    supplier_id=context.supplier_id,
    portfolio_id=context.portfolio_id,
    market_id=context.market_id,
    delivery_start=context.delivery_start,
    delivery_end=context.delivery_end,
    first_available_at=context.proposal_cutoff,
    commercial_relationship="partial_overlap",
)
result = qualify_synthetic_secured_supply_relationship(
    source_ids=("expected-other", "fixture-source"),
    assertions=(overlap,),
    context=context,
)
assert result.status == "qualified"
assert result.evidence is overlap
assert result.evidence.physical_backing_relationship is None

unknown = qualify_synthetic_secured_supply_relationship(
    source_ids=("fixture-source", "another-source"),
    assertions=(),
    context=context,
)
assert unknown.status == "unknown"
assert unknown.evidence is None
```

Qualification supports an explicit pair relationship only. In the example, it supports partial commercial overlap and leaves physical backing unknown. It supplies no amount of overlap, transitive claim, or permission to combine energy. Future consumers must establish applicability to the exact source evidence versions they intend to use, particularly after an entitlement changes. The operation does not qualify either source, establish completeness or joint feasibility, or authorize allocations.

#### Chunk 275 one explicit synthetic supply allocation claim

Chunk 275 was published in the combined batch 272–281. [ADR-265](DECISIONS.md#adr-265--qualify-one-explicit-synthetic-supply-allocation-against-an-independently-resolved-source-and-obligation) adds two frozen canonical models. `SyntheticOutgoingObligationEvidence` carries the original `SyntheticSaleEvidence` as `sale`, canonical `portfolio_id`, `market_id`, `consumer_id`, `sale_revision_reference`, and the association's own UTC-normalized `first_available_at`. The sale carries the workflow, seller, `SELL`, commitment, both endpoints, source record reference, kind and sale availability. In this fixture the seller represents the supplier and `sale.source_reference` identifies the obligation. A changed term in the canonical declaration changes its binding. The caller must change the revision reference when unrepresented terms such as price change. The qualifier cannot observe an unrepresented change if that reference is reused.

`SyntheticSupplyAllocationEvidence` carries canonical `allocation_id` and `assertion_reference`, aware `first_available_at`, strict finite nonnegative Decimal `allocated_mwh`, and nested `source` and `obligation` values. Intrinsic validation normalizes mathematical zero to unsigned Decimal zero and retains the representation of positive Decimal quantities. Unexpected fields and naive timestamps fail validation. A structurally valid claim can fail application qualification.

`qualify_synthetic_supply_allocation` validates the full invocation. It then checks visibility, resolves the independently declared source, evaluates the independent obligation at the same cutoff, checks exact fixture scope and evidence binding, and finally checks both bounds. The claim cannot replace either independent input. Source and obligation comparison uses all canonical fields, including provenance and availability. The one-hour fixture scope and exact Decimal 2 MWh obligation bound apply only to this operation.

The frozen slotted result carries `status`, a `reasons` tuple, and `evidence`. `locally_admissible` carries the original claim and an empty reasons tuple. `unknown` carries exactly one of `allocation_missing`, `allocation_late`, `source_unknown`, or `obligation_missing`. `source_conflict` carries the single reason of the same name. `ineligible` carries one of `source_ineligible`, `sale_ineligible`, `obligation_association_late`, `context_out_of_scope`, `obligation_out_of_scope`, `source_binding_mismatch`, `obligation_binding_mismatch`, `source_limit_exceeded`, or `obligation_limit_exceeded`. When both limits fail, the source reason precedes the obligation reason. Only the qualifier establishes admissibility. A locally admissible claim leaves competing claims, aggregate conservation and coverage unverified.

```python
from datetime import UTC, datetime
from decimal import Decimal

from energy_trading.application.synthetic_secured_supply import SyntheticSecuredSupplyContext
from energy_trading.application.synthetic_supply_allocation import (
    qualify_synthetic_supply_allocation,
)
from energy_trading.domain.models.pricing_and_sales import SyntheticSaleEvidence
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.models.synthetic_supply_allocation import (
    SyntheticOutgoingObligationEvidence,
    SyntheticSupplyAllocationEvidence,
)

start = datetime(2026, 10, 1, 16, tzinfo=UTC)
end = datetime(2026, 10, 1, 17, tzinfo=UTC)
cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
context = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=start,
    delivery_end=end,
    proposal_cutoff=cutoff,
)
source = SyntheticSecuredSupplyEvidence(
    source_id="example-source",
    confirmation_reference="example-source-confirmation",
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    confirmed_mwh=Decimal("1.50"),
    delivery_start=start,
    delivery_end=end,
    first_available_at=cutoff,
    source_kind="stipulated_synthetic_confirmation",
    entitlement_confirmed=True,
    delivery_applicable=True,
    deliverability_confirmed=True,
)
sale = SyntheticSaleEvidence(
    workflow_id="fixture-proposal-workflow",
    seller_id="fixture-seller",
    direction="SELL",
    committed_mwh=2,
    delivery_start=start,
    delivery_end=end,
    source_reference="fixture-sale-obligation",
    first_available_at=cutoff,
    source_kind="prior_confirmation",
)
obligation = SyntheticOutgoingObligationEvidence(
    sale=sale,
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    consumer_id="fixture-consumer",
    sale_revision_reference="example-sale-revision",
    first_available_at=cutoff,
)
claim = SyntheticSupplyAllocationEvidence(
    allocation_id="example-allocation",
    assertion_reference="example-allocation-assertion",
    allocated_mwh=Decimal("1.00"),
    first_available_at=cutoff,
    source=source,
    obligation=obligation,
)
result = qualify_synthetic_supply_allocation(
    allocation=claim,
    source_id="example-source",
    source_assertions=(source,),
    obligation=obligation,
    context=context,
)
assert result.status == "locally_admissible"
assert result.reasons == () and result.evidence is claim

missing = qualify_synthetic_supply_allocation(
    allocation=claim,
    source_id="example-source",
    source_assertions=(source,),
    obligation=None,
    context=context,
)
assert missing.status == "unknown"
assert missing.reasons == ("obligation_missing",) and missing.evidence is None
```

#### Chunk 276 one allocation assertion resolution

Chunk 276 was published in the combined batch 272–281. [ADR-266](DECISIONS.md#adr-266--resolve-assertions-for-one-synthetic-supply-allocation) adds a pure application operation in `energy_trading.application.synthetic_supply_allocation`.

```text
def resolve_synthetic_supply_allocation(
    *,
    allocation_id: EntityId,
    assertions: tuple[SyntheticSupplyAllocationEvidence, ...],
    proposal_cutoff: datetime,
) -> SyntheticSupplyAllocationResolution: ...
```

The caller supplies the allocation ID and aware cutoff independently. Validate argument types, canonical ID and all tuple members before applying inclusive visibility to the outer assertion timestamps. Wrong types raise `TypeError`, blank IDs raise `ValidationError`, and a non-aware cutoff or foreign assertion ID raises `ValueError`. Replay uses the same supplied cutoff. A later cutoff can expose a new contradiction.

The result is a frozen, slotted, keyword-only record of `allocation_id`, `status` and `evidence`. Empty and late-only tuples yield `unknown`. Disagreement among visible assertions yields `conflict`. Both statuses forbid evidence. Visible agreement yields `resolved` and requires original evidence with the matching canonical ID. Direct construction enforces shape and identity. Only resolution evaluates visibility and agreement, and the separate Chunk 275 qualifier owns commercial admissibility.

Canonical equality includes the outer `assertion_reference`, outer first availability, allocated MWh, and all nested source, obligation and sale fields including the sale revision. A change in provenance alone conflicts. Determine the original representative among equal assertions using lowest allocated Decimal exponent, then lowest source Decimal exponent, then positive sale float zero on an otherwise equal signed-zero tie. Neither Decimal quantity is converted or rounded. Exact representation ties can return either indistinguishable original. Distinct IDs are evaluated independently. Chunk 277 composes these outcomes for a declared population. Aggregate processing remains separate.

```python
from datetime import UTC, datetime
from decimal import Decimal

from energy_trading.application.synthetic_secured_supply import SyntheticSecuredSupplyContext
from energy_trading.application.synthetic_supply_allocation import (
    qualify_synthetic_supply_allocation,
    resolve_synthetic_supply_allocation,
)
from energy_trading.domain.models.pricing_and_sales import SyntheticSaleEvidence
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.models.synthetic_supply_allocation import (
    SyntheticOutgoingObligationEvidence,
    SyntheticSupplyAllocationEvidence,
)

start = datetime(2026, 10, 1, 16, tzinfo=UTC)
end = datetime(2026, 10, 1, 17, tzinfo=UTC)
cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
context = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=start,
    delivery_end=end,
    proposal_cutoff=cutoff,
)
source = SyntheticSecuredSupplyEvidence(
    source_id="example-source",
    confirmation_reference="source-confirmation",
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    confirmed_mwh=Decimal("1.50"),
    delivery_start=start,
    delivery_end=end,
    first_available_at=cutoff,
    source_kind="stipulated_synthetic_confirmation",
    entitlement_confirmed=True,
    delivery_applicable=True,
    deliverability_confirmed=True,
)
obligation = SyntheticOutgoingObligationEvidence(
    sale=SyntheticSaleEvidence(
        workflow_id="fixture-proposal-workflow",
        seller_id="fixture-seller",
        direction="SELL",
        committed_mwh=2,
        delivery_start=start,
        delivery_end=end,
        source_reference="fixture-sale-obligation",
        first_available_at=cutoff,
        source_kind="prior_confirmation",
    ),
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    consumer_id="fixture-consumer",
    sale_revision_reference="sale-revision",
    first_available_at=cutoff,
)


def assertion(reference: str, quantity: str) -> SyntheticSupplyAllocationEvidence:
    return SyntheticSupplyAllocationEvidence(
        allocation_id="example-allocation",
        assertion_reference=reference,
        allocated_mwh=Decimal(quantity),
        first_available_at=cutoff,
        source=source,
        obligation=obligation,
    )


first = assertion("allocation-assertion", "1.0")
preferred = assertion("allocation-assertion", "1.00")
resolved = resolve_synthetic_supply_allocation(
    allocation_id="example-allocation", assertions=(first, preferred), proposal_cutoff=cutoff
)
assert resolved.status == "resolved" and resolved.evidence is preferred

conflict = resolve_synthetic_supply_allocation(
    allocation_id="example-allocation",
    assertions=(first, assertion("other-provenance", "1.0")),
    proposal_cutoff=cutoff,
)
assert conflict.status == "conflict" and conflict.evidence is None

admissibility = qualify_synthetic_supply_allocation(
    allocation=resolved.evidence,
    source_id="example-source",
    source_assertions=(source,),
    obligation=obligation,
    context=context,
)
assert admissibility.status == "locally_admissible" and admissibility.evidence is preferred
```

#### Chunk 277 declared allocation roster resolution

Chunk 277 was published in the combined batch 272–281. [ADR-267](DECISIONS.md#adr-267--resolve-a-declared-roster-of-synthetic-supply-allocation-ids) defines this pure operation in `energy_trading.application.synthetic_supply_allocation`.

```text
def resolve_synthetic_supply_allocations(
    *,
    allocation_ids: tuple[EntityId, ...],
    assertions: tuple[SyntheticSupplyAllocationEvidence, ...],
    proposal_cutoff: datetime,
) -> tuple[SyntheticSupplyAllocationResolution, ...]: ...
```

The caller independently supplies an ordered roster and original aware cutoff. Both inputs containing members must be tuples. Canonical IDs strip surrounding whitespace and preserve case and internal whitespace. Wrong argument or member types raise `TypeError`. Blank IDs raise canonical `ValidationError`. A non-aware cutoff, duplicate canonical IDs and assertions for undeclared IDs raise `ValueError`. Membership applies even to late assertions and members after a visible contradiction. All validation precedes delegation, including cutoff validation for empty inputs.

Empty inputs return `()`. Partial rosters are valid. The operation groups original assertion objects in their relative input order, including late members, and delegates each group's tuple with the original cutoff object. Each declared ID gets the exact existing Chunk 276 result, including `unknown` for empty and late-only groups. Result order follows the roster and conflicts stay local. Same-ID provenance differences, exact UTC and Decimal comparisons, representative selection, and original-cutoff replay follow ADR-266.

```python
from datetime import UTC, datetime
from decimal import Decimal

from energy_trading.application.synthetic_supply_allocation import (
    resolve_synthetic_supply_allocations,
)
from energy_trading.domain.models.pricing_and_sales import SyntheticSaleEvidence
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.models.synthetic_supply_allocation import (
    SyntheticOutgoingObligationEvidence,
    SyntheticSupplyAllocationEvidence,
)

start = datetime(2026, 10, 1, 16, tzinfo=UTC)
end = datetime(2026, 10, 1, 17, tzinfo=UTC)
cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
source = SyntheticSecuredSupplyEvidence(
    source_id="example-source",
    confirmation_reference="example-confirmation",
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    confirmed_mwh=Decimal("3.00"),
    delivery_start=start,
    delivery_end=end,
    first_available_at=cutoff,
    source_kind="stipulated_synthetic_confirmation",
    entitlement_confirmed=True,
    delivery_applicable=True,
    deliverability_confirmed=True,
)
obligation = SyntheticOutgoingObligationEvidence(
    sale=SyntheticSaleEvidence(
        workflow_id="fixture-proposal-workflow",
        seller_id="fixture-seller",
        direction="SELL",
        committed_mwh=2,
        source_reference="fixture-sale-obligation",
        source_kind="prior_confirmation",
        delivery_start=start,
        delivery_end=end,
        first_available_at=cutoff,
    ),
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    consumer_id="fixture-consumer",
    sale_revision_reference="example-sale-revision",
    first_available_at=cutoff,
)


def assertion(allocation_id: str, reference: str) -> SyntheticSupplyAllocationEvidence:
    return SyntheticSupplyAllocationEvidence(
        allocation_id=allocation_id,
        assertion_reference=reference,
        allocated_mwh=Decimal("1.75"),
        first_available_at=cutoff,
        source=source,
        obligation=obligation,
    )


agreed = assertion("accepted-assertion", "reference-1")
conflicting = assertion("disputed-assertion", "reference-1")
repeated_with_other_provenance = assertion("disputed-assertion", "reference-2")
results = resolve_synthetic_supply_allocations(
    allocation_ids=("disputed-assertion", "missing-assertion", " accepted-assertion "),
    assertions=(agreed, conflicting, repeated_with_other_provenance),
    proposal_cutoff=cutoff,
)
assert tuple((result.allocation_id, result.status) for result in results) == (
    ("disputed-assertion", "conflict"),
    ("missing-assertion", "unknown"),
    ("accepted-assertion", "resolved"),
)
assert results[2].evidence is agreed
assert results[0].evidence is results[1].evidence is None
```

These results describe assertion agreement for the requested IDs. Shared source, obligation or provenance across IDs establishes neither aliasing nor independence. The tuple conveys no commercial qualification, claim-set completeness, aggregate conservation, coverage or remaining supply.

#### Planned synthetic allocation claim-set completeness

Documentation-only Chunk 278 was published in the combined batch 272–281. [ADR-268](DECISIONS.md#adr-268--synthetic-allocation-claim-set-completeness-and-aggregate-conservation-evidence) defines semantic evidence requirements for future evaluation of the existing one-sale fixture.

| Evidence | Required meaning |
| --- | --- |
| Independent declaration | Identify the issuer, declaration reference or revision, first availability, stable namespace, supplier, portfolio, market, exact delivery endpoints and independently supplied original cutoff. Declare the exact population and its expected allocation identities, relevant source and obligation endpoints, explicitly empty populations and relevant competing or boundary-crossing claims. A roster or Boolean flag alone is insufficient. |
| Applicable revisions | Bind the relevant source identity to canonical qualifying evidence and a confirmation or applicable revision, the obligation to its exact sale confirmation revision, and each allocation identity to applicable assertion evidence. Preserve quantities, timing, provenance and the revision evidence for terms outside the canonical models. |
| Visibility and consistency | Use the original inclusive cutoff in UTC. A late declaration or a late-only expected assertion cannot establish original completeness. Missing, contradictory, unexplained, stale or mismatched evidence blocks dependent findings. Preserve the existing distinction between invalid roster input and a well-formed submission with insufficient evidence. A later evaluation establishes its own applicability. |
| Endpoint closure | A source-side pass requires all relevant eligible outgoing allocations, including claims to other obligations or across the chosen boundary. An obligation-side pass requires all relevant eligible incoming allocations. A combined conclusion requires each boundary on which it depends. An explicitly complete empty population establishes zero allocation only within its scope. |
| Prospective quantitative findings | With adequate closure and settled eligible membership, an exact total at or below the applicable bound can pass. A settled subset of distinct eligible claims above a fixed applicable bound establishes a violation before closure. Otherwise the evidence is insufficient. Remaining supply requires an applicable qualified source and source-side closure. Aggregation and residuals require a separate exact numerical policy. |

A future evaluator can assess consistency of a caller-stipulated synthetic population. Authoritative commercial completeness, source overlap, physical backing and simultaneous deliverability require separate evidence. These requirements introduce no schema, public API, executable arithmetic or operational authority. The [prospective acceptance matrix](TESTING_STRATEGY.md#chunk-278-prospective-claim-set-and-conservation-acceptance) distinguishes current executable capabilities from later evaluation.

#### Minimum declaration for one exact endpoint revision

Documentation-only Chunk 279 was published in the combined batch 272–281. Chunk 277 was the latest executable increment through Chunk 279. [ADR-269](DECISIONS.md#adr-269--minimum-synthetic-allocation-completeness-declaration-for-one-exact-endpoint-revision) requires the offline caller to identify the issuer and declaration reference or revision, the namespace and fixture scope, first availability and original cutoff, and one exact source revision for outgoing uses or one exact obligation revision for incoming claims.

Chunk 280 was published in the combined batch 272–281. The report consumes `ForecastingSuccess` and a script-local frozen `_ScenarioResult`. The latter associates the decision, fixture position, original optional handoff, coverage opt-in and observed coverage and reconciliation findings. The daily series must each match all 24 hourly UTC targets on 2026-10-01, the 2026-09-30 23:30 UTC issue and AMD price currency. Daily and hourly results have independent provenance. The one-hour issue is 10:00 UTC on delivery day and the inclusive commercial cutoff is 10:30 UTC. Zero is a determined value. An undetermined comparison, unavailable margin, missing observation, unevaluated coverage and inapplicable BUY remain distinct. Ordinary stops omit one-hour commercial results. The report introduces no public schema or allocation evidence.

The declaration binds each unique expected allocation identity to its complete canonical assertion evidence and accounts for other relevant uses or contributions. Keep the endpoint binding for an empty expected population. Express absence, known unsupported uses, and remaining uncertainty carry different meanings. Expected snapshots state the issuer's expectations. Future closure depends on independent evidence and an independent evaluation context. See the [prospective declaration cases](TESTING_STRATEGY.md#chunk-279-prospective-endpoint-declaration-acceptance).


### Armenian wholesale market source evidence

On 12 December 2026, the Architect checked both official ARLIS records. Both displayed consolidated revisions effective from 4 December 2026.

- **Source A — Trading Rules of the Wholesale Electricity Market of the Republic of Armenia**, PSRC Decision No. 516-Ն of 25 December 2019. [Official Armenian text](https://arlis.am/hy/acts/234233)
  - **Paragraphs 137–138** establish hourly day-ahead market (DAM) trading for the following trading day. **Paragraph 141(1)(բ)** specifies kWh as the unit for the energy quantity in a simple DAM order.
  - **Paragraphs 160–162** distinguish published clearing prices and aggregate results from participant records of energy bought or sold. Transactions on satisfied orders are deemed concluded at the time specified in paragraph 160. The offered quantity is the amount in the order. The sold quantity is the amount determined through clearing and allocated among buyers by trading interval under paragraph 162.
  - **Paragraphs 129–133** cover the separate unregulated direct-contract segment. The parties confirm transactions, and the market operator records the transactions and the energy due for delivery between the parties. The unit and delivery interval for an individual contract require contract-specific evidence.
- **Source B — Model Agreement (Offer) for the Wholesale Electricity Market of the Republic of Armenia**, PSRC Decision No. 518-Ն of 25 December 2019. **Paragraph 2(5)** requires participants to perform concluded electricity or capacity transactions. Source A supplies the DAM interval and simple-order energy unit. [Official Armenian text](https://www.arlis.am/hy/acts/234215)

The reviewed material contains neither a completed participant transaction record nor a verified direct-contract delivery schedule.

## Operator-declared synthetic consumption snapshot

Chunk 281 was published in the combined batch 272–281. [ADR-271](DECISIONS.md#adr-271--operator-supplied-synthetic-consumption-for-the-offline-report) applies only when both report options are present. The UTF-8 CSV (optional BOM, at most 4096 bytes) has the required destinations `consumer_id,timestamp,value_mw`. The existing MW-safe `Consumption_MW` alias is supported. Supply exactly one nonblank data row, canonical consumer `fixture-consumer`, an aware ISO datetime equal to `2026-09-30T16:00:00Z` after UTC normalization and finite nonnegative MW. Equivalent explicit offsets qualify. The existing adapter owns mapping, conversion and duplicate detection. Canonical float conversion can lose source precision.

The operator must separately declare the entire synthetic snapshot available at exactly `2026-10-01T09:00:00Z`. Observation time, file metadata and commercial cutoff cannot supply that declaration. Warnings, errors, rejected rows or DLQ metadata disqualify the alternative. The original ADR-258 route retains its warning and informational policy. The independent market snapshot, 10:00 UTC issue, 10:30 UTC commercial cutoff and 16:00–17:00 UTC delivery on 1 October 2026 are unchanged.

## Synthetic reference day

Chunks 272–281 were Architect-accepted and published together in one commit `06e17d6fc637f53bac126f2322e29beb5a64e16a` with one direct lightweight tag `chunk-281`. AramArch8 accepted Chunk 282, published as `516128f9c1cf71fd37d0413263f3070c8448a5ac` with direct lightweight tag `chunk-282`, tree `43a4dde0a6ebe0ebf8787852c1cd25085f3f9cc1` and sole parent `06e17d6fc637f53bac126f2322e29beb5a64e16a`.

The [ADR-272](DECISIONS.md#adr-272--optional-synthetic-reference-day) builder `build_reference_day_forecast_fixture()` supplies the following invented inputs in two independent immutable sequences. Load uses finite nonnegative canonical float MW for `fixture-consumer`. DAM uses `EnergyPrice` from exact Decimal strings in AMD/MWh for `fixture-market`. The run identifiers are `fixture-reference-day-load-forecast` and `fixture-reference-day-price-forecast`. These values describe no actual consumer, country, tariff or market.

Each aware UTC key on 2026-09-30 occurs once per series. Complete load and DAM snapshots are declared available at 23:10 and 23:20 UTC respectively. Both forecasts issue at 23:30 UTC that day for the 24 hourly starts on 2026-10-01 UTC. Each model uses its own T − 24 h observation. The 16:00 pair belongs only to this reference day. The commercial scenario retains separate evidence and a 10:00 UTC issue on delivery day.

| Hour UTC | Load MW | DAM AMD/MWh |
|---|---:|---:|
| 00:00 | 1.875 | 31.00 |
| 01:00 | 1.625 | 29.00 |
| 02:00 | 1.500 | 27.50 |
| 03:00 | 1.375 | 26.00 |
| 04:00 | 1.375 | 25.00 |
| 05:00 | 1.625 | 28.00 |
| 06:00 | 2.125 | 35.00 |
| 07:00 | 2.875 | 44.00 |
| 08:00 | 3.500 | 51.00 |
| 09:00 | 3.750 | 47.00 |
| 10:00 | 3.500 | 41.00 |
| 11:00 | 3.250 | 37.00 |
| 12:00 | 3.375 | 33.00 |
| 13:00 | 3.125 | 30.00 |
| 14:00 | 3.000 | 34.00 |
| 15:00 | 3.250 | 39.00 |
| 16:00 | 3.625 | 48.00 |
| 17:00 | 4.125 | 63.00 |
| 18:00 | 4.750 | 58.00 |
| 19:00 | 5.125 | 54.00 |
| 20:00 | 4.875 | 56.00 |
| 21:00 | 4.125 | 49.00 |
| 22:00 | 3.250 | 40.00 |
| 23:00 | 2.500 | 34.00 |

## Chunk 283 — Windows launcher

Chunk 283 was published as `c875c4f39e0a7e30932a292bb71590fd08f638ce` with direct lightweight tag `chunk-283`, tree `357ad358b43899e493baa53886e5196f145d02e2` and sole parent `516128f9c1cf71fd37d0413263f3070c8448a5ac`.

Under [ADR-273](DECISIONS.md#adr-273--interactive-windows-launcher-for-the-standalone-synthetic-offline-report) the four labels select `scenario-0mw.csv`, `scenario-2mw.csv`, `scenario-3mw.csv` or `scenario-7mw.csv` in the dedicated operator directory. Each prepared file follows the [existing single-observation contract](#operator-declared-synthetic-consumption-snapshot). Labels describe expected inputs. Only the gated adapter supplies the measurement. A positive decision requires the operator's separate declaration for `2026-10-01T09:00:00Z`. Neither stopped route supplies the CSV or declaration. The independent day retains all 24 approved observations and its original issue time.

## Chunk 284 — ARAM Editorial

Chunk 284 was published as `385d97cc9856de051b542dd7c50be8a5b0bb8888` with direct lightweight tag `chunk-284`, tree `694b03bbbfc86e2ad620e6c50b798868cc4ec669` and sole parent `c875c4f39e0a7e30932a292bb71590fd08f638ce`.

Under [ADR-274](DECISIONS.md#adr-274--editorial-presentation-for-the-reference-profile), only `--daily-profile reference` selects the editorial presentation. No canonical types or input contracts change. A successful title uses returned average load, standard or coverage-requested mode, and delivery date. Stopped titles distinguish decline from missing permission. A request alone establishes no BUY eligibility.

Signed MWh variance compares forecast energy to the confirmed sale. An unavailable comparison stays undetermined. Neither a deficit nor excess changes the stipulated purchase need or creates a trade. The assessment supplies expected margin and the handoff supplies the actual hypothetical sides. The daily 16:00 annotations come from the same validated points as the hourly table and remain independent of the commercial CSV and price.

## Chunk 285 — Partner data intake and ML pilot preparation

Documentation-only Chunk 285 was published as `069dd0d54b3d6772eebc99ffb732273dd41ca236` with direct lightweight tag `chunk-285`, tree `6d41ee40c295b41b7390d6bc76c706330a63df2d` and sole parent `385d97cc9856de051b542dd7c50be8a5b0bb8888`.

The [illustrative exchange examples](PARTNER_DATA_REQUEST.md#illustrative-exchange-examples) are discussion material only. The canonical models and [operator-declared synthetic input](#operator-declared-synthetic-consumption-snapshot) remain unchanged.

## Chunk 286 — Synthetic Consumer Load holdout qualification

Chunk 286 was published as `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` with direct lightweight tag `chunk-286`, tree `b9e627d0a7c02fe8b1d482f3cd49683ce8bbc4cb`, sole parent `069dd0d54b3d6772eebc99ffb732273dd41ca236` and subject `feat: qualify synthetic consumer load holdout evidence`.

Under [ADR-275](DECISIONS.md#adr-275--synthetic-consumer-load-holdout-qualification), the [qualification module](src/energy_trading/ml/consumer_load/synthetic_holdout.py) defines two offline ML records. `SyntheticConsumerLoadObservation` pairs an unchanged canonical `ConsumptionRecord` contract with an aware `available_at`. The declared version becomes final at availability. Each hourly key denotes instantaneous power in MW. Normalize aware times to UTC before comparing instants or checking the grid. Availability may equal the observation time.

`SyntheticConsumerLoadTargetEvidence` carries `consumer_id`, `target_timestamp`, `issue_at`, `partition` (`training` or `evaluation`), `lag_24h`, `lag_168h`, `actual` and `exclusion_reasons`. Each eligible role carries its wrapper, preserving both `.record` and `.available_at`. An unavailable role is `None`. Zero MW remains a value. The immutable reason tuple follows daily lag, weekly lag, actual order, with at most one reason per role.

| Role | Reasons in precedence order |
| --- | --- |
| Exact daily input | `missing_24h_lag`, `late_24h_lag`, `lag_24h_unavailable_at_fit` |
| Exact weekly input | `missing_168h_lag`, `late_168h_lag`, `lag_168h_unavailable_at_fit` |
| Target label | `missing_actual`, then either `training_actual_unavailable` or `evaluation_actual_unavailable` according to partition |

For each lag, check presence first, then strict availability before the target day's synthetic issue at 23:30 UTC on the preceding day, then strict availability before `fit_at` for training only. A training label must be available before `fit_at`. Evaluation truth may arrive after issue and must be available by `truth_as_of`, inclusive. A missing label leaves usable inputs intact.

Declare a nonempty, hour-aligned training interval `[training_start, evaluation_start)` of at most ten calendar years. The evaluation day starts at UTC midnight and ends 24 hours later, exclusively. Require `fit_at` before the evaluation issue and `truth_as_of` at or after the day ends. Even empty history yields the full roster. The declared timestamps do not establish partner measurement or market timing rules.

## Chunk 287 — Historical Consumer Load arithmetic

Chunk 287 was published as `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` with direct lightweight tag `chunk-287`, tree `898230f65fd68280f81a19033c941ae8d5ee734f`, sole parent `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` and subject `fix: reject overflow in consumer load persistence MAE and lag-24h OLS`.

Under [ADR-276](DECISIONS.md#adr-276--historical-consumer-load-arithmetic), finite nonnegative `ConsumptionRecord.value_mw` inputs can still overflow intermediate calculations. The [persistence evaluator](src/energy_trading/ml/consumer_load/previous_day_persistence_evaluation.py) returns `case_count` and finite nonnegative `mae_mw`, including genuine zero. The [one-feature fitter](src/energy_trading/ml/consumer_load/lag_24h_linear_regression.py) returns finite signed `slope` and `intercept_mw`. Unsafe arithmetic raises sanitized `InvalidRequestError` without a partial result, even when the exact answer would fit.

No new magnitude bound applies. ADR-159 signed offline prediction semantics and ADR-275 eligibility, provenance and coverage rules are unchanged.

## Chunk 288 — Synthetic Consumer Load experiment

Chunk 288 was published as `6728b46b10fce828db407f2c51fe1b7973ca8631` with direct lightweight tag `chunk-288`, tree `67c902c28b3627f6138dc1b1941ac9a31c6185ab`, sole parent `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` and subject `feat: run reproducible synthetic consumer load holdout comparison`.

Under [ADR-277](DECISIONS.md#adr-277--synthetic-consumer-load-experiment), the [standalone runner](scripts/run_synthetic_consumer_load_experiment.py) constructs `synthetic-consumer-load-hourly` version `v1` for `synthetic-load`. It contains 360 consecutive instantaneous MW observations from January 1 at 00:00 through January 15 at 23:00 UTC in 2026. Each becomes final five minutes after its timestamp. The immutable formula for zero-based day `d` and hour `h` is `2.0 + (12 - abs(12 - h)) / 8 + (d % 7) / 8 + (d // 7) * (h % 5) / 16`.

The observation fingerprint covers chronological arrays of consumer ID, UTC timestamp, availability and `value_mw.hex()`. Both instants use `isoformat()` with `+00:00`. Serialize the outer array as compact ASCII JSON with no BOM, spaces, non-finite values or terminal newline. The 35,281 UTF-8 bytes have SHA-256 `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c`. Keep the schedule separate from this identity.

`SyntheticConsumerLoadExperimentResult` is frozen and slotted. It retains the four normalized boundaries, all ordered ADR-275 evidence, eligible training counts, both fits, labeled persistence cases, both complete prediction tuples, common target timestamps and the ADR-158 comparison. Training and evaluation windows are half-open. The truth cutoff is inclusive.

The JSON lists training and evaluation targets with issue times, lag and actual MW, and ordered exclusion reasons. Evaluation adds signed predicted MW, absolute errors in MW and common membership. Unavailable values are null. Per-model counts distinguish intended targets, available inputs, eligible truth, scoreable cases, produced artifacts and common cases. Reason counts can overlap across roles. See [EXP-20261223-01](EXPERIMENT_LOG.md#exp-20261223-01) for the fixed schedule and actual results.

## Chunk 289 — Previous-week Consumer Load comparison

Chunk 289 was published as `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` with direct lightweight tag `chunk-289`, tree `95425666c88e6e060535fb3cbc8c5ce53abf4cbf`, sole parent `6728b46b10fce828db407f2c51fe1b7973ca8631` and subject `feat: compare weekly persistence with two-feature consumer load OLS`.

Under [ADR-278](DECISIONS.md#adr-278--independent-previous-week-persistence-and-aligned-two-feature-ols-evaluation-on-synthetic-consumer-load), all three operations are synchronous and keyword-only. Their result records are frozen and slotted. The [v1 data and fingerprint](#chunk-288--synthetic-consumer-load-experiment) and ADR-275 timing rules are unchanged.

- `build_previous_week_persistence_case(lag_168h=..., actual=...)` accepts two canonical `ConsumptionRecord` values for one consumer exactly 168 elapsed UTC hours apart. `PreviousWeekPersistenceBacktestCase` holds `consumer_id`, `target_timestamp`, `predicted_value_mw` copied from the earlier record and `actual_value_mw` from the target.
- `evaluate_previous_week_persistence_mae(cases=...)` requires a nonempty tuple for one consumer in strictly increasing UTC order. It returns `PreviousWeekPersistenceMAEResult(case_count, mae_mw)` using the ordinary unweighted mean of absolute errors. Values must be finite and nonnegative. Zero is valid. Invalid evidence and unsafe arithmetic, including non-finite accumulation, raise sanitized `InvalidRequestError`.
- `run_synthetic_consumer_load_weekly_experiment` accepts `consumer_id`, `observations`, `training_start`, `evaluation_start`, `fit_at` and `truth_as_of`. `SyntheticConsumerLoadWeeklyExperimentResult` holds the four normalized schedule instants, `evidence`, `ols_training_count`, `ols_fit`, `weekly_cases`, `ols_predictions`, `common_targets`, `weekly_common_mae` and `ols_common_mae`.

Let W and D denote independently eligible weekly and daily lags. Y denotes eligible truth. Training uses every qualified OLS triple. The common hours are fixed before fitting.

| Evaluation method | Eligible inputs | Eligible truth | Scoreable | Common |
| --- | --- | --- | --- | --- |
| Previous-week persistence | W | Y | W and Y | D and W and Y |
| Lag-24h + lag-168h OLS | D and W | Y | D and W and Y | D and W and Y |

The [weekly runner](scripts/run_synthetic_consumer_load_weekly_experiment.py) reports `intended`, `eligible_inputs`, `eligible_truth`, `scoreable`, `produced` and `common` separately for each method. Target evidence retains identity, issue, availability, lag MW, actual MW and ordered reasons. Evaluation adds predictions, absolute errors and common membership. Missing roles or outputs are JSON `null` in partial evidence. The fixed run requires complete coverage and zero exclusions. See [EXP-20261223-02](EXPERIMENT_LOG.md#exp-20261223-02) for the schedule, fit and measured scores.

## Chunk 290 — Seven rolling origins for synthetic Consumer Load

Chunk 290 was published as `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` with direct lightweight tag `chunk-290`, tree `060a764f9010e82cb94824136bebbbaf4501d9d4`, sole parent `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` and subject `feat: evaluate synthetic consumer load over seven rolling origins`.

The [walk-forward runner](scripts/run_synthetic_consumer_load_walk_forward.py) extends `synthetic-consumer-load-hourly` to `v2` for `synthetic-load`. It generates 528 consecutive hourly instantaneous MW values from January 1 through January 22, 2026 UTC. For zero-based day `d` from 0 through 21 and hour `h` from 0 through 23, use `2.0 + (12 - abs(12 - h)) / 8 + (d % 7) / 8 + (d // 7) * (h % 5) / 16`. Availability is five minutes after observation. Preserve the v1 compact chronological ASCII JSON encoding, explicit UTC `isoformat()` and finite `value_mw.hex()`. Omit BOM and trailing newline. Before invoking ML, serialize the first 360 observations as a complete array and check both arrays independently.

| Array | Bytes | SHA-256 |
| --- | ---: | --- |
| v1 prefix | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| v2 | 51,745 | `bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a` |

The keyword-only [walk-forward coordinator](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) takes `consumer_id`, `observations` and `first_evaluation_start`. Its frozen, slotted `SyntheticConsumerLoadWalkForwardResult` contains exactly `consumer_id`, seven ordered `folds` of type `SyntheticConsumerLoadWeeklyExperimentResult`, `weekly_pooled_mae` and `ols_pooled_mae`. Each fold retains 192 evidence records, the fit and training count, independent weekly cases and OLS predictions, common timestamps, daily scores and denominators.

The report counts `intended`, `eligible_inputs`, `eligible_truth`, `scoreable`, `produced` and `common` separately per method, daily and overall. Weekly inputs need only the 168-hour lag. OLS needs both lags. Each scored artifact also needs truth. Count excluded targets once per partition and each reason separately. Repeated training hours count once per fold. Evaluation times are unique across folds. The operation permits incomplete coverage under [ADR-279](DECISIONS.md#adr-279--seven-rolling-origins-for-synthetic-consumer-load) if every fold remains usable. The fixed runner requires complete coverage and zero exclusions. It serializes the full strict JSON document before writing successful output.

## Chunk 291 — Paired persistent level-shift stress experiment for synthetic Consumer Load

Chunk 291 was published as `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` with direct lightweight tag `chunk-291`, tree `c6860afa543db64b287d729b00fef8168709f6af`, sole parent `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` and subject `feat: measure synthetic consumer load response to a persistent level shift`.

The [level-shift runner](scripts/run_synthetic_consumer_load_level_shift.py) uses `synthetic-consumer-load-hourly` for `synthetic-load`. Both scenarios retain 528 instantaneous MW measurements, the [v2 generation rule](#chunk-290--seven-rolling-origins-for-synthetic-consumer-load), UTC keys and five-minute finality. Each 360-row prefix independently reproduces the 35,281-byte v1 array. The `persistent_level_shift` scenario has `parent_version` equal to `v2`. Only indices 432–527 change, each by exactly +0.5 MW from January 19 at 00:00 through January 22 at 23:00 UTC inclusive.

| Scenario | Version | Compact bytes | SHA-256 |
| --- | --- | ---: | --- |
| `control` | `v2` | 51,745 | `bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a` |
| `persistent_level_shift` | `v2-level-shift-0p5mw-20260119` | 51,745 | `e43c54b9b384557107b820d65605db7a2ef22b6c6202036887e2efbb71870083` |

The strict JSON includes `experiment_id`, `synthetic_only`, `consumer_id`, `datasets`, `intervention`, `policy`, `folds`, `aggregate`, `coverage` and `limitations`. Each fold has one schedule, shifted source counts and both complete scenario projections. Each projection retains 168 training rows and 24 evaluation rows with issue, lags, actuals, availability and membership, plus the fitted parameters, coverage, exclusions and original daily scores. `paired` carries target timestamps and per-method forecast movement. Evaluation rows carry both predictions and signed and absolute errors. The aggregate retains the two original pooled scores per scenario. All comparisons preserve target positions.

Signed error is prediction minus actual in MW. Positive values indicate overprediction and negative values indicate underprediction. Movement and MAE change subtract control from stress for the same method. Positive MAE change means increased absolute error. The six coverage fields above apply to each method and scenario. The disjoint phases `pre_intervention`, `onset` and `subsequent` contain 72, 24 and 72 hours. `intervention` combines the last two once for 96 hours. `overall` covers 168. Every count must equal its intended denominator and exclusions must be empty. See [EXP-20261224-01](EXPERIMENT_LOG.md#exp-20261224-01).

## Chunk 292 — Shifted weekly lag arrival in synthetic Consumer Load

Chunk 292 was published as `134bd53724914d9ac5aa49e809e538017676c888` with direct lightweight tag `chunk-292`, tree `cbc4e88ec9b4fba8d104f9e1fa1be0fa64257f55`, sole parent `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` and subject `feat: evaluate shifted weekly lags in synthetic consumer load forecasts`.

The [weekly lag arrival runner](scripts/run_synthetic_consumer_load_weekly_lag_arrival.py) extends the [published generator](#chunk-290--seven-rolling-origins-for-synthetic-consumer-load) through day index 27. Each scenario contains 672 hourly instantaneous MW values for `synthetic-load` from January 1 at 00:00 through January 28 at 23:00 UTC in 2026. Finality remains five minutes after each observation. Control `v3` extends `v2`. Stress `v3-level-shift-0p5mw-20260119` derives from v3 and increases only indices 432–671 by 0.5 MW. Each dataset retains its parent, its 360-row `prefix` and the corresponding `prefix_528`. Independently serialize each complete array using the [v1 encoding](#chunk-288--synthetic-consumer-load-experiment).

| Array | Bytes | SHA-256 |
| --- | ---: | ---: |
| v1-control | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| v1-stress | 35,281 | `207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c` |
| v2-control | 51,745 | `bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a` |
| v2-stress | 51,745 | `e43c54b9b384557107b820d65605db7a2ef22b6c6202036887e2efbb71870083` |
| v3-control | 65,857 | `13e09d8829bd6dc80691059f670e746c5c8b978d95a85051d2a3c5b95fe0d4f2` |
| v3-stress | 65,857 | `e857a57243b7fad2f4afe986b5736433d36bb70ae6bde94020fcf4bb557d41dc` |

The [Chunk 291 fold schema](#chunk-291--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load) is unchanged. Seven ordered days start at January 22 midnight. Each fold has 168 training and 24 paired evaluation targets per scenario. Each scenario and method requires six complete coverage counts with empty exclusions. Overall includes 168 unique targets. The disjoint periods `before_weekly_arrival`, `first_weekly_arrival` and `weekly_in_training` cover 96, 24 and 48 hours. January 22 stays in this aggregate and counts once in any cross-experiment union.

In MW, signed error e equals prediction minus actual. Movement m equals stress prediction minus control prediction. On this window e_stress − e_control equals m − 0.5. Report m > 0.5, e_stress > 0 and their intersection as separate hourly counts in the independent evidence. A tie at either threshold is excluded from that comparison. Absolute error equals |e|. A positive stress-minus-control MAE change indicates larger absolute error on average. See [ADR-281](DECISIONS.md#adr-281--shifted-weekly-lag-arrival-in-synthetic-consumer-load) and [EXP-20261224-02](EXPERIMENT_LOG.md#exp-20261224-02).

## Chunk 293 — File-driven 24-hour Consumer Load forecasting

Chunk 293 was published as `0be97b7773af062b13bb44a3b30cfacc11d054ff` with direct lightweight tag `chunk-293`, tree `2cb31e7eff7194d5bd33cd368b3444e26f9295b5`, sole parent `134bd53724914d9ac5aa49e809e538017676c888` and subject `feat: forecast a full UTC day of consumer load from a local CSV`.

Under [ADR-282](DECISIONS.md#adr-282--file-driven-24-hour-consumer-load-forecasting) the [operator command](scripts/run_consumer_load_forecast.py) accepts one operator assertion of hourly instantaneous active power in MW for one pseudonymous consumer. Each UTC key has exactly one supplied immutable version. Interval averages, energy, cumulative registers and inferred units are outside this contract.

* Use a regular UTF-8 comma-separated file, optionally with a BOM, of at most 4,096 bytes. The first nonblank line is literally `consumer_id,timestamp,value_mw`. All-blank rows retain the adapter's existing treatment. Every data row has exactly three fields. No aliases, fuzzy matching, quoted header, unit conversion or additional columns are accepted.
* Consumer and run IDs contain 1–64 ASCII letters, digits, dots, underscores or hyphens and start with a letter or digit. Each consumer field must match exactly without padding. Supply finite, nonnegative decimal MW, optionally in scientific notation. Nonzero quantities that convert to floating-point zero fail. Genuine zero and representable subnormals survive.
* Specify a UTC day as `YYYY-MM-DD` with a representable previous day and exclusive end. Observations, issue and availability use `YYYY-MM-DDTHH:MM:SS`, optionally 1–6 fractional digits, then `Z` or a signed `HH:MM` offset. Unknown `-00:00`, naive times and UTC overflows fail. Normalize before comparing instants.
* For UTC midnight D and h in 0 through 23, target = D + h hours and required observation = target − 24 elapsed hours. The set of supplied keys must match exactly. Missing, duplicate (including equivalent offsets), conflicting, extra and off-grid keys fail. The existing hourly grid checks and canonical UTC normalization remain active. Row order is preserved in the request.
* Every observation must be at or before the declared complete-snapshot availability. Require `D - 1 hour <= snapshot_available_at < generated_at < D`. Both declarations come directly from the operator for this batch and invocation. The clock, file metadata and last row cannot supply them. This declaration does not establish actual receipt, version history or market eligibility.
* Accept only the expected `operator-instantaneous-mw` source, with 24 accepted records, no diagnostics of any severity and no rejected-row metadata. The result is one chronological tuple of 24 finite nonnegative MW points matching the requested consumer, run, normalized issue and exact targets. There is no partial result, retry, fallback, interpolation or clipping.

See the [PowerShell example](README.md#forecast-one-utc-day-from-a-local-csv) for directory policy, all seven required options and exit codes.

## Chunk 294 — File-driven retrospective Consumer Load persistence evaluation

Chunk 294 is local, unpublished and pending AramArch10 review.

### Observation and file

The [Windows benchmark](scripts/run_consumer_load_benchmark.py) accepts one UTF-8 CSV with optional BOM and literal header `consumer_id,timestamp,value_mw`. Each row is one immutable version of instantaneous active power at an exact UTC hour for the same explicitly named pseudonymous consumer. Use aware ISO timestamps with seconds and Z or a numeric offset. Compare after UTC normalization. Supply finite nonnegative MW in the existing strict decimal representation. Genuine zero and representable subnormal values are valid. Reject nonzero measurements that convert to zero, overflow, inferred units, aliases, whitespace repairs, invalid offsets and naive times. Exclude interval averages, cumulative meters, energy conversion and resampling.

Use a stable trusted local Windows directory outside all registered worktrees, with a plain regular CSV filename and no redirected components. The size ceiling is 131,072 bytes. Supply a consumer ID of 1–64 characters and run prefix of 1–61. Both start with an ASCII letter or digit and then allow ASCII letters, digits, dot, underscore and hyphen. Append `-01` through `-31` by evaluation order.

### Population and time

Let F be the first UTC evaluation midnight and E the midnight after the last inclusive date. Require 1–31 representable consecutive dates with representable context and end. Accept unordered readings only in `[F - 24h, E)`, at most 768 distinct keys. Independently enumerate `D + h hours` for every midnight D in `[F, E)` and h from 0 through 23, at most 744 targets.

The first issue must normalize into `[F - 24h, F)`. Advance by 24 elapsed hours per day. Assume each supplied reading at t becomes available and final at `t + delay`, with a common explicit integer delay of 0–1,440 minutes. Use only the exact lag at `T - 24h` if final strictly before issue. Use the actual at T if final **at or before** the following UTC midnight. A lag final exactly at issue is late. A truth final exactly at cutoff is eligible. With this shared delay, lag eligibility implies `T + delay < issue + 24h < D + 24h`. A supplied actual for that forecast therefore meets the cutoff. A missing actual can still leave a forecast unscored.

### Batch and evidence

Construct `ConsumptionCsvAdapter` once with `strict_operator=True`, `PowerUnit.MW` and an hourly UTC `IntervalGrid`. Qualify the complete original result from one ingestion. Reject unexpected source, wrong or mixed consumers, rejected-row metadata, duplicate or conflicting keys, off-grid or out-of-period observations, representation errors and unexpected diagnostics at any severity. Only `consumption_missing_interval_gap` with severity `ERROR` and field `timestamp` is permitted. Require exactly one diagnostic per separate contiguous internal gap between sorted surviving keys. Ignore message text. Detect omissions at the ends through the independent roster. Never repair or fill a hole. ADR-282 retains its own 4,096-byte ceiling and rejects every diagnostic.

Each frozen daily plan retains consumer, day, run, issue, delay, cutoff and 24 positions. Each position carries target and required lag timestamps, assumed finalization instants when present, original eligible records and ordered reasons. The result preserves each returned point even without truth, plus the aligned case, signed and absolute errors where scoreable. Count an excluded position once and count each applicable reason separately in this order.

| Reason | Meaning |
| --- | --- |
| `missing_24h_lag` | No observation at the required lag |
| `late_24h_lag` | Lag finalization at or after issue |
| `missing_actual` | No observation at the target |
| `actual_unavailable_at_cutoff` | Actual finalization after cutoff |

### Scores and failure

Preserve exact target correspondence. Produced forecasts equal eligible inputs. Scoreable targets are the intersection of produced forecasts and eligible truth. Excluded equals intended minus scoreable. Input, forecast, truth and scoring coverage each divide by **all** intended hours, daily or pooled. The signed error is returned forecast minus actual in MW. Positive means overforecasting and negative means underforecasting. Report mean absolute error, mean signed error and maximum absolute error. Each scored hour has equal weight across the pooled cohort.

Never call the evaluator on an empty tuple. Show `N/A` on a day without scores and fail if no hour scores overall. Apply ADR-276, retaining finite values throughout and rejecting overflow or a nonzero error total lost to zero in its mean. Preserve exact matches and genuine signed cancellation. Format only after scoring. A failed inference, mismatched result, invalid evaluator response or arithmetic failure aborts the report. The assumed schedule provides no evidence of receipt, revisions or market eligibility.
