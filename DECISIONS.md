# Architecture Decision Records

Log of significant decisions. Status values: **Proposed**, **Accepted**, **Superseded**. Decisions are reversible with a new ADR; none are claimed permanent.

---

## ADR-001 — Clean Architecture layering

- **Status:** Accepted
- **Context:** The platform will mix DAM business rules, ML, LLMs, scrapers, and several data stores. Without a dependency rule, vendor schemas and framework types will leak into forecasts and agents.
- **Decision:** Structure the codebase as `domain`, `application` (agents, use cases, ports, LangGraph), `ml`, `infrastructure`, and `api`. Domain is innermost and depends on nothing application- or infrastructure-specific. Application depends inward on domain and owns ports. Infrastructure and `ml` are outer implementation layers: both may depend on application ports and domain contracts. The API / composition root wires those implementations into application abstractions. Enforce with `.cursorrules` now and architecture tests later.
- **Consequences:** Extra ports/indirection for simple I/O. Independent evolution of adapters, ML runtimes, and market rules. Import direction becomes a CI concern. Chunk 1 clarified that `ml` is not a sibling of `application` that agents import directly.

---

## ADR-002 — Strict Anti-Corruption Layer / adapter boundary

- **Status:** Accepted
- **Context:** Armenian and vendor sources will arrive as CSV, Excel, PDF, HTML, APIs, scrapers, renamed columns, mixed units, and malformed timestamps. Direct consumption would couple agents and models to each file drop.
- **Decision:** External data never reaches agents, ML, or domain services directly. All inputs pass infrastructure adapters through schema mapping, validation, unit and timezone normalization, and time-series cleaning into canonical models. Unrecoverable rows go to a DLQ.
- **Consequences:** Ingestion work is front-loaded (Phase 1). Mapping tables must be maintained. DLQ operations become part of the product. Safer ML and agent layers.

---

## ADR-003 — Pydantic canonical contracts

- **Status:** Accepted
- **Context:** Layers need a single typed language for records, forecasts, bids, and diagnostics. Untyped dicts will reintroduce external schemas.
- **Decision:** Canonical contracts are Pydantic models owned by the domain. Agents consume and return those models. Implemented in Chunk 2; see `DATA_CONTRACTS.md`.
- **Consequences:** Validation cost at boundaries. Versioning of contracts must be deliberate. Alternative serializers (e.g. msgspec) remain possible later behind the same shapes.

---

## ADR-004 — PostgreSQL / TimescaleDB for relational and time-series data

- **Status:** Accepted (local/dev direction)
- **Context:** DAM workflows need interval time series (load, weather, prices, availability) plus relational entities (bids, settlements, DLQ metadata).
- **Decision:** Use PostgreSQL with TimescaleDB as the system of record for relational and time-series canonical data. Not for unstructured regulatory search.
- **Consequences:** Operational burden of a database. WSL2 8 GB RAM means the DB should be on-demand via Compose profiles, not always-on during documentation/ML-only work. Could be replaced by another SQL+TS store if operations demand it.

---

## ADR-005 — Qdrant for regulatory / document retrieval

- **Status:** Accepted (local/dev direction)
- **Context:** Regulatory PDFs need retrieval-augmented interpretation by the Regulatory Intelligence Agent without putting document search into Postgres primary tables.
- **Decision:** Qdrant holds embeddings and retrieval payloads for regulatory/document chunks. Authoritative structured `RegulatoryConstraint` rows still belong in PostgreSQL once extracted.
- **Consequences:** Second stateful service. Dual-write discipline between chunks and relational constraints. Another vector DB could substitute if operations require it.

---

## ADR-006 — Redis for ephemeral state and cache

- **Status:** Accepted (local/dev direction)
- **Context:** Orchestration, adapter caches, and short-lived locks should not overload TimescaleDB.
- **Decision:** Redis is the ephemeral state/cache layer. It is not the system of record for bids, settlements, or canonical time series.
- **Consequences:** Third service in Compose. Data loss on flush is acceptable for cache, not for financial records. Local RAM budget argues for optional start.

---

## ADR-007 — LangGraph for application orchestration

- **Status:** Accepted (conceptual selection; first executable skeleton is ADR-038)
- **Context:** Thirteen agents and five business phases need explicit routing, parallel Phase 2 join, retries, fallback, and workflow status.
- **Decision:** LangGraph lives in the application layer. Nodes are thin. The Chief Orchestrator Agent owns graph state and policy. Conceptual flow: contract → parallel ingestion → ML forecasting → portfolio/risk → trading strategy → market-clearing input/result → settlement.
- **Consequences:** LangGraph versioning and debugging become skills for the team. Orchestration could later move to another graph/workflow library without changing domain contracts. Graph must not contain ML training or DAM arithmetic. Chunk 28 / ADR-038 implements only `START → workflow_entry → END`; five-phase routing remains future work.

---

## ADR-008 — ML separate from LLM reasoning

- **Status:** Accepted
- **Context:** LLMs are unreliable for numerical load and price forecasts. Tree/boosting models (XGBoost, LightGBM, optional Prophet baseline) are the intended forecasters.
- **Decision:** `ml` is an outer implementation layer. It may depend on application port interfaces and canonical domain contracts, and must not depend on LLM agents or LangGraph. Consumer Load Forecast Agent and DAM Price Forecast Agent call forecasting services through dependency injection. Application agents must never import XGBoost, LightGBM, Prophet, concrete model classes, or other concrete ML implementations. LLMs may explain, not calculate, those numbers.
- **Consequences:** Two pipelines to operate. Feature engineering is first-class. Forbids “just ask the model for tomorrow’s AMD/MWh” as an implementation shortcut. Forbids agents importing `ml` packages directly; the composition root performs wiring. Clarified in Chunk 1 relative to the original “domain contracts only / beside application” wording.

---

## ADR-009 — Docker Compose for local development services

- **Status:** Accepted (planned; not implemented in Chunk 0)
- **Context:** PostgreSQL/TimescaleDB, Redis, and Qdrant should be reproducible on Windows 11 + WSL2 without snowflake installs. RAM is tight (WSL2 8 GB).
- **Decision:** Package supporting services with Docker Compose and **profiles** so unused containers stay down. Application code remains OS-agnostic. GPU LLM serving is not a default Compose service.
- **Consequences:** Docker Desktop/WSL2 memory interaction must be watched. Compose is a development (and later demo) tool, not a claim of production topology. Production orchestration is explicitly undecided.

---

## ADR-010 — Python 3.12 baseline

- **Status:** Accepted
- **Context:** The platform needs a conservative, well-supported interpreter for Windows 11 + WSL2 and a future ML stack (XGBoost, LightGBM, optional Prophet) without chasing the newest CPython while the architecture is still being built.
- **Decision:** Use Python 3.12 as the project baseline. Pin it with `.python-version` (`3.12`) and `requires-python = ">=3.12,<3.13"`. Developers provision the interpreter through uv. Do not record machine-specific absolute Python paths.
- **Consequences:** Python 3.13+ language features are unavailable until a later ADR. uv can install CPython 3.12 on machines that lack it. ML wheels targeting 3.12 are mature. Local and CI environments must use 3.12, not the newest interpreter on the machine.

---

## ADR-011 — uv for project and dependency management

- **Status:** Accepted
- **Context:** The repository needs reproducible installs on Windows and WSL without Poetry, Pipenv, Conda, or a hand-maintained `requirements.txt`.
- **Decision:** Use uv as the project dependency manager. Commit `uv.lock`. Create and use a local `.venv` that remains gitignored. Execute tools with `uv run` so activation of the virtual environment is not required. Do not add Poetry, Pipenv, Conda, or `requirements.txt` unless a future ADR changes this.
- **Consequences:** Contributors must have uv installed; the project does not silently install system software. Lockfile drift is detectable with `uv lock --check`. Dependency additions happen in explicit later chunks rather than opportunistic installs.

---

## ADR-012 — Canonical internal data semantics

- **Status:** Accepted
- **Context:** External Armenian and vendor sources will mix units, timezones, currencies, and file schemas. Agents and ML models need one internal language that does not silently guess missing source metadata.
- **Decision:** Internal canonical semantics are independent of external representation:
  - Timestamps are timezone-aware on input and normalized to **UTC** (`UtcDateTime`). Naive datetimes are rejected. Adapters resolve missing source timezones.
  - Power is **MW**. Energy is **MWh**. The two are not equated; DAM interval length is not assumed.
  - Money and energy prices use **`Decimal`** (`MoneyAmount`, `EnergyPrice`), not `float`.
  - Currency is an explicit ISO-style three-letter code. `AMD` is a valid value, not a hardcoded market default.
  - `DLQRecord` stores a `payload_reference` rather than the raw external payload so vendor schemas cannot leak past the ACL envelope.
- **Consequences:** Adapters must perform unit and timezone conversion before constructing domain models. JSON money should travel as Decimal-safe strings. Unverified DAM product, gate, and tariff rules remain outside these types.

---

## ADR-013 — Transport-neutral errors, API envelopes, and stdlib observability

- **Status:** Accepted
- **Context:** Chunk 3 needed a failure and observability foundation before adapters exist. HTTP status codes must not leak into application or domain types. Client responses must stay free of secrets and stack traces, while operators still need a correlation key into structured logs. Third-party logging/telemetry stacks would add RAM, lock-in, and dependencies the project does not yet need.
- **Decision:**
  - Application failures are `ApplicationError` subclasses with stable machine-readable codes and safe messages. They carry no HTTP status, FastAPI/Starlette types, raw payloads, or stack traces as contract data.
  - HTTP mapping and the public error envelope live only in the API layer. Unexpected exceptions become a generic HTTP 500 (`internal_error`); internals are logged, never returned.
  - Each HTTP request binds a correlation ID in a `contextvars.ContextVar` via pure ASGI middleware. Valid `X-Correlation-ID` values are reused; invalid values are replaced rather than rejecting the request. The ID is also stored on ASGI scope state because Starlette handles `Exception` in outer `ServerErrorMiddleware`, after the ContextVar scope has exited.
  - Structured JSON logs use the Python standard library (`logging` + `json`), configured from the composition root. Request completion logs record method, path, status, duration, and correlation ID. Request bodies, credentials, Authorization headers, cookies, and query strings are not logged.
  - `AdapterDiagnostic` remains a domain ingestion diagnostic and is not reused as the HTTP/application exception format.
  - OpenTelemetry, Sentry, Prometheus, structlog, and loguru are deferred.
- **Consequences:** Operators correlate a sanitized client error with an internal JSON log using the same ID, without a vendor observability stack. Application code stays transport-portable. Stdlib JSON logs are less feature-rich than structlog/OTel; that tradeoff is accepted until a later telemetry chunk. ContextVar isolation depends on not using `BaseHTTPMiddleware`, which can break context propagation.

---

## ADR-014 — Structured ingestion application boundary

- **Status:** Accepted
- **Context:** Phase 1 must stop raw vendor payloads before agents, ML, or use cases see them. Adapters will later read CSV, Excel, and APIs, but the application-facing signature has to be stable now. Record-level normalization failures must not crash an entire DAM ingestion batch, and failed raw bytes must not leak into canonical envelopes.
- **Decision:**
  - The application owns `StructuredIngestionPort[TRecord]` (`typing.Protocol`) and the immutable generic envelope `StructuredIngestionResult[TRecord]`. Infrastructure adapters will implement the protocol structurally; there is no mandatory infrastructure base class.
  - Application-facing signatures contain canonical domain models only, plus `AdapterDiagnostic` and `DLQRecord`. `ingest` accepts no raw payload (`dict`, `bytes`, DataFrame, vendor JSON, file path, or URL).
  - Partial success is first-class: a batch may return canonical records together with diagnostics and DLQ metadata. Complete normalization failure and a valid empty source are also valid results. The port must not raise merely because DLQ entries are present or because the source contained no rows.
  - Raw failed payload stays outside the application and is referenced only through `DLQRecord.payload_reference`.
  - DLQ persistence is abstracted behind `DeadLetterQueuePort`. Application/orchestration may later enqueue `dlq_records` from a result; infrastructure will persist them in a later chunk.
  - Source-specific adapter implementations (CSV, Excel, REST, schema mapping, unit/timezone cleaning) are deferred.
- **Consequences:** Call sites can be written and tested against fakes before any vendor parser exists. Adapters must finish acquisition and normalization before crossing the port. An extra mapping from infrastructure result → application envelope is avoided because the adapter *is* the port implementation. The tradeoff is that configuration (paths, credentials, URLs) cannot appear on the port and must be injected into concrete adapters later. Runtime DLQ transport remains undecided.

---

## ADR-015 — Deterministic-first schema field resolution

- **Status:** Accepted
- **Context:** Structured adapters will later read CSV, Excel, and APIs whose headers are renamed, inconsistently cased, punctuated, or written in Unicode (including Armenian). Chunk 4 already forbids raw schemas on the application ingestion boundary. Field meaning must be interpreted before validation and unit normalization, without guessing, without new fuzzy/LLM dependencies, and without leaking vendor headers into application or domain.
- **Decision:**
  - Schema field interpretation is an infrastructure/ACL responsibility. The engine lives under `energy_trading.infrastructure.adapters.structured.schema_mapping`. No application-layer schema-mapping port is added. Chunk 4's `StructuredIngestionPort` / `StructuredIngestionResult` / `DeadLetterQueuePort` signatures are unchanged.
  - Callers supply `CanonicalFieldSpec` values. There is no production global vendor alias catalog. Canonical names are exact matches even when not repeated as aliases.
  - The implemented path is deterministic and synchronous: Unicode NFKC normalization and `casefold()`, exact alias matching, then `difflib.SequenceMatcher` fuzzy matching. Default `fuzzy_threshold = 0.85` and `ambiguity_margin = 0.05` are resolver constructor parameters, not environment/business settings.
  - Ambiguous and low-confidence matches fail closed: `canonical_field` stays `None`; the resolver does not pick the first candidate. Schema-level missing required fields and destination collisions are reported, not silently overwritten.
  - The resolver performs no unit conversion, record parsing, file I/O, DLQ emission, or canonical-model construction. Aliases such as `Consumption_MW` and `Consumption_kW` may share a destination field; values are not converted here.
  - No new dependency is required. RapidFuzz, pandas, OpenAI, LangChain, LangGraph, embeddings, and transliteration libraries are out of scope.
  - A future optional infrastructure-local semantic/LLM fallback may run after the deterministic path. It must not be required for resolution to work, and any abstraction that carries raw external field names must stay inside infrastructure.
- **Consequences:** CSV/Excel/REST adapters can later call this engine before validating row values. Mapping tables remain adapter configuration. Semantic/LLM mapping, if ever added, cannot push raw headers across the application boundary. Ambiguous source schemas will surface as schema diagnostics rather than invented canonical fields.

---

## ADR-016 — First concrete structured adapter: Consumption CSV

- **Status:** Accepted
- **Context:** Chunk 4 defined the application ingestion port. Chunk 5 provided deterministic header resolution. The platform still needed one real source adapter that acquires a file, maps headers, validates rows into `ConsumptionRecord`, and preserves ACL privacy. Pandas would add a heavy dependency for a narrow CSV job. Blocking the event loop on filesystem I/O would violate the async port. Guessing kW→MW or attaching `Asia/Yerevan` would smuggle unverified semantics into canonical data.
- **Decision:**
  - `ConsumptionCsvAdapter` lives in infrastructure and structurally implements the existing async `StructuredIngestionPort[ConsumptionRecord]`. It does not inherit a base adapter class and does not change the port.
  - Path, `source_name`, optional Consumption field specs, and an optional UTC clock are constructor-injected. `ingest()` accepts no path, file, or raw payload.
  - The Python standard library `csv` reader is sufficient. pandas, Polars, Excel, and HTTP clients are out of scope.
  - Synchronous filesystem parsing runs behind `asyncio.to_thread` so the async port does not block the event loop.
  - Files are opened as UTF-8 with BOM tolerance (`utf-8-sig`, `newline=""`). Encoding detection is not implemented.
  - Chunk 5 `DeterministicFieldResolver` is reused. The default profile requires `consumer_id`, `timestamp`, and `value_mw`, with an exact MW-safe alias `Consumption_MW`. `Consumption_kW`, `Load`, and `Energy Usage` are not default aliases.
  - Ambiguous headers, missing required canonical fields, and destination collisions fail closed: no data rows are interpreted; diagnostics plus one schema-level `DLQRecord` are returned. Unresolved extra columns emit a warning and are ignored. Fuzzy MW-safe mappings are accepted with a warning on the canonical field name.
  - Fuzzy mapping to `value_mw` is accepted only when the source header still explicitly and safely identifies MW (after Chunk 5 normalization, the final token is exactly `mw`). Unit-ambiguous or energy-like headers fail closed. No numeric unit conversion is performed.
  - Row validation uses `ConsumptionRecord.model_validate` on an infrastructure-local three-key dict. Pydantic `ValidationError` is isolated per row. Broad `Exception` is not caught. CSV values must already be MW. Source timestamps must already carry timezone information; naive timestamps fail the row. Bare numeric timestamp strings are not treated as Unix epoch values; they fail closed at the adapter before canonical validation. Canonical UTC normalization remains the domain contract.
  - File acquisition `OSError` becomes `DependencyUnavailableError` with a generic message. Malformed CSV syntax and invalid UTF-8 are normalization failures, not dependency unavailability.
  - Raw headers, rows, cell values, file paths, and Pydantic `input` values must not appear on `StructuredIngestionResult`, `AdapterDiagnostic`, or `DLQRecord`. DLQ metadata uses opaque `csv://<source_name>/...` references. No DLQ persistence is implemented.
- **Consequences:** Application call sites can ingest Consumption CSV through the existing port. Other domains, Excel, REST, unit conversion, timezone inference, and time-series cleaning remain later chunks. A later unit-normalization stage can distinguish `Consumption_kW` because the raw header never becomes canonical MW here.

---

## ADR-017 — Consumption XLSX ingestion with openpyxl

- **Status:** Accepted
- **Context:** Chunk 6 delivered Consumption CSV. The same canonical `ConsumptionRecord` destination must also be reachable from modern Excel workbooks without pandas, Excel application automation, unit conversion, or timezone inference. Excel typed datetime cells are typically naive, so attaching `Asia/Yerevan` or UTC at this boundary would smuggle unverified semantics into canonical data. Formula calculation would require a second engine and is out of scope.
- **Decision:**
  - `ConsumptionExcelAdapter` lives in infrastructure and structurally implements the existing async `StructuredIngestionPort[ConsumptionRecord]`. It does not inherit a base adapter class and does not change the port.
  - Only modern `.xlsx` files are in scope. Legacy `.xls`, pandas, Polars, xlrd, pyxlsb, LibreOffice, and Excel COM automation are out of scope.
  - openpyxl is the reader. Workbooks load with `read_only=True` and `data_only=True`. Cached formula results may be consumed; formulas are not calculated.
  - Path, `source_name`, optional `sheet_name`, optional Consumption field specs, and an optional UTC clock are constructor-injected. `ingest()` accepts no workbook, path, sheet, or raw payload.
  - Explicit `sheet_name` selects that worksheet or fails closed as a source/schema normalization failure. `None` uses the workbook active worksheet. Multi-sheet aggregation is deferred. Requested and available worksheet names do not appear on outward diagnostics.
  - Synchronous openpyxl/filesystem work runs behind `asyncio.to_thread`. The workbook is closed in a `finally` block.
  - CSV and Excel share the infrastructure-local Consumption mapping policy (`DEFAULT_CONSUMPTION_FIELD_SPECS` and the standalone-token `mw` fuzzy-safety predicate). The Chunk 5 resolver is unchanged and still does not understand energy units.
  - Excel-native naive datetimes fail canonical validation. Timezone-aware ISO strings may normalize to UTC. No timezone is attached. Values reaching `value_mw` must already be MW; no conversion is performed.
  - Excel source values are type-narrowed before canonical validation so ambiguous numeric timestamps and boolean measurements are not silently coerced. Timestamp cells must be `str` or `datetime`; `value_mw` rejects `bool`. Numeric Excel serials and Unix epoch numbers are not interpreted. This is not timezone normalization.
  - Malformed workbook ZIP/XML/openpyxl format errors are source normalization failures (`excel_workbook_invalid` plus source-level DLQ metadata). Missing or unreadable files (`OSError`) become `DependencyUnavailableError` with a generic message. Missing configured worksheets fail as schema/source diagnostics, not as a silent active-sheet fallback.
  - Raw workbook paths, worksheet names, header cells, cell values, formula text, and Pydantic `input` values must not appear on `StructuredIngestionResult`, `AdapterDiagnostic`, or `DLQRecord`. DLQ metadata uses opaque `excel://<source_name>/...` references. No DLQ persistence is implemented.
- **Consequences:** Application call sites can ingest Consumption `.xlsx` through the existing port. REST adapters, other domain Excel readers, timezone inference, duplicate/gap repair, and formula engines remain later chunks. Chunk 8 added explicit opt-in kW and IANA timezone normalization on the same adapters; default constructor behavior remains unaware MW-only.

---

## ADR-018 — Explicit deterministic unit and timezone normalization

- **Status:** Accepted
- **Context:** Chunks 6 and 7 ingest Consumption CSV/XLSX into canonical `ConsumptionRecord` without converting units or attaching a timezone. That fail-closed default is correct, but operators still need a deterministic way to accept kW sources and naive local clocks when those semantics are known. Inferring MW vs kW from magnitude, assuming `Asia/Yerevan`, using the machine timezone, or converting energy (MWh/kWh) into power would smuggle unverified market rules into canonical data. DST fall-back and spring-forward local clocks are also ambiguous without an explicit policy.
- **Decision:**
  - Normalization is infrastructure ACL work. A narrow package (`structured/normalization/`) owns power-unit conversion and IANA timezone localization. It does not import application, API, ML, pandas, openpyxl, or domain models. Adapters feed normalized values into existing `ConsumptionRecord` validation.
  - Canonical Consumption power remains MW. Infrastructure `PowerUnit` supports only `MW` and `KW`. kW→MW is deterministic (`1000 kW = 1 MW`) using `Decimal` internally. Energy units (MWh, kWh, Wh) are not power and are never converted. No interval length is assumed; MW is not equated with MWh.
  - `ConsumptionCsvAdapter` and `ConsumptionExcelAdapter` accept `source_power_unit: PowerUnit = PowerUnit.MW` and `source_timezone: str | None = None`. These stay on concrete adapters. `StructuredIngestionPort`, `StructuredIngestionResult`, domain models, `AppSettings`, and the API are unchanged. `ingest()` still takes no configuration arguments.
  - Default constructor configuration preserves Chunk 6/7 behavior: MW in, MW out; `Consumption_kW` fails schema; naive timestamps fail. Conversion and localization occur only when explicitly configured.
  - Default field profiles follow the configured power unit (`Consumption_MW` vs `Consumption_kW`). Header/config mismatches (for example `PowerUnit.KW` with `value_mw`) fail closed. Energy-like headers fail regardless of `PowerUnit`. Fuzzy mapping still requires the last standalone token to be the expected power unit. The Chunk 5 `DeterministicFieldResolver` is not taught electrical-unit semantics.
  - Timezones use stdlib `zoneinfo.ZoneInfo` plus the `tzdata` package so Windows and WSL/Linux share an IANA database. No timezone is inferred or defaulted, including no default `Asia/Yerevan`. Invalid IANA names fail fast as `NormalizationConfigurationError` at construction.
  - Aware source timestamps retain their represented instant and are converted to UTC; a configured fallback zone must not overwrite them. Naive timestamps require an explicit source timezone. Bare numeric timestamps, Unix epoch strings, Excel serial dates, and date-only values remain rejected.
  - DST-ambiguous (fold 0 vs 1 differ) and nonexistent (spring-forward skipped) naive local clocks fail closed as `SourceValueNormalizationError`. Chunk 8 does not invent a fold/repair policy.
  - Configuration failures (unknown zone, unsupported unit) fail at construction. Source-value failures stay row-isolated (diagnostic + DLQ metadata). File `OSError` remains `DependencyUnavailableError`. Diagnostics still must not leak raw values, headers, paths, or exception reprs.
  - Duplicate timestamps, missing intervals, interpolation, resampling, Unix/Excel serial parsing, automatic unit/timezone detection, and DST repair are deferred.
- **Consequences:** Operators can opt into kW and IANA localization without changing canonical contracts. Default paths remain fail-closed. Duplicate/gap/repair policy remains a later chunk. Units and timezones for other domains are still unimplemented. Chunk 9 (ADR-019) later implemented fail-closed duplicate detection and optional interval-grid alignment; missing-interval detection remains deferred.

---

## ADR-019 — Fail-closed duplicate timestamps and explicit interval-grid validation

- **Status:** Accepted
- **Context:** Chunk 8 normalized Consumption units and timezones into canonical `ConsumptionRecord` values, but a batch could still contain duplicate `(consumer_id, timestamp)` observations or timestamps that do not lie on a known reporting cadence. Silently keeping the first or last row, averaging MW, inferring an hourly DAM product, or reporting missing hours would smuggle unverified market policy into the ACL. Application ports must not grow source-cadence configuration.
- **Decision:**
  - Structural time-series validation stays in the infrastructure ACL (`structured/time_series/`). `StructuredIngestionPort`, `StructuredIngestionResult`, domain models, `AppSettings`, and the API are unchanged. `ingest()` still takes no configuration arguments.
  - Duplicate identity is `(consumer_id, canonical UTC timestamp)`. Source offsets that represent the same instant collide after UTC normalization. Different consumers at the same instant are not duplicates.
  - Every member of a duplicate group is rejected. There is no first-wins, last-wins, highest-value, average, or sum policy. Exact duplicate MW values and conflicting MW values are treated the same: all members fail closed with `consumption_duplicate_timestamp`.
  - Interval alignment is opt-in. Adapters accept `interval_grid: IntervalGrid | None = None`. `None` (the default) still detects duplicates but does not impose a cadence. An `IntervalGrid` requires a positive `timedelta` and a timezone-aware anchor; the anchor is normalized to UTC. Naive anchors and non-positive intervals fail at construction as `NormalizationConfigurationError`.
  - Alignment uses exact integer-microsecond arithmetic: `(timestamp - anchor_utc)` converted to microseconds, modulo interval microseconds equals zero. Pre-anchor timestamps are included. Floating-point seconds are not used.
  - Off-grid rows fail individually (`consumption_interval_misaligned`) without discarding unrelated valid rows. Duplicate classification precedes interval classification; one structural reason per rejected candidate is sufficient.
  - Output preserves source order after invalid rows are removed. Out-of-order aligned timestamps are accepted and are not sorted. A two-hour gap on an hourly grid is not a Chunk 9 failure.
  - No Armenian DAM interval is hardcoded. No missing-interval detection, interpolation, resampling, or chronological-ordering policy is implemented. Duplicate detection is per `ingest()` batch only; cross-ingestion and persistence uniqueness are deferred.
  - CSV and Excel adapters collect infrastructure-local `ConsumptionRecordCandidate` values (canonical record + source position), run the synchronous validator, and translate findings into adapter-specific row DLQ URIs. The validator does not know CSV/Excel URI schemes.
- **Consequences:** Operators can reject duplicate Consumption observations and optionally enforce a known reporting lattice without changing canonical contracts. Chunk 10 (ADR-020) later added internal compact gap reporting; leading/trailing coverage windows and repair remain deferred. Other domains still have no time-series cleaner.

---

## ADR-020 — Internal gap detection without automatic repair

- **Status:** Accepted
- **Context:** Chunk 9 rejected duplicate and off-grid Consumption observations but did not describe incompleteness between surviving aligned timestamps. Inferring a DAM delivery window, filling missing hours, or fabricating DLQ rows for timestamps that never existed in the source would smuggle unverified market policy and false provenance into the ACL.
- **Decision:**
  - Gap detection remains an infrastructure ACL responsibility inside `structured/time_series/`. Domain contracts, application ports, `AppSettings`, and the API are unchanged.
  - Detection requires an explicit `IntervalGrid`. `interval_grid=None` still means no cadence and no gap diagnostics. Cadence is never inferred from adjacent records.
  - Detection runs after duplicate groups and off-grid rows are removed. Rejected source rows keep their existing diagnostics and DLQ metadata. The resulting canonical series may then contain an internal gap.
  - Evaluation is independent per `consumer_id`. Timelines are not merged across consumers.
  - Only internal observed-span gaps are detected: between each consumer's earliest and latest surviving timestamps. Leading and trailing coverage cannot be inferred without a future explicit delivery-window contract.
  - Contiguous missing slots are one compact `ConsumptionGap` (`missing_count`, first/last missing timestamp). Missing timestamps are not materialized one-by-one. Gaps separated by valid observations stay separate. Ordering is `consumer_id` then `first_missing_timestamp`.
  - Valid observed records remain in `StructuredIngestionResult.records` in source order. Gap detection does not reject, sort, interpolate, fill, resample, or synthesize `ConsumptionRecord` values.
  - A missing interval has no source row, so adapters emit only a sanitized `AdapterDiagnostic` (`consumption_missing_interval_gap`, severity ERROR, `field_name="timestamp"`, count-only message). No fabricated DLQ URI is created.
  - No Armenian DAM interval is hardcoded. Cross-batch completeness and persistence of gap objects are deferred.
- **Consequences:** Operators can see that an explicitly configured cadence is incomplete inside the observed batch without losing valid observations or inventing source provenance. Delivery-window completeness, gap repair, and other domains remain later work.

---

## ADR-021 — Filesystem-backed DLQ metadata persistence boundary

- **Status:** Accepted
- **Context:** Chunks 4–10 emit canonical `DLQRecord` metadata on `StructuredIngestionResult`, but there was no persistence implementation behind `DeadLetterQueuePort`. Introducing PostgreSQL/TimescaleDB, Redis, a broker, or replay in this slice would expand into Phase 2 infrastructure. Adapters also must not persist DLQ records themselves: that would couple acquisition/normalization to runtime persistence policy. `EntityId` is an opaque string and is not a safe filesystem path component.
- **Decision:**
  - Keep the existing single-record application port: `async enqueue(record: DLQRecord) -> None`. Do not add a batch method, path argument, raw-payload argument, query API, or persistence DTO.
  - Retry idempotency uses the existing canonical `record_id`. Enqueueing an identical canonical record succeeds without creating a second artifact. The same `record_id` with different canonical metadata fails closed as `ConflictError` and does not overwrite the stored record.
  - `FilesystemDeadLetterQueue` is an interim local/development infrastructure adapter. It stores canonical `DLQRecord` metadata only. `payload_reference` remains opaque and is never dereferenced. Raw failed payloads are not stored and are not replayed.
  - Storage is one UTF-8 JSON file per record. The filename is a SHA-256 digest of the UTF-8 `record_id`, not the raw identifier. Exclusive file creation is used so a concurrent writer cannot silently overwrite an existing file. Incomplete newly-created files are removed on a best-effort basis.
  - Blocking filesystem I/O is offloaded from the async `enqueue()` boundary with `asyncio.to_thread`. Expected filesystem availability/integrity failures become sanitized `DependencyUnavailableError`. Messages must not include paths, OS error text, or persisted contents.
  - Each `enqueue()` is independent. No cross-record batch atomicity, distributed locking, SQLite, PostgreSQL, Redis, broker, Docker, API endpoint, or FastAPI composition wiring is introduced.
  - Future application/orchestration owns iteration over `StructuredIngestionResult.dlq_records`. This chunk does not add that use case.
  - This filesystem adapter does not supersede ADR-004. PostgreSQL/TimescaleDB remains the planned system of record for canonical DLQ metadata. ADR-023 later added the first PostgreSQL infrastructure foundation without a DLQ table or PostgreSQL DLQ adapter.
- **Consequences:** Local/dev callers can persist canonical DLQ metadata without a database. At-least-once retries of the same record are safe. Conflicting same-ID writes fail closed. Replay, listing, payload-reference resolution, and production durability remain later chunks. Ingestion CSV/Excel adapters continue to return DLQ metadata without persisting it.

---

## ADR-022 — Unstructured document extraction application boundary

- **Status:** Accepted
- **Context:** Phase 1 must stop PDF/document bytes, OCR-provider schemas, and parser objects before application orchestration, embedding, or regulatory interpretation can see them. Introducing a concrete PDF/OCR adapter, embeddings, Qdrant, or `RegulatoryConstraint` derivation in this slice would collapse later stages into one chunk.
- **Decision:**
  - The application owns `DocumentExtractionPort`, the immutable `ExtractedDocumentChunk` DTO, and the immutable `DocumentExtractionResult` envelope. Infrastructure implementations will satisfy the protocol structurally later; there is no infrastructure base class in this chunk.
  - `async extract() -> DocumentExtractionResult` accepts no raw document input. File paths, URLs, tokens, OCR credentials, and parser selection belong to future concrete adapter constructors.
  - Normalized application output is extracted text plus minimal generic provenance (`document_id`, `chunk_id`, `ordinal`, optional `page_number`). No embeddings, vectors, token IDs, OCR confidence, bounding boxes, paths, URLs, or arbitrary metadata dictionaries.
  - The result envelope reuses canonical `AdapterDiagnostic` and `DLQRecord`. Raw failed bytes remain behind opaque `payload_reference`. Chunk 11's filesystem DLQ adapter is unchanged and is not wired here.
  - Extracted text is not a `RegulatoryConstraint`. Regulatory interpretation, effective dates, numeric limits, currency, and Armenian DAM rules are out of scope.
  - Embedding/indexing, vector-store ports, Qdrant, RAG/retrieval, LLM extraction, and concrete PDF/OCR/HTML/DOCX adapters are deferred. No parser/OCR/embedding dependency is introduced.
- **Consequences:** Application call sites can be written against a fake extractor before any document parser exists. Future adapters must finish acquisition and normalization before crossing the port. Regulatory Intelligence remains a later interpretation stage, not a PDF-to-constraint shortcut.

---

## ADR-023 — Async PostgreSQL/TimescaleDB persistence foundation

- **Status:** Accepted
- **Context:** ADR-004 selected PostgreSQL/TimescaleDB as the system of record for relational and time-series canonical data. Chunk 13 needed a production-style but lightweight persistence foundation before any canonical repository, business table, or FastAPI database wiring exists. A running database service, Docker Compose, Redis, and Qdrant remain out of scope. Process health (`create_app()`, `GET /api/v1/health`) must keep working without database environment variables.
- **Decision:**
  - ADR-004 is not superseded. This ADR implements its first infrastructure foundation.
  - Runtime persistence uses SQLAlchemy 2's async API (`AsyncEngine`, `AsyncSession`, `async_sessionmaker`) with the psycopg 3 driver (`postgresql+psycopg`). The `sqlalchemy[asyncio]` extra supplies greenlet. Alembic owns migrations. asyncpg, psycopg2, SQLModel, and other ORMs are not used.
  - `DatabaseSettings` is a separate typed settings object (`ENERGY_DB_*`) with `SecretStr` password handling. It is not required by `AppSettings` or `create_app()`. Host, database, username, and password have no implicit defaults; pool/port/timeout values have safe non-secret defaults.
  - Infrastructure exposes factories only: `build_postgres_url`, `create_postgres_engine`, `create_session_factory`. There is no global engine, no connection on import or construction, and no FastAPI lifespan/session injection yet.
  - SQLAlchemy URL objects are built with `URL.create(...)`. Callers must not log password-bearing DSN strings.
  - The first Alembic revision bootstraps `CREATE EXTENSION IF NOT EXISTS timescaledb` and `CREATE SCHEMA IF NOT EXISTS energy_trading`. It creates no canonical business tables, DLQ tables, or ORM models (`target_metadata = None`).
  - Downgrade drops the dedicated `energy_trading` schema without `CASCADE` if the schema is empty enough for PostgreSQL to allow it. The TimescaleDB extension is never dropped automatically; it may be shared by other schemas or workloads.
  - Application repository ports, concrete repositories, Unit of Work, and PostgreSQL-backed DLQ are deferred. Chunk 11's `FilesystemDeadLetterQueue` remains the implemented DLQ adapter.
  - Docker Compose remains deferred (ADR-009). Default tests require no PostgreSQL/TimescaleDB process. Live migration execution belongs to a later Compose/integration slice.
- **Consequences:** Later repository chunks can add tables and ports against a known driver, migration tool, and settings contract. Operators still should not start TimescaleDB until a chunk needs a running service. Alembic `upgrade` against an arbitrary developer database is not part of default validation.

---

## ADR-024 — Canonical Consumption PostgreSQL persistence identity

- **Status:** Accepted
- **Context:** Chunk 13 established SQLAlchemy async factories, psycopg 3, and an Alembic bootstrap. The first canonical aggregate that must be persisted is `ConsumptionRecord`. A generic repository, other domain tables, FastAPI wiring, and a running TimescaleDB service would expand this slice past a reviewable write path. Consumption adapters already reject duplicates inside one `ingest()` batch; they do not query PostgreSQL.
- **Decision:**
  - The first concrete canonical database aggregate is Consumption. Application owns `ConsumptionRepositoryPort`. The initial contract is intentionally write-focused: `async save_many(records: tuple[ConsumptionRecord, ...]) -> None`.
  - Infrastructure maps the contract with SQLAlchemy Core, not ORM declarative models and not a domain shadow schema. Table `energy_trading.consumption_observations` stores only canonical fields: `consumer_id`, `timestamp`, `value_mw`.
  - Persistence identity is `(consumer_id, timestamp)`. The composite primary key includes the Timescale partition key `timestamp`.
  - Canonical `NonNegativeMW` is a finite Python `float`, so PostgreSQL `DOUBLE PRECISION` is used. A CHECK constraint rejects negative MW and non-finite IEEE values. The domain type is not changed to accommodate storage.
  - One `save_many()` call is one transaction. Identical canonical retries succeed as no-ops. The same identity with a different canonical value is `ConflictError`. There is no last-write-wins path.
  - Inserts use PostgreSQL `ON CONFLICT (consumer_id, timestamp) DO NOTHING`, never `DO UPDATE`. After the conflict-safe insert, the repository reads persisted rows and reconstructs `ConsumptionRecord` as the semantic authority. Exact match succeeds; a differing stored value raises `ConflictError` and rolls back the call; unreadable/corrupt storage is a sanitized `DependencyUnavailableError`.
  - Timescale conversion uses `create_hypertable(..., 'timestamp', if_not_exists => TRUE)` without an explicit chunk interval, hash/space partitioning, compression, or continuous aggregates. Chunk 15 pins a compatible runtime (`timescale/timescaledb:2.29.2-pg17`) and exercises this migration live.
  - Adapter cross-batch duplicate detection is still not implemented. CSV/Excel adapters are not wired to this port. `create_app()` is unchanged. Filesystem DLQ remains the only DLQ adapter.
- **Consequences:** Callers persist canonical Consumption observations with deterministic identity and conflict semantics. Chunk 15 runs those semantics against a pinned local TimescaleDB. Historical-range reads, other aggregates, and orchestration wiring remain later chunks.

---

## ADR-025 — Pinned local TimescaleDB service profile and live persistence validation

- **Status:** Accepted
- **Context:** Chunks 13–14 delivered SQLAlchemy factories, Alembic 0001/0002, and `PostgresConsumptionRepository` without a running database. Live migration execution, hypertable proof, and real transaction/concurrency semantics require a pinned local TimescaleDB. Redis, Qdrant, and an API container would expand this slice past infrastructure validation. WSL2 RAM is limited, so the database must not be an always-on dependency.
- **Decision:**
  - Local TimescaleDB uses the exact image `timescale/timescaledb:2.29.2-pg17` (PostgreSQL 17, TimescaleDB 2.29.2). The pin is a release tag, not `latest`, `latest-pg17`, a HA image, or a digest.
  - Compose defines one service, `timescaledb`, gated on profile `postgres`. It is started with `docker compose --profile postgres up -d timescaledb` and is not an implicit always-on dependency.
  - The published port is loopback-only (`127.0.0.1` plus `ENERGY_DB_PORT`). Password authentication remains required. `POSTGRES_HOST_AUTH_METHOD=trust` is not used. Credentials come from existing `ENERGY_DB_*` interpolation; Compose does not hardcode a password.
  - PostgreSQL data uses the Compose named volume `timescale-data`. It is not bind-mounted into the Git tree.
  - Health uses `pg_isready` against the configured user and database, without a password in the healthcheck.
  - Host `uv run alembic` applies migrations. On Windows, `alembic/env.py` selects `WindowsSelectorEventLoopPolicy` because psycopg async cannot use ProactorEventLoop. `create_app()` is unchanged.
  - Live tests live under `tests/integration/persistence/postgres/`, use marker `postgres_integration`, and require `ENERGY_RUN_POSTGRES_INTEGRATION=1`. They cover Alembic upgrade/downgrade/upgrade, PostgreSQL 17 and TimescaleDB 2.29.2 runtime versions, hypertable registration, repository insert, exact idempotent retry, conflict preservation, mixed-batch rollback, concurrent exact retry, concurrent conflicting writers, CHECK defense for negative MW, and timezone-aware instant round-trip. Default `uv run pytest` stays service-independent. testcontainers and the Docker SDK are not used.
  - The database is not intended to remain running under the WSL RAM budget. Redis and Qdrant remain deferred.
- **Consequences:** Developers can prove Consumption persistence against a compatible TimescaleDB without starting unrelated services. Other canonical repositories, API readiness, and remaining Compose profiles remain later chunks. This ADR does not supersede ADR-004, ADR-023, or ADR-024.

---

## ADR-026 — Application-owned cache boundary precedes Redis implementation

- **Status:** Accepted
- **Context:** ADR-006 selected Redis as the local/dev technology for ephemeral cache/state infrastructure. Chunk 16 needed a reviewable application contract before any Redis package, client, settings class, Compose service, or `create_app()` wiring. A broad ephemeral-state port, CAS/versioning, and distributed locks would mix distinct semantics into one abstraction.
- **Decision:**
  - Application owns `CachePort[TValue]`, a generic `typing.Protocol`. Infrastructure may later implement it structurally. Implementations are not required to inherit from an application or infrastructure base class.
  - The public async operations are `get(key) -> TValue | None`, `set(key, value, *, ttl: timedelta) -> None`, and `delete(key) -> None`.
  - `key` is an opaque application identifier. After surrounding whitespace is ignored it must be non-empty. Redis key syntax, prefixes, hashes, database numbers, cluster slots, and hashing algorithms are not part of the contract.
  - `TValue` is a static generic. The application layer does not serialize. Bytes, JSON dictionaries, mappings, `Any`, and Redis response types are forbidden on the port.
  - Every `set` requires a `timedelta` TTL strictly greater than zero. There is no non-expiring cache API. Cache loss or expiry is acceptable. PostgreSQL/TimescaleDB remains the system of record (ADR-004).
  - A cache miss or expired entry returns `None`; that is not an exception. `set` may replace cached data for the same key and reset TTL; that overwrite is not compare-and-set for authoritative orchestration state. `delete` of a missing/expired key is a successful no-op.
  - Invalid caller input (blank key or non-positive TTL) is `InvalidRequestError` for conforming implementations. Expected backend unavailability is `DependencyUnavailableError`. No Redis-specific application errors are added.
  - This port is ordinary cache behavior only. Generic workflow-state/CAS and distributed-lock/lease contracts are deliberately omitted and will be defined separately if Phase 3 requirements demonstrate a need.
  - Chunk 16 introduces no Redis Python dependency, Redis settings, Redis DSN, Redis Compose service, serializer, health check, use case, agent, or API composition wiring. ADR-006 remains Accepted and is not superseded: Redis is still the planned local/dev implementation technology for this port.
  - The cache is not approved for secret storage. Credentials, authorization material, raw vendor payloads, and document bytes are not part of the port.
- **Consequences:** Application call sites and tests can use a structural fake before any Redis adapter exists. A later Redis infrastructure chunk can implement this port without changing application signatures. Orchestration checkpoints and locks cannot silently reuse cache overwrite semantics.

---

## ADR-027 — Async Redis cache infrastructure remains outside application

- **Status:** Accepted
- **Context:** ADR-006 selected Redis as the local/dev cache technology. ADR-026 published application-owned `CachePort[TValue]` without a concrete adapter. Chunk 17 needed a reviewable redis-py implementation before any Compose service, live integration, or `create_app()` wiring. Pickle and other executable serializers would turn the cache into an unsafe object store. Application keys must not become visible Redis key names. Cache overwrite is not CAS for orchestration state.
- **Decision:**
  - The official `redis` package (`redis>=8,<9`, redis-py async API) implements the cache. `hiredis`, RedisOM, fakeredis, and `aioredis` are out of scope. ADR-006 and ADR-026 remain Accepted and are not superseded.
  - `RedisSettings` is loaded separately from `AppSettings` (`REDIS_` prefix). `create_app()` does not require or load Redis settings. There is no process-wide Redis settings cache.
  - `create_redis_client(settings)` returns `redis.asyncio.Redis` with keyword construction (`decode_responses=False`). It does not connect on import, does not `PING`, and does not build or log a password-bearing DSN. A future composition root owns `await client.aclose()`. The factory and `RedisCache` do not close the shared client.
  - Serialization is an injected infrastructure-local `CacheCodec[TValue]` (`encode`/`decode` bytes). `CacheCodecError` is infrastructure-only and must not appear on `CachePort`. There is no default pickle/marshal/shelve/`Any`/dict serializer.
  - `RedisCache[TValue]` structurally implements `CachePort[TValue]` and does not inherit it. Backend keys are `energy-trading:cache:` plus the SHA-256 hex digest of the normalized UTF-8 application key.
  - Positive `timedelta` TTL converts to integer Redis `PX` milliseconds. Sub-millisecond positive durations round up to 1 ms. Blank keys and non-positive TTL are `InvalidRequestError` before backend I/O.
  - Redis `RedisError`, codec failures, non-byte GET payloads, and unsuccessful SET outcomes become sanitized `DependencyUnavailableError`. No Redis-specific application errors. No retries in the adapter.
  - Chunk 17 adds no Redis Compose service, live integration marker, API wiring, orchestration state, CAS, or distributed locks. PostgreSQL/TimescaleDB remains the system of record. Cache loss/flush/expiry is acceptable.
- **Consequences:** Offline tests can exercise Redis settings, client construction, and adapter semantics with fakes. Operators still must not start Redis until a later service-profile chunk. Application code remains Redis-type-free.

---

## ADR-028 — Pinned local Redis service profile and live cache validation

- **Status:** Accepted
- **Context:** Chunk 17 published redis-py `RedisCache` without a running server. Live proof required a pinned, on-demand Compose service that cannot become a system of record, cannot share a profile with TimescaleDB, and cannot be reached from the LAN. WSL2 RAM remains limited, so Redis must not be always-on. Application `CachePort` and `RedisCache` public semantics stay unchanged.
- **Decision:**
  - Local Redis uses the exact Docker Official Image `redis:8.2.9-alpine`. The pin is a patch tag, not `latest`, `redis:8`, `redis:8-alpine`, `redis:8.2`, Redis Stack, Bitnami, Sentinel, or Cluster.
  - Compose defines one cache service, `redis`, gated on profile `redis`. Start with `docker compose --profile redis up -d redis`. Stop/remove with `docker compose --profile redis stop redis` and `docker compose --profile redis rm -f redis` so an independently running TimescaleDB is undisturbed.
  - The published port is loopback-only (`127.0.0.1` plus `REDIS_PORT`). Local Compose Redis requires a non-empty `REDIS_PASSWORD` interpolated into the container. `RedisSettings.password` remains optional for other future providers. Healthcheck uses `redis-cli ping` and `PONG`, authenticating via container `REDISCLI_AUTH`, not `redis-cli -a`.
  - Persistence is disabled (`save ""`, `appendonly no`). There is no Redis named volume and no `/data` bind mount. Cache loss on container removal is acceptable. PostgreSQL/TimescaleDB remains the system of record (ADR-004).
  - TimescaleDB (`postgres` profile) and Redis (`redis` profile) have no `depends_on` relationship.
  - Live tests live under `tests/integration/cache/redis/`, use marker `redis_integration`, and require `ENERGY_RUN_REDIS_INTEGRATION=1`. They cover authenticated PING, exact version `8.2.9`, unauthenticated rejection, disabled AOF/RDB, and real `RedisCache` set/get/overwrite/delete/expiry. They accept only `127.0.0.1`/`localhost`, use unique keys, and never `FLUSHALL`/`FLUSHDB`/`KEYS *`. Default `uv run pytest` stays service-independent. testcontainers, the Docker SDK, and fakeredis are not used.
  - `create_app()` remains unwired. No Redis readiness endpoint, orchestration state, CAS, or locks.
  - ADR-006, ADR-026, and ADR-027 remain Accepted and are not superseded.
- **Consequences:** Developers can prove the published Redis adapter against a compatible local server without starting TimescaleDB, Qdrant, or the API. API cache injection remains a later chunk.

---

## ADR-029 — Document embedding generation is separate from vector storage/retrieval

- **Status:** Accepted
- **Context:** ADR-005 selected Qdrant as the local/dev vector database for regulatory/document retrieval. Chunk 12 published application-owned document extraction without embeddings. Hiding embedding generation inside a future Qdrant or generic `VectorStore` abstraction would collapse distinct responsibilities: text-to-vector generation, persistence of vectors, and later search. Selecting a model SDK now would add a heavy dependency before any retrieval contract exists.
- **Decision:**
  - ADR-005 remains Accepted and is not superseded. Qdrant is still the planned local/dev vector database.
  - Application owns `DocumentEmbeddingPort`. Infrastructure or `ml` may later implement it structurally. There is no infrastructure base class.
  - The port embeds only already-normalized `ExtractedDocumentChunk` values. It does not accept document bytes, paths, URLs, OCR payloads, credentials, vendor dictionaries, or Qdrant objects.
  - Output is `DocumentChunkEmbedding` (`document_id`, `chunk_id`, finite float `vector`). This is an application orchestration DTO, not a domain contract and not a `RegulatoryConstraint`.
  - Embedding generation is not hidden inside Qdrant and is not a vector-index or search operation. No persistence or retrieval occurs through this port.
  - No concrete embedding model or provider is selected. No model SDK, OpenAI, SentenceTransformers, HuggingFace, torch, tensorflow, or NumPy dependency is added.
  - Vector indexing/storage is deferred to its own application boundary. Retrieval/search is deferred separately. Query embedding semantics are deferred until retrieval requirements are designed.
  - No RAG, reranking, hybrid search, BM25, LangChain, LangGraph, agent, or LLM regulatory interpretation is added.
  - Invalid caller input is `InvalidRequestError`. Unavailable or unusable embedding backends become sanitized `DependencyUnavailableError`. Public messages must not include chunk text, secrets, provider bodies, stack traces, model paths, or URLs. Retries are not part of this boundary.
- **Consequences:** Application call sites and tests can use a structural fake before any embedding adapter exists. A later concrete implementation can satisfy this port without changing application signatures. Qdrant remains a future infrastructure concern behind a still-to-be-designed indexing/storage boundary, not behind this embedding port.

---

## ADR-030 — Application vector indexing boundary precedes Qdrant infrastructure

- **Status:** Accepted
- **Context:** ADR-005 selected Qdrant as the local/dev vector database. ADR-029 published application-owned embedding generation without persistence. Hiding indexing behind Qdrant collection/point/payload types, or collapsing write and search into a generic `VectorStore`, would couple application orchestration to one vendor and mix distinct consumers. Retrieval/search needs its own later contract.
- **Decision:**
  - ADR-005 remains Accepted and is not superseded. Qdrant remains the chosen local/dev vector-store technology. Concrete Qdrant implementation is still deferred.
  - Application first owns vendor-neutral indexing semantics through `DocumentVectorIndexPort` and `DocumentVectorIndexEntry`.
  - Indexing pairs a normalized `ExtractedDocumentChunk` with the matching `DocumentChunkEmbedding`. Nested DTOs are reused; there is no shadow document schema.
  - Logical identity is `(document_id, chunk_id)`. Exact retries of the same application entry are idempotent. The same identity with different chunk or vector content fails closed as `ConflictError` rather than overwrite. There is no last-write-wins, replace, or reindex API in this chunk.
  - There is no generic `VectorStore`, generic `Repository`, or Unit of Work.
  - Retrieval/search is a separate future application concern. This port exposes only `index()`.
  - Collection names, point IDs, payload schema, distance metric, and client objects remain infrastructure concerns and are absent from the public contract.
  - Invalid batch semantics such as mixed vector dimensions are `InvalidRequestError`. Expected backend failure in a future adapter is sanitized `DependencyUnavailableError`. No retry policy belongs on the port.
- **Consequences:** Application call sites and tests can exercise indexing identity, idempotency, and conflict rules with a structural fake. A later Qdrant adapter can implement this port without changing application signatures. Query embeddings remain deferred. Search is owned by a separate retrieval port (ADR-031).

---

## ADR-031 — Vector retrieval exposes ranked normalized chunks, not backend search types

- **Status:** Accepted
- **Context:** ADR-005 selected Qdrant as the local/dev vector database. ADR-029 published application-owned embedding generation. ADR-030 published application-owned indexing without retrieval. Exposing Qdrant point IDs, payloads, collection names, distance metrics, or raw similarity scores on an application search port would couple orchestration to one vendor and leak backend ranking types into agents. Combining indexing and search into a generic `VectorStore` would mix distinct consumers. Embedding query text on this port would collapse deferred query-embedding work into retrieval.
- **Decision:**
  - ADR-005 remains Accepted and is not superseded. Qdrant remains the chosen local/dev vector-store technology. Concrete Qdrant implementation is still deferred and is now the next infrastructure concern.
  - Application owns retrieval/search through `DocumentVectorSearchPort` and `DocumentVectorSearchQuery`.
  - Search consumes an already-embedded numeric query vector plus a positive `limit`. Query-text embedding remains a separate deferred concern and does not extend `DocumentEmbeddingPort`.
  - The port returns ranked normalized `ExtractedDocumentChunk` values. Tuple order conveys ranking. There is no score DTO and no raw similarity/distance score on the application contract.
  - Collection names, point IDs, filters, distance metrics, score thresholds, pagination, namespace/tenant, and Qdrant objects are absent from the public contract.
  - Indexing remains `DocumentVectorIndexPort`. Retrieval remains `DocumentVectorSearchPort`. There is no generic `VectorStore`.
  - Zero matches are a valid empty tuple, not `ResourceNotFoundError`. Logical identity `(document_id, chunk_id)` is unique within one response.
  - A query vector incompatible with a configured index dimension, when clearly a request incompatibility, is sanitized `InvalidRequestError`. Unusable backend results (duplicate identities, too many hits, malformed payloads, reconstructable-chunk failures) are sanitized `DependencyUnavailableError`. No retry policy belongs on the port.
- **Consequences:** Application call sites and tests can exercise ranking, limit, uniqueness, empty-result, and sanitized failure semantics with a structural fake before any vector database exists. A later Qdrant adapter can implement this port without changing application signatures. Query embedding, collection configuration, filters, and live Qdrant remain later work.

---

## ADR-032 — Official async Qdrant client remains infrastructure-only and does not perform embedding

- **Status:** Accepted
- **Context:** ADR-005 selected Qdrant as the local/dev vector database. Chunks 19–21 published application-owned embedding, indexing, and retrieval ports without a concrete vector database. Introducing Qdrant types into domain, application, API, or ML, or using Qdrant/FastEmbed inference, would collapse `DocumentEmbeddingPort` into the storage client and couple inner layers to one SDK. Collection dimension and distance cannot be chosen until an embedding model exists.
- **Decision:**
  - ADR-005 remains Accepted and is not superseded. Qdrant remains the chosen local/dev vector-store technology.
  - The official `qdrant-client` library (`>=1.19,<2`) is the Python integration. `AsyncQdrantClient` is used.
  - Client construction is lazy: `create_qdrant_client(settings)` performs no eager Qdrant command, version check, health probe, collection call, or upsert/query. There is no module-global client and no `lru_cache` of a client.
  - REST is the initial transport (`prefer_grpc=False`). Local embedded mode (`location=":memory:"` / filesystem `path`) is not used as production infrastructure.
  - Application, API, domain, and ML never import Qdrant SDK types. `QdrantSettings` is separate from `AppSettings` and does not import `qdrant_client`. Process health does not require Qdrant environment variables.
  - The optional API key is `SecretStr | None`. Callers must not build or log a credential-bearing URL.
  - FastEmbed, Qdrant `models.Document` inference, and `cloud_inference` are not used. Embeddings remain produced through `DocumentEmbeddingPort`.
  - Collection schema, vector-size provisioning in Qdrant, and distance metric remain deferred. Point identity, closed payload, and insert-only writes are specified in ADR-033. A running Qdrant service remains deferred to the service-profile slice.
- **Consequences:** Tests can construct `AsyncQdrantClient` against an unreachable host without a server. Chunk 23 adapters implement `DocumentVectorIndexPort` and `DocumentVectorSearchPort` using this factory without changing application signatures. Compose Qdrant and live tests are still future work.

---

## ADR-033 — Qdrant document points use deterministic identity and insert-only verified writes

- **Status:** Accepted
- **Context:** ADR-005 selected Qdrant as the local/dev vector database. ADR-029/030/031 published application-owned embedding, indexing, and retrieval ports. ADR-032 added an infrastructure-only `AsyncQdrantClient` without points or collections. Ordinary Qdrant upsert overwrite would violate application exact-retry/conflict semantics. Exposing Qdrant scores, point IDs, or open metadata payloads would leak infrastructure into application DTOs. Collection creation and distance choice still cannot be made until embedding-model/provisioning work exists.
- **Decision:**
  - ADR-005, ADR-029, ADR-030, ADR-031, and ADR-032 remain Accepted and are not superseded.
  - Application ports remain Qdrant-free. Concrete adapters `QdrantDocumentVectorIndex` and `QdrantDocumentVectorSearch` structurally implement the existing ports in infrastructure.
  - There is no generic `VectorStore`, `DocumentVectorStorePort`, or `QdrantVectorStorePort`. Index and search stay separate application abstractions and may share one client and one infrastructure `QdrantDocumentVectorConfig` (`collection_name`, `vector_size`).
  - Qdrant point UUID derives deterministically (UUID5 over an unambiguous JSON encoding) from application identity `(document_id, chunk_id)`. Raw document/chunk strings are never used as point IDs. Point IDs do not appear on application DTOs.
  - Payload is closed to normalized chunk fields plus an integrity fingerprint: `document_id`, `chunk_id`, `ordinal`, `text`, `page_number`, `content_sha256`. No arbitrary metadata, paths, URLs, OCR/provider objects, scores, or embedding-model fields.
  - Exact application-entry fingerprint is SHA-256 over a deterministic serialization of `DocumentVectorIndexEntry`, including the embedding vector via exact stable `float.hex()` representation. The fingerprint is stored as hex `content_sha256`; the vector is not duplicated in payload for conflict detection. Qdrant's stored float representation is not compared.
  - Ordinary Qdrant upsert overwrite semantics are not used. Writes use `UpdateMode.INSERT_ONLY` with `wait=True`.
  - Pre-read and post-write retrieval (`with_payload=True`, `with_vectors=False`) enforce exact retry versus conflict. Matching fingerprint is an idempotent no-op. Differing fingerprint for the same identity is `ConflictError`. Malformed stored payload is `DependencyUnavailableError`, not an application conflict.
  - There is no cross-entry transactional guarantee. Partial physical effects from concurrent writers are acceptable under existing port semantics. Exact retries remain safe.
  - Search uses `query_points` with already-produced numeric query vectors. Qdrant scores remain infrastructure-only and are discarded. Result order is the backend ranking order. Returned values are existing `ExtractedDocumentChunk` objects.
  - Collection creation, vector-size provisioning inside Qdrant, and distance choice are separate deployment infrastructure concerns. These adapters assume a future-provisioned collection.
  - Qdrant inference remains disabled. Embeddings stay behind `DocumentEmbeddingPort`. Query-text embedding remains deferred.
  - Adapters do not own `AsyncQdrantClient` lifecycle. A future composition root remains responsible for `await client.close()`. `create_app()` stays unwired.
- **Consequences:** Offline fakes can prove identity, fingerprint, insert-only conflict, concurrent-writer, and search-translation behavior without a Qdrant process. Live collection provisioning, distance selection, Compose, and API wiring remain later work.

---

## ADR-034 — Local Qdrant runs as an authenticated opt-in profile with test-only collection provisioning

- **Status:** Accepted
- **Context:** ADR-005 selected Qdrant as the local/dev vector database. Chunks 22–23 delivered an infrastructure-only `AsyncQdrantClient` plus insert-only document index/search adapters without a running server. Live proof requires a pinned, on-demand Compose service that cannot become a system of record, cannot share a profile with TimescaleDB or Redis, and cannot be reached from the LAN. WSL2 RAM remains limited, so Qdrant must not be always-on. Production collection schema and embedding distance still cannot be chosen until an embedding model exists. Application ports and Chunk 22/23 adapter semantics stay unchanged.
- **Decision:**
  - ADR-005, ADR-029, ADR-030, ADR-031, ADR-032, and ADR-033 remain Accepted and are not superseded.
  - Local/dev Qdrant uses the exact image `qdrant/qdrant:v1.19.1`. The pin is a patch tag, not `latest`, `v1`, `v1.19`, `dev`, `master`, a GPU image, or an unprivileged variant.
  - Compose defines one vector service, `qdrant`, gated on profile `qdrant`. Start with `docker compose --profile qdrant up -d qdrant`. Stop with `docker compose --profile qdrant stop qdrant` so independently running TimescaleDB or Redis is undisturbed.
  - Only REST port 6333 is host-published, loopback-only (`127.0.0.1` plus `QDRANT_PORT`). Ports 6334 and 6335 are not published. The production Python client remains REST (`prefer_grpc=False`).
  - The local profile requires a non-empty `QDRANT_API_KEY` interpolated as `QDRANT__SERVICE__API_KEY`. An empty read-only API key is not configured. `QdrantSettings.api_key` remains optional for other future providers.
  - Local HTTP plus API key is acceptable only because the published port is loopback-only. This is local development/test infrastructure, not the production Qdrant security architecture. Production requires appropriately secured networking/TLS.
  - Telemetry is disabled for the local project service (`QDRANT__TELEMETRY_DISABLED=true`).
  - Storage uses the Compose named volume `qdrant-data` mounted at `/qdrant/storage`. There is no Windows host bind mount and no snapshots volume in this chunk.
  - The service is opt-in. Process health and `create_app()` do not require Qdrant. Default pytest does not contact Qdrant.
  - Live tests live under `tests/integration/infrastructure/vector_store/qdrant/`, use marker `qdrant_integration`, and require `ENERGY_RUN_QDRANT_INTEGRATION=1`. They use `QdrantSettings` and `create_qdrant_client()`, poll `get_collections()` with a bounded 30-second timeout, and accept only `127.0.0.1`/`localhost`. They never print the API key.
  - Temporary test collections are uniquely named per fixture and deleted in cleanup. Test-only vector configuration is size `3` and `models.Distance.DOT`. That fixture metric does **not** select a production embedding distance and is not added to `QdrantSettings` or `QdrantDocumentVectorConfig` defaults.
  - Production Qdrant modules still do not recreate, update, or delete collections and still do not hardcode distance enum members. Chunk 107 may inspect `VectorParams` and the `Distance` type in the read-only collection-readiness verifier to confirm unnamed dense-vector dimension and exact expected distance; it must not construct `VectorParams` or hardcode `Distance` members. Chunk 106 may construct unnamed dense `VectorParams` and call `create_collection` once from `collection_creation.py` using a caller-supplied `Distance`; it must not default a metric, probe existence, or ensure/reconcile collections. Automatic production collection provisioning and production distance policy remain deferred.
  - Application ports/contracts remain unchanged. `create_app()` remains unwired. Qdrant inference remains disabled. Query-text embedding, RAG, and agents remain deferred.
  - Default `uv run pytest` stays service-independent. testcontainers and the Docker SDK are not used.
- **Consequences:** Developers can prove the published document index/search adapters against a compatible local Qdrant without starting TimescaleDB, Redis, or the API. Production distance selection, collection bootstrap, embedding models, and API composition remain later chunks.

---

## ADR-035 — n8n is an opt-in outer acquisition service and cannot bypass the ingestion ACL

- **Status:** Accepted
- **Context:** The architecture needs a local n8n service for future external acquisition / ETL workflow execution. Adding workflows, source credentials, FastAPI callbacks, Redis-backed n8n queues, or sharing the platform Timescale database would collapse later acquisition work into this foundation slice. n8n must not become a shortcut around the Anti-Corruption Layer, and it must not replace Chief Orchestrator / LangGraph application orchestration.
- **Decision:**
  - n8n stable image is pinned to `n8nio/n8n:2.37.10` for this checkpoint. The pin is a patch tag, not `latest`, `stable`, `2`, `2.37`, `nightly`, or `beta`. No custom n8n Dockerfile and no Python n8n SDK.
  - Compose defines one service, `n8n`, gated on profile `n8n`. Start with `docker compose --profile n8n up -d n8n`. Default `docker compose up` does not start n8n. TimescaleDB, Redis, and Qdrant remain independently profile-gated with no `depends_on` relationship to n8n.
  - Host exposure is loopback-only HTTP (`127.0.0.1` plus overridable `N8N_HOST_PORT`, default 5678). The container n8n port remains exactly 5678 (`N8N_PORT=5678`). Custom host ports such as `N8N_HOST_PORT=5680` must publish `127.0.0.1:5680 -> 5678`.
  - A deployment `N8N_ENCRYPTION_KEY` is required through Compose required-variable interpolation. There is no default key. The key protects n8n's own stored credentials/configuration. It is not an application API secret and is not consumed by Python settings (`N8nSettings` / `load_n8n_settings` are not created).
  - Persistence uses the Compose named volume `n8n-data` mounted at `/home/node/.n8n`. There is no Windows host bind mount. n8n may use its own local SQLite/metadata inside that volume; that store is n8n internal orchestration metadata only and is not the platform energy-data system of record. PostgreSQL/TimescaleDB remains the system of record (ADR-004). n8n is not configured to share the application Timescale database.
  - n8n is outer infrastructure for future source acquisition/scheduling. Raw external data must still pass application-approved ACL/adapters before becoming canonical domain truth. n8n workflows may not directly establish canonical domain truth, write vendor payloads into application DTOs, Timescale canonical tables, or Qdrant application-facing payloads.
  - No workflow/API handoff is selected yet. No workflows, credentials, owner bootstrap, webhooks, or FastAPI callbacks are added.
  - Local diagnostics, version notifications, templates, and personalization are disabled (`N8N_DIAGNOSTICS_ENABLED`, `N8N_VERSION_NOTIFICATIONS_ENABLED`, `N8N_TEMPLATES_ENABLED`, `N8N_PERSONALIZATION_ENABLED` all false). Ask-AI, n8n Cloud, and external template libraries are not enabled.
  - No LangGraph or agent ownership is assigned to n8n. n8n does not replace Chief Orchestrator/LangGraph application orchestration (ADR-007).
  - Live tests live under `tests/integration/infrastructure/orchestration/n8n/`, use marker `n8n_integration`, and require `ENERGY_RUN_N8N_INTEGRATION=1`. They prove service readiness only (`GET /healthz` and `GET /healthz/readiness` return HTTP 200) against `127.0.0.1` with a bounded ~60-second readiness poll. Default pytest stays service-independent. testcontainers and the Docker SDK are not used.
  - This local HTTP profile is development/test infrastructure, not the production n8n security architecture. Production deployment/security remains separate future work.
- **Consequences:** Developers can start a pinned local n8n and prove readiness without TimescaleDB, Redis, Qdrant, or the API. Future acquisition workflows must still terminate at an infrastructure/application ACL boundary. Operators must not treat n8n SQLite as canonical energy data.

---

## ADR-036 — Agent invocation is application-owned, structurally typed, and framework-neutral

- **Status:** Accepted
- **Context:** Phase 3 needs a reviewable invocation seam before any concrete agent, LangGraph runtime, shared workflow snapshot, retry policy, or LLM SDK exists. Letting LangGraph, LangChain, or a generic payload dictionary define agent interfaces would couple orchestration to one framework and collapse 13 different request/result shapes into an untyped envelope. An inheritance-based `BaseAgent` would force a shared constructor, logger, and lifecycle that the architecture does not yet have.
- **Decision:**
  - Exactly 13 canonical agent identities exist. They match `AGENTS.md` display names and are not renamed or aliased.
  - `AgentName` is an application-level `enum.StrEnum`. It is not a domain entity and not a runtime lookup table.
  - The shared contract is generic `AgentPort[TRequest, TResult]`, a `typing.Protocol`.
  - Only identity (`name`) and async `run(request)` are common. There is no `execute`/`invoke`/`stream` surface.
  - No base class or inheritance is required. Future agents satisfy the protocol structurally.
  - Request and result types remain specific to later agents. This chunk does not constrain them to one canonical model.
  - There is no generic payload dictionary, `Any`, `Mapping`, or shared `AgentResult` envelope.
  - LangGraph does not define agent interfaces. When it invokes agents, it must call them through `AgentPort`.
  - Chunk 28 installs LangGraph for a no-op graph skeleton only (ADR-038). No LangChain, OpenAI, Anthropic, or other agent SDK is installed as a direct dependency, and no agent is wired.
  - No registry, factory, shared workflow snapshot, retry, or fallback policy is added.
  - Existing `ApplicationError` types remain the expected-failure vocabulary. No `AgentError` hierarchy is introduced.
- **Consequences:** Orchestration and tests can type against `AgentPort` with structural fakes before any agent exists. Each later agent can introduce a precise request/result pair without changing this seam. Graph runtime, snapshots, and retries stay later chunks.

---

## ADR-037 — Orchestration workflow state is application-owned, minimal, immutable, and framework-neutral

- **Status:** Accepted
- **Context:** Phase 3 requires an application-owned workflow snapshot before a graph runtime (planned LangGraph, ADR-007) is installed. Letting LangGraph, Redis, PostgreSQL, or an untyped payload dictionary define that snapshot would couple identity, delivery context, and diagnostics to one framework and invite a speculative global state object. ADR-036 deferred the snapshot; Chunk 27 implements it without execution semantics.
- **Decision:**
  - Application owns `WorkflowPhase`, `WorkflowStatus`, and frozen `WorkflowState`. These are orchestration DTOs, not domain entities and not LangGraph state.
  - `WorkflowPhase` has exactly the five already-documented business phases: `contract`, `ingestion`, `forecasting`, `risk_and_bid`, `settlement`. Clearing, initialization, completion, degradation, retry, agent names, and graph node names are not phases.
  - `WorkflowStatus` is coarse lifecycle vocabulary only: `pending`, `running`, `succeeded`, `failed`. Cancelled, paused, retrying, degraded, partial, waiting, and skipped are omitted until later lifecycle requirements exist.
  - `WorkflowState` carries explicit `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, `phase`, `status`, and accumulated canonical `AdapterDiagnostic` values. Identifiers are opaque non-empty strings after surrounding whitespace is stripped; UUID syntax and FastAPI `X-Correlation-ID` rules are not duplicated. `delivery_date` is an actual `datetime.date`, not a `datetime` and not a timezone-bearing instant. No DAM interval is inferred.
  - There is no generic payload bag (`dict`, `Mapping`, `Any`, `TState`, metadata/artifacts/context). Phase-specific canonical output slots (`weather_records`, forecasts, bids, settlements, and similar) are not pre-created.
  - Construction validates field types and identifier non-emptiness only. There is no state machine: phase and status are not cross-validated, and there are no `advance`/`transition`/`mark_*` helpers.
  - No Redis/PostgreSQL persistence, CAS, locks, retries, fallback, routing, or graph compilation is implied. LangGraph must consume this contract rather than redefine it. ADR-007 and ADR-036 remain Accepted and are not superseded. Chunk 28 / ADR-038 consumes this snapshot as the graph schema without changing it.
- **Consequences:** Tests and later graph nodes can hold a typed snapshot before any runtime exists. A different orchestration framework can reuse the same contract. Transition policy, persistence, and concrete agents remain later chunks.

---

## ADR-038 — LangGraph is a thin application-layer runtime over application-owned workflow state

- **Status:** Accepted
- **Context:** ADR-007 selected LangGraph conceptually as the application orchestration engine. Chunk 26 published `AgentPort`. Chunk 27 published framework-neutral `WorkflowState`. Installing LangGraph without a deliberately tiny first seam would invite five-phase routing, agent wiring, retries, and persistence in one drop. The first executable integration must prove only that LangGraph can consume the already-published snapshot.
- **Decision:**
  - ADR-007, ADR-036, and ADR-037 remain Accepted and are not superseded. Chunk 28 implements only LangGraph's first executable skeleton, not the Chief Orchestrator and not five-phase routing.
  - LangGraph is a direct application-runtime dependency with constraint `langgraph>=1.2.11,<1.3`. That range is the current reviewed pin, not a claim that 1.2.x is permanent; later upgrades require normal dependency review.
  - LangGraph belongs to application orchestration. Production imports are confined to `energy_trading.application.orchestration.graph`. `state.py`, agents, domain, infrastructure, ML, and API remain LangGraph-free.
  - Chunk 27 `WorkflowState` remains framework-neutral and authoritative. LangGraph consumes that contract as `state_schema`. There is no second graph state schema, TypedDict shadow, or Pydantic copy.
  - The public factory is `build_workflow_graph()`. Every call constructs and compiles a fresh graph. There is no module-global compiled graph, singleton, or registry.
  - Initial topology is only `START → workflow_entry → END`. `workflow_entry` is a private async no-op node: it performs no I/O, does not mutate state, and returns an empty LangGraph state update. The update changes no application state.
  - Compilation is plain. No checkpointer, store, cache, interrupt, durable execution, Redis saver, or PostgreSQL saver is configured.
  - No concrete agent is wired. The graph does not import `AgentPort` / `AgentName` and does not call use cases.
  - No five-phase routing, conditional edges, retries, fallback, LangChain messages, or LLM provider dependency is added. Direct `langchain` is not a project dependency. Transitive `langchain-core` may exist because LangGraph requires it; project source must not import it.
  - Future graph expansion (phase nodes, retries/fallback, agent invocation, persistence) must happen in separate reviewed chunks.
- **Consequences:** The repository can compile and asynchronously invoke a no-op graph over frozen `WorkflowState` without encoding business workflow. Later chunks can add routing and policy without redefining state.

---

## ADR-039 — Retry/fallback decisions are application-owned policy, separate from execution

- **Status:** Accepted
- **Context:** Chief Orchestrator will eventually own failure handling. Chunk 28 installed a no-op LangGraph skeleton. Letting LangGraph `RetryPolicy`, Tenacity, or a raw exception object define business retry/fallback semantics would couple orchestration policy to one runtime and leak unsanitized failure details into decision-making. Chunk 29 needs a reviewable decision seam before any fallible business node exists.
- **Decision:**
  - Framework runtime must not define business retry/fallback semantics. Application owns `FailureAction`, frozen `FailurePolicyContext`, and async structural `FailurePolicyPort`.
  - `FailurePolicyContext` carries only `phase` (`WorkflowPhase`), a sanitized stable `error_code` string, a 1-based failed `attempt_number`, and optional canonical `agent_name` (`AgentName | None`).
  - Raw exceptions, exception classes, messages, and tracebacks are excluded. Future execution code must translate an observed failure into `error_code` before policy evaluation. This chunk does not implement that translation.
  - `FailureAction` is the closed initial decision set: `RETRY`, `FALLBACK`, and `FAIL`. Continue/skip/ignore/degraded/abort/pause/cancel are omitted until verified.
  - `FALLBACK` means only that a future runtime may attempt a separately defined fallback path. It does not identify or implement that path.
  - `FailurePolicyPort.decide(context)` is asynchronous and accepts only `FailurePolicyContext`. It does not accept `WorkflowState`, exception objects, dict metadata, graph runtime, Redis, retry callbacks, or fallback callables.
  - No concrete policy exists yet. No fixed retry count, backoff, delay, timeout, fallback target, or degraded-mode semantics exist.
  - LangGraph does not appear in the policy module. The Chunk 28 skeleton remains `START → workflow_entry → END` and does not call the policy. Retry/fallback execution will be introduced only when a real fallible orchestration node justifies it.
- **Consequences:** Future graph nodes can ask a framework-neutral policy whether to retry, fall back, or fail without encoding those rules in LangGraph. Tests can use structural fakes. Concrete rules and execution remain later workflow work.

---

## ADR-040 — First concrete Weather agent consumes canonical records through an application-owned source port

- **Status:** Accepted
- **Context:** Chunks 26–29 established shared application orchestration contracts (`AgentPort`, `WorkflowState`, a no-op LangGraph skeleton, and a failure-policy decision hook) but no concrete agent. Phase 4 now needs the first concrete agent pattern. Choosing an HTTP weather provider, or allowing raw weather payloads into application, would violate the Anti-Corruption Layer. Persistence, graph invocation, retry/fallback execution, and ML are separate concerns and must not ride along with the first agent slice.
- **Decision:**
  - The first concrete agent is Weather & Renewable Forecast Agent. It structurally satisfies `AgentPort[WeatherAndRenewableForecastRequest, WeatherAndRenewableForecastResult]` and does not inherit a base class.
  - Agent-specific request/result remain frozen application DTOs. The request carries only opaque `location_id` plus explicit `horizon_start` / `horizon_end`. The result contains a canonical `WeatherRecord` tuple.
  - `WeatherRecordSourcePort` is application-owned. `fetch` is keyword-only and returns only already-canonical `WeatherRecord` values. External adapters remain infrastructure.
  - Empty results are valid. The port and agent do not sort, interpolate, resample, infer cadence, or assume an Armenian DAM interval.
  - No weather provider, persistence, graph wiring, retry/fallback execution, ML, or LLM numerical calculation is added. No new dependency is added.
  - Canonical identity remains the existing `AgentName.WEATHER_AND_RENEWABLE_FORECAST` display value `Weather & Renewable Forecast Agent`.
- **Consequences:** The first concrete agent pattern is proven without vendor coupling. A future infrastructure weather adapter can satisfy `WeatherRecordSourcePort`. Graph, persistence, and provider work remain separately reviewable. Hydro and other agents must not be auto-generated from this pattern until individually reviewed.

---

## ADR-041 — First concrete Hydro agent consumes canonical records through an application-owned source port

- **Status:** Accepted
- **Context:** Chunk 30 established the first concrete Weather agent pattern: a thin application agent structurally satisfying `AgentPort`, consuming already-canonical records through an application-owned source port. Phase 4 now needs Hydro without leaking raw telemetry into application. Hydrological calculation, provider selection, persistence, graph invocation, retry/fallback execution, and Generation Availability coupling are separate concerns and must not ride along with this first Hydro slice. Two similar agents are not sufficient justification for a generic ingestion-agent framework.
- **Decision:**
  - The second concrete agent is Hydro Resources Agent. It structurally satisfies `AgentPort[HydroResourcesRequest, HydroResourcesResult]` and does not inherit a base class.
  - Agent-specific request/result remain frozen application DTOs. The request carries only opaque `resource_id` plus explicit `horizon_start` / `horizon_end`. The result contains a canonical `HydroRecord` tuple.
  - `HydroRecordSourcePort` is application-owned. `fetch` is keyword-only and returns only already-canonical `HydroRecord` values. External adapters remain infrastructure.
  - Empty results are valid. The port and agent do not sort, interpolate, resample, infer cadence, fabricate missing records, or assume an Armenian DAM interval.
  - The agent does not calculate reservoir level, river flow, available generation, head, turbine efficiency, discharge policy, or water-to-power conversion. Optional canonical `available_generation_mw` is passed through unchanged if already present.
  - No hydro provider, persistence, graph wiring, retry/fallback execution, ML, LLM, or Generation Availability coupling is added. No new dependency is added.
  - Weather and Hydro are not generalized into a shared ingestion-agent base class, registry, or factory.
  - Canonical identity remains the existing `AgentName.HYDRO_RESOURCES` display value `Hydro Resources Agent`.
- **Consequences:** The second concrete deterministic ingestion-agent pattern is proven without vendor coupling. A future infrastructure hydro adapter can satisfy `HydroRecordSourcePort`. Canonical Hydro can later feed other workflows through explicit reviewed boundaries. Generation Availability interaction remains later. Other agents remain separately reviewed.

---

## ADR-042 — First concrete Generation Availability agent consumes canonical records through an application-owned source port

- **Status:** Accepted
- **Context:** Chunks 30–31 established provider-neutral Weather and Hydro application-agent patterns: thin agents structurally satisfying `AgentPort`, consuming already-canonical records through application-owned source ports. Generation Availability is the next deterministic ingestion agent. External outage and plant-availability schemas must remain inside the infrastructure ACL. Hydro-derived capacity, status-to-MW rules, missing-asset semantics, and fleet-completeness policy are premature. Graph wiring, persistence, retry/fallback execution, and provider selection remain separate concerns and must not ride along with this first Generation slice. Three similar agents are not sufficient justification for a generic ingestion-agent framework.
- **Decision:**
  - The third concrete agent is Generation Availability Agent. It structurally satisfies `AgentPort[GenerationAvailabilityRequest, GenerationAvailabilityResult]` and does not inherit a base class.
  - Agent-specific request/result remain frozen application DTOs. The request carries only opaque `asset_id` plus explicit `horizon_start` / `horizon_end`. The result contains a canonical `GenerationAvailabilityRecord` tuple.
  - `GenerationAvailabilityRecordSourcePort` is application-owned. `fetch` is keyword-only and returns only already-canonical `GenerationAvailabilityRecord` values. External adapters remain infrastructure.
  - Empty results are valid. Tuple order is preserved as returned by the future implementation. The port and agent do not sort, interpolate, resample, aggregate, infer cadence, fabricate missing assets or time points, or assume an Armenian DAM interval.
  - The agent does not infer status, calculate `available_capacity_mw` or `total_capacity_mw`, apply derates, assume missing-asset availability or outage, or implement fleet-completeness policy. Canonical status and capacity fields are passed through unchanged if already present.
  - There is no Hydro coupling: the Generation agent does not import `HydroResourcesAgent`, `HydroRecordSourcePort`, or `HydroRecord`, and does not construct generation records from Hydro output.
  - No generation provider, persistence, graph wiring, retry/fallback execution, ML, LLM, or generic ingestion-agent abstraction is added. No new dependency is added.
  - Weather, Hydro, and Generation are not generalized into a shared ingestion-agent base class, registry, or factory.
  - Canonical identity remains the existing `AgentName.GENERATION_AVAILABILITY` display value `Generation Availability Agent`.
- **Consequences:** The third concrete deterministic ingestion-agent boundary is proven without vendor coupling. A future infrastructure generation adapter may satisfy `GenerationAvailabilityRecordSourcePort`. Hydro/Generation composition remains future reviewed work. Partial fleet completeness must be defined explicitly later. Remaining agents continue to be added individually.

---

## ADR-043 — First concrete News Intelligence agent consumes canonical News records through an application-owned source port

- **Status:** Accepted
- **Context:** Chunks 30–32 established three concrete provider-neutral ingestion agents: thin application agents structurally satisfying `AgentPort`, consuming already-canonical records through application-owned source ports. News Intelligence is the next Phase 4 ingestion agent. Text and “intelligence” concepts make accidental LLM, embedding, scraper, and provider coupling particularly risky. Raw feeds, HTML, and vendor article objects must remain behind the ACL. The application must consume the already-published canonical `NewsEvent` only. Chunk 33 must not invent a new News domain schema (`NewsRecord`, `NewsArticle`, relevance, impact, URL, sentiment) and must not reconcile `AGENTS.md` narrative wording about future extractable relevance/entities with the existing typed `NewsEvent` contract.
- **Decision:**
  - The fourth concrete agent is News Intelligence Agent. It structurally satisfies `AgentPort[NewsIntelligenceRequest, NewsIntelligenceResult]` and does not inherit a base class.
  - Canonical domain type remains existing `NewsEvent` (`energy_trading.domain.models.observations`). Fields remain `event_id`, `timestamp`, `headline`, `summary`, optional `category`, and optional `severity`. Provider/source identity, URL, body text, sentiment, relevance, and impact are not canonical fields and are not added.
  - Application-owned source port is `NewsEventSourcePort` in `application/ports/news_events.py`. `fetch` is keyword-only and accepts only `horizon_start` / `horizon_end` because `NewsEvent` is temporal and not entity-scoped. It returns only already-canonical `NewsEvent` tuples.
  - Agent-specific request/result remain frozen application DTOs. `NewsIntelligenceRequest` carries only explicit `horizon_start` / `horizon_end`. `NewsIntelligenceResult` contains only `records: tuple[NewsEvent, ...]`.
  - Empty results are valid. Tuple order is preserved as returned by the future implementation. The port and agent do not sort, filter, deduplicate, scrape, parse HTML/RSS, summarize, classify, score, embed, vectorize, translate, fabricate missing events, or assume publication cadence.
  - The agent does not infer sentiment, relevance, market impact, urgency, credibility, or topic. Existing canonical headline, summary, category, and severity pass through unchanged.
  - No news provider, RSS/scraper, HTTP client, persistence, embeddings, Qdrant News indexing, graph wiring, retry/fallback execution, ML, or LLM is added. No new dependency is added. Existing document RAG/Qdrant ports are not repurposed.
  - Weather, Hydro, Generation, and News are not generalized into a shared ingestion-agent base class, registry, or factory.
  - Canonical identity remains the existing `AgentName.NEWS_INTELLIGENCE` display value `News Intelligence Agent`.
- **Consequences:** The fourth concrete ingestion-agent boundary is established without vendor or LLM coupling. A future infrastructure news adapter may satisfy `NewsEventSourcePort` only after ACL normalization to `NewsEvent`. Future LLM summarization, sentiment/relevance inference, or vector indexing requires separately reviewed ports and implementation. Remaining Phase 4 agents continue to be added individually.

---

## ADR-044 — First concrete Market Monitoring agent consumes canonical MarketPriceRecord values through an application-owned source port

- **Status:** Accepted
- **Context:** Chunks 30–33 established provider-neutral application boundaries for the other Phase 4 ingestion agents: thin application agents structurally satisfying `AgentPort`, consuming already-canonical records through application-owned source ports. Market Monitoring is the fifth ingestion agent. Canonical `MarketPriceRecord` already represents official/historical market observations, not forecasts. Market interval, currency, operator, and DAM product rules are intentionally not hardcoded. Forecasting belongs to DAM Price Forecast Agent. Market clearing belongs elsewhere. Raw operator reports and vendor schemas must remain behind the ACL.
- **Decision:**
  - The fifth concrete agent is Market Monitoring Agent. It structurally satisfies `AgentPort[MarketMonitoringRequest, MarketMonitoringResult]` and does not inherit a base class.
  - Canonical domain type remains existing `MarketPriceRecord` (`energy_trading.domain.models.observations`). Fields remain `market_id`, `timestamp`, `price` (`EnergyPrice`), and optional `volume_mwh`. Currency is explicit on `EnergyPrice`. Interval duration is not part of the contract. AMD is not implied. No market-status, tick, or DAM-price replacement schema is added.
  - Application-owned source port is `MarketPriceRecordSourcePort` in `application/ports/market_price_records.py`. `fetch` is keyword-only and accepts opaque `market_id` plus explicit `horizon_start` / `horizon_end`. It returns only already-canonical `MarketPriceRecord` tuples.
  - Agent-specific request/result remain frozen application DTOs. `MarketMonitoringRequest` carries only `market_id` plus an explicit horizon. `MarketMonitoringResult` contains only `records: tuple[MarketPriceRecord, ...]`.
  - Empty results are valid. Tuple order is preserved as returned by the future implementation. The port and agent do not sort, interpolate, aggregate, resolve duplicates, fill missing hours, infer cadence or interval duration, convert currency, default a currency, forecast prices, clear the market, infer market status, or fabricate missing prices.
  - Canonical `EnergyPrice` objects pass through unchanged, including explicit currency. Optional `volume_mwh` passes through unchanged; missing volume stays missing.
  - No market provider, operator SDK, HTTP client, CSV/Excel adapter, persistence, graph wiring, retry/fallback execution, ML, or LLM is added. No new dependency is added. `PriceForecastPoint` is not constructed.
  - Weather, Hydro, Generation, News, and Market are not generalized into a shared ingestion-agent base class, registry, or factory.
  - Canonical identity remains the existing `AgentName.MARKET_MONITORING` display value `Market Monitoring Agent`.
- **Consequences:** All five Phase 4 ingestion-agent application boundaries now have first concrete slices. Live source acquisition and ACL remain separate. Market Monitoring can later be wired to a verified official source without application-layer vendor coupling. Phase 2 parallel orchestration remains a separately reviewed future chunk. Remaining concrete agents continue to be added individually.

---

## ADR-045 — Parallel ingestion fan-out planning is typed and framework-neutral

- **Status:** Accepted
- **Context:** Chunks 30–34 published five concrete Phase 2 ingestion-agent request DTOs. Chunks 27–29 published `WorkflowState`, a no-op LangGraph skeleton, and a failure-policy decision hook. Letting a future executor derive agent-specific scope from `WorkflowState.portfolio_id`, or packing the five requests into a generic payload/registry, would collapse distinct request contracts into an untyped bag and couple planning to graph runtime. Fan-in/result semantics, retry/fallback execution, and degraded-mode policy are not yet defined and must not ride along with the first planning contract.
- **Decision:**
  - Application owns frozen `ParallelIngestionPlan`. It is an orchestration DTO, not a domain contract, not `WorkflowState`, and not a LangGraph type.
  - The plan contains exactly the five existing strongly typed request DTOs: `WeatherAndRenewableForecastRequest`, `HydroResourcesRequest`, `GenerationAvailabilityRequest`, `NewsIntelligenceRequest`, and `MarketMonitoringRequest`. Those classes are reused; they are not duplicated or shadowed.
  - There is no generic payload dictionary, `Any`, `Mapping`, agent registry, factory, or `(AgentName, request)` collection helper.
  - The plan preserves supplied request objects exactly. It does not derive `location_id`, `resource_id`, `asset_id`, or `market_id` from `portfolio_id`, and it does not invent a portfolio-to-source-scope mapping.
  - Horizons are not required to be equal. Chunk 35 does not invent cross-request horizon policy.
  - The plan does not execute agents. LangGraph remains `START → workflow_entry → END` and does not import or consume the plan.
  - Fan-in/result/outcome contracts are omitted. Failure-policy semantics remain unchanged. `WorkflowState` remains unchanged.
  - A future executor/join remains a separately reviewed chunk. This ADR does not define retry, fallback, degraded, or partial-success execution policy.
- **Consequences:** A later executor can fan out from five already-typed requests without reading `WorkflowState` as a payload bag. Join, retry/fallback execution, graph wiring, and Chief Orchestrator remain future work.

---

## ADR-046 — Successful parallel-ingestion fan-in is a typed application contract

- **Status:** Accepted
- **Context:** Chunk 35 published `ParallelIngestionPlan` with the five existing Phase 2 request DTOs. A later executor will need a typed place to hold successful results. Naming that object `ParallelIngestionResult` / `Outcome` / `Join`, or using `Optional` branches, unions, or exception fields, would imply that failure, degraded, and partial-completion semantics already exist. Those policies are not yet defined and must not ride along with the first success aggregate.
- **Decision:**
  - Application owns frozen `ParallelIngestionSuccess`. It is an orchestration DTO, not a domain contract, not `WorkflowState`, and not a LangGraph type.
  - The aggregate contains exactly the five existing strongly typed result DTOs: `WeatherAndRenewableForecastResult`, `HydroResourcesResult`, `GenerationAvailabilityResult`, `NewsIntelligenceResult`, and `MarketMonitoringResult`. Those classes are reused; they are not duplicated or shadowed.
  - Semantics are all-five-success only. There is no `None` branch placeholder, no generic status field, no `Optional` failure slot, no error envelope, and no degraded flag.
  - There is no generic result wrapper, registry, factory, or payload dictionary.
  - Supplied result objects are preserved exactly. Records are not merged, sorted, deduplicated, or completeness-checked. Cross-result horizons are not equalized. Nothing is derived from `WorkflowState`.
  - The aggregate does not execute agents. LangGraph remains `START → workflow_entry → END` and does not import or consume the plan or success aggregate.
  - `WorkflowState` remains unchanged. Failure-policy semantics remain unchanged.
  - A future executor and any failure/partial/degraded fan-in policy remain separately reviewed chunks. This ADR does not define those behaviors.
- **Consequences:** A later successful join can return one typed object without collapsing five result contracts into a generic bag. Partial-failure representation, retry/fallback execution, graph wiring, and Chief Orchestrator remain future work.

---

## ADR-047 — Parallel ingestion execution is application-owned behind a specific Protocol

- **Status:** Accepted
- **Context:** Chunks 35–36 published typed `ParallelIngestionPlan` and `ParallelIngestionSuccess`. A future runtime will need an application seam between those contracts. Encoding concurrency (`asyncio.gather` vs `TaskGroup`), retries, cancellation, or partial-failure unions on that first seam would freeze implementation policy before it is reviewed. A generic `ParallelIngestionExecutionPort[TPlan, TResult]` would also collapse the Phase 2 contract into an unconstrained payload.
- **Decision:**
  - Application owns non-generic `ParallelIngestionExecutionPort`, a `typing.Protocol` with exactly one public operation: `async execute(self, plan: ParallelIngestionPlan) -> ParallelIngestionSuccess`.
  - There is no ABC, registry, factory, or concrete production executor in this chunk.
  - The port does not encode sequential vs parallel execution, `asyncio.gather`, `TaskGroup`, retries, cancellation, timeout, fallback, degraded mode, or partial success.
  - LangGraph remains `START → workflow_entry → END` and does not import or inject the port. `WorkflowState` remains unchanged. `FailurePolicyPort` remains unconnected. `AgentPort` remains unchanged.
  - A future concrete implementation and any failure/partial/degraded fan-in policy remain separately reviewed chunks. This ADR does not pick an execution strategy.
- **Consequences:** A later executor can implement the already-specific plan-to-success boundary without a generic payload bag. Graph wiring, Chief Orchestrator, and concurrency choice remain future work.

---

## ADR-048 — Phase 2 ingestion execution uses application-layer structured concurrency

- **Status:** Accepted
- **Context:** Chunks 35–37 published `ParallelIngestionPlan`, `ParallelIngestionExecutionPort`, and `ParallelIngestionSuccess`. The five Phase 2 agents already exist as application-layer services. Encoding this first executable slice inside LangGraph, or attaching retry/fallback/degraded unions to the first implementation, would freeze orchestrator policy before it is reviewed. Sequential execution would also hide the intended Phase 2 independence of the five branches.
- **Decision:**
  - Application owns concrete `ConcurrentParallelIngestionExecutor`. It structurally implements the already-published `ParallelIngestionExecutionPort`. It is not a generic executor framework, registry, or factory.
  - Constructor dependencies are exactly the five existing application agents: `WeatherAndRenewableForecastAgent`, `HydroResourcesAgent`, `GenerationAvailabilityAgent`, `NewsIntelligenceAgent`, and `MarketMonitoringAgent`. Source adapters, `FailurePolicyPort`, LangGraph, Redis, persistence, and n8n are not injected.
  - `execute` launches all five `agent.run(plan.<branch>)` calls inside one `asyncio.TaskGroup` before waiting for completion. This ADR scopes `TaskGroup` to this executor; it is not a platform-wide concurrency standard.
  - `ParallelIngestionSuccess` is returned only when all five branches succeed. Result DTO objects are preserved. Records are not merged, sorted, or rewritten.
  - Branch exceptions follow native TaskGroup cancellation and exception-group propagation. This slice does not retry, fall back, degrade, convert errors to empty results, or invent a partial-success aggregate.
  - LangGraph remains `START → workflow_entry → END` and does not import or invoke the executor. `WorkflowState` remains unchanged. `FailurePolicyPort` remains unconnected.
  - Graph join, failure/degraded fan-in contracts, retry/fallback execution, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Callers can run the five current ingestion agents concurrently behind the existing port without a graph runtime. Orchestrator wiring and failure policy remain future work. A later chunk may replace or wrap this executor if reviewed concurrency or policy requirements differ.

---

## ADR-049 — Phase 2 workflow payloads remain outside WorkflowState behind a typed context port

- **Status:** Accepted
- **Context:** Chunks 35–38 published `ParallelIngestionPlan`, `ParallelIngestionExecutionPort`, `ConcurrentParallelIngestionExecutor`, and `ParallelIngestionSuccess`. A future LangGraph node will need to start from `WorkflowState.workflow_id`, obtain the already-prepared plan, call the execution port, and record the all-five-success aggregate. Expanding the published seven-field `WorkflowState` with Phase 2 request/result bags, or introducing a generic dict/payload envelope, would collapse typed contracts into graph state and freeze storage policy before it is reviewed. Redis, PostgreSQL, and LangGraph checkpoint choices are not yet authorized for this seam.
- **Decision:**
  - Application owns non-generic `ParallelIngestionWorkflowContextPort`, a `typing.Protocol` with exactly two public operations: `async resolve_plan(self, workflow_id) -> ParallelIngestionPlan` and `async record_success(self, workflow_id, success: ParallelIngestionSuccess) -> None`.
  - `workflow_id` reuses the published `WorkflowState.workflow_id` type. Chunk 39 does not invent a new workflow-identity type.
  - `WorkflowState` remains the seven-field control snapshot. Plan and success objects are not embedded on it.
  - There is no generic payload dictionary, `Any`, `Mapping`, callback, exception object, or storage-specific method name.
  - The protocol does not choose in-memory, Redis, PostgreSQL, filesystem, cache, or LangGraph checkpoint storage. There is no concrete production implementation in this chunk.
  - LangGraph remains `START → workflow_entry → END` and does not import or inject the context port. The executor, `FailurePolicyPort`, and `create_app()` remain unwired.
  - A future context implementation and any graph-node wiring remain separately reviewed chunks. This ADR does not define missing-plan behavior, retry, fallback, or degraded semantics.
- **Consequences:** A later graph node can use workflow identity plus this typed port instead of stuffing Phase 2 payloads into `WorkflowState`. Concrete context storage, LangGraph Phase 2 join, and Chief Orchestrator remain future work.

---

## ADR-050 — Phase 2 workflow execution is composed in a framework-neutral application step

- **Status:** Accepted
- **Context:** Chunks 35–39 published `ParallelIngestionPlan`, `ParallelIngestionExecutionPort`, `ConcurrentParallelIngestionExecutor`, `ParallelIngestionSuccess`, and `ParallelIngestionWorkflowContextPort`. Callers still had to sequence resolve → execute → record themselves. Putting that composition into LangGraph, or mutating `WorkflowState` phase/status as part of the first composition, would freeze graph topology and routing policy before they are reviewed.
- **Decision:**
  - Application owns concrete `ParallelIngestionWorkflowStep`. It is a small application service, not a LangGraph node, not a generic workflow-step framework, and not the Chief Orchestrator.
  - Constructor dependencies are exactly `ParallelIngestionWorkflowContextPort` and `ParallelIngestionExecutionPort`. The five ingestion agents, `ConcurrentParallelIngestionExecutor`, `FailurePolicyPort`, LangGraph, Redis, PostgreSQL, and API objects are not injected.
  - The only public operation is `async run(self, state: WorkflowState) -> WorkflowState`. Successful execution is exactly `resolve_plan(state.workflow_id)` → `execute(plan)` → `record_success(state.workflow_id, success)`.
  - The original `WorkflowState` object is returned unchanged by identity. Phase, status, diagnostics, and all other fields are not mutated. A replacement snapshot is not constructed.
  - Failures from resolve, execute, or record propagate naturally. Remaining operations do not run after an earlier failure. There is no retry, fallback, degraded continuation, diagnostics append, or `FailurePolicyPort` consultation.
  - LangGraph remains `START → workflow_entry → END` and does not import or invoke the step. Graph integration, phase/status transition, concrete context storage, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Application callers can run one typed Phase 2 workflow step without a graph runtime. Orchestrator wiring and control-state transitions remain future work.

---

## ADR-051 — LangGraph invokes Phase 2 through an injected workflow step

- **Status:** Accepted
- **Context:** Chunk 40 published framework-neutral `ParallelIngestionWorkflowStep`. The graph was still `START → workflow_entry → END` and invoked no Phase 2 work. Expanding `WorkflowState`, importing the executor or five agents into `graph.py`, or adding phase/status transitions in the first graph wiring would freeze storage and routing policy before they are reviewed.
- **Decision:**
  - `build_workflow_graph(*, parallel_ingestion_step: ParallelIngestionWorkflowStep)` requires the Phase 2 step through keyword-only dependency injection. The factory does not instantiate the step, a context implementation, `ConcurrentParallelIngestionExecutor`, or any ingestion agent.
  - Topology for this slice is `START → workflow_entry → parallel_ingestion → END`. `workflow_entry` remains an async no-op. `parallel_ingestion` awaits `parallel_ingestion_step.run(state)` and returns that `WorkflowState`.
  - LangGraph depends only on the framework-neutral step for Phase 2. Lower-level execution and context dependencies remain behind the step.
  - `WorkflowState` remains the published seven-field snapshot. The graph performs no phase/status mutation.
  - Failures from the step propagate from `ainvoke`. There is no retry, fallback, degraded continuation, diagnostics append, or `FailurePolicyPort` consultation.
  - Concrete context storage, API/composition wiring, Phase 2 join as phase-complete routing, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Callers who can construct `ParallelIngestionWorkflowStep` can run Phase 2 through LangGraph on the all-success path. Production still has no context implementation and no `create_app()` graph wiring.

---

## ADR-052 — Successful Phase 2 control-state transition stays outside WorkflowState and LangGraph

- **Status:** Accepted
- **Context:** Chunks 40–41 published `ParallelIngestionWorkflowStep` and wired it into LangGraph as `START → workflow_entry → parallel_ingestion → END`. The step still returns the original `WorkflowState` unchanged. Putting `advance()` methods on the snapshot DTO would mix transition policy into a frozen identity record. Putting the first phase movement inside `graph.py` would freeze routing and graph topology before they are reviewed. A generic workflow-transition framework, registry, or state-machine library would over-abstract one Phase-2-specific replacement.
- **Decision:**
  - Application owns `advance_after_parallel_ingestion(state: WorkflowState) -> WorkflowState` in `parallel_ingestion_transition.py`. It is one Phase-2-specific function, not a method on `WorkflowState`, not a Protocol, not a factory, and not a generic state machine.
  - The function is valid only when `state.phase is WorkflowPhase.INGESTION` and `state.status is WorkflowStatus.RUNNING`. Any other phase or status fails closed as existing `InvalidRequestError` with a stable sanitized message that does not include workflow identity, correlation ID, diagnostics, or exception internals.
  - A valid call returns a **new** frozen `WorkflowState` with `phase = WorkflowPhase.FORECASTING` and `status = WorkflowStatus.RUNNING`. Replacement uses `dataclasses.replace`. The input object is not mutated. `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, and `diagnostics` are preserved exactly. Diagnostics are neither appended nor cleared. No Phase 3 payload is derived.
  - `WorkflowState` remains the published seven-field snapshot and gains no `advance()` / `transition()` helpers. `WorkflowPhase` and `WorkflowStatus` members are unchanged.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → END`. `ParallelIngestionWorkflowStep` still returns the original state. Graph wiring of this transition, Phase 3 execution, general status lifecycle (pending/succeeded/failed), retry/fallback, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Application callers can apply the successful Phase 2 control-state transition without a graph runtime. Production still has no LangGraph invocation of the transition and no Phase 3 routing.

---

## ADR-053 — LangGraph applies the published Phase 2 success transition in a thin node

- **Status:** Accepted
- **Context:** Chunk 42 published `advance_after_parallel_ingestion` outside `WorkflowState` and outside LangGraph. Chunk 41 still ended after `parallel_ingestion`. Inlining the replacement in `graph.py`, injecting the transition as a new factory dependency, or adding a Phase 3 forecasting node would mix policy, ports, and later routing into one slice.
- **Decision:**
  - Topology is `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`.
  - `parallel_ingestion_success_transition` is a thin async node whose only application behavior is `advance_after_parallel_ingestion(state)` and return of that `WorkflowState`. It does not reimplement preconditions, `dataclasses.replace`, or phase/status assignment.
  - `build_workflow_graph(*, parallel_ingestion_step: ParallelIngestionWorkflowStep)` is unchanged as a factory signature. The transition is pure application policy, not an injected port.
  - The workflow step still sees the original `ingestion`/`running` snapshot. The transition runs only after that step returns successfully. A successful graph path ends at `forecasting`/`running` and does not execute Phase 3.
  - If `ParallelIngestionWorkflowStep.run` raises, the transition node does not run. The exception propagates without retry, fallback, catch, or status mutation. An invalid state reaching the transition still raises the published `InvalidRequestError`.
  - Conditional edges, five-phase routing, retry/degraded fan-in, checkpointer/store, Chief Orchestrator, and API/composition wiring remain separately reviewed chunks.
- **Consequences:** Callers who can construct `ParallelIngestionWorkflowStep` can run the all-success Phase 2 path through LangGraph and receive a `forecasting`/`running` snapshot. Production still has no concrete context implementation and no Phase 3 agents.

---

## ADR-054 — Process-local in-memory workflow context is local/dev reference infrastructure

- **Status:** Accepted
- **Context:** Chunk 39 published `ParallelIngestionWorkflowContextPort` without choosing storage. Fixture-driven workflow execution and offline orchestration tests need a deterministic adapter before Redis or PostgreSQL is reviewed. Putting that adapter in application would mix a storage choice into the port owner. Wiring it into LangGraph or `create_app()` would freeze composition before a production store is chosen.
- **Decision:**
  - Infrastructure owns `InMemoryParallelIngestionWorkflowContext` in `infrastructure/orchestration/parallel_ingestion_context.py`. It structurally implements the published port and does not inherit it, an ABC, or a generic repository/UoW.
  - The constructor accepts `plans: Mapping[str, ParallelIngestionPlan]`, copies that mapping, and keeps the supplied plan objects by identity. Plans are not derived from `portfolio_id`, delivery date, environment, or providers.
  - `resolve_plan` returns the stored plan for a known workflow ID. An unknown identity fails closed as existing `ResourceNotFoundError` with a stable sanitized message that does not echo workflow identity or plan contents. No default plan is invented.
  - `record_success` stores the first `ParallelIngestionSuccess` for a workflow ID. Equal retries, compared by value, are idempotent no-ops and retain the originally stored object. A different success for the same identity is existing `ConflictError` with a stable sanitized message. There is no last-write-win and no merge.
  - An infrastructure-local `asyncio.Lock` serializes check-and-write inside one process. This is not threading, multiprocessing, Redis locking, or database CAS. There is no durability or cross-process guarantee.
  - Public operations remain only `resolve_plan` and `record_success`. Redis, PostgreSQL, CachePort, filesystem, graph wiring, and API/composition wiring remain separately reviewed chunks.
- **Consequences:** Local/dev and offline tests can resolve prepared plans and record all-five-success output without a database. Production still has no durable workflow-context implementation and no Chief Orchestrator composition root.

---

## ADR-055 — Terminal Phase 2 failure control-state transition stays outside WorkflowState and LangGraph

- **Status:** Accepted
- **Context:** Chunk 42 published the successful Phase 2 replacement `ingestion`/`running` → `forecasting`/`running`. Chunk 43 wired that success path into LangGraph. Chunk 29 still owns only a decision hook (`FailureAction.FAIL`); nothing yet records a terminal failed snapshot. Putting `fail()` methods on `WorkflowState` would mix transition policy into a frozen identity record. Catching graph exceptions, consulting `FailurePolicyPort`, or mapping runtime errors into `AdapterDiagnostic` values would freeze routing, policy execution, and diagnostic authorship before those concerns are reviewed. A generic workflow-transition framework, registry, or state-machine library would collapse two Phase-2-specific policies into an over-abstracted engine.
- **Decision:**
  - Application owns `fail_parallel_ingestion(state: WorkflowState) -> WorkflowState` in `parallel_ingestion_failure_transition.py`. It is one Phase-2-specific function, not a method on `WorkflowState`, not a Protocol, not a factory, and not a generic state machine. It stays separate from `advance_after_parallel_ingestion`.
  - The function is valid only when `state.phase is WorkflowPhase.INGESTION` and `state.status is WorkflowStatus.RUNNING`. Any other phase or status fails closed as existing `InvalidRequestError` with a stable sanitized message that does not include workflow identity, correlation ID, diagnostics, or exception internals. A previously failed snapshot cannot be failed again through this function.
  - A valid call returns a **new** frozen `WorkflowState` with `phase = WorkflowPhase.INGESTION` and `status = WorkflowStatus.FAILED`. Phase remains ingestion because this is a terminal outcome of the current Phase 2 attempt, not a progression into forecasting. Replacement uses `dataclasses.replace`. The input object is not mutated. `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, and `diagnostics` are preserved exactly.
  - Diagnostics remain untouched because converting runtime failures into canonical diagnostics is a separate orchestration concern and has not been specified. The function does not accept an exception or error argument.
  - `FailurePolicyPort` remains a decision hook only. A future execution layer may call this transition after deciding `FailureAction.FAIL`; Chunk 45 does not integrate that hook, execute retries or fallbacks, or continue into Phase 3.
  - `WorkflowState` remains the published seven-field snapshot and gains no `fail()` / `mark_failed()` / `transition()` helpers. `WorkflowPhase` and `WorkflowStatus` members are unchanged.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`. If `ParallelIngestionWorkflowStep` raises, the exception still propagates without catch, failure node, or status mutation. Graph wiring of this transition, exception mapping, retry/fallback execution, degraded fan-in, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Application callers can apply a terminal Phase 2 failure snapshot without a graph runtime. Production still has no LangGraph failure handling, no retry/fallback execution, and no complete failure-handling workflow.

---

## ADR-056 — Phase 2 failure-policy decision stays separate from context construction and action execution

- **Status:** Accepted
- **Context:** Chunk 29 published `FailureAction`, `FailurePolicyContext`, and `FailurePolicyPort.decide`. Chunk 45 published `fail_parallel_ingestion` as a terminal control-state replacement. Nothing yet composed those seams for Phase 2. Folding exception inspection, policy decision, and action execution into one service would freeze three independently reviewable concerns: how a runtime failure becomes a sanitized context, which action the policy chooses, and whether that action retries, falls back, or applies `fail_parallel_ingestion`. Wiring that composition into LangGraph now would also freeze catch/conditional routing before those nodes are specified. A general failure engine, registry, or concrete policy would over-abstract a Phase-2-specific decision boundary.
- **Decision:**
  - Application owns `ParallelIngestionFailureDecisionService` in `parallel_ingestion_failure_decision.py`. It is a concrete application service, not a Protocol, not an ABC, not a factory, and not a concrete `FailurePolicyPort` implementation.
  - The only constructor dependency is the published `FailurePolicyPort`. There is no concrete failure policy in this chunk. Tests use structural fakes that do not inherit the Protocol.
  - The only public operation is `async decide(self, context: FailurePolicyContext) -> FailureAction`. That name matches the published port operation. The caller must supply an already-valid published context object. The service does not accept `Exception`, `BaseException`, error strings, or `WorkflowState` for derivation, and it does not construct `FailurePolicyContext`.
  - `decide` awaits `FailurePolicyPort.decide(context)` exactly once and returns the produced `FailureAction` unchanged. `RETRY`, `FALLBACK`, and `FAIL` all pass through without branching, remapping, retry counters, delays, fallback targets, or a call to `fail_parallel_ingestion`.
  - If the injected policy raises an existing application exception, that exception propagates unchanged. The service does not catch, translate, retry, or return a default action. No new exception class is introduced.
  - `fail_parallel_ingestion` remains a separate Chunk 45 operation. A future action-execution chunk may apply it only after this service returns `FailureAction.FAIL`.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`. This service is not imported or called by `graph.py`, `parallel_ingestion_workflow.py`, or the terminal-failure transition. Runtime Phase 2 exceptions still propagate. Exception-to-context mapping, action execution, retry/fallback, degraded fan-in, concrete policy, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Application callers can obtain a Phase 2 failure-policy decision from a prepared context without executing that decision. Production still has no exception-to-context mapping, no action execution, no LangGraph failure routing, and no concrete policy.

---

## ADR-057 — Phase 2 failure-policy context construction stays separate from exception capture and policy decision

- **Status:** Accepted
- **Context:** Chunk 29 published `FailurePolicyContext` as a frozen sanitized DTO. Chunk 46 published `ParallelIngestionFailureDecisionService`, which requires an already-constructed context. Folding raw exception inspection, agent-identity guessing, `WorkflowState` extraction, and policy decision into one mapper would freeze independently reviewable concerns: how a runtime failure becomes sanitized typed facts, how those facts become `FailurePolicyContext`, and which `FailureAction` the policy chooses. Parallel Phase 2 fan-out also has no verified rule for which of the five agents failed; inventing `"parallel_ingestion"` or defaulting to Chief Orchestrator would fabricate identity. Graph exception capture remains unspecified.
- **Decision:**
  - Application owns `build_parallel_ingestion_failure_policy_context` in `parallel_ingestion_failure_context.py`. It is one synchronous Phase-2-specific function, not a service class, Protocol, factory, registry, or generic mapper.
  - Keyword-only parameters are a one-for-one source for the published `FailurePolicyContext` fields: `phase: WorkflowPhase`, `error_code: str`, `attempt_number: int`, and `agent_name: AgentName | None = None`. The published optional default for `agent_name` is preserved; omitting it yields `None` rather than a fabricated identity.
  - The function calls the published `FailurePolicyContext(...)` constructor once and returns that object. Existing `__post_init__` validation runs unchanged. The builder does not duplicate strip/type/range checks, increment attempt counters, or infer `FailureAction`.
  - The function does not accept `Exception`, `BaseException`, traceback, `ExceptionGroup`, or raw messages. It does not inspect exception class, `repr`, cause chains, or stack traces. The caller supplies the already-sanitized `error_code`.
  - The function does not accept `WorkflowState`. Control facts required by the published context are passed explicitly. Parallel-ingestion failing-branch identification remains a separately reviewed concern.
  - `FailureAction`, `FailurePolicyContext`, and `FailurePolicyPort` remain unchanged. Chunk 46 still decides; Chunk 45 still owns the terminal transition. This function does not call either.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`. Exception capture, graph wiring, action execution, retry/fallback, degraded fan-in, concrete policy, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Application callers can construct a published Phase 2 failure-policy context from typed facts without inspecting exceptions or executing policy. Production still has no graph failure capture, no exception-to-facts mapping, and no action execution.

---

## ADR-058 — Terminal Phase 2 FAIL action execution stays separate from decision and graph routing

- **Status:** Accepted
- **Context:** Chunk 29 published `FailureAction` as a closed decision set. Chunk 45 published `fail_parallel_ingestion` as the terminal control-state replacement. Chunk 46 published `ParallelIngestionFailureDecisionService`, which returns an already-decided `FailureAction` without executing it. Chunk 47 published context construction from sanitized facts. Folding action execution into the decision service, the context builder, or LangGraph would freeze independently reviewable concerns: which action the policy chooses, how that action is applied, and when graph catch/conditional routing exists. Silently treating `RETRY` or `FALLBACK` as a no-op would hide missing mechanics. Duplicating `fail_parallel_ingestion` inside an executor would split terminal-transition ownership.
- **Decision:**
  - Application owns `execute_parallel_ingestion_failure_action(*, state: WorkflowState, action: FailureAction) -> WorkflowState` in `parallel_ingestion_failure_action.py`. It is one synchronous Phase-2-specific function, not a service class, Protocol, registry, command bus, handler hierarchy, or generic action executor.
  - The function receives an already-decided `FailureAction`. It does not accept `FailurePolicyContext`, does not inject `FailurePolicyPort`, does not call `ParallelIngestionFailureDecisionService` or `build_parallel_ingestion_failure_policy_context`, and does not inspect `error_code`, `attempt_number`, `agent_name`, exceptions, or diagnostics.
  - `FailureAction.FAIL` returns `fail_parallel_ingestion(state)` unchanged. Chunk 45 remains the owner of phase/status preconditions, `dataclasses.replace`, identity/diagnostic preservation, and the sanitized invalid-state `InvalidRequestError`. This slice does not reimplement that transition.
  - `FailureAction.RETRY` and `FailureAction.FALLBACK` fail closed as existing `InvalidRequestError` with stable sanitized messages (`Parallel-ingestion retry action is not implemented.` / `Parallel-ingestion fallback action is not implemented.`). They do not retry, sleep, increment attempts, invoke another agent, return the input state, mark the workflow failed, or degrade.
  - Every currently published `FailureAction` member is handled explicitly. There is no silent default that returns success or original state. An unreachable assertion may exist only as a typing exhaustiveness guard.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`. This function is not imported or called by `graph.py`, `parallel_ingestion_workflow.py`, the decision service, the context builder, or `fail_parallel_ingestion`. Runtime Phase 2 exceptions still propagate. Retry/fallback execution, graph failure routing, exception capture, and Chief Orchestrator remain separately reviewed chunks.
- **Consequences:** Application callers can apply a terminal Phase 2 `FAIL` decision without a graph runtime. Production still has no retry/fallback mechanics, no LangGraph failure routing, and no complete failure-handling workflow.

---

## ADR-059 — Prepared Phase 2 failure handling is composed before runtime exception routing

- **Status:** Accepted
- **Context:** Chunk 46 published `ParallelIngestionFailureDecisionService`, which returns an already-decided `FailureAction` without executing it. Chunk 47 published context construction from already-sanitized typed facts. Chunk 48 published `execute_parallel_ingestion_failure_action`, which applies terminal `FAIL` and rejects `RETRY` / `FALLBACK` as not implemented. Folding those steps into LangGraph, into exception capture, or into a generic orchestrator would freeze independently reviewable concerns: how sanitized facts become context, which action the policy chooses, how that action is applied, and when graph catch/conditional routing exists. Duplicating `FailureAction` branching or `fail_parallel_ingestion` inside a composition service would split ownership already assigned to Chunks 45 and 48.
- **Decision:**
  - Application owns `ParallelIngestionFailureHandlingService` in `parallel_ingestion_failure_handling.py`. It is one concrete Phase-2-specific service, not a Protocol, ABC, registry, factory, generic handler, or workflow framework.
  - Constructor injects exactly the published `ParallelIngestionFailureDecisionService`. Public operation is keyword-only `async handle(*, state: WorkflowState, context: FailurePolicyContext) -> WorkflowState`.
  - The caller supplies an already-built sanitized `FailurePolicyContext`. This service does not construct context, does not inspect exceptions, and does not invent an agent identity.
  - `handle` awaits `decide(context)` exactly once, then passes the returned `FailureAction` and the supplied `WorkflowState` to `execute_parallel_ingestion_failure_action`. Decision remains owned by `ParallelIngestionFailureDecisionService`. Action semantics remain owned by `execute_parallel_ingestion_failure_action`. Terminal state mutation remains owned by `fail_parallel_ingestion`.
  - The composition service adds no `FailureAction` branching, no retry/fallback loops, no diagnostics mutation, and no exception translation. Policy exceptions and published executor errors propagate unchanged.
  - Raw runtime failure interpretation remains deferred. LangGraph failure routing remains deferred. Retry/fallback execution remains deferred. This slice does not claim failure handling is complete.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`. This service is not imported or called by `graph.py`. Runtime Phase 2 exceptions still propagate.
- **Consequences:** Application callers can compose an already-prepared Phase 2 failure path without a graph runtime. Production still has no exception capture, no sanitized-facts derivation from raw failures, no retry/fallback mechanics, no LangGraph failure routing, and no complete failure-handling workflow.

---

## ADR-060 — Phase 2 agent failures are attributed before TaskGroup aggregation

- **Status:** Accepted
- **Context:** `ConcurrentParallelIngestionExecutor` runs the five Phase 2 agents concurrently through `asyncio.TaskGroup`. Native TaskGroup propagation yields an `ExceptionGroup` whose leaves no longer identify which agent owned the failed task. Downstream policy context needs a canonical `AgentName`, but that identity is only known at the executor boundary. Interpreting the `ExceptionGroup`, mapping error codes, or wiring LangGraph catch/conditional edges in the same slice would freeze independently reviewable concerns.
- **Decision:**
  - Application owns `ParallelIngestionAgentFailure` in `parallel_ingestion_agent_failure.py`. It is one Phase-2-specific exception class, not a generic orchestration-failure hierarchy, DTO, or `WorkflowState` field.
  - Constructor input is exactly canonical `AgentName`. The outward message is a stable sanitized sentence that identifies that agent and does not include original exception text, repr, stack, vendor payload, or request/result contents.
  - The original Python failure is retained only through `raise ParallelIngestionAgentFailure(agent_name) from exc`. There is no custom public exception-payload field.
  - Each of the five executor tasks awaits one agent `run(...)` through an internal helper. Ordinary `Exception` failures are attributed. `asyncio.CancelledError` is a `BaseException` and is not wrapped, so sibling TaskGroup cancellation is not classified as agent failure.
  - `ParallelIngestionExecutionPort.execute` remains an all-success contract returning `ParallelIngestionSuccess`. Failure still propagates. This slice does not flatten or interpret `ExceptionGroup`, does not derive `error_code`, does not construct `FailurePolicyContext`, and does not invoke Chunk 46–49 policy/handling surfaces.
  - LangGraph remains `START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END`. Runtime Phase 2 exceptions still propagate from the graph.
- **Consequences:** Callers can recover which Phase 2 agent failed from an attributed leaf while TaskGroup aggregation remains native. Production still has no ExceptionGroup interpretation, no error-code mapping, no policy routing, no LangGraph failure catching, and no complete failure-handling workflow.

---

## ADR-061 — Attributed Phase 2 failures are extracted before classification

- **Status:** Accepted
- **Context:** Chunk 50 attributes ordinary Phase 2 agent failures as `ParallelIngestionAgentFailure` before `asyncio.TaskGroup` aggregates them. Native aggregation yields a possibly nested `ExceptionGroup` / `BaseExceptionGroup`. Folding leaf extraction together with error-code classification, primary-failure selection, attempt tracking, or LangGraph catch/conditional routing would freeze independently reviewable concerns. TaskGroup aggregation and failure classification are separate.
- **Decision:**
  - Application owns `extract_parallel_ingestion_agent_failures(failure: BaseExceptionGroup) -> tuple[ParallelIngestionAgentFailure, ...]` in `parallel_ingestion_exception_group.py`. It is one synchronous Phase-2-specific function, not a DTO, service class, Protocol, visitor, registry, or generic exception framework.
  - Chunk 50 remains the owner of task→agent attribution. Chunk 51 owns only deterministic extraction of already-attributed leaves from an already-created exception group.
  - Traversal is recursive over nested groups, depth-first and left-to-right, preserving native leaf encounter order. Exact original `ParallelIngestionAgentFailure` objects are returned. `__cause__` is not inspected or rewritten.
  - Multiple real failures are preserved. Two attributed leaves with the same `AgentName` are not collapsed, grouped, or sorted.
  - Any non-group leaf that is not `ParallelIngestionAgentFailure` fails closed as existing `InvalidRequestError` with a stable sanitized message. Unattributed leaves are not skipped and do not produce a partial tuple. A cancellation leaf supplied directly is unattributed; this does not redefine native TaskGroup sibling-cancellation behavior.
  - The function does not call `.split()`, `.subgroup()`, or `.derive()`, and does not rebuild exception groups.
  - Exception→`error_code` mapping, selection among multiple failures, attempt tracking, `FailurePolicyContext` construction, policy decision, action execution, diagnostics mutation, and LangGraph routing remain deferred.
- **Consequences:** Callers can recover the attributed Phase 2 leaves from a nested exception group without classifying them. Production still has no error-code mapping, no multi-failure selection policy, no retry/fallback mechanics, no LangGraph failure routing, and no complete failure-handling workflow.

---

## ADR-062 — Phase 2 failure classification produces sanitized facts before policy selection

- **Status:** Accepted
- **Context:** Chunk 50 attributes ordinary Phase 2 agent failures as `ParallelIngestionAgentFailure` with canonical `AgentName` before TaskGroup aggregation. Chunk 51 extracts those already-attributed leaves from a possibly nested exception group. Downstream `FailurePolicyContext` requires a stable sanitized `error_code` plus that agent identity, but exception text, class names, and tracebacks must never become policy facts. Folding one-leaf classification together with multi-failure selection, attempt tracking, `FailurePolicyContext` construction, or LangGraph catch/conditional routing would freeze independently reviewable concerns.
- **Decision:**
  - Application owns frozen `ParallelIngestionFailureFact` and synchronous `classify_parallel_ingestion_agent_failure(failure: ParallelIngestionAgentFailure) -> ParallelIngestionFailureFact` in `parallel_ingestion_failure_fact.py`. This is one Phase-2-specific DTO plus one classifier, not a generic exception framework, registry, factory, or policy service.
  - Chunk 50 remains the owner of task→agent attribution. Chunk 51 remains the owner of ExceptionGroup attributed-leaf extraction. Chunk 52 owns only sanitized classification of exactly one already-extracted leaf.
  - The fact fields are exactly canonical `AgentName` and a stable `error_code`. There is no exception object, message, traceback, attempt number, workflow state, diagnostic, retryable flag, severity, timestamp, or provider/vendor field.
  - When `failure.__cause__` is an `ApplicationError`, the published application error `code` is reused unchanged. There is no second mapping table for existing application errors.
  - Non-application causes and a missing `__cause__` collapse to one stable sanitized code: `parallel_ingestion_unexpected_failure`. Codes are never derived from Python exception class names, module names, messages, repr, traceback, or vendor type names.
  - The classifier inspects only `failure.__cause__`. It does not mutate the attribution wrapper or the chained cause. Exception text never appears on the fact.
  - Multi-failure selection, attempt tracking, `FailurePolicyContext` construction, policy decision, action execution, diagnostics mutation, and LangGraph routing remain deferred.
- **Consequences:** Callers can turn one attributed Phase 2 leaf into a sanitized `AgentName` + `error_code` fact without selecting among failures or invoking policy. Production still has no multi-failure selection policy, no attempt tracking, no exception-capture composition into `FailurePolicyContext`, no retry/fallback mechanics, no LangGraph failure routing, and no complete failure-handling workflow.

---

## ADR-063 — Tuple-level Phase 2 failure classification is a pure composition over one-leaf facts

- **Status:** Accepted
- **Context:** Chunk 50 attributes ordinary Phase 2 agent failures as `ParallelIngestionAgentFailure`. Chunk 51 extracts those already-attributed leaves from a possibly nested exception group. Chunk 52 classifies exactly one extracted leaf into sanitized `ParallelIngestionFailureFact`. Downstream multi-failure policy, if later approved, needs a sanitized fact tuple rather than raw exceptions. Folding tuple composition together with primary-failure selection, ranking, aggregation, attempt tracking, `FailurePolicyContext` construction, or LangGraph catch/conditional routing would freeze independently reviewable concerns.
- **Decision:**
  - Application owns synchronous `classify_parallel_ingestion_agent_failures(failures: tuple[ParallelIngestionAgentFailure, ...]) -> tuple[ParallelIngestionFailureFact, ...]` in `parallel_ingestion_failure_classification.py`. This is one Phase-2-specific composition helper, not a policy service, registry, factory, or generic exception framework.
  - Chunk 50 remains the owner of task→agent attribution. Chunk 51 remains the owner of ExceptionGroup attributed-leaf extraction. Chunk 52 remains the owner of one-leaf error-code classification. Chunk 53 owns only tuple-level composition of already-extracted attributed failures.
  - Each input element is classified by delegating to the existing `classify_parallel_ingestion_agent_failure`. Encounter order, cardinality, and duplicate agent identities are preserved. There is no sorting, deduplication, grouping, ranking, or aggregation.
  - An empty input tuple is valid and returns an empty output tuple. No failure is fabricated.
  - The composer does not inspect `__cause__`, exception messages, class names, or tracebacks, and does not maintain a second error-code mapping.
  - Primary-failure selection, multi-failure policy, attempt tracking, `FailurePolicyContext` construction, policy decision, action execution, diagnostics mutation, and LangGraph routing remain deferred. A later explicitly reviewed multi-failure policy may operate on this sanitized tuple boundary; this ADR does not invent that policy.
- **Consequences:** Callers can turn an attributed Phase 2 failure tuple into a sanitized fact tuple without selecting among failures or invoking policy. Production still has no multi-failure selection policy, no attempt tracking, no exception-capture composition into `FailurePolicyContext`, no retry/fallback mechanics, no LangGraph failure routing, and no complete failure-handling workflow.

---

## ADR-064 — Phase 2 multi-failure resolution uses an explicit selection boundary

- **Status:** Accepted
- **Context:** `asyncio.TaskGroup` can produce multiple simultaneous sanitized Phase 2 failure facts. Existing `FailurePolicyContext` carries one `error_code` and one optional agent identity. Embedding a winner rule into classification, context construction, exception handling, or LangGraph would couple independently reviewable concerns.
- **Decision:**
  - Application owns a Phase-2-specific, LangGraph-free, non-generic Protocol `ParallelIngestionFailureSelectionPort` in `parallel_ingestion_failure_selection.py`.
  - The only public operation is synchronous `select(facts: tuple[ParallelIngestionFailureFact, ...]) -> ParallelIngestionFailureFact`.
  - The port accepts already-sanitized `ParallelIngestionFailureFact` values only and resolves them to exactly one fact before a single-failure `FailurePolicyContext` can later be built.
  - Chunk 54 introduces no concrete implementation, no ABC, no registry, no factory, and no empty-tuple production default.
  - No first-element, last-element, agent-order, error-code, retryability, severity, frequency, majority, or aggregation winner rule is approved. Concrete selection semantics require separate architectural review.
- **Consequences:** Runtime composition gains a stable seam. Tests can use structural fakes without inheriting a production base. Production cannot silently choose among simultaneous failures until a later concrete-policy chunk. Attempt tracking, `FailurePolicyContext` runtime construction, and LangGraph failure routing remain separate deferred concerns.

---

## ADR-065 — Phase 2 attempt number is read through an explicit application boundary

- **Status:** Accepted
- **Context:** Existing `FailurePolicyContext` requires a 1-based `attempt_number`, but current runtime orchestration has no approved source for it. Attempt storage and retry mechanics must not leak into `WorkflowState`, failure classification, failure selection, context construction, or LangGraph nodes.
- **Decision:**
  - Application owns a Phase-2-specific, LangGraph-free, non-generic Protocol `ParallelIngestionAttemptNumberPort` in `parallel_ingestion_attempt_number.py`.
  - The only public operation is async `get_attempt_number(self, workflow_id: str) -> int`.
  - The port accepts only workflow identity and returns the current 1-based parallel-ingestion execution attempt. It is read-only, implementation-free, and storage-neutral.
  - Chunk 55 introduces no concrete implementation, no ABC, no registry, no factory, and no increment/reset/set/record write API.
  - Chunk 55 defines no mutation semantics, concurrency policy, maximum attempts, or durable backend. Concrete tracking requires separate architectural review.
- **Consequences:** Future runtime composition has an explicit seam for the attempt number. Later infrastructure may read from an appropriate store without changing application consumers. How attempts are initialized, when increment occurs, concurrency, reset, retry ownership, and durable implementation remain deferred.

---

## ADR-066 — Phase 2 failure-policy context assembly is a dedicated application composition

- **Status:** Accepted
- **Context:** Runtime failure preparation now has a sanitized fact tuple, an explicit selection boundary, an explicit attempt-number boundary, and an existing context builder. Without a dedicated composition service, future LangGraph code could improperly own selection, attempt lookup, and context construction.
- **Decision:**
  - Application owns Phase-2-specific, LangGraph-free `ParallelIngestionFailureContextResolutionService` in `parallel_ingestion_failure_context_resolution.py`.
  - Constructor injects exactly `ParallelIngestionFailureSelectionPort` and `ParallelIngestionAttemptNumberPort`.
  - The only public operation is keyword-only `async resolve(*, workflow_id: str, phase: WorkflowPhase, facts: tuple[ParallelIngestionFailureFact, ...]) -> FailurePolicyContext`.
  - The service delegates selection once, awaits attempt lookup once, delegates to existing `build_parallel_ingestion_failure_policy_context`, and returns `FailurePolicyContext`.
  - It does not implement selection, attempt tracking, failure-policy decision, action execution, exception inspection, or LangGraph coupling.
- **Consequences:** Future graph/runtime composition can remain thin. Concrete selector and attempt-number implementations remain independently swappable and independently reviewable. Runtime wiring remains a later chunk.

---

## ADR-067 — Phase 2 selection proceeds only when one sanitized failure is unambiguous

- **Status:** Accepted
- **Context:** Concurrent Phase 2 can yield zero, one, or multiple sanitized failure facts. The system has no approved business rule for choosing among simultaneous failures. Allowing first/last/native TaskGroup order to determine policy context would introduce accidental semantics.
- **Decision:**
  - Application owns LangGraph-free `StrictSingleParallelIngestionFailureSelector` in `parallel_ingestion_strict_single_failure_selector.py`.
  - The class satisfies existing `ParallelIngestionFailureSelectionPort` structurally and does not inherit the Protocol.
  - Exactly one sanitized fact is returned as the same instance. Zero facts fail closed. Multiple facts fail closed.
  - Empty and multi-fact inputs raise the same sanitized `InvalidRequestError`.
  - There is no ranking, deduplication, aggregation, first/last winner, agent/error/severity priority, or synthetic combined error.
- **Consequences:** The prepared failure pipeline can proceed for unambiguous single-agent failure cases. Multiple simultaneous failures remain unsupported and explicit. A future multi-failure policy requires separate architectural review and is not defined here. Attempt tracking and LangGraph failure routing remain later work.

---

## ADR-068 — The no-retry Phase 2 runtime resolves the initial attempt as one

- **Status:** Accepted
- **Context:** `FailurePolicyContext` requires an attempt number. The application now has an attempt-number port, but runtime retry execution and attempt tracking do not exist. Introducing mutable or persistent tracking before retries exist would design unsupported semantics.
- **Decision:**
  - Application owns LangGraph-free `InitialParallelIngestionAttemptNumberSource` in `parallel_ingestion_initial_attempt_number_source.py`.
  - The class satisfies existing `ParallelIngestionAttemptNumberPort` structurally and does not inherit the Protocol.
  - The method remains async `get_attempt_number(self, workflow_id: str) -> int`.
  - The source is stateless and returns exactly `1` for every workflow identity.
  - There is no increment, reset, persistence, per-workflow map, or retry ownership.
- **Consequences:** The existing single-failure application pipeline can construct a real `FailurePolicyContext` using concrete selection and concrete initial-attempt resolution. This source is intentionally insufficient for future retry execution. Retry-capable attempt tracking requires separate architectural review.

---

## ADR-069 — Phase 2 exception-group interpretation is composed inside application before runtime routing

- **Status:** Accepted
- **Context:** The application now has individually reviewed stages for attributed-leaf extraction, sanitized failure classification, and failure-context resolution. Future LangGraph runtime code should not duplicate or own these interpretation steps.
- **Decision:**
  - Application owns LangGraph-free `ParallelIngestionFailureContextPreparationService` in `parallel_ingestion_failure_context_preparation.py`.
  - Constructor injects an already-constructed `ParallelIngestionFailureContextResolutionService`.
  - Keyword-only `async prepare(*, workflow_id, phase, failure_group) -> FailurePolicyContext` accepts workflow identity, `WorkflowPhase`, and `BaseExceptionGroup`.
  - The service delegates extraction, tuple-level classification, and context resolution in that order.
  - It does not invoke failure policy, execute a failure action, or mutate `WorkflowState`.
- **Consequences:** Future runtime/LangGraph failure routing can call one application-level entry point. Exception interpretation remains application-owned and testable independently of LangGraph. Multi-failure selection, retries, and graph wiring remain separate reviewed concerns.

---

## ADR-070 — The current no-retry Phase 2 failure policy always terminates

- **Status:** Accepted
- **Context:** The application can now prepare a real `FailurePolicyContext`. However, retry execution does not exist, fallback execution does not exist, retry-capable attempt tracking does not exist, and retryability semantics are not approved. A concrete policy is required before runtime failure handling can be composed.
- **Decision:**
  - Application owns LangGraph-free `InitialParallelIngestionFailurePolicy` in `parallel_ingestion_initial_failure_policy.py`.
  - The class satisfies existing `FailurePolicyPort` structurally and does not inherit the Protocol.
  - The method remains async `decide(self, context: FailurePolicyContext) -> FailureAction`.
  - The policy is stateless and returns exactly `FailureAction.FAIL` for every valid context.
  - It does not branch on phase, error code, attempt number, or agent.
- **Consequences:** The current single-failure application path now has a concrete, honest policy decision. The system does not silently pretend retries or fallback are supported. Future RETRY/FALLBACK behavior requires separate architectural review and supporting runtime mechanisms.

---

## ADR-071 — Phase 2 application failure handling is composed before LangGraph routing

- **Status:** Accepted
- **Context:** All current single-failure application components now exist independently: context preparation, a concrete initial policy, and existing handling/action execution. Without an outer application composition service, future graph code would have to orchestrate application internals itself.
- **Decision:**
  - Application owns LangGraph-free `ParallelIngestionFailureRuntimeHandlingService` in `parallel_ingestion_failure_runtime_handling.py`.
  - Constructor injects the published `ParallelIngestionFailureContextPreparationService` and `ParallelIngestionFailureHandlingService`.
  - Keyword-only `async handle(*, state: WorkflowState, failure_group: BaseExceptionGroup) -> WorkflowState` accepts the current snapshot and one exception group.
  - The service delegates context preparation, then existing failure handling, and returns the resulting `WorkflowState`.
  - It does not inspect exceptions, select failures, resolve attempts, decide actions directly, or depend on LangGraph.
- **Consequences:** The single-failure terminal path is executable entirely inside application code. Future LangGraph wiring can remain thin. Multi-failure selection and retry/fallback behavior remain separate concerns.

---

## ADR-072 — LangGraph captures Phase 2 exception groups at the workflow-step boundary and delegates terminal failure handling

- **Status:** Accepted
- **Context:** Chunk 61 published `ParallelIngestionFailureRuntimeHandlingService` as the outer application composition for Phase 2 `BaseExceptionGroup` handling. Without a narrow graph catch and route, successful Phase 2 still reached `FORECASTING` / `RUNNING`, while exception groups still escaped the graph. Duplicating preparation, selection, policy, or `fail_parallel_ingestion` inside `graph.py` would violate the already-published application ownership of those seams.
- **Decision:**
  - `build_workflow_graph` injects the published runtime failure handler through keyword-only dependency injection alongside `ParallelIngestionWorkflowStep`.
  - The graph factory does not construct the handler or any of its dependencies.
  - Node `parallel_ingestion` awaits the injected step and catches only `BaseExceptionGroup`. The exact group object and the original current `WorkflowState` are forwarded to `handle` exactly once.
  - Ordinary non-group exceptions continue to propagate and are not sent through the Phase 2 ExceptionGroup pipeline.
  - A Phase-2-specific conditional edge after `parallel_ingestion` routes `INGESTION` / `RUNNING` to `parallel_ingestion_success_transition` and `INGESTION` / `FAILED` to `END`.
  - Unexpected post-Phase-2 phase/status combinations fail closed as `InvalidRequestError`.
  - Lower-level failure interpretation stays outside `graph.py`.
- **Consequences:** The currently supported one-attributed-failure path can terminate at `INGESTION` / `FAILED` through LangGraph without expanding `WorkflowState` or adding a checkpointer, store, retry/fallback execution, multi-failure selector, diagnostics mapping, or Phase 3. Direct non-group failures retain existing propagation. Multi-failure selection and retry/fallback remain deferred.

---

## ADR-073 — Regulatory Intelligence composes canonical document retrieval with an agent-specific inference port

- **Status:** Accepted
- **Context:** Chunks 30–34 established five provider-neutral Phase 2 ingestion agents. Chunk 21 already published `DocumentVectorSearchPort` over already-embedded `DocumentVectorSearchQuery` values returning ranked `ExtractedDocumentChunk` tuples. Phase 5 now needs the first Regulatory Intelligence application slice. Introducing a Qdrant type, a generic `LLMPort`, query-text embedding, or hardcoded Armenian DAM rules on this first slice would couple the agent to a vendor, collapse distinct retrieval and interpretation seams, or invent unverified market constraints. Empty retrieval must not become fabricated enforceable limits.
- **Decision:**
  - The sixth concrete agent is Regulatory Intelligence Agent. It structurally satisfies `AgentPort[RegulatoryIntelligenceRequest, RegulatoryIntelligenceResult]` and does not inherit a base class.
  - Agent-specific request/result remain frozen application DTOs. `RegulatoryIntelligenceRequest` carries only `search_query: DocumentVectorSearchQuery`. `RegulatoryIntelligenceResult` contains only `constraints: tuple[RegulatoryConstraint, ...]`. Canonical domain type remains existing `RegulatoryConstraint`; it is not shadowed or wrapped.
  - Existing `DocumentVectorSearchPort` is reused. No Qdrant client, collection, score, point ID, or payload type enters the agent. Query-text embedding remains outside this chunk; the caller supplies an already-constructed search query.
  - `RegulatoryConstraintInferencePort` is a narrow application-owned, agent-specific Protocol. `infer` is keyword-only and accepts only `chunks: tuple[ExtractedDocumentChunk, ...]`, returning canonical `RegulatoryConstraint` tuples. It is not a generic `LLMPort`, prompt catalog, or provider hierarchy.
  - Empty retrieval is fail-safe: `search` returning `()` yields `constraints=()` and does not invoke inference. The agent never constructs `RegulatoryConstraint` values itself, does not invent fallback constraints, and does not hardcode Armenian DAM gate times, bid envelopes, price caps, currencies, or license limits.
  - Existing application exceptions from retrieval or inference propagate unchanged. There is no new exception taxonomy and no silent empty-success conversion of inference failure.
  - No concrete inference provider, PDF/OCR, Qdrant composition, graph wiring, API wiring, persistence, retry/fallback execution, or verified Armenian rule extraction is added. No new dependency is added.
  - Weather, Hydro, Generation, News, Market, and Regulatory are not generalized into a shared agent base class, registry, factory, or RAG framework.
  - Canonical identity remains the existing `AgentName.REGULATORY_INTELLIGENCE` display value `Regulatory Intelligence Agent`.
- **Consequences:** The first Regulatory Intelligence application boundary is proven without vendor, LLM-SDK, or hardcoded-rule coupling. A future infrastructure/LLM adapter may satisfy `RegulatoryConstraintInferencePort` only after receiving already-normalized retrieved chunks. Actual RAG runtime, query-preparation composition, and contract-phase graph wiring remain separately reviewed work. Chunk 64 added a dedicated query-text embedding port; it is not wired into this agent.

---

## ADR-074 — Query-text embedding uses a dedicated application port separate from document-chunk embedding

- **Status:** Accepted
- **Context:** Chunk 63 accepts an already-constructed `DocumentVectorSearchQuery` and delegates it to `DocumentVectorSearchPort`. That query DTO requires a finite vector. Chunk 19 already published `DocumentEmbeddingPort` over `ExtractedDocumentChunk` values returning `DocumentChunkEmbedding` (`document_id`, `chunk_id`, `vector`). Broadening that document-chunk port to accept query text, or reusing `DocumentChunkEmbedding` / `DocumentVectorSearchQuery` as a query-embedding result, would collapse distinct use cases, invent fake document identity, or treat a search request as an embedding result. A generic `EmbeddingPort` / `LLMPort` would hide those differences behind a framework the application does not own.
- **Decision:**
  - Query-text embedding is a dedicated application-owned Protocol: `DocumentQueryEmbeddingPort.embed_query(query_text: str) -> DocumentQueryEmbedding`.
  - Document-chunk embedding remains `DocumentEmbeddingPort`. Query embedding does not inherit it, does not accept `ExtractedDocumentChunk`, and does not search or index.
  - Query text and document chunks are separate application use cases. Normalized query text is not a document chunk. Document chunks are not query text.
  - Provider, model, credentials, token limits, HTTP clients, and Qdrant types stay outside application. There is no concrete embedding implementation in this chunk.
  - A generic embedding framework (`EmbeddingPort[T]`, `LLMPort`, `AIProviderPort`) is rejected.
  - Existing vector DTOs were inspected and not reused: `DocumentChunkEmbedding` is document-identity-specific; `DocumentVectorSearchQuery` is a search request (`vector` plus `limit`), not an embedding result. There was no provider-neutral finite-vector-only application value. Chunk 64 therefore introduces minimal frozen `DocumentQueryEmbedding` with exactly `vector: tuple[float, ...]`, using the already-published finite-tuple validation semantics.
  - Query-preparation composition (`DocumentQueryEmbedding` → `DocumentVectorSearchQuery`) remains deferred. Regulatory Intelligence still receives an already-built search query and is not injected with this port.
- **Consequences:** Callers can later compose query text → query embedding → search query without changing document-chunk embedding, vector search, or Regulatory Intelligence in this chunk. A future provider adapter may satisfy `DocumentQueryEmbeddingPort` structurally. No live embedding provider, RAG orchestration, or graph/API wiring is authorized here. Chunk 65 added `DocumentVectorSearchQueryPreparationService` as that composition. Chunk 66 added `RegulatoryIntelligenceQueryExecutionService` as the outer composition over that service plus the unchanged agent; neither is injected into Regulatory Intelligence.

---

## ADR-075 — Vector-search query construction is a narrow application composition over query embedding

- **Status:** Accepted
- **Context:** Chunk 64 published `DocumentQueryEmbeddingPort.embed_query(query_text) -> DocumentQueryEmbedding`. Chunk 63 Regulatory Intelligence still requires an already-constructed `DocumentVectorSearchQuery` (`vector` plus positive `limit`). Folding that construction into the Regulatory agent would make the agent accept raw query text, inject embedding, and stop being a retrieval-plus-inference composition. Invoking `DocumentVectorSearchPort` here would collapse query construction with retrieval. Inventing a new prepared-query DTO, default limit, query rewriting, or a generic RAG/embedding framework would add policy this repository does not own.
- **Decision:**
  - Query preparation is a narrow application-owned service: `DocumentVectorSearchQueryPreparationService`.
  - Constructor injects exactly `DocumentQueryEmbeddingPort`. The service does not inject vector search, Regulatory Intelligence, Qdrant, an LLM, cache, or a generic embedding abstraction.
  - Public operation is keyword-only `async prepare(*, query_text: str, limit: int) -> DocumentVectorSearchQuery`.
  - Sequence is fixed: await `embed_query(query_text)` exactly once, then construct existing `DocumentVectorSearchQuery(vector=embedding.vector, limit=limit)`. Query text is forwarded unchanged. Limit validation stays with the existing query contract. The service does not prevalidate, clamp, or default the limit.
  - The returned object remains existing `DocumentVectorSearchQuery`. No new prepared-query DTO, wrapper, provider/model/prompt/metadata, collection, score, filter, or correlation fields.
  - Search is not invoked. Regulatory Intelligence remains unchanged and still consumes a prebuilt `DocumentVectorSearchQuery`. This service is not injected into that agent.
  - Existing embedding and query-contract failures propagate unchanged. There is no fallback vector or fallback query.
  - Query rewriting, query expansion, tokenization, hybrid lexical/vector retrieval, default search limits, caching, retries, embedding providers, Qdrant wiring, and generic RAG machinery remain deferred.
- **Consequences:** Application callers can compose query text → query embedding → `DocumentVectorSearchQuery` without changing Chunk 63–64 contracts. Regulatory RAG is still not operational: no embedding provider, no graph/API wiring. Chunk 66 added `RegulatoryIntelligenceQueryExecutionService` as an outer composition over this service plus the unchanged Regulatory Intelligence Agent.

---

## ADR-076 — Regulatory query execution composes query preparation with the existing Regulatory Intelligence Agent

- **Status:** Accepted
- **Context:** Chunks 63–65 published query-text embedding, query preparation into `DocumentVectorSearchQuery`, and a Regulatory Intelligence Agent that still consumes that already-built query. Folding query text into the agent would change its typed retrieval-plus-inference boundary. Duplicating embedding, search, or inference inside a new use case would collapse distinct seams. A new request/result DTO or generic RAG/executor framework would invent policy this repository does not own.
- **Decision:**
  - Query execution is a narrow application-owned service: `RegulatoryIntelligenceQueryExecutionService`.
  - Constructor injects exactly `DocumentVectorSearchQueryPreparationService` and `RegulatoryIntelligenceAgent`. It does not inject embedding, search, or inference ports, Qdrant, an LLM, cache, graph, API, or a generic agent registry/executor.
  - Public operation is keyword-only `async execute(*, query_text: str, limit: int) -> RegulatoryIntelligenceResult`.
  - Sequence is fixed: await `prepare(query_text=query_text, limit=limit)` exactly once, construct existing `RegulatoryIntelligenceRequest(search_query=prepared_query)`, await `run(request)` exactly once, and return that `RegulatoryIntelligenceResult` unchanged.
  - The agent remains typed around `DocumentVectorSearchQuery`. Query text never enters the agent. No new DTO is introduced.
  - The service does not call `embed_query`, `.search(...)`, or inference. Those remain owned by query preparation and the agent.
  - Existing preparation and agent errors propagate unchanged. Preparation failure does not invoke the agent. Empty `constraints=()` remains legitimate success.
  - Embedding providers, inference providers, Qdrant/API composition, Phase 1 graph wiring, prompt catalogs, and generic RAG machinery remain deferred.
- **Consequences:** Application callers can compose query text + limit through real published services and the unchanged agent when dependencies are injected. This is application composition, not production RAG readiness. Chunk 67 added API-owned `build_regulatory_intelligence_query_execution` as the explicit object-construction root over the three published application ports.

---

## ADR-077 — Regulatory runtime wiring uses one explicit outer composition root instead of a generic DI framework

- **Status:** Accepted
- **Context:** Chunks 63–66 published the provider-neutral Regulatory path as separately constructed application objects. Tests already assembled that path by hand. Folding construction into the agent or query-execution service would mix object wiring with retrieval/inference policy. A generic container, registry, factory, or decorator DI framework would invent a composition product this repository does not own. Constructing embedding, search, or inference adapters inside the builder would couple the composition root to deferred providers.
- **Decision:**
  - Object construction belongs in the API composition root: `build_regulatory_intelligence_query_execution` in `energy_trading.api.composition`.
  - The builder is a narrow synchronous function. It accepts exactly the three already-published application ports and returns `RegulatoryIntelligenceQueryExecutionService`.
  - Provider instances are injected, not constructed. The builder does not read settings, environment variables, API keys, model names, or endpoints, and it performs no I/O.
  - Construction sequence is fixed: `DocumentVectorSearchQueryPreparationService`, then `RegulatoryIntelligenceAgent`, then `RegulatoryIntelligenceQueryExecutionService`. The builder does not call `.prepare`, `.run`, `.execute`, `.search`, `.infer`, or `.embed_query`.
  - Application does not import the outer builder. `create_app()` does not invoke it. `graph.py` remains unwired.
  - Generic containers, registries, factories, service locators, plugin discovery, and RAG/executor frameworks are rejected.
  - Concrete OpenAI query-embedding adapter construction, inference providers, Qdrant/API provider wiring, HTTP routes, and Phase 1 LangGraph nodes remain deferred from this builder.
- **Consequences:** Callers can assemble the published Regulatory application stack consistently from three port implementations. This is object composition, not production RAG deployment. Chunk 68 added an infrastructure OpenAI query-embedding adapter that can later be injected behind `DocumentQueryEmbeddingPort` without changing this builder.

---

## ADR-078 — OpenAI query embedding is implemented as an infrastructure adapter behind the existing application port

- **Status:** Accepted
- **Context:** Chunk 64 published provider-neutral `DocumentQueryEmbeddingPort`. Chunk 67 published an outer composition root that accepts a concrete implementation of that port. Folding OpenAI types into application would couple Regulatory Intelligence to a vendor SDK. A generic `EmbeddingPort` / `LLMPort` / LiteLLM framework would invent an abstraction this repository does not own. Constructing `AsyncOpenAI` inside the adapter or `create_app()` would mix client lifecycle and secrets with Anti-Corruption conversion.
- **Decision:**
  - Provider decision for query-text embedding is OpenAI.
  - Official async SDK `openai` (`AsyncOpenAI`) is used. The adapter calls `await client.embeddings.create(...)` with `encoding_format="float"`.
  - `OpenAIDocumentQueryEmbeddingAdapter` lives in `energy_trading.infrastructure.embeddings`. It structurally satisfies `DocumentQueryEmbeddingPort` without inheriting it.
  - The adapter injects an already-constructed `AsyncOpenAI` client and an explicit model string. It does not load API keys, read settings, or construct the client.
  - Valid query text is forwarded unchanged. Empty/whitespace-only text is `InvalidRequestError` before any provider call, without echoing the query.
  - Provider responses convert immediately to canonical `DocumentQueryEmbedding` (`tuple` of floats). OpenAI response types do not enter application.
  - `OpenAIError` and subclasses become sanitized `DependencyUnavailableError`. Malformed provider data (empty/multiple embeddings, invalid vectors) is the same dependency failure. Exception chaining follows existing infrastructure adapters (`from exc`) while the application-visible message stays static.
  - No generic embedding/LLM framework, no Qdrant coupling, no retry loop, no dimensions/model fallback, and no `create_app()` / LangGraph / Chunk 67 builder wiring.
- **Consequences:** Application remains OpenAI-independent. Callers can inject the adapter behind the published port when they own client lifecycle. This is not production RAG deployment.

---

## ADR-079 — OpenAI Regulatory constraint inference is an infrastructure adapter behind the agent-specific application port

- **Status:** Accepted
- **Context:** Chunk 63 published provider-neutral `RegulatoryConstraintInferencePort`. Chunk 67 published an outer composition root that accepts a concrete implementation of that port. Folding OpenAI types into the Regulatory Intelligence Agent would couple application to a vendor SDK. A generic `LLMPort` / RAG framework / prompt catalog would invent an abstraction this repository does not own. Hardcoding Armenian DAM rules would violate the unverified-market constraint. Constructing `AsyncOpenAI` inside the adapter or `create_app()` would mix client lifecycle and secrets with Anti-Corruption conversion.
- **Decision:**
  - Provider decision for Regulatory constraint inference is OpenAI, behind the existing agent-specific `RegulatoryConstraintInferencePort`. No generic `LLMPort` is introduced.
  - `OpenAIRegulatoryConstraintInferenceAdapter` lives in `energy_trading.infrastructure.regulatory`. It structurally satisfies the published port without inheriting it.
  - The adapter injects an already-constructed `AsyncOpenAI` client and an explicit model string. It does not load API keys, read settings, or construct the client.
  - One non-empty `infer(*, chunks)` call uses the official Responses structured-output surface `await client.responses.parse(...)` with an infrastructure-local Pydantic envelope. Empty `chunks` returns `()` without a provider call.
  - Provider-local candidates carry the typed fields required to construct canonical `RegulatoryConstraint` plus `evidence_chunk_ids`. Evidence IDs are checked against the supplied normalized chunks before canonical conversion. Unknown IDs fail closed. `evidence_chunk_ids` is not added to the domain model.
  - Validated private candidates map explicitly to canonical `RegulatoryConstraint` in encounter order. Provider objects do not enter application. There is no ranking, merging, or invented defaults.
  - The adapter-local instruction is generic and evidence-bound. It does not contain Armenian DAM values, dates, limits, tariffs, or market-rule constants.
  - `OpenAIError` and unusable structured output (missing parsed result, refusal, invalid candidate, invalid canonical construction) become sanitized `DependencyUnavailableError`. Exception chaining follows existing infrastructure adapters (`from exc`) while the application-visible message stays static.
  - No Qdrant coupling, no retry loop, no prompt catalog, no generic RAG/LLM framework, and no `create_app()` / LangGraph / Chunk 67 builder wiring.
- **Consequences:** Application remains OpenAI-independent and still depends only on `RegulatoryConstraintInferencePort`. Callers can inject the adapter when they own client lifecycle. This is not production RAG deployment and does not claim verified Armenian rule extraction.

**Chunks 268–270 implementation notes.** Published Chunk 268 adds the bounded fictional fixture. Published Chunk 269 (`25a4fac325e03a627e46355069bf5f8ce2b1404d`, `chunk-269`) adds sanitized field-level diagnostics. Alex's first two reported runs passed the evidence gate and failed before canonical conversion. The first mismatch categories and usage remain unknown. The second reported only `rule_identity_mismatch`. Published Chunk 270 (`11833d131ca252cc50a2cc0570181fe018fe1f0d`, `chunk-270`) asks for the source rule identifier in the test-local wrapper. Alex reported that the third separately authorized live request completed through canonical conversion using Chunk 270's additional test-local instruction to use the source rule identifier. [Chunk 270 fixture verification](TESTING_STRATEGY.md#chunk-270-source-derived-fixture-identifier).

**Chunk 271 implementation notes.** Published Chunk 271 (`dd495a17b850518c304bc8052bc976fbe415bfe6`, tag `chunk-271`, subject `fix: reject incomplete OpenAI regulatory inference responses`) requires an explicitly completed response and explicitly completed output messages before accepting parsed output. It preserves refusal rejection and translates a Pydantic `ValidationError` from `responses.parse` to the existing sanitized `DependencyUnavailableError`. Missing, null, and unexpected statuses fail closed. The message check is scoped to output items of type `message`. The parse exception is chained with the static application message. The canonical return type, valid completed empty result, and HTTP 503 mapping retain their contracts. The published Chunk 270 adapter could convert a parseable incomplete response. The published correction rejects it before canonical conversion.

**Architect-approved test compatibility amendment.** The Architect-approved harness classifier recognizes a directly chained Pydantic validation error and preserves the existing `invalid_structured_output` fixture diagnostic after the adapter started translating SDK parse failures. The existing fixture acceptance checks remain in force. [Chunk 271 offline verification](TESTING_STRATEGY.md#chunk-271-regulatory-inference-completion-and-error-translation).

At the published Chunk 271 checkpoint, source-document identity validation, ambiguous evidence IDs across documents, production constraint identifier stability and its replay implications, and the first-envelope policy for multiple completed structured outputs were deferred. [Chunk 271 checkpoint and offline verification](TESTING_STRATEGY.md#chunk-271-regulatory-inference-completion-and-error-translation)

**Chunk 272 clarification approved by Alex.** Chunk 272 was published in the combined batch 272–281. Every cited bare chunk ID must exist in the retrieved chunks. An explicit source requires at least one matching retrieved document/chunk pair among that candidate’s citations. An absent or null source stays `None`. Cross-document and repeated citations remain permitted. Collisions between bare chunk IDs remain unresolved. A mismatch rejects the whole inference with the existing sanitized `DependencyUnavailableError`. Evidence stays in the private provider candidate. The canonical result retains its existing optional source field. Provider completion and evidence identity do not establish semantic correctness, extraction completeness, or regulatory clearance. No additional live OpenAI request occurred. Production constraint identifier stability and the first-envelope policy remain deferred. [Chunk 272 offline verification](TESTING_STRATEGY.md#chunk-272-regulatory-source-document-consistency)

---

## ADR-080 — OpenAI client construction uses standalone typed settings and outer-layer lazy factory

- **Status:** Accepted
- **Context:** Chunks 68 and 69 published OpenAI adapters that inject an already-constructed `AsyncOpenAI` client. Folding client construction, API-key loading, or model selection into those adapters, `AppSettings`, `create_app()`, or the Chunk 67 Regulatory builder would mix secrets, provider lifecycle, and Anti-Corruption conversion. A generic LLM/provider registry or DI container would invent an abstraction this repository does not own. The pinned OpenAI SDK enables automatic retries by default; a second hidden retry policy inside provider plumbing would compete with application/orchestration retry ownership.
- **Decision:**
  - Typed `OpenAISettings` lives with the other service-specific settings in `energy_trading.shared.config`. The only field is required `api_key: SecretStr` (`ENERGY_OPENAI_`). There is no production default. Blank and whitespace-only values fail. Nonblank secrets are preserved. The value remains masked in `repr` / `str`.
  - `OpenAISettings` is separate from `AppSettings`. Process health and `create_app()` do not load it. Tests isolate local `.env` with `env_file=None`.
  - The settings module does not import the OpenAI SDK and holds no runtime client object.
  - Infrastructure `create_openai_client(settings: OpenAISettings) -> AsyncOpenAI` is a provider-specific lazy factory. It obtains the key only via `settings.api_key.get_secret_value()`, constructs `AsyncOpenAI(api_key=..., max_retries=0)`, and returns the client. Construction performs no network request and selects no model.
  - There is no global/module-level client. The factory does not own adapter or FastAPI lifecycle. Callers that construct a client must close it.
  - Provider adapters still do not construct the client, load environment variables, or read settings.
  - Model selection, base URL, organization, timeout, and retry/fallback mechanics remain outside this settings object and factory.
  - Implicit SDK retries are disabled (`max_retries=0`) so application orchestration retains retry ownership. This is not an implementation of retry logic.
  - `create_app()`, LangGraph, and `build_regulatory_intelligence_query_execution` remain unwired to OpenAI settings and the factory. Chunk 71's provider-aware builder receives an already-created client and does not call this factory.
- **Consequences:** Client construction capability exists offline. Production OpenAI runtime lifecycle and Regulatory RAG remain absent. Domain, application, and ML remain OpenAI-SDK-free. HTTP routes/`create_app()` remain OpenAI-SDK-free. The approved production OpenAI SDK allowlist is the published OpenAI adapters, this client-factory module, the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`), and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`).

---

## ADR-081 — Regulatory provider composition is a separate API-owned outer builder

- **Status:** Accepted
- **Context:** Chunk 67 published a provider-neutral Regulatory application builder that accepts already-constructed application ports. Chunks 68–70 published concrete OpenAI adapters and an OpenAI client factory. Folding OpenAI, Qdrant, settings, or client construction into the Chunk 67 builder would make application composition provider-aware. Folding that construction into agents, LangGraph, or domain would violate Clean Architecture. A generic provider registry, DI container, or runtime-settings DTO would invent an abstraction this repository does not own.
- **Decision:**
  - Provider-aware object composition lives in a separate API composition module: `build_regulatory_intelligence_provider_runtime` in `energy_trading.api.composition.regulatory_intelligence_runtime`.
  - Chunk 67 `build_regulatory_intelligence_query_execution` remains provider-neutral and does not import OpenAI, Qdrant, infrastructure adapters, settings, or client factories.
  - The provider-aware builder is synchronous and keyword-only. It receives already-created `AsyncOpenAI` and `AsyncQdrantClient` instances, existing `QdrantDocumentVectorConfig`, and two explicit model strings (`query_embedding_model`, `constraint_inference_model`).
  - It constructs exactly `OpenAIDocumentQueryEmbeddingAdapter`, `QdrantDocumentVectorSearch`, and `OpenAIRegulatoryConstraintInferenceAdapter`, then delegates application composition to `build_regulatory_intelligence_query_execution` exactly once and returns that service unchanged.
  - Clients are injected. The builder does not call `load_openai_settings`, `create_openai_client`, Qdrant settings loaders, or `create_qdrant_client`. It does not read environment variables or `.env`.
  - Model IDs remain explicit and separate at this composition boundary. They are not placed in `OpenAISettings` and are not inferred from task type.
  - Qdrant adapter configuration is the already-published `QdrantDocumentVectorConfig`. The builder does not create collections, indexes, distance metrics, or payload schemas.
  - Construction performs no provider I/O: no embed, search, infer, execute, run, health, collection, or close/aclose operations.
  - The builder owns no FastAPI lifespan, client lifecycle, or LangGraph wiring. `create_app()` remains unwired.
  - Application, agents, domain, and ML do not import the provider-aware builder. HTTP routes remain provider-SDK-free. The OpenAI/Qdrant SDK exception is limited to the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`), the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`), plus existing approved infrastructure modules.
- **Consequences:** Concrete Regulatory provider object composition exists offline. Production settings loading, client lifecycle, HTTP invocation, LangGraph Phase 1 wiring, document extraction/indexing, and operational RAG remain absent.

---

## ADR-082 — Regulatory runtime configuration is use-case-specific and separate from provider connection settings

- **Status:** Accepted
- **Context:** Chunk 71's provider-aware builder requires an explicit query-embedding model, an explicit constraint-inference model, and existing `QdrantDocumentVectorConfig` (`collection_name`, `vector_size`). Folding those values into `OpenAISettings` would mix use-case model selection with the OpenAI API credential. Folding collection/vector targeting into `QdrantSettings` would mix Regulatory document-runtime identity with generic host/port/API-key connection settings. A generic runtime-settings hierarchy, model catalog, or settings→client DI container would invent an abstraction this repository does not own. Wiring settings into the Chunk 71 builder in this chunk would mix typed configuration with still-deferred client lifecycle.
- **Decision:**
  - Typed `RegulatoryIntelligenceRuntimeSettings` lives in `energy_trading.shared.config` beside the other service-specific settings objects.
  - The object owns exactly four fields: `query_embedding_model`, `constraint_inference_model`, `qdrant_collection_name`, and `qdrant_vector_size`.
  - The environment prefix is dedicated: `ENERGY_REGULATORY_`. Exact variables are `ENERGY_REGULATORY_QUERY_EMBEDDING_MODEL`, `ENERGY_REGULATORY_CONSTRAINT_INFERENCE_MODEL`, `ENERGY_REGULATORY_QDRANT_COLLECTION_NAME`, and `ENERGY_REGULATORY_QDRANT_VECTOR_SIZE`.
  - Model identifiers belong here, not in `OpenAISettings`. Collection name and vector size belong here, not in generic `QdrantSettings`.
  - All four fields are required with no production defaults. String fields strip whitespace and reject blank/whitespace-only values. Vector size must be a strictly positive integer and is not inferred from the embedding model.
  - The two model fields may hold the same value. They remain separate configuration fields.
  - The settings module is SDK-free and runtime-object-free. It does not import OpenAI or Qdrant clients, does not construct `QdrantDocumentVectorConfig`, and does not call Chunk 67 or Chunk 71 builders.
  - `load_regulatory_intelligence_runtime_settings(*, env_file=...)` is uncached and separate from `AppSettings`. Process health and `create_app()` do not load it.
  - Generic configuration frameworks, model catalogs, provider registries, and settings aggregation DTOs are rejected.
- **Consequences:** Callers can load Regulatory runtime-specific values independently of provider connection settings. Production settings→client→runtime wiring, HTTP invocation, and operational RAG remain absent. Chunk 73 adapts an already-constructed settings object without loading environment values.

---

## ADR-083 — Regulatory runtime settings are adapted in a separate configured composition layer

- **Status:** Accepted
- **Context:** Chunk 72 published typed `RegulatoryIntelligenceRuntimeSettings` without constructing `QdrantDocumentVectorConfig` or calling Chunk 71. Folding that translation into the settings module would mix typed configuration with adapter config. Folding it into the Chunk 71 builder would change that explicit five-argument seam. Folding env loading, client factories, or FastAPI lifespan into the same function would mix still-deferred lifecycle with configuration-to-composition adaptation. A generic runtime abstraction, settings registry, or DI container would invent an abstraction this repository does not own.
- **Decision:**
  - Configured composition lives in a separate API composition module: `build_regulatory_intelligence_configured_runtime` in `energy_trading.api.composition.regulatory_intelligence_configured_runtime`.
  - Chunk 72 remains plain typed config. It still does not construct `QdrantDocumentVectorConfig`.
  - Chunk 71 remains unchanged. It still receives already-created clients, existing `QdrantDocumentVectorConfig`, and two explicit model strings.
  - The configured builder is synchronous and keyword-only. It receives already-created `AsyncOpenAI` and `AsyncQdrantClient` instances plus already-constructed `RegulatoryIntelligenceRuntimeSettings`.
  - It constructs exactly one `QdrantDocumentVectorConfig` from `settings.qdrant_collection_name` and `settings.qdrant_vector_size`, then calls `build_regulatory_intelligence_provider_runtime` exactly once with those clients, that config, and `settings.query_embedding_model` / `settings.constraint_inference_model`, and returns that service unchanged.
  - Clients remain injected. The builder does not call settings loaders, client factories, `os.getenv`, or `.env`. It does not construct OpenAI or Qdrant clients.
  - Vector size is not inferred from the embedding model. No score thresholds, filters, distance metrics, collection-creation options, or defaults are added.
  - The builder does not construct provider adapters, the query-preparation service, the Regulatory agent, or the query-execution service. Chunk 71 and Chunk 67 retain those responsibilities.
  - Construction performs no provider I/O and owns no client lifecycle, FastAPI lifespan, or LangGraph wiring. `create_app()` remains unwired.
  - The API provider-composition exception is exactly two modules: `regulatory_intelligence_runtime.py` and `regulatory_intelligence_configured_runtime.py`. It is not broadened to all `api/composition`. HTTP routes remain provider-SDK-free.
  - Generic runtime abstractions, provider registries, and DI containers are rejected.
- **Consequences:** Callers can supply injected clients plus typed Regulatory settings and receive a wired `RegulatoryIntelligenceQueryExecutionService`. Settings loading, client construction, client lifecycle, HTTP invocation, and operational RAG remain absent. Chunk 74 owns client lifetime separately from this adaptation seam.

---

## ADR-084 — Regulatory provider clients are owned by a narrow async managed-runtime boundary

- **Status:** Accepted
- **Context:** Chunk 73 can assemble a Regulatory query-execution service from already-created provider clients plus already-constructed `RegulatoryIntelligenceRuntimeSettings`, but callers still had to construct and close those clients themselves. Folding environment loading into that seam would mix configuration discovery with object composition. Folding FastAPI lifespan into the same function would couple a reusable resource owner to one HTTP framework. A generic DI container, resource registry, provider registry, or `ManagedRuntime[T]` would invent an abstraction this repository does not own. Direct `AsyncOpenAI` / `AsyncQdrantClient` construction in API composition would widen the provider-SDK allowlist beyond the two approved modules.
- **Decision:**
  - Resource lifetime lives in a separate Regulatory-specific API composition module: `managed_regulatory_intelligence_runtime` in `energy_trading.api.composition.regulatory_intelligence_managed_runtime`.
  - The callable is an async context manager (`contextlib.asynccontextmanager`) and is keyword-only. It receives already-loaded `OpenAISettings`, `QdrantSettings`, and `RegulatoryIntelligenceRuntimeSettings`.
  - It does not load environment values, accept an `env_file`, accept caller-supplied clients, or accept loose model/Qdrant arguments.
  - Clients are created through existing `create_openai_client` and `create_qdrant_client`. Direct SDK client constructors are not used. Direct OpenAI/Qdrant SDK type imports are not added to this module.
  - Cleanup is registered immediately after each successful client creation via `AsyncExitStack.push_async_callback(...close)` because both pinned clients expose async `close()`.
  - Service construction delegates exactly once to `build_regulatory_intelligence_configured_runtime`. Chunks 67, 71, and 73 retain object-composition responsibilities.
  - Expected cleanup order is LIFO: Qdrant then OpenAI, provided both were created. If Qdrant construction fails, the OpenAI client is still closed. If Chunk 73 fails, both created clients are closed. Consumer exceptions still close both clients and then propagate. If one cleanup raises, the other registered cleanup is still attempted and the cleanup exception is not suppressed.
  - Entering the context performs no provider I/O. The yielded service is constructed, not executed.
  - FastAPI lifespan, `create_app()`, HTTP routes, app state, and LangGraph remain unwired.
  - Generic lifecycle managers, DI containers, resource registries, and provider registries are rejected.
- **Consequences:** Callers can supply already-loaded typed settings and receive a lifecycle-owned `RegulatoryIntelligenceQueryExecutionService`. Settings loading, FastAPI integration, HTTP invocation, and operational RAG remain absent. Direct provider SDK API-composition imports remain limited to the existing two approved modules.

---

## ADR-085 — Regulatory settings loading is composed above the managed runtime

- **Status:** Accepted
- **Context:** Chunk 74 can own Regulatory provider-client lifetime from already-loaded `OpenAISettings`, `QdrantSettings`, and `RegulatoryIntelligenceRuntimeSettings`, but callers still had to invoke the three existing typed loaders themselves. Folding environment discovery into the managed runtime would mix configuration loading with resource lifetime. Folding FastAPI lifespan into the same function would couple a reusable settings-to-runtime seam to one HTTP framework. A generic settings aggregator, runtime manager, DI container, or provider registry would invent an abstraction this repository does not own. Direct `os.environ` / `dotenv` parsing in API composition would bypass the published loaders.
- **Decision:**
  - Settings loading lives in a separate Regulatory-specific API composition module: `loaded_regulatory_intelligence_runtime` in `energy_trading.api.composition.regulatory_intelligence_loaded_runtime`.
  - The callable is a keyword-only async context manager (`contextlib.asynccontextmanager`). It exposes one `env_file: str | Path | None = ".env"` argument matching the existing three loader contracts and forwards that exact value to each loader.
  - It calls `load_openai_settings`, `load_qdrant_settings`, and `load_regulatory_intelligence_runtime_settings` exactly once each, then delegates resource ownership and service construction to `managed_regulatory_intelligence_runtime`.
  - It does not instantiate settings classes as a substitute for loaders, construct clients, import OpenAI/Qdrant SDK types, call client factories, construct provider adapters, or invoke Chunks 73/71/67 directly.
  - Loader validation failures propagate unchanged. An earlier loader failure does not fabricate settings or enter the managed runtime. Managed-runtime entry failures and consumer exceptions propagate according to normal context-manager semantics. This layer adds no `try/except` translation or suppression.
  - Entering the context performs no provider I/O and does not call `.execute(...)`. The yielded object is the exact `RegulatoryIntelligenceQueryExecutionService` produced by Chunk 74.
  - FastAPI lifespan, `create_app()`, HTTP routes, app state, and LangGraph remain unwired.
  - Generic settings aggregators, runtime/lifecycle managers, DI containers, and provider registries are rejected.
- **Consequences:** Callers can supply an explicit settings source and receive a lifecycle-owned `RegulatoryIntelligenceQueryExecutionService`. FastAPI integration, HTTP invocation, LangGraph routing, document indexing, and operational RAG remain absent. Direct provider SDK API-composition imports remain limited to the existing two approved modules. Chunk 74 continues to own client creation and cleanup.

---

## ADR-086 — FastAPI lifecycle ownership is separated from Regulatory service exposure

- **Status:** Accepted
- **Context:** Chunk 75 can load typed Regulatory settings and own the managed runtime for an `async with` scope, but FastAPI process lifetime still had no dedicated seam. Installing that runtime into `create_app()` in the same slice would couple lifecycle ownership to HTTP application construction before the service-access mechanism is chosen. Storing the yielded service on `app.state`, yielding a Starlette lifespan-state dict, or inventing a generic lifespan/resource/DI framework would pre-commit a later architect-reviewed exposure path. Importing settings loaders, provider SDKs, or lower Regulatory layers in the FastAPI boundary would collapse Chunks 75/74/73/71/67.
- **Decision:**
  - FastAPI-compatible lifecycle ownership lives in a separate Regulatory-specific API composition module: `build_regulatory_intelligence_lifespan` in `energy_trading.api.composition.regulatory_intelligence_lifespan`.
  - The factory is synchronous and keyword-only. It reuses the existing Chunk 75 `env_file: str | Path | None = ".env"` contract and returns a callable compatible with FastAPI's `lifespan=` argument: `Callable[[FastAPI], AbstractAsyncContextManager[None]]`.
  - Constructing the returned callback loads no settings and enters no runtime. Only lifespan startup enters `loaded_regulatory_intelligence_runtime`; lifespan shutdown exits it through ordinary async-context-manager semantics.
  - The composed service yielded by Chunk 75 is intentionally unused. This boundary does not write it to `app.state`, does not yield a lifespan-state dictionary, does not create a request-state key, and does not invoke `.execute(...)` or provider operations.
  - The module may import FastAPI's application type and Chunk 75. It does not import settings loaders, settings objects, provider SDKs, client factories, adapters, or Chunks 74/73/71/67.
  - `create_app()` is unchanged and does not install this lifespan. HTTP routes, health, middleware, error handling, and LangGraph remain unwired.
  - Generic lifespan frameworks, service registries, DI containers, and resource managers are rejected.
- **Consequences:** FastAPI-compatible lifecycle ownership can be proven independently of service exposure. `create_app()` installation, the service-access mechanism, route/dependency wiring, LangGraph routing, and operational RAG remain deferred. Direct provider SDK API-composition imports remain limited to the existing two approved modules. Chunk 75 continues to own settings loading; Chunk 74 continues to own client lifetime.

---

## ADR-087 — Regulatory lifecycle is installed in the app factory before service exposure

- **Status:** Accepted
- **Context:** Chunk 76 defined a FastAPI-compatible Regulatory lifespan that owns Chunk 75 entry/exit without exposing the composed service. Leaving it unwired meant production process lifetime still did not own Regulatory clients. Folding settings, clients, or the query-execution service into `AppSettings` or `app.state` in the same slice would mix HTTP factory construction with provider configuration and pre-commit a service-access mechanism. A generic lifespan registry, DI container, or environment kill-switch would invent abstractions this repository does not own. Existing health/error tests must remain offline and must not require OpenAI/Qdrant credentials.
- **Decision:**
  - Production `create_app()` installs `build_regulatory_intelligence_lifespan()` as the default FastAPI `lifespan=` callback.
  - App construction remains lazy. Calling `create_app()` does not load OpenAI, Qdrant, or Regulatory settings and does not create provider clients. Those actions remain inside Chunk 75, entered only on lifespan startup.
  - A narrow keyword-only `lifespan` argument lets tests inject an explicit no-op/test callback. When that override is supplied, the production Chunk 76 builder is not called. There is no environment flag and no silent skip when settings are absent on the production path.
  - Provider-specific settings do not enter `AppSettings`. `create_app()` does not read OpenAI keys, Qdrant URLs, model names, collection names, or vector size.
  - The composed Regulatory service remains unexposed: no `app.state` key, no lifespan-state dictionary, no request-state mapping, no dependency provider, and no query execution on startup.
  - Generic lifespan frameworks, service registries, and DI containers are rejected.
- **Consequences:** Production FastAPI processes own Regulatory client lifetime through the existing Chunk 76/75/74 stack. HTTP handlers still cannot access the query-execution service. Route DTOs, dependency injection, LangGraph wiring, and operational RAG remain deferred. Transport tests stay credential-free by injecting the explicit no-op lifespan.

---

## ADR-088 — Regulatory service exposure is lifespan-scoped application state

- **Status:** Accepted
- **Context:** Chunk 77 installed the Regulatory FastAPI lifespan so production processes own provider-client lifetime, but the yielded `RegulatoryIntelligenceQueryExecutionService` remained unused. Adding a typed accessor, FastAPI `Depends`, request-state mapping, or HTTP route in the same slice would pre-commit a handler contract before the smallest exposure primitive exists. A global singleton, service registry, DI container, or generic app-state manager would invent abstractions this repository does not own. Leaving a closed service on `app.state` after teardown would retain a stale reference after Chunk 75 exits.
- **Decision:**
  - While the Regulatory lifespan is active, FastAPI `app.state.regulatory_intelligence_query_execution_service` holds the exact object yielded by `loaded_regulatory_intelligence_runtime`.
  - Identity is preserved. The object is not wrapped, cloned, proxied, reconstructed, or placed in a mapping.
  - The attribute does not exist before lifespan startup. A `try`/`finally` deletes it before the inner Chunk 75 context exits, including on body failure.
  - If Chunk 75 entry fails, the attribute is never assigned. If Chunk 75 teardown fails, the attribute is already gone when that failure propagates.
  - There is no global singleton, service registry, typed accessor, FastAPI dependency, request-state key, or HTTP route. `create_app()` does not write `app.state`.
  - The service is not invoked during startup or shutdown.
- **Consequences:** Request handlers still have no published way to retrieve the service. Route DTOs, dependency injection, LangGraph wiring, and operational RAG remain deferred. Lifespan-scoped identity on `app.state` is the only exposure primitive.

---

## ADR-089 — Regulatory request-time service access is a narrow API dependency boundary

- **Status:** Accepted
- **Context:** Chunk 78 stores the exact lifespan-managed `RegulatoryIntelligenceQueryExecutionService` on `app.state.regulatory_intelligence_query_execution_service` while the Regulatory lifespan is active. HTTP handlers still needed a published, typed way to read that object. A global singleton, service registry, DI container, generic state accessor, or production `Depends(...)`/route in the same slice would either invent abstractions this repository does not own or pre-commit an HTTP contract. Raising `HTTPException`, `AttributeError`, or `RuntimeError` from the accessor would leak transport or runtime internals into a request-time application boundary.
- **Decision:**
  - Request-time lookup is a dedicated API dependency function `get_regulatory_intelligence_query_execution_service(request: Request) -> RegulatoryIntelligenceQueryExecutionService`.
  - The accessor reads the exact published state key and returns that exact service identity. It does not wrap, proxy, clone, or reconstruct the object.
  - Missing or wrong-type state fails closed as existing `DependencyUnavailableError` with sanitized message `Regulatory Intelligence service is unavailable.` and published code `dependency_unavailable`. No new exception class is introduced. HTTP translation remains in the existing API mapping layer (503).
  - The accessor is read-only. It does not assign or delete application state, enter or exit lifecycle, load settings, construct clients, or invoke the service.
  - There is no global singleton, service registry, service locator, or generic DI container. Production code does not wrap the accessor in `Depends(...)` and does not add an HTTP Regulatory route.
- **Consequences:** Active FastAPI requests can resolve the lifespan-scoped service through a typed reader. Handlers, query DTOs, query execution, LangGraph wiring, and operational RAG remain deferred.

---

## ADR-090 — Regulatory HTTP contracts are API-owned projections of canonical application contracts

- **Status:** Accepted
- **Context:** Chunk 79 published a typed accessor for the lifespan-scoped query-execution service, but HTTP handlers still lacked a deliberate transport shape. Generating OpenAPI models from application dataclasses, reusing domain `RegulatoryConstraint` as a FastAPI `response_model`, or dynamically reflecting application fields would couple HTTP JSON to inner-layer types and invite provider or vector fields into the public contract. Adding a route, `Depends`, or mapper in the same slice would pre-commit execution before the transport contract exists.
- **Decision:**
  - API owns `RegulatoryIntelligenceQueryRequest` and `RegulatoryIntelligenceQueryResponse` in `api/schemas`.
  - The request DTO mirrors `RegulatoryIntelligenceQueryExecutionService.execute` (`query_text: str`, `limit: int`). Limit positivity follows existing `DocumentVectorSearchQuery` semantics. Query text is not stripped.
  - The response DTO mirrors `RegulatoryIntelligenceResult.constraints` through nested `RegulatoryConstraintResponse` fields already present on canonical `RegulatoryConstraint`. Provider configuration, scores, citations, and invented narrative fields are excluded.
  - Models are frozen with `extra="forbid"`. There is no dynamic DTO generation, generic mapper, or schema factory.
  - Transport and application contracts remain separate. No route, production `Depends`, accessor invocation, or `.execute` exists in this slice.
- **Consequences:** Future HTTP handlers can bind JSON to these DTOs without inventing business fields. Mapping orchestration, route installation, and query execution remain deferred.

---

## ADR-091 — Regulatory HTTP query route is a thin API boundary not installed in create_app()

- **Status:** Accepted
- **Context:** Chunk 80 published HTTP request/response DTOs and Chunk 79 published a typed request-time accessor for the lifespan-scoped query-execution service. HTTP still lacked a handler that binds those DTOs, resolves the service through FastAPI `Depends`, and projects canonical `RegulatoryConstraint` values. Installing that router in production `create_app()` in the same slice would expose an incomplete RAG surface before a separately authorized production-installation chunk. A generic mapper, route factory, service registry, or handler-local exception translation would invent abstractions this repository does not own.
- **Decision:**
  - API owns a dedicated `APIRouter` in `api/routers/regulatory_intelligence.py` with prefix `/regulatory-intelligence` and POST `/query`.
  - The handler accepts exactly `RegulatoryIntelligenceQueryRequest`, obtains `RegulatoryIntelligenceQueryExecutionService` through `Depends(get_regulatory_intelligence_query_execution_service)`, awaits `execute(query_text=request.query_text, limit=request.limit)` exactly once, and returns `RegulatoryIntelligenceQueryResponse`.
  - Canonical constraint fields are projected explicitly into existing `RegulatoryConstraintResponse`. Query text is not stripped. There is no handler-local `try`/`except`, provider logic, or reusable mapping abstraction.
  - Production `create_app()` does not import or `include_router` this router. Tests may install it on a test-only FastAPI application. Existing centralized API exception mapping remains the only HTTP translation path.
- **Consequences:** Isolated HTTP query behavior is proven. Production HTTP exposure remains incomplete. PDF/OCR, document indexing runtime, verified Armenian DAM rules, Regulatory LangGraph wiring, and Pricing & Sales remain deferred.

---

## ADR-092 — Regulatory Intelligence production router installation

- **Status:** Accepted
- **Context:** Chunk 81 published a thin Regulatory HTTP query router, but production `create_app()` still installed only health. Isolated tests could mount the endpoint; the production factory did not. Reconstructing the path, wrapping the accessor, moving provider setup into `create_app()`, or introducing a generic router registry would expand this composition slice.
- **Decision:**
  - Production `create_app()` imports the existing `router` from `api/routers/regulatory_intelligence.py` as `regulatory_intelligence_router` and includes it once with `prefix=resolved_settings.api_prefix`, the same prefix used by health.
  - The handler, DTOs, accessor, HTTP method, endpoint path, and mapping remain unchanged. No second prefix is added in `create_app()`.
  - Construction remains lazy. The existing keyword-only `lifespan` seam remains. The published lifespan still owns service lifecycle. `create_app()` still does not load Regulatory/OpenAI/Qdrant settings, construct clients, call composition builders, assign `app.state`, or invoke `.execute`.
- **Consequences:** `POST /api/v1/regulatory-intelligence/query` is reachable through the production factory when the default prefix is `/api/v1`. Execution still depends on the lifespan-scoped service. Offline tests can inject a no-op lifespan and keep health credential-free; missing service state maps to the published 503. Operational RAG, PDF/OCR, document indexing, verified Armenian DAM rules, Regulatory LangGraph wiring, and Pricing & Sales remain deferred.

---

## ADR-093 — OpenAI document chunk embedding infrastructure adapter

- **Status:** Accepted
- **Context:** Chunk 19 published `DocumentEmbeddingPort` and `DocumentChunkEmbedding` for already-normalized `ExtractedDocumentChunk` values. Query-text embedding already has a concrete OpenAI adapter, and Qdrant already implements indexing/search, but document-chunk vectors still lacked a provider implementation. Folding this adapter into Regulatory runtime composition, `create_app()`, LangGraph, extraction, or a generic embedding hierarchy would pre-commit an indexing pipeline this slice does not own.
- **Decision:**
  - Infrastructure owns `OpenAIDocumentEmbeddingAdapter` in `infrastructure/embeddings/openai_document_embedding.py`.
  - The adapter structurally implements `DocumentEmbeddingPort` without inheriting the Protocol. It injects `AsyncOpenAI` and an explicit model, calls `embeddings.create(..., encoding_format="float")`, forwards stored chunk text unchanged, copies canonical `document_id` / `chunk_id`, and returns `tuple[DocumentChunkEmbedding, ...]`.
  - Empty input returns `()` without a provider call. Provider cardinality mismatches, invalid vectors, and inconsistent dimensions fail closed as sanitized `DependencyUnavailableError`. `OpenAIError` is translated the same way as the query-embedding adapter. There is no retry, settings loading, client construction, or client lifecycle ownership.
  - The adapter remains unwired from `create_app()`, Regulatory runtime composition, LangGraph, document extraction, and Qdrant indexing.
- **Consequences:** Document-chunk embeddings can be produced offline behind the published application port. Operational indexing, PDF/OCR, verified Armenian corpus, Regulatory LangGraph wiring, and Pricing & Sales remain deferred.

---

## ADR-094 — Document vector index-entry preparation service

- **Status:** Accepted
- **Context:** Chunks 19–20 published `DocumentEmbeddingPort` and `DocumentVectorIndexEntry`, and Chunk 83 added a concrete document-chunk embedder. Callers still had no provider-neutral application step that embeds already-normalized chunks and pairs them into index entries. Folding that pairing into `DocumentVectorIndexPort.index()`, Qdrant, OpenAI adapter construction, FastAPI, or a generic indexing/RAG pipeline would pre-commit a write runtime this slice does not own.
- **Decision:**
  - Application owns `DocumentVectorIndexEntryPreparationService` in `application/orchestration/document_vector_index_entry_preparation.py`.
  - The service injects exactly `DocumentEmbeddingPort`. Keyword-only `async prepare(*, chunks) -> tuple[DocumentVectorIndexEntry, ...]` awaits `embed(...)` exactly once, forwards the original chunk tuple unchanged, preserves input order, and constructs existing `DocumentVectorIndexEntry` values from matching `(document_id, chunk_id)` identities.
  - Empty input delegates to the published embedding contract and returns `()`. Cardinality mismatch or identity mismatch fails closed as sanitized `DependencyUnavailableError` without exposing chunk text, identifiers, vectors, or provider details. Existing application errors from `embed(...)` propagate unchanged. There is no retry, fallback, sorting, deduplication, or `.index(...)`.
  - The service remains unwired from `create_app()`, Regulatory runtime composition, the OpenAI document embedding adapter, Qdrant indexing, LangGraph, and extraction.
- **Consequences:** Canonical index entries can be prepared offline behind the published embedding port. Operational document indexing, PDF/OCR, verified Armenian corpus, Regulatory LangGraph wiring, and Pricing & Sales remain deferred.

---

## ADR-095 — Document vector index execution service

- **Status:** Accepted
- **Context:** Chunk 84 can prepare canonical `DocumentVectorIndexEntry` values, and application already owns `DocumentVectorIndexPort.index(...)`. Callers still had no provider-neutral application composition that prepares once and indexes once. Injecting `DocumentEmbeddingPort` directly, reconstructing entries, calling Qdrant, or introducing a generic indexing pipeline would duplicate Chunk 84 and pre-commit a provider runtime this slice does not own.
- **Decision:**
  - Application owns `DocumentVectorIndexExecutionService` in `application/orchestration/document_vector_index_execution.py`.
  - The service injects exactly `DocumentVectorIndexEntryPreparationService` and `DocumentVectorIndexPort`. Keyword-only `async execute(*, chunks) -> None` awaits `prepare(...)` exactly once, forwards the original chunk tuple unchanged, then awaits `index(entries)` exactly once with the exact prepared tuple.
  - Empty input preserves the published contracts: `prepare(())` then `index(())`, both called once, returning `None`. Existing application errors from either dependency propagate unchanged. There is no retry, fallback, `embed(...)`, or `DocumentVectorIndexEntry` construction.
  - The service remains unwired from `create_app()`, Regulatory runtime composition, OpenAI adapters, Qdrant, LangGraph, and extraction.
- **Consequences:** Normalized chunks can be indexed through the published application composition without a provider runtime. Operational corpus ingestion, PDF/OCR, verified Armenian corpus, Regulatory LangGraph wiring, and Pricing & Sales remain deferred.

---

## ADR-096 — Provider-neutral document vector index execution composition

- **Status:** Accepted
- **Context:** Chunks 84 and 85 already provide provider-neutral preparation and execution services. Callers still had to assemble those services manually. Constructing OpenAI or Qdrant adapters, loading settings, or introducing a generic DI container would pre-commit a provider runtime this slice does not own.
- **Decision:**
  - API composition owns `build_document_vector_index_execution` in `api/composition/document_vector_index_execution.py`.
  - The builder is a synchronous keyword-only function over already-constructed `DocumentEmbeddingPort` and `DocumentVectorIndexPort`. It constructs one `DocumentVectorIndexEntryPreparationService` and one `DocumentVectorIndexExecutionService`, then returns that execution service.
  - Construction is inert: no `.embed`, `.prepare`, `.execute`, or `.index`; no settings/env; no client factories; no OpenAI or Qdrant imports. Existing application errors from later `execute` calls propagate unchanged through the published services.
  - The builder is exported from `api/composition/__init__.py`. It remains unwired from `create_app()`, Regulatory runtime composition, LangGraph, extraction, and concrete provider adapters.
- **Consequences:** Callers can assemble the published indexing stack from injected ports without a provider runtime. Operational corpus ingestion, PDF/OCR, verified Armenian corpus, Regulatory LangGraph wiring, and Pricing & Sales remain deferred. Chunk 87 later added provider-aware adapter construction above this builder.

---

## ADR-097 — Provider-aware document vector index composition

- **Status:** Accepted
- **Context:** Chunk 83 published `OpenAIDocumentEmbeddingAdapter`. Chunk 23 published `QdrantDocumentVectorIndex`. Chunk 86 published provider-neutral `build_document_vector_index_execution`. Callers still had to construct those adapters manually. Loading settings, constructing clients, owning lifecycle, or introducing a generic provider/DI framework would expand this slice beyond inert object composition.
- **Decision:**
  - API composition owns `build_document_vector_index_provider_runtime` in `api/composition/document_vector_index_runtime.py`.
  - The builder is a synchronous keyword-only function over already-created `AsyncOpenAI`, `AsyncQdrantClient`, existing `QdrantDocumentVectorConfig`, and an explicit `document_embedding_model` string.
  - It constructs one `OpenAIDocumentEmbeddingAdapter` with `client=` / `model=` and one `QdrantDocumentVectorIndex` with the published positional `(client, config)` constructor, then delegates exactly once to `build_document_vector_index_execution` and returns that `DocumentVectorIndexExecutionService`.
  - Construction is inert: no `.embed`, `.index`, or `.execute`; no settings/env; no client factories; no client close; no collection management. Existing application errors from later `execute` calls propagate unchanged through the published Chunk 86 stack.
  - The builder is exported from `api/composition/__init__.py`. It remains unwired from `create_app()`, Regulatory runtime lifecycle, LangGraph, and document extraction.
- **Consequences:** Callers can assemble the published indexing stack from already-created provider clients without a settings-loaded runtime. Chunk 89 later added configured settings mapping above this builder. Chunk 90 owns client lifetime above Chunk 89. Document acquisition, PDF/OCR, actual corpus indexing, reindex strategy, and Regulatory contract-phase integration remain deferred.

---

## ADR-098 — Document vector index runtime configuration is indexing-specific and separate from provider connection and Regulatory settings

- **Status:** Accepted
- **Context:** Chunk 87's provider-aware builder requires an explicit document-embedding model and existing `QdrantDocumentVectorConfig` (`collection_name`, `vector_size`). Folding those values into `OpenAISettings` would mix indexing model selection with the OpenAI API credential. Folding collection/vector targeting into `QdrantSettings` would mix indexing-runtime identity with generic host/port/API-key connection settings. Folding them into `RegulatoryIntelligenceRuntimeSettings` would mix document-index configuration with Regulatory query-embedding and constraint-inference models. A generic runtime-settings hierarchy, model catalog, or settings→client DI container would invent an abstraction this repository does not own. Wiring settings into the Chunk 87 builder in this chunk would mix typed configuration with still-deferred configured/managed indexing runtime.
- **Decision:**
  - Typed `DocumentVectorIndexRuntimeSettings` lives in `energy_trading.shared.config` beside the other service-specific settings objects.
  - The object owns exactly three fields: `document_embedding_model`, `qdrant_collection_name`, and `qdrant_vector_size`.
  - The environment prefix is dedicated: `ENERGY_DOCUMENT_INDEX_`. Exact variables are `ENERGY_DOCUMENT_INDEX_DOCUMENT_EMBEDDING_MODEL`, `ENERGY_DOCUMENT_INDEX_QDRANT_COLLECTION_NAME`, and `ENERGY_DOCUMENT_INDEX_QDRANT_VECTOR_SIZE`.
  - The document-embedding model identifier belongs here, not in `OpenAISettings`. Collection name and vector size belong here, not in generic `QdrantSettings` and not in `RegulatoryIntelligenceRuntimeSettings`.
  - All three fields are required with no production defaults. String fields strip whitespace and reject blank/whitespace-only values. Vector size must be a strictly positive integer and is not inferred from the embedding model.
  - Query-embedding and constraint-inference fields are not part of this object.
  - The settings module is SDK-free and runtime-object-free. It does not import OpenAI or Qdrant clients, does not construct `QdrantDocumentVectorConfig`, and does not call Chunk 86 or Chunk 87 builders.
  - `load_document_vector_index_runtime_settings(*, env_file=...)` is uncached and separate from `AppSettings`. Process health, `create_app()`, and the Chunk 87 builder do not load it.
  - Generic configuration frameworks, model catalogs, provider registries, and settings aggregation DTOs are rejected.
- **Consequences:** Callers can load document-index runtime-specific values independently of provider connection settings and Regulatory query runtime settings. Chunk 89 and Chunk 90 consume an already-constructed instance without calling the loader. Settings-loaded indexing runtime, HTTP ingestion, and operational corpus indexing remain absent.

---

## ADR-099 — Configured document vector index composition maps typed settings onto the provider-aware builder

- **Status:** Accepted
- **Context:** Chunk 87's provider-aware builder requires already-created clients, existing `QdrantDocumentVectorConfig`, and an explicit document-embedding model. Chunk 88 published `DocumentVectorIndexRuntimeSettings` with those two Qdrant targeting fields plus the model identifier. Loading settings, constructing clients, owning lifecycle, or introducing a generic configured-runtime/DI hierarchy would expand this slice beyond a settings-to-provider-aware mapping seam.
- **Decision:**
  - API composition owns `build_document_vector_index_configured_runtime` in `api/composition/document_vector_index_configured_runtime.py`.
  - The builder is a synchronous keyword-only function over already-created `AsyncOpenAI`, `AsyncQdrantClient`, and already-constructed `DocumentVectorIndexRuntimeSettings`.
  - It constructs exactly one `QdrantDocumentVectorConfig(collection_name=settings.qdrant_collection_name, vector_size=settings.qdrant_vector_size)`, then delegates exactly once to `build_document_vector_index_provider_runtime` with those clients, that config, and `settings.document_embedding_model`, and returns that `DocumentVectorIndexExecutionService` unchanged.
  - Construction is inert: no `.embed`, `.index`, or `.execute`; no settings/env loading; no client factories; no client close; no collection management; no direct adapter construction except `QdrantDocumentVectorConfig`; no direct Chunk 86 call.
  - The builder is exported from `api/composition/__init__.py`. It remains unwired from `create_app()`, FastAPI lifespan, LangGraph, and document extraction.
- **Consequences:** Callers can assemble the published indexing stack from already-created provider clients plus already-constructed typed settings. Chunk 90 owns client lifetime separately from this adaptation seam. Chunk 91 owns settings loading above Chunk 90. Document acquisition, PDF/OCR, actual corpus indexing, collection-management strategy, and Regulatory contract-phase integration remain deferred.

---

## ADR-100 — Document-index provider clients are owned by a narrow async managed-runtime boundary

- **Status:** Accepted
- **Context:** Chunk 89 can assemble a document vector index execution service from already-created provider clients plus already-constructed `DocumentVectorIndexRuntimeSettings`, but callers still had to construct and close those clients themselves. Folding environment loading into that seam would mix configuration discovery with object composition. Folding FastAPI lifespan into the same function would couple a reusable resource owner to one HTTP framework. A generic DI container, resource registry, provider registry, or `ManagedRuntime[T]` would invent an abstraction this repository does not own. Direct `AsyncOpenAI` / `AsyncQdrantClient` construction in API composition would widen the provider-SDK allowlist beyond the approved provider-composition modules.
- **Decision:**
  - Resource lifetime lives in a separate document-index-specific API composition module: `managed_document_vector_index_runtime` in `energy_trading.api.composition.document_vector_index_managed_runtime`.
  - The callable is an async context manager (`contextlib.asynccontextmanager`) and is keyword-only. It receives already-loaded `OpenAISettings`, `QdrantSettings`, and `DocumentVectorIndexRuntimeSettings`.
  - It does not load environment values, accept an `env_file`, accept caller-supplied clients, or accept loose model/Qdrant arguments.
  - Clients are created through existing `create_openai_client` and `create_qdrant_client`. Direct SDK client constructors are not used. Direct OpenAI/Qdrant SDK type imports are not added to this module.
  - Cleanup is registered immediately after each successful client creation via `AsyncExitStack.push_async_callback(...close)` because both pinned clients expose async `close()`.
  - Service construction delegates exactly once to `build_document_vector_index_configured_runtime`. Chunks 86, 87, and 89 retain object-composition responsibilities.
  - Expected cleanup order is LIFO: Qdrant then OpenAI, provided both were created. If OpenAI construction fails, later factories and the configured builder are not called. If Qdrant construction fails, the OpenAI client is still closed. If Chunk 89 fails, both created clients are closed. Consumer exceptions still close both clients and then propagate. If one cleanup raises, the other registered cleanup is still attempted and the cleanup exception is not suppressed.
  - Entering the context performs no provider I/O. The yielded service is constructed, not executed.
  - FastAPI lifespan, `create_app()`, HTTP routes, app state, and LangGraph remain unwired.
  - Generic lifecycle managers, DI containers, resource registries, and provider registries are rejected.
- **Consequences:** Callers can supply already-loaded typed settings and receive a lifecycle-owned `DocumentVectorIndexExecutionService`. Chunk 91 owns settings loading separately from this resource-lifetime seam. FastAPI integration, document acquisition, PDF/OCR, actual corpus indexing, collection-management strategy, and Regulatory contract-phase integration remain absent. Direct provider SDK API-composition imports remain limited to the existing approved provider-composition modules.

---

## ADR-101 — Document-index settings loading is composed above the managed runtime

- **Status:** Accepted
- **Context:** Chunk 90 can own document-index provider-client lifetime from already-loaded `OpenAISettings`, `QdrantSettings`, and `DocumentVectorIndexRuntimeSettings`, but callers still had to invoke the three existing typed loaders themselves. Folding environment discovery into the managed runtime would mix configuration loading with resource lifetime. Folding FastAPI lifespan into the same function would couple a reusable settings-to-runtime seam to one HTTP framework. A generic settings aggregator, runtime manager, DI container, or provider registry would invent an abstraction this repository does not own. Direct `os.environ` / `dotenv` parsing in API composition would bypass the published loaders.
- **Decision:**
  - Settings loading lives in a separate document-index-specific API composition module: `loaded_document_vector_index_runtime` in `energy_trading.api.composition.document_vector_index_loaded_runtime`.
  - The callable is a keyword-only async context manager (`contextlib.asynccontextmanager`). It exposes one `env_file: str | Path | None = ".env"` argument matching the existing three loader contracts and forwards that exact value to each loader.
  - It calls `load_openai_settings`, `load_qdrant_settings`, and `load_document_vector_index_runtime_settings` exactly once each, then delegates resource ownership and service construction to `managed_document_vector_index_runtime`.
  - It does not instantiate settings classes as a substitute for loaders, construct clients, import OpenAI/Qdrant SDK types, call client factories, construct provider adapters, or invoke Chunks 89/87/86 directly.
  - Loader validation failures propagate unchanged. An earlier loader failure does not fabricate settings or enter the managed runtime. Managed-runtime entry failures and consumer exceptions propagate according to normal context-manager semantics. This layer adds no `try/except` translation or suppression.
  - Entering the context performs no provider I/O and does not call `.execute(...)`, `.embed(...)`, or `.index(...)`. The yielded object is the exact `DocumentVectorIndexExecutionService` produced by Chunk 90.
  - FastAPI lifespan, `create_app()`, HTTP routes, app state, and LangGraph remain unwired.
  - Generic settings aggregators, runtime/lifecycle managers, DI containers, and provider registries are rejected.
- **Consequences:** Callers can supply an explicit settings source and receive a lifecycle-owned `DocumentVectorIndexExecutionService`. FastAPI integration, document acquisition, PDF/OCR, actual corpus indexing, collection-management strategy, and Regulatory contract-phase integration remain absent. Direct provider SDK API-composition imports remain limited to the existing approved provider-composition modules. Chunk 90 continues to own client creation and cleanup.

---

## ADR-102 — FastAPI lifecycle ownership is separated from document-index service exposure

- **Status:** Accepted
- **Context:** Chunk 91 can load typed document-index settings and own the managed runtime for an `async with` scope, but FastAPI process lifetime still had no dedicated seam. Installing that runtime into `create_app()` in the same slice would couple lifecycle ownership to HTTP application construction before the service-access mechanism is chosen. Storing the yielded service on `app.state`, yielding a Starlette lifespan-state dict, or inventing a generic lifespan/resource/DI framework would pre-commit a later architect-reviewed exposure path. Importing settings loaders, provider SDKs, or lower document-index layers in the FastAPI boundary would collapse Chunks 91/90/89/87/86.
- **Decision:**
  - FastAPI-compatible lifecycle ownership lives in a separate document-index-specific API composition module: `build_document_vector_index_lifespan` in `energy_trading.api.composition.document_vector_index_lifespan`.
  - The factory is synchronous and keyword-only. It reuses the existing Chunk 91 `env_file: str | Path | None = ".env"` contract and returns a callable compatible with FastAPI's `lifespan=` argument: `Callable[[FastAPI], AbstractAsyncContextManager[None]]`.
  - Constructing the returned callback loads no settings and enters no runtime. Only lifespan startup enters `loaded_document_vector_index_runtime`; lifespan shutdown exits it through ordinary async-context-manager semantics.
  - The composed service yielded by Chunk 91 is intentionally unused. This boundary does not write it to `app.state`, does not yield a lifespan-state dictionary, does not create a request-state key, and does not invoke `.execute(...)`, `.embed(...)`, or `.index(...)`.
  - The module may import FastAPI's application type and Chunk 91. It does not import settings loaders, settings objects, provider SDKs, client factories, adapters, or Chunks 90/89/87/86.
  - `create_app()` is unchanged and does not install this lifespan. HTTP routes, health, middleware, error handling, and LangGraph remain unwired.
  - Generic lifespan frameworks, service registries, DI containers, and resource managers are rejected.
- **Consequences:** FastAPI-compatible lifecycle ownership can be proven independently of service exposure. `create_app()` installation, the service-access mechanism, route/dependency wiring, LangGraph routing, document acquisition, PDF/OCR, and actual corpus indexing remain deferred. Direct provider SDK API-composition imports remain limited to the existing approved provider-composition modules. Chunk 91 continues to own settings loading; Chunk 90 continues to own client lifetime.

---

## ADR-103 — Production FastAPI lifespan composition nests Regulatory outside document-index without a generic lifecycle framework

- **Status:** Accepted
- **Context:** FastAPI supports one application lifespan callback. Production `create_app()` already installs `build_regulatory_intelligence_lifespan`, which owns published Regulatory query-service exposure. Chunk 92 added `build_document_vector_index_lifespan` without installing it. Replacing the Regulatory lifespan would drop published query behavior. Installing the document-index lifespan beside it is not possible at the FastAPI application boundary. A generic `compose_lifespans(...)`, lifespan registry, resource manager, or DI container would invent a framework this repository does not own. Sharing OpenAI/Qdrant clients across the two runtimes would collapse separately published lifetime seams.
- **Decision:**
  - Production-specific nested composition lives in `build_production_lifespan` in `energy_trading.api.composition.production_lifespan`.
  - The factory is synchronous and keyword-only. It reuses the existing `env_file: str | Path | None = ".env"` contract and returns a FastAPI-compatible callback: `Callable[[FastAPI], AbstractAsyncContextManager[None]]`.
  - It delegates only to the two published child factories, forwarding the exact supplied `env_file` unchanged, and nests Regulatory as the outer context and Document Vector Index as the inner context. The same FastAPI `app` is passed to both callbacks. The composite yields `None`.
  - Constructing the factory does not load settings, enter either runtime, create clients, or invoke provider operations. Child lifespan modules retain their own runtime ownership. Ordinary nesting teardown is preserved; lifecycle exceptions are not caught or remapped.
  - This is not a reusable lifespan framework, service locator, or client-pooling refactor. There is no `app.state` assignment in this module.
  - `create_app()` remained unchanged in Chunk 93 and continued to install `build_regulatory_intelligence_lifespan` directly. Installation of the composite was deferred to Chunk 94.
- **Consequences:** Both published lifespans can be owned together without replacing Regulatory behavior. Direct provider SDK API-composition imports remain limited to the existing approved provider-composition modules.

---

## ADR-104 — Production create_app installs the published composite lifespan without duplicating child nesting

- **Status:** Accepted
- **Context:** Chunk 93 published `build_production_lifespan` as the production-specific nesting seam, but `create_app()` still defaulted directly to `build_regulatory_intelligence_lifespan`. Reproducing child-lifespan `async with` nesting inside `app.py` would duplicate Chunk 93. Importing the child factories into `app.py` would collapse that composition boundary. Dropping the keyword-only `lifespan` override would force offline HTTP tests onto provider credentials. Exposing or executing the Document Vector Index service would pre-commit an indexing API that is not authorized.
- **Decision:**
  - Production `create_app()` defaults to `build_production_lifespan()` when no explicit `lifespan` is supplied.
  - A caller-supplied `lifespan` still replaces that default exactly. If `lifespan is not None`, `build_production_lifespan()` is not called.
  - `app.py` does not import `build_regulatory_intelligence_lifespan` or `build_document_vector_index_lifespan` and does not reproduce nested child composition.
  - `create_app()` construction remains lazy: it may construct the composite callback, but it does not load Regulatory or document-index settings, create OpenAI/Qdrant clients, execute provider calls, or index anything.
  - Regulatory query-router installation and lifespan-owned `app.state` exposure are unchanged. The Document Vector Index service remains unexposed and is not executed.
- **Consequences:** Entering the real production application lifespan enters both published child runtimes through Chunk 93. Offline tests can still inject a no-op lifespan. Document-index indexing HTTP routes, shared-client refactoring, and automatic indexing remain deferred.

---

## ADR-105 — Document-index FastAPI app.state exposes the exact lifespan-scoped execution service

- **Status:** Accepted
- **Context:** Chunk 94 enters the document-index lifecycle through `create_app` → `build_production_lifespan` → `build_document_vector_index_lifespan` → `loaded_document_vector_index_runtime`, but the exact yielded `DocumentVectorIndexExecutionService` was discarded. ADR-102 separated FastAPI lifecycle ownership from service exposure. Regulatory already publishes its query service on lifespan-scoped `app.state`. Inventing a generic service registry, DI container, or shared state map would collapse those independently owned attributes. Adding an accessor, HTTP route, or automatic `execute(...)` would expand beyond lifespan-scoped exposure.
- **Decision:**
  - The document-index lifespan callback accepts the real FastAPI `app`, enters `loaded_document_vector_index_runtime` exactly once, captures the exact yielded `DocumentVectorIndexExecutionService`, stores that identity on `app.state.document_vector_index_execution_service`, yields `None`, and deletes that attribute in `finally` before the loaded runtime exits.
  - Factory construction remains lazy. The module does not wrap, proxy, reconstruct, adapt, or invoke the service.
  - Ownership is exclusively `document_vector_index_lifespan.py`. `app.py` and `production_lifespan.py` do not assign or delete the attribute. Regulatory continues to own `app.state.regulatory_intelligence_query_execution_service` independently.
  - No typed accessor, FastAPI dependency, HTTP route, automatic indexing, or generic service registry is added.
- **Consequences:** Production now owns both runtimes, and the exact document-index execution service is available on application state only while that child lifespan is active. Accessor, HTTP ingestion, corpus indexing, PDF/OCR, and LangGraph remain deferred.

---

## ADR-106 — Document-index request-time service access is a narrow API dependency boundary

- **Status:** Accepted
- **Context:** Chunk 95 stores the exact lifespan-managed `DocumentVectorIndexExecutionService` on `app.state.document_vector_index_execution_service` while the document-index lifespan is active. HTTP handlers still needed a published, typed way to read that object. A global singleton, service registry, DI container, generic state accessor, or production `Depends(...)`/route in the same slice would either invent abstractions this repository does not own or pre-commit an HTTP indexing contract. Raising `HTTPException`, `AttributeError`, or `RuntimeError` from the accessor would leak transport or runtime internals into a request-time application boundary.
- **Decision:**
  - Request-time lookup is a dedicated API dependency function `get_document_vector_index_execution_service(request: Request) -> DocumentVectorIndexExecutionService`.
  - The accessor reads the exact published state key and returns that exact service identity. It does not wrap, proxy, clone, or reconstruct the object.
  - Missing or wrong-type state fails closed as existing `DependencyUnavailableError` with sanitized message `Document Vector Index service is unavailable.` and published code `dependency_unavailable`. No new exception class is introduced. HTTP translation remains in the existing API mapping layer (503).
  - The accessor is read-only. It does not assign or delete application state, enter or exit lifecycle, load settings, construct clients, or invoke the service.
  - There is no global singleton, service registry, service locator, or generic DI container. Production code does not wrap the accessor in `Depends(...)` and does not add an HTTP document-index route.
- **Consequences:** Active FastAPI requests can resolve the lifespan-scoped document-index execution service through a typed reader. HTTP indexing transport, route installation, automatic indexing, corpus ingestion, PDF/OCR, and LangGraph remain deferred.

---

## ADR-107 — Document-index HTTP request transport is an API-owned already-normalized chunk contract

- **Status:** Accepted
- **Context:** Chunk 96 published a typed request-time accessor for the lifespan-scoped `DocumentVectorIndexExecutionService`. An HTTP indexing route still needs a public request body that FastAPI can validate. Reusing application `ExtractedDocumentChunk` as the HTTP model would leak application DTO ownership across the API boundary. Adding file-upload, path, URL, provider, embedding, or Qdrant fields would invent an acquisition/indexing surface that is not authorized. Adding a route, mapper, or success response in the same slice would pre-commit HTTP execution and response semantics while `execute(...)` still returns `None`.
- **Decision:**
  - The API layer owns frozen Pydantic request DTOs `DocumentVectorIndexChunkRequest` and `DocumentVectorIndexRequest` in `api/schemas`.
  - Chunk fields are exactly the already-normalized extracted-chunk shape: `document_id`, `chunk_id`, `text`, `ordinal`, and optional `page_number`. The outer request field is exactly `chunks: tuple[DocumentVectorIndexChunkRequest, ...]`.
  - Unknown fields are forbidden. The models do not accept raw files, bytes, paths, URLs, MIME types, OCR options, provider/model identifiers, vectors, embeddings, scores, or metadata bags.
  - FastAPI transport does not accept `ExtractedDocumentChunk` as the public request model. No production mapper, route, accessor usage, `.execute(...)`, or response DTO is added in this slice.
- **Consequences:** HTTP clients can be described against a narrow already-normalized chunk request contract. Indexing route installation, response semantics, document acquisition/PDF/OCR, automatic indexing, and LangGraph remain deferred.

---

## ADR-108 — Document-index HTTP indexing is an unwired route over already-normalized chunks

- **Status:** Accepted
- **Context:** Chunk 97 published API-owned request DTOs for already-normalized extracted chunks. Chunk 96 published a typed accessor for the lifespan-scoped `DocumentVectorIndexExecutionService`. An HTTP route is needed to connect those surfaces without installing production exposure, inventing a success payload, or accepting raw document upload. Reusing a generic mapper, reading `app.state` in the handler, or calling embedding/Qdrant ports directly would collapse the published boundaries.
- **Decision:**
  - The API layer owns a dedicated `APIRouter` that accepts `DocumentVectorIndexRequest`, resolves the service through `Depends(get_document_vector_index_execution_service)`, and explicitly constructs `ExtractedDocumentChunk` values field-by-field.
  - The handler awaits the published `execute(*, chunks=...)` exactly once and returns HTTP 204 No Content because the application service returns `None`.
  - There is no response DTO, raw file/upload surface, or generic mapper. Application and provider exceptions are not translated locally.
  - Production `create_app()` does not import or `include_router` this module. Route existence is not production installation.
- **Consequences:** The indexing HTTP boundary can be unit-tested independently. Production router installation, corpus ingestion, PDF/OCR, automatic indexing, and LangGraph remain deferred.

---

## ADR-109 — Document Vector Index production router installation

- **Status:** Accepted
- **Context:** Chunk 98 published a thin Document Vector Index HTTP indexing router, but production `create_app()` still installed only health and Regulatory Intelligence. Isolated tests could mount the endpoint; the production factory did not. Reconstructing the path, wrapping the accessor, moving provider setup into `create_app()`, or introducing a generic router registry would expand this composition slice.
- **Decision:**
  - Production `create_app()` imports the existing `router` from `api/routers/document_vector_index.py` as `document_vector_index_router` and includes it once with `prefix=resolved_settings.api_prefix`, the same prefix used by health and Regulatory Intelligence.
  - The handler, DTOs, accessor, HTTP method, endpoint path, 204 mapping, and explicit `ExtractedDocumentChunk` projection remain unchanged. No second prefix is added in `create_app()`.
  - Construction remains lazy. The existing keyword-only `lifespan` seam remains. The published document-index lifespan still owns service lifecycle. `create_app()` still does not load document-index/OpenAI/Qdrant settings, construct clients, call composition builders, assign `app.state`, or invoke `.execute`.
- **Consequences:** `POST /api/v1/document-vector-index/index` is reachable through the production factory when the default prefix is `/api/v1`. Execution still depends on the lifespan-scoped service. The request body remains already-normalized chunks only. Offline tests can inject a no-op lifespan and keep health credential-free; missing service state maps to the published 503. Corpus ingestion, PDF/OCR, automatic/background/startup indexing, reindex/replace/delete, Qdrant collection management, verified Armenian DAM rules, Regulatory LangGraph wiring, and Pricing & Sales remain deferred.

---

## ADR-110 — Concrete PDF text-layer extraction adapter, no OCR, unwired

- **Status:** Accepted
- **Context:** Chunk 12 published `DocumentExtractionPort` and canonical `ExtractedDocumentChunk` / `DocumentExtractionResult` contracts. Regulatory Intelligence and document-index HTTP still consume already-normalized chunks. Corpus ingestion cannot start from application-layer PDF parsing, OCR, or a generic document-loader framework without collapsing the ACL. A first concrete adapter is needed for PDFs that already contain a text layer, without wiring extraction into `create_app()`, indexing, OpenAI, Qdrant, or LangGraph.
- **Decision:**
  - Add exactly one production PDF library, `pypdf`, for text-layer extraction. Do not add OCR, Tesseract, cloud OCR, LangChain document loaders, or a second PDF library.
  - Implement `PdfTextExtractionAdapter` in `infrastructure/adapters/unstructured/pdf_text_extraction.py`. It structurally satisfies `DocumentExtractionPort` without subclassing the Protocol.
  - Constructor injection owns the local `.pdf` `Path`, opaque `document_id`, and `source_name`. Public `extract()` remains `async extract() -> DocumentExtractionResult` and offloads blocking parse/extraction through `asyncio.to_thread`.
  - Chunking is deterministic and page-based: one chunk per non-empty normalized page; `chunk_id` is `<document_id>:page:<page_number>`; `ordinal` is zero-based among emitted chunks; `page_number` is one-based physical PDF page. Blank pages are skipped, not failures.
  - A readable PDF with no extractable text returns empty chunks plus a sanitized `pdf_no_extractable_text` diagnostic and no DLQ, matching the published "document that yields no normalized text" result case. Invalid/corrupt/non-PDF bytes return empty chunks, a sanitized `pdf_invalid` diagnostic, and opaque `pdf://{source_name}/source` DLQ metadata. Missing/unreadable files raise sanitized `DependencyUnavailableError`. Page `extract_text` parser failures fail closed at document level.
  - Filesystem paths, raw PDF bytes, parser exceptions, and OCR never appear on application DTOs, diagnostics, error messages, or `DLQRecord.payload_reference`. The adapter does not persist DLQ records.
  - The adapter remains unwired from `create_app()`, Regulatory runtime, document-index runtime, `DocumentVectorIndexExecutionService`, LangGraph, OpenAI, and Qdrant. No HTTP extraction endpoint or settings are added.
- **Consequences:** Local text-layer PDFs can be converted into existing canonical chunks in tests and future composition. OCR, scanned documents, URL/HTTP acquisition, automatic corpus ingestion, production wiring of extraction-to-index composition, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-111 — Application Document Extraction-to-Index Execution Composition

- **Status:** Accepted
- **Context:** Chunk 12 published `DocumentExtractionPort` / `DocumentExtractionResult`. Chunk 85 published `DocumentVectorIndexExecutionService` over already-normalized chunks. Chunk 100 published an unwired PDF text-layer adapter that can return non-empty chunks, empty chunks plus diagnostics, or empty chunks plus DLQ metadata. Callers still had no application-owned use case that composes extraction into indexing without inventing a generic document pipeline, FastAPI route, or automatic corpus ingestion. Wiring that composition into `create_app()`, lifespan, OpenAI, Qdrant, or LangGraph would collapse independently owned boundaries.
- **Decision:**
  - Application owns `DocumentExtractionIndexExecutionService` in `application/orchestration/document_extraction_index_execution.py`.
  - Constructor dependencies are exactly `DocumentExtractionPort` and `DocumentVectorIndexExecutionService`.
  - The only public operation is `async execute(self) -> DocumentExtractionResult`. It accepts no runtime source, path, or bytes.
  - `execute` awaits `DocumentExtractionPort.extract()` exactly once, then awaits `DocumentVectorIndexExecutionService.execute(chunks=result.chunks)` only when `result.chunks` is non-empty, and returns the original `DocumentExtractionResult` object unchanged.
  - Empty `chunks=()` does not invoke index execution. Extraction diagnostics and DLQ records are not rewritten, dropped, or converted into indexing failures.
  - Extraction and indexing exceptions propagate unchanged. There is no local `try/except`, retry, fallback, or new application error.
  - The service remains unwired from `create_app()`, FastAPI routes, production lifespan, Regulatory runtime, document-index runtime composition, LangGraph, `PdfTextExtractionAdapter`, OpenAI, and Qdrant. No composition root, settings, or HTTP endpoint is added.
- **Consequences:** Callers that later compose this service can extract then conditionally index through published application boundaries. Automatic corpus ingestion, OCR, URL/HTTP acquisition, production wiring, collection management, reindex/delete/replace, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-112 — API PDF Extraction-to-Index Composition Root

- **Status:** Accepted
- **Context:** Chunk 100 published `PdfTextExtractionAdapter` for constructor-configured local text-layer PDFs. Chunk 101 published application-owned `DocumentExtractionIndexExecutionService` over `DocumentExtractionPort` plus `DocumentVectorIndexExecutionService`. Callers still had no API composition root that constructed that concrete PDF adapter into the published extraction-to-index service without inventing a generic document pipeline, executing extraction/indexing, loading settings, constructing OpenAI/Qdrant clients, or wiring `create_app()`.
- **Decision:**
  - API owns `build_pdf_document_extraction_index_execution` in `api/composition/pdf_document_extraction_index.py`.
  - The function is synchronous and keyword-only. Inputs are `path: Path`, `document_id: str`, `source_name: str`, and an already-constructed `DocumentVectorIndexExecutionService`. The return type is `DocumentExtractionIndexExecutionService`.
  - Construction sequence is exactly one `PdfTextExtractionAdapter(path=..., document_id=..., source_name=...)` then one `DocumentExtractionIndexExecutionService(adapter, index_execution_service)`. The supplied index execution service identity is preserved. The optional adapter test clock is not exposed.
  - The builder does not call `.extract()` or `.execute()`, inspect file existence, open the PDF, embed, index, load settings, or construct provider clients. Construction therefore works when the supplied PDF path does not exist.
  - The builder remains unwired from `create_app()`, FastAPI routes, production lifespan, `app.state`, dependency accessors, Regulatory runtime, document-index runtime lifecycle, and LangGraph. No owner/lifecycle, route, or startup execution is added.
- **Consequences:** Callers can later compose a local PDF path into the published extraction-to-index application service. OCR, URL/file-upload/directory acquisition, automatic/startup/background corpus ingestion, production wiring, collection management, reindex/replace/delete, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-113 — Settings-Loaded PDF Extraction-to-Index Runtime Composition

- **Status:** Accepted
- **Context:** Chunk 91 published `loaded_document_vector_index_runtime`, which loads typed settings and yields `DocumentVectorIndexExecutionService` while the existing managed runtime owns provider-client lifetime. Chunk 102 published `build_pdf_document_extraction_index_execution`, which constructs `PdfTextExtractionAdapter` plus `DocumentExtractionIndexExecutionService` from a local path, identities, and an already-constructed index execution service. Callers still had no settings-loaded composition that nested those two published seams without executing extraction/indexing, inventing PDF-specific settings, constructing OpenAI/Qdrant clients, duplicating settings loading, or wiring `create_app()`.
- **Decision:**
  - API owns `loaded_pdf_document_extraction_index_runtime` in `api/composition/pdf_document_extraction_index_loaded_runtime.py`.
  - The function is a keyword-only async context manager. Inputs are `path: Path`, `document_id: str`, `source_name: str`, and the existing `env_file: str | Path | None = ".env"` contract from `loaded_document_vector_index_runtime`. The yielded type is `DocumentExtractionIndexExecutionService`.
  - The context manager enters `loaded_document_vector_index_runtime(env_file=env_file)` exactly once, calls `build_pdf_document_extraction_index_execution` exactly once with the supplied path/identities and the exact yielded index execution service, and yields that builder result unchanged. Inner runtime teardown occurs after the outer yield, including when the Chunk 102 builder raises.
  - Chunk 103 does not own provider clients, close clients, register cleanup, load settings itself, call `.extract()` or `.execute()`, or inspect the filesystem. Provider lifetime remains owned by the existing document-index loaded/managed chain. No PDF-specific environment variables are added.
  - The runtime remains unwired from `create_app()`, FastAPI routes, production lifespan, `app.state`, dependency accessors, Regulatory runtime, and LangGraph. No lifespan factory, accessor, route, or startup execution is added.
- **Consequences:** Callers can later obtain a constructed PDF extraction-to-index application service from settings plus a local path without entering real extraction or indexing in this composition layer. OCR, URL/file-upload/directory acquisition, automatic/startup/background corpus ingestion, production wiring, collection management, reindex/replace/delete, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-114 — Explicit One-Shot Loaded PDF Extraction-to-Index Execution

- **Status:** Accepted
- **Context:** Chunk 101 published application-owned `DocumentExtractionIndexExecutionService.execute()`, which extracts once and indexes only non-empty chunks. Chunk 103 published `loaded_pdf_document_extraction_index_runtime`, which constructs that service from settings plus a local PDF path without invoking it. Callers still had no explicit one-shot API composition function that entered that loaded runtime and executed the application use case exactly once without inventing HTTP upload, startup/background ingestion, directory scanning, retry/fallback, or `create_app()` wiring.
- **Decision:**
  - API owns `execute_loaded_pdf_document_extraction_index` in `api/composition/pdf_document_extraction_index_execute.py`.
  - The function is keyword-only and async. Inputs are `path: Path`, `document_id: str`, `source_name: str`, and the existing `env_file: str | Path | None = ".env"` contract from Chunk 103. The return type is `DocumentExtractionResult`.
  - The function enters `loaded_pdf_document_extraction_index_runtime(...)` exactly once, awaits `service.execute()` exactly once with no arguments, and returns that exact result object. Nested extraction and index-execution rules remain owned by Chunk 101. Provider lifetime remains owned by the existing document-index loaded/managed chain.
  - Runtime-entry failures and `execute()` failures propagate unchanged. Inner runtime teardown still occurs after a failed `execute()`. There is no local `try/except`, retry, fallback, result reconstruction, or new diagnostic.
  - The function remains unwired from `create_app()`, FastAPI routes, production lifespan, `app.state`, dependency accessors, Regulatory runtime, LangGraph, scheduler, background tasks, and n8n. No automatic/startup/background caller is installed.
- **Consequences:** An explicit external caller can now run one local text-layer PDF through extraction → embedding → vector-index execution. OCR, URL/file-upload/directory acquisition, automatic/startup/background corpus ingestion, production trigger wiring, collection management, reindex/replace/delete, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-115 — Qdrant Document Collection Readiness Verification

- **Status:** Accepted
- **Context:** ADR-005/032/033/034 remain the Qdrant direction: official async client, insert-only document adapters, and test-only collection provisioning. Index and search still assume a future-provisioned collection. Callers had no infrastructure-only way to verify that an already-created collection exists and exposes the unnamed dense-vector size expected by those adapters without inventing collection managers, choosing a production distance, or wiring startup/HTTP/LangGraph.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, and ADR-034 remain Accepted and are not superseded. This chunk does not provision collections and does not select a production distance.
  - Infrastructure owns `verify_qdrant_document_collection_ready` in `infrastructure/vector_store/qdrant/collection_readiness.py`. It is a keyword-only async function, not an application port and not a manager/registry/lifecycle service.
  - Inputs are an already-created `AsyncQdrantClient` plus existing `QdrantDocumentVectorConfig`. The function does not construct or close the client, load settings, or inspect the environment. Chunk 107 later added a required caller-supplied expected `Distance` without changing those ownership rules.
  - Readiness is one `get_collection(collection_name=config.collection_name)` metadata lookup. Compatible unnamed dense configuration is SDK `VectorParams` whose `size` equals `config.vector_size`. The function returns `None`.
  - Named-vector mappings, sparse-only/missing dense configuration, malformed metadata, missing collections, and provider call failures fail closed as sanitized `DependencyUnavailableError`. The verifier does not select a named vector.
  - The module may import/inspect `VectorParams` to recognize the unnamed dense shape. It must not construct `VectorParams` and must not create, update, or delete collections or payload indexes. Chunk 107 later required a caller-supplied expected `Distance` without making this verifier choose a production metric.
  - Index/search adapters remain unchanged and do not call this verifier. `create_app()`, production/document-index/Regulatory lifespans and runtimes, Chunk 104 execution, HTTP routers, and LangGraph remain unwired. No automatic startup readiness occurs.
- **Consequences:** Explicit callers can preflight an already-provisioned document collection without mutating Qdrant. Chunk 106 later added a separate create-only mutation; the verifier remains independent and still does not create collections. Chunk 107 later required exact expected distance alongside vector size. Automatic production collection provisioning, production distance selection, payload-index provisioning, automatic startup checks, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-116 — Explicit Qdrant Document Collection Creation

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, and a separate read-only readiness verifier. Callers had no infrastructure-only way to create a new unnamed dense document collection from an explicit vector size plus an explicit caller-selected Qdrant distance without inventing collection managers, defaulting a production metric, probing existence, or wiring startup/HTTP/LangGraph.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, and ADR-115 remain Accepted and are not superseded.
  - Chunk 105 remains verify-only. Chunk 106 is create-only. They must not call each other. This chunk does not introduce `ensure_qdrant_document_collection`.
  - Infrastructure owns `create_qdrant_document_collection` in `infrastructure/vector_store/qdrant/collection_creation.py`. It is a keyword-only async function, not an application port and not a manager/registry/lifecycle/provisioner service.
  - Inputs are an already-created `AsyncQdrantClient`, existing `QdrantDocumentVectorConfig`, and an explicit caller-supplied Qdrant `Distance`. The function does not construct or close the client, load settings, or inspect the environment.
  - Production constructs exactly one unnamed/default dense `VectorParams` with `size=config.vector_size` and `distance=distance`, then calls `create_collection` exactly once with `collection_name=config.collection_name` and that `vectors_config`. The function returns `None`.
  - There is no existence lookup (`get_collection` / `get_collections` / `collection_exists`), no recreate/update/delete, no payload-index mutation, and no idempotent reconciliation. An already-existing collection is a provider creation failure.
  - The caller-supplied `Distance` is forwarded unchanged. Production does not default COSINE/DOT/EUCLID/MANHATTAN, does not translate metrics, and does not add distance to settings or `QdrantDocumentVectorConfig`.
  - Provider creation failures become sanitized `DependencyUnavailableError`. The public message must not leak collection name, host, API key, provider text, `VectorParams` repr, or the distance value.
  - Index/search adapters remain unchanged and do not call this function. `create_app()`, production/document-index/Regulatory lifespans and runtimes, Chunk 104 execution, Chunk 105 readiness, HTTP routers, and LangGraph remain unwired. Production still performs zero automatic collection creation.
- **Consequences:** Explicit callers can create a document collection once when they already know the vector size and have chosen a Qdrant distance. Automatic ensure/startup provisioning, production distance policy, collection migration, payload indexes, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-117 — Explicit Expected Distance in Qdrant Collection Readiness

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only collection mutation with explicit `Distance`, and a separate read-only readiness verifier. After Chunk 106, creation required `(config.vector_size, explicit distance)` while readiness still checked size only. That left an invariant gap: a collection created with one metric could pass readiness even if the caller expected another.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, and ADR-116 remain Accepted and are not superseded.
  - Chunk 107 evolves the existing `verify_qdrant_document_collection_ready` function. It does not add a second verifier, an application port, a manager, or `verify_collection_compatible`.
  - The public signature is keyword-only `client`, `config`, and required `distance: Distance` with no default. The caller supplies expected Qdrant `Distance`. Production does not default COSINE/DOT/EUCLID/MANHATTAN, does not translate metrics, and does not add distance to settings, env, `QdrantDocumentVectorConfig`, `QdrantSettings`, `DocumentVectorIndexRuntimeSettings`, or `RegulatoryIntelligenceRuntimeSettings`.
  - Readiness remains one `get_collection(collection_name=config.collection_name)` metadata lookup. Compatible unnamed dense configuration is SDK `VectorParams` whose `size` equals `config.vector_size` and whose `distance` equals the caller-supplied expected `Distance`. The function returns `None` only when both match exactly.
  - Named-vector mappings, sparse-only/missing dense configuration, malformed metadata, size mismatch, distance mismatch, missing collections, and provider call failures fail closed as the same sanitized `DependencyUnavailableError("Document vector collection is unavailable.")`. Local compatibility failures do not fabricate a cause. Provider exceptions remain chained `from exc`.
  - The module may import `Distance` and `VectorParams` because it is Qdrant infrastructure. It must not construct `VectorParams`, must not hardcode `Distance` members, and must not create, update, delete, or recreate collections.
  - Chunk 106 remains create-only. Chunk 107 remains verify-only. They must not call each other. This chunk does not introduce `ensure_qdrant_document_collection` or any verify-then-create composition.
  - Symmetry:
    - Chunk 106 creation: `(config.vector_size, explicit distance)`
    - Chunk 107 readiness: `(config.vector_size, explicit expected distance)`
  - Index/search adapters remain unchanged and do not call this verifier. `create_app()`, production/document-index/Regulatory lifespans and runtimes, Chunk 104 execution, Chunk 106 creation, HTTP routers, and LangGraph remain unwired. No automatic startup readiness occurs.
- **Consequences:** Explicit callers can preflight an already-provisioned document collection against both vector size and a chosen Qdrant metric without mutating Qdrant or selecting a production default. Automatic production collection provisioning, production distance policy, payload-index provisioning, automatic startup checks, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-118 — Non-Destructive Qdrant Document Collection Ensure

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116/117 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only collection mutation with explicit `Distance`, and verify-only readiness with explicit expected `Distance`. Callers had no infrastructure-only way to create a missing unnamed dense document collection or verify a present one without inventing collection managers, defaulting a production metric, reconciling races, or wiring startup/HTTP/LangGraph.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, ADR-116, and ADR-117 remain Accepted and are not superseded.
  - Chunk 106 remains create-only. Chunk 107 remains verify-only. Chunk 108 is create-if-missing / verify-if-present orchestration and must not duplicate create or verify logic.
  - Infrastructure owns `ensure_qdrant_document_collection_ready` in `infrastructure/vector_store/qdrant/collection_ensure.py`. It is a keyword-only async function, not an application port and not a manager/registry/lifecycle/provisioner service.
  - Inputs are an already-created `AsyncQdrantClient`, existing `QdrantDocumentVectorConfig`, and an explicit caller-supplied Qdrant `Distance`. The function does not construct or close the client, load settings, or inspect the environment.
  - Control flow is one `collection_exists(collection_name=config.collection_name)` probe. `False` awaits `create_qdrant_document_collection` once with the same `client`, `config`, and `distance`, then returns `None`. `True` awaits `verify_qdrant_document_collection_ready` once with those same values, then returns `None`. Successful creation is not followed by readiness in this chunk.
  - The caller-supplied `Distance` is forwarded unchanged. Production does not default COSINE/DOT/EUCLID/MANHATTAN, does not translate metrics, and does not add distance to settings or `QdrantDocumentVectorConfig`.
  - An incompatible existing collection (wrong size, wrong distance, named vectors, sparse-only/malformed metadata, or verifier provider failure) fails closed through Chunk 107. Ensure does not delete, recreate, update, repair, migrate, rename, alias, or retry creation.
  - Existence-probe provider failures (`UnexpectedResponse`, `ResponseHandlingException`, `ResourceExhaustedResponse`) become sanitized `DependencyUnavailableError("Document vector collection availability could not be determined.")` with causal chaining. Create and verify `DependencyUnavailableError` values propagate unchanged. Ensure does not catch and wrap those delegate errors.
  - Concurrent create/disappear races are not reconciled. A 409 after a `False` probe remains the Chunk 106 creation failure. A vanished collection after a `True` probe remains the Chunk 107 readiness/provider failure. There is no distributed lock, Redis lock, advisory lock, second existence check, or retry.
  - The ensure module may import Qdrant `Distance` because it is Qdrant infrastructure. It must not import or construct `VectorParams` and must not call `create_collection` or `get_collection` directly. The only direct client operation is `collection_exists`.
  - Index/search adapters remain unchanged and do not call this function. Chunk 106 creation and Chunk 107 readiness must not import ensure. `create_app()`, production/document-index/Regulatory lifespans and runtimes, Chunk 104 execution, HTTP routers, and LangGraph remain unwired. Production still performs zero automatic collection provisioning.
- **Consequences:** Explicit callers can non-destructively ensure a document collection when they already know the vector size and have chosen a Qdrant distance. Automatic startup/API/LangGraph provisioning, production distance policy, collection migration, payload indexes, race retries, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-119 — Explicit Qdrant Document-Vector Distance Configuration

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116/117/118 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only mutation, verify-only readiness, and create-if-missing / verify-if-present ensure. Chunks 106–108 all require an explicit Qdrant `Distance` argument and must not default COSINE/DOT/EUCLID/MANHATTAN. Callers had no validated configuration contract for that metric and no outer mapping from a provider-neutral value onto the Qdrant SDK enum. Putting distance on connection `QdrantSettings` would make it globally mandatory for unrelated HTTP-client consumers. Hardcoding a production metric in infrastructure or composition would select architecture policy that ADR-118 deferred.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, ADR-116, ADR-117, and ADR-118 remain Accepted and are not superseded.
  - Chunk 109 introduces explicit validated distance configuration. Canonical values are exactly `cosine`, `dot`, `euclid`, and `manhattan`. There are no aliases (`cos`, `l2`, `euclidean`, `inner-product`, `ip`, `default`, `auto`) and no default.
  - Shared/provider-neutral config owns `QdrantDocumentVectorDistance` and `QdrantDocumentVectorDistanceSettings` in `shared/config/qdrant.py`. The required field is `document_vector_distance` loaded from `QDRANT_DOCUMENT_VECTOR_DISTANCE`. This module does not depend on the Qdrant SDK.
  - The setting is a narrow extra contract, not a new field on `QdrantSettings`, `DocumentVectorIndexRuntimeSettings`, or `RegulatoryIntelligenceRuntimeSettings`. Connection settings remain usable without a metric.
  - Outer composition owns `map_qdrant_document_vector_distance(*, distance: QdrantDocumentVectorDistance) -> Distance` in `api/composition/qdrant_document_vector_distance.py`. Mapping is deterministic and explicit: `cosine` → `Distance.COSINE`, `dot` → `Distance.DOT`, `euclid` → `Distance.EUCLID`, `manhattan` → `Distance.MANHATTAN`. Unknown values fail closed rather than selecting a metric.
  - Concrete Qdrant `Distance` members are allowed in production only inside that mapping table. Chunk 106–108 primitives still must not hardcode those members.
  - No ensure/runtime/startup wiring occurs. The mapper does not call create, verify, or ensure. `create_app()`, production/document-index/Regulatory lifespans and runtimes, PDF extraction/index execution, HTTP routers, and LangGraph remain unwired. No production metric is selected by architecture. Deployment supplies the choice.
  - Role separation:
    - Chunk 106 = create mechanism
    - Chunk 107 = verify mechanism
    - Chunk 108 = ensure orchestration
    - Chunk 109 = explicit distance configuration + provider mapping
    - Chunk 110 = configured document-index ensure composition (unwired)
- **Consequences:** Callers can validate a document-vector distance independently of Qdrant connection settings and translate it to the SDK enum without inventing a default. Automatic provisioning, production distance policy, collection migration, and Pricing & Sales remain deferred. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-120 — Configured Document-Index Qdrant Collection Ensure Composition

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116/117/118/119 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only mutation, verify-only readiness, create-if-missing / verify-if-present ensure, and explicit provider-neutral distance configuration with no default. Callers who already hold an `AsyncQdrantClient`, `DocumentVectorIndexRuntimeSettings`, and `QdrantDocumentVectorDistanceSettings` had no API composition seam that constructed `QdrantDocumentVectorConfig`, mapped the configured metric through Chunk 109, and delegated once to Chunk 108. Wiring that path into production lifespan, managed runtime, settings loaders, or `create_app()` would select automatic provisioning that those ADRs deferred.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, ADR-116, ADR-117, ADR-118, and ADR-119 remain Accepted and are not superseded.
  - Chunk 110 introduces API composition `ensure_configured_document_vector_index_collection_ready` in `api/composition/document_vector_index_collection_ensure.py`. It is a keyword-only async function, not a manager, registry, factory hierarchy, or DI container.
  - Inputs are an already-created `AsyncQdrantClient`, already-constructed `DocumentVectorIndexRuntimeSettings`, and already-constructed `QdrantDocumentVectorDistanceSettings`. The function does not load environment or settings, does not accept `env_file`, and does not construct or close clients.
  - It constructs exactly one existing `QdrantDocumentVectorConfig` from `runtime_settings.qdrant_collection_name` and `runtime_settings.qdrant_vector_size`. The document-embedding model does not participate.
  - It maps `distance_settings.document_vector_distance` through published `map_qdrant_document_vector_distance` once. It does not locally reproduce the mapping table or default COSINE or any other metric.
  - It awaits `ensure_qdrant_document_collection_ready` once with the exact injected client, the newly constructed config, and the mapped Qdrant `Distance`, then returns `None`.
  - It does not call `create_qdrant_document_collection`, `verify_qdrant_document_collection_ready`, or `collection_exists` directly. Published sanitized errors, including `DependencyUnavailableError`, propagate unchanged.
  - Concrete Qdrant `Distance.COSINE` / `DOT` / `EUCLID` / `MANHATTAN` remain confined to the Chunk 109 mapper. This composition imports `AsyncQdrantClient` only as an injected type.
  - `create_app()`, production/document-index/Regulatory lifespans, PDF extraction/index execution, HTTP routers, API dependencies, and LangGraph do not call this function directly. Chunk 111 later authorized the existing document-index managed runtime to await it on the managed Qdrant client. Regulatory collection provisioning remains out of scope. Collection migration, delete/recreate/update, race retry/locking, payload indexes, aliases, schema versioning, OCR, automatic corpus scanning/indexing, and Pricing & Sales remain deferred.
- **Consequences:** Explicit callers can provision or verify the document-index collection from already-constructed settings without inventing a default metric or a generic collection manager. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-121 — Document Vector Index Managed Runtime Owns Collection Readiness

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116/117/118/119/120 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only mutation, verify-only readiness, create-if-missing / verify-if-present ensure, explicit provider-neutral distance configuration with no default, and a configured document-index ensure composition. Chunk 110 left that composition unwired from runtime. A second standalone provisioning client or generic collection manager would duplicate the existing managed Qdrant client and violate single-ownership lifecycle discipline.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, ADR-116, ADR-117, ADR-118, ADR-119, and ADR-120 remain Accepted and are not superseded.
  - Chunk 111 extends the existing document-index runtime rather than introducing a new lifecycle abstraction.
  - `loaded_document_vector_index_runtime` loads exactly one additional typed settings object through the published loader `load_qdrant_document_vector_distance_settings`, using the same existing `env_file` argument already forwarded to `load_openai_settings`, `load_qdrant_settings`, and `load_document_vector_index_runtime_settings`.
  - `managed_document_vector_index_runtime` receives those four already-constructed settings objects. It does not load environment values.
  - After constructing the existing OpenAI and Qdrant clients and registering their cleanup immediately, the managed runtime awaits `ensure_configured_document_vector_index_collection_ready` once with that exact managed Qdrant client, the injected `DocumentVectorIndexRuntimeSettings`, and the injected `QdrantDocumentVectorDistanceSettings`.
  - Only after successful ensure does it delegate to `build_document_vector_index_configured_runtime` and yield `DocumentVectorIndexExecutionService`.
  - If collection ensure raises, the exact exception propagates unchanged, the configured builder is not called, no service is yielded, and both already-created clients still close according to existing `AsyncExitStack` cleanup. There is no local wrap, translation, retry, or fallback.
  - There is no second Qdrant client, no standalone provisioning runtime, and no direct call to mapper / Chunk 108 / create / verify from the managed or loaded runtime.
  - `create_app()`, `production_lifespan.py`, and `document_vector_index_lifespan.py` are not given a second ensure call. Production application lifespan therefore performs Document Vector Index collection provisioning indirectly through the already-published chain: production lifespan → document-index lifespan → loaded runtime → managed runtime.
  - Regulatory collection automatic provisioning, shared Regulatory/index collection identity or vector-size policy, collection migration, recreate/update/delete, race retry/locking, aliases, payload indexes, schema versioning, OCR, automatic corpus scanning/indexing, Pricing & Sales, and Regulatory LangGraph wiring remain out of scope. There is no default distance.
- **Consequences:** Entering the existing Document Vector Index runtime now provisions or verifies that collection on the same managed Qdrant client before the indexing service is yielded. Failure remains fail-closed with ordinary cleanup. Not all Qdrant collections are automatically provisioned.

---

## ADR-122 — Regulatory Collection Readiness Is Verify-Existing and Unwired

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116/117/118/119/120/121 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only mutation, verify-only readiness, create-if-missing / verify-if-present ensure, explicit provider-neutral distance configuration with no default, a configured document-index ensure composition, and Document Vector Index managed-runtime ownership of that ensure. The Document Index writer may create its target collection because it owns indexing. The Regulatory query path reads an authoritative regulatory corpus. Automatically creating a missing empty Regulatory collection could make corpus absence look like a valid empty retrieval result. Callers who already hold an `AsyncQdrantClient`, `RegulatoryIntelligenceRuntimeSettings`, and `QdrantDocumentVectorDistanceSettings` had no API composition seam that constructed `QdrantDocumentVectorConfig`, mapped the configured metric through Chunk 109, and delegated once to Chunk 107 verify-existing readiness.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, ADR-116, ADR-117, ADR-118, ADR-119, ADR-120, and ADR-121 remain Accepted and are not superseded.
  - Chunk 112 introduces API composition `verify_configured_regulatory_intelligence_collection_ready` in `api/composition/regulatory_intelligence_collection_readiness.py`. It is a keyword-only async function, not a manager, registry, factory hierarchy, or DI container.
  - Inputs are an already-created `AsyncQdrantClient`, already-constructed `RegulatoryIntelligenceRuntimeSettings`, and already-constructed `QdrantDocumentVectorDistanceSettings`. The function does not load environment or settings, does not accept `env_file`, and does not construct or close clients.
  - It constructs exactly one existing `QdrantDocumentVectorConfig` from `runtime_settings.qdrant_collection_name` and `runtime_settings.qdrant_vector_size`. `query_embedding_model` and `constraint_inference_model` do not participate.
  - It maps `distance_settings.document_vector_distance` through published `map_qdrant_document_vector_distance` once. It does not locally reproduce the mapping table or default COSINE or any other metric.
  - It awaits `verify_qdrant_document_collection_ready` once with the exact injected client, the newly constructed config, and the mapped Qdrant `Distance`, then returns `None`.
  - It does not call `ensure_qdrant_document_collection_ready`, `create_qdrant_document_collection`, `collection_exists`, `create_collection`, `recreate_collection`, `delete_collection`, or `update_collection`. Published sanitized errors, including `DependencyUnavailableError`, propagate unchanged.
  - Concrete Qdrant `Distance.COSINE` / `DOT` / `EUCLID` / `MANHATTAN` remain confined to the Chunk 109 mapper. This composition imports `AsyncQdrantClient` only as an injected type.
  - `create_app()`, production/document-index/Regulatory lifespans, loaded runtime, HTTP routers, Document Index runtime, PDF extraction/index execution, API dependencies, and LangGraph do not call this function directly. Chunk 113 later authorized the existing Regulatory managed runtime to await it on the managed Qdrant client. Collection migration, delete/recreate/update, race retry/locking, payload indexes, aliases, schema versioning, shared Regulatory/Document Index collection policy, OCR, automatic corpus scanning/indexing, Pricing & Sales, and Regulatory LangGraph wiring remain deferred.
- **Consequences:** Explicit callers can verify an existing Regulatory collection from already-constructed settings without inventing a default metric, creating an empty corpus, or a generic collection manager. Regulatory Intelligence parent capability remains incomplete.

---

## ADR-123 — Regulatory Managed Runtime Owns Fail-Closed Collection Readiness

- **Status:** Accepted
- **Context:** ADR-005/032/033/034/115/116/117/118/119/120/121/122 remain the Qdrant direction: official async client, insert-only document adapters, test-only live-fixture provisioning, create-only mutation, verify-only readiness, create-if-missing / verify-if-present ensure, explicit provider-neutral distance configuration with no default, a configured document-index ensure composition, Document Vector Index managed-runtime ownership of that ensure, and a configured Regulatory verify-existing composition. Chunk 112 left that Regulatory composition unwired from runtime. A second standalone verification client or generic collection manager would duplicate the existing managed Qdrant client and violate single-ownership lifecycle discipline. Automatically creating a missing empty Regulatory collection remains forbidden because Regulatory Intelligence reads an authoritative corpus.
- **Decision:**
  - ADR-005, ADR-032, ADR-033, ADR-034, ADR-115, ADR-116, ADR-117, ADR-118, ADR-119, ADR-120, ADR-121, and ADR-122 remain Accepted and are not superseded.
  - Chunk 113 extends the existing Regulatory runtime rather than introducing a new lifecycle abstraction.
  - `loaded_regulatory_intelligence_runtime` loads exactly one additional typed settings object through the published loader `load_qdrant_document_vector_distance_settings`, using the same existing `env_file` argument already forwarded to `load_openai_settings`, `load_qdrant_settings`, and `load_regulatory_intelligence_runtime_settings`.
  - `managed_regulatory_intelligence_runtime` receives those four already-constructed settings objects. It does not load environment values.
  - After constructing the existing OpenAI and Qdrant clients and registering their cleanup immediately, the managed runtime awaits `verify_configured_regulatory_intelligence_collection_ready` once with that exact managed Qdrant client, the injected `RegulatoryIntelligenceRuntimeSettings`, and the injected `QdrantDocumentVectorDistanceSettings`.
  - Only after successful verification does it delegate to `build_regulatory_intelligence_configured_runtime` and yield `RegulatoryIntelligenceQueryExecutionService`.
  - If collection verification raises, the exact exception propagates unchanged, the configured builder is not called, no service is yielded, and both already-created clients still close according to existing `AsyncExitStack` cleanup. There is no local wrap, translation, retry, fallback, or collection creation.
  - There is no second Qdrant client, no standalone verification runtime, and no direct call to mapper / Chunk 107 / ensure / create from the managed or loaded runtime.
  - `create_app()`, `production_lifespan.py`, and `regulatory_intelligence_lifespan.py` are not given a second verify call. Production application lifespan therefore performs Regulatory collection readiness verification indirectly through the already-published chain: production lifespan → Regulatory lifespan → loaded runtime → managed runtime.
  - Document Index writer: missing collection → ensure/create-if-missing may be valid through the already-published Chunk 111 path. Regulatory reader: missing or incompatible collection → fail closed. These policies are intentional and independent. There is no shared collection name, vector-size, or lifecycle invariant.
  - Regulatory collection automatic provisioning, shared Regulatory/index collection identity or vector-size policy, collection migration, recreate/update/delete, race retry/locking, aliases, payload indexes, schema versioning, OCR, automatic corpus scanning/indexing, Pricing & Sales, and Regulatory LangGraph wiring remain out of scope. There is no default distance.
- **Consequences:** Entering the existing Regulatory runtime now verifies that collection on the same managed Qdrant client before the query service is yielded. A missing or incompatible collection prevents startup. Failure remains fail-closed with ordinary cleanup. Not all Qdrant collections are automatically provisioned.

---

## ADR-124 — Regulatory Orchestration Uses an Application-Owned Workflow Step

- **Status:** Accepted
- **Context:** Chunk 113 made the real Regulatory runtime safe to enter. Future workflow/LangGraph code still needed a provider-neutral application seam through which Regulatory Intelligence can be invoked. Expanding `WorkflowState` with a generic artifact/context bag, inventing a second agent-port protocol, or importing API composition / provider clients into application orchestration would violate Clean Architecture and the published `AgentPort` contract.
- **Decision:**
  - ADR-036 (`AgentPort`) and ADR-037 (`WorkflowState` as a frozen seven-field snapshot) remain Accepted and are not superseded.
  - Chunk 114 adds application-owned `RegulatoryIntelligenceWorkflowRequest` (`query_text`, `limit`, no defaults) and `RegulatoryIntelligenceWorkflowStep` in `application/orchestration`.
  - The step receives an already-constructed `RegulatoryIntelligenceQueryExecutionService` by constructor injection. Provider/runtime lifecycle remains outside the step.
  - The step structurally satisfies existing `AgentPort[RegulatoryIntelligenceWorkflowRequest, RegulatoryIntelligenceResult]` using canonical `AgentName.REGULATORY_INTELLIGENCE` and async `run(request)`. No `RegulatoryAgentPort`, `WorkflowStepPort`, or other generic protocol is introduced.
  - `run` awaits `execute(query_text=request.query_text, limit=request.limit)` exactly once and returns the existing `RegulatoryIntelligenceResult` unchanged. Exact exception identity propagates. There is no retry, wrap, or provider work.
  - `WorkflowState` still has no typed agent-output mechanism (`phase`-specific canonical outputs are not slots on that type). Result integration is deferred rather than adding an untyped artifact/context bag. `WorkflowState` is not modified.
  - LangGraph topology remains unchanged. The graph does not import, instantiate, or call the new step. HTTP, production runtime, and lifespan modules are not modified.
  - Pricing & Sales, Phase-1 end-to-end execution, and an authoritative Armenian rule corpus remain out of scope.
- **Consequences:** Future graph/node adapters can depend on an application-owned typed Regulatory invocation seam without knowing how the query-execution service is constructed. Regulatory Intelligence is not yet wired into LangGraph. Parent Regulatory capability remains incomplete.

---

## ADR-125 — Regulatory Phase Context Stays Outside the Global Workflow Snapshot

- **Status:** Accepted
- **Context:** Chunk 114 published `RegulatoryIntelligenceWorkflowRequest` and `RegulatoryIntelligenceWorkflowStep`. A future Regulatory orchestration node still needs a way to obtain that typed request and record the existing `RegulatoryIntelligenceResult` for a workflow snapshot. Expanding the published seven-field `WorkflowState` with `query_text`/`limit`/result slots, or introducing a generic artifact/context dictionary, would collapse typed contracts into the global snapshot and freeze storage policy before it is reviewed. Merging this seam into `ParallelIngestionWorkflowContextPort` or inventing `WorkflowContextPort[TRequest, TResult]` would genericize two phase-specific workflows that need different typed behavior.
- **Decision:**
  - ADR-037 (`WorkflowState` as a frozen seven-field snapshot) and ADR-049 (Phase 2 payloads remain outside `WorkflowState`) remain Accepted and are not superseded. ADR-124 remains Accepted.
  - Application owns non-generic `RegulatoryIntelligenceWorkflowContextPort`, a `typing.Protocol` with exactly two public operations: `async resolve_request(*, state: WorkflowState) -> RegulatoryIntelligenceWorkflowRequest` and `async record_result(*, state: WorkflowState, result: RegulatoryIntelligenceResult) -> None`.
  - The published `WorkflowState`, Chunk 114 request, and existing `RegulatoryIntelligenceResult` are reused. No second request/result DTO is introduced.
  - Keyword-only `state` is the identity argument because Regulatory request resolution may depend on the full snapshot, not only `workflow_id`. This is an intentional asymmetry with `ParallelIngestionWorkflowContextPort.resolve_plan(workflow_id)` / `record_success(workflow_id, success)`; the two ports are not merged and neither inherits a generic context abstraction.
  - `WorkflowState` remains the seven-field control snapshot. Regulatory request and result objects are not embedded on it. There is no generic payload dictionary, `Any`, `Mapping`, `TypedDict`, callback, or storage-specific method name.
  - The protocol does not choose in-memory, Redis, PostgreSQL, filesystem, cache, or LangGraph checkpoint storage. There is no concrete production implementation in this chunk.
  - LangGraph remains `START → workflow_entry → parallel_ingestion` then success or terminal-failure routing and does not import or inject the context port. The Chunk 114 step does not resolve context itself. `create_app()` remains unwired.
  - A future graph node will coordinate this port and the Chunk 114 step. Storage/backend implementation, Phase-1 transition, Pricing & Sales, and an authoritative Armenian query-generation policy remain separately reviewed chunks.
- **Consequences:** A later Regulatory node can use typed workflow context instead of stuffing phase-specific input/output into `WorkflowState`. Concrete context storage, LangGraph wiring, and Chief Orchestrator remain future work.

---

## ADR-126 — Regulatory Graph-Node Coordination Remains Framework-Neutral

- **Status:** Accepted
- **Context:** ADR-124 published `RegulatoryIntelligenceWorkflowStep`. ADR-125 published `RegulatoryIntelligenceWorkflowContextPort` so a future Regulatory node could obtain a typed `RegulatoryIntelligenceWorkflowRequest` and record the existing `RegulatoryIntelligenceResult` without expanding the seven-field `WorkflowState`. Wiring that sequence directly into LangGraph, adding request/result slots to the snapshot, or inventing a generic `WorkflowNodePort` / `WorkflowContextPort` would freeze topology and storage policy before they are reviewed.
- **Decision:**
  - ADR-037 (`WorkflowState` as a frozen seven-field snapshot), ADR-124, and ADR-125 remain Accepted and are not superseded.
  - Chunk 116 adds application-owned `RegulatoryIntelligenceWorkflowNodeAdapter` in `application/orchestration`. Constructor injection is exactly the published context port and workflow step.
  - `async run(self, state: WorkflowState) -> WorkflowState` coordinates `resolve_request → workflow_step.run → record_result` and returns the original `WorkflowState` object unchanged. Request and result objects are forwarded by identity. There is no reconstruction, mutation, retry, fallback, or local `try/except`.
  - No Regulatory request/result field, payload dictionary, `Any`, `Mapping`, `TypedDict`, or generic node/context/step port is introduced. The adapter is not a concrete context backend and does not merge with `ParallelIngestionWorkflowContextPort`.
  - The adapter does not import LangGraph. `graph.py` remains `START → workflow_entry → parallel_ingestion` then success or terminal-failure routing and does not import or inject the adapter, context port, or workflow step. There is no Phase-1 transition.
  - Storage/backend implementation, Pricing & Sales, and an authoritative Armenian query-generation policy remain separately reviewed chunks. Future topology wiring of this adapter remains a separately reviewed chunk.
- **Consequences:** Application code can now coordinate Regulatory context plus the workflow step without knowing LangGraph or storage. Regulatory Intelligence is still not on the graph. Parent Regulatory capability remains incomplete.

---

## ADR-127 — Regulatory LangGraph Wiring Uses a Terminal Contract-Phase Slice

- **Status:** Accepted
- **Context:** ADR-126 published framework-neutral `RegulatoryIntelligenceWorkflowNodeAdapter` without LangGraph topology. The existing application graph still entered only at ingestion/running and executed Parallel Ingestion. Wiring Regulatory required a reviewed entry router, but Pricing & Sales does not exist and inventing `CONTRACT → INGESTION` would freeze an incomplete Phase-1 policy.
- **Decision:**
  - ADR-037, ADR-124, ADR-125, and ADR-126 remain Accepted and are not superseded.
  - Chunk 117 extends `build_workflow_graph` with keyword-only `regulatory_intelligence_node: RegulatoryIntelligenceWorkflowNodeAdapter` beside the existing Phase 2 step and runtime failure handler. There are no defaults and no registry/factory/container. The graph receives an already-constructed adapter and does not construct it.
  - `workflow_entry` remains an async no-op. `_route_after_workflow_entry` routes exactly `CONTRACT` / `RUNNING` to `regulatory_intelligence` and `INGESTION` / `RUNNING` to `parallel_ingestion`. Every other phase/status combination fails closed with `InvalidRequestError`.
  - The Regulatory graph node is `return await regulatory_intelligence_node.run(state)` exactly once. There is no `try/except`, retry, fallback, phase mutation, or result reconstruction. Direct adapter exceptions propagate unchanged.
  - The Regulatory slice is terminal: adapter success returns the original `CONTRACT` / `RUNNING` `WorkflowState` and the graph ends. There is no Pricing & Sales node and no CONTRACT→INGESTION transition.
  - Existing Phase-2 success/failure routing is preserved. `WorkflowState` remains the seven-field snapshot. Request/result stay outside that snapshot through the already-published context port.
  - `graph.py` may import the Chunk 116 adapter only. It must not import the context port, workflow step, query-execution service, agent, or API/infrastructure/provider/config modules. LangGraph imports remain isolated to `graph.py`; the adapter itself remains framework-neutral.
  - Production/API/FastAPI graph composition, concrete Regulatory context storage, and future Phase-1 continuation after Regulatory remain separately reviewed chunks.
- **Consequences:** Contract/running workflows can now execute Regulatory through the published adapter and then stop. Ingestion/running workflows still run the existing Phase 2 slice. Phase 1 is not complete. Parent Regulatory capability remains incomplete.

## ADR-128 — Consumer Load Forecasting Starts with a Typed Application-Owned ML Port

- **Status:** Accepted
- **Context:** Phase 3 Consumer Load Forecasting needs a first application↔ML seam before any agent, trainer, or vendor adapter. A generic `ModelPort` / `ForecastModelPort` / `MLPort` would hide quantity semantics and invite DataFrame or ndarray leakage. Canonical historical consumption already exists as `ConsumptionRecord` with `value_mw`. Canonical forecast output already exists as `LoadForecastPoint` with `value_mw`. Inventing a second history schema or a `ConsumerLoadForecastPoint` duplicate would split the published MW contract.
- **Decision:**
  - ADR-001, ADR-008, and ADR-012 remain Accepted and are not superseded. Application owns forecasting ports; future `energy_trading.ml` adapters structurally implement them. LLMs must not calculate the numeric forecast. Power remains MW and is not equated with MWh.
  - ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 118 introduces one narrow Protocol, `ConsumerLoadForecastModelPort`, in `energy_trading.application.ports`. There is no generic ML framework, registry, factory, or predictor hierarchy.
  - The request DTO is frozen/slots `ConsumerLoadForecastModelRequest` with exactly `consumer_id: EntityId`, `history: tuple[ConsumptionRecord, ...]`, and explicit `target_timestamps: tuple[UtcDateTime, ...]`. Canonical `EntityId` identifies the target consumer independently of whether historical observations are supplied. Empty history remains structurally permitted. When history is present, every `ConsumptionRecord.consumer_id` must match the request consumer; mixed-consumer history fails closed. Consumer identity is never inferred from an arbitrary first observation. An integer `horizon=24` is not a substitute. Hyperparameters, model paths/versions, providers, feature registries, weather/hydro/news features, Redis keys, and database IDs are excluded.
  - Historical observations reuse `ConsumptionRecord`. Forecast points reuse `LoadForecastPoint`. The quantity on both sides is load/power in MW (`value_mw`), not interval energy in MWh. This chunk does not convert MW↔MWh.
  - The only public operation is keyword-only `async forecast(*, request) -> tuple[LoadForecastPoint, ...]`. Concrete CPU scheduling (`asyncio.to_thread`) is deferred until a production adapter exists.
  - DataFrames, ndarrays, sklearn/LightGBM/XGBoost types, pickle/ONNX, `Any`, `dict`, `Mapping`, and `TypedDict` payloads must not appear on the application/domain side of this boundary. A future adapter may use those types internally.
  - Concrete ML technology, `ConsumerLoadForecastAgent`, feature preparation, workflow context, LangGraph wiring, API composition, persistence, and `WorkflowState` expansion are deferred.
- **Consequences:** Application can type-check Consumer Load Forecast inference without owning a model. Phase 3 is not complete. The agent is not implemented. ML vendor remains unspecified.

---

## ADR-129 — Consumer Load Forecast Agent Delegates Only Through the Typed Model Port

- **Status:** Accepted
- **Context:** ADR-128 published `ConsumerLoadForecastModelPort` and `ConsumerLoadForecastModelRequest` without an application agent. Phase 3 still needed a typed application invocation seam that could call that port without importing LightGBM/XGBoost, inventing a second request DTO, expanding `WorkflowState`, or creating a generic forecast-agent framework.
- **Decision:**
  - ADR-128 remains Accepted and is not superseded. ADR-036 (`AgentName` / `AgentPort`) and ADR-037 (`WorkflowState` as a frozen seven-field snapshot) remain Accepted.
  - Chunk 119 adds application-owned `ConsumerLoadForecastAgent` in `application/agents`. It satisfies existing `AgentPort[ConsumerLoadForecastModelRequest, tuple[LoadForecastPoint, ...]]` structurally. No Consumer-specific Protocol, generic `ForecastAgentPort`, `AgentFactory`, or `AgentRegistry` is introduced.
  - Canonical identity is existing `AgentName.CONSUMER_LOAD_FORECAST`. Constructor injection is exactly `ConsumerLoadForecastModelPort` with no default, factory, or concrete ML type.
  - `async run(request)` awaits `model.forecast(request=request)` exactly once and returns that `tuple[LoadForecastPoint, ...]` unchanged. The published Chunk 118 request and canonical `LoadForecastPoint` result types are reused. There is no reconstruction, sorting, filtering, MW conversion, missing-point fill, retry, fallback, or exception translation.
  - Concrete ML adapter, feature preparation, model lifecycle, workflow context, LangGraph Phase-3 wiring, API composition, and `WorkflowState` expansion remain deferred.
- **Consequences:** Application can invoke Consumer Load Forecast through the existing agent contract without owning a model. Phase 3 is not complete. Numerical forecasting remains an outer ML concern.

---

## ADR-130 — DAM Price Forecasting Starts with a Market- and Currency-Explicit Typed ML Port

- **Status:** Accepted
- **Context:** Chunk 119 published `ConsumerLoadForecastAgent` over ADR-128's load-forecast model port. DAM Price Forecast still had no application↔ML seam. Phase 3 needed a typed inference boundary that could identify both the target market and the target price currency independently of historical observations, reuse canonical market-price types, and avoid inventing a generic ML framework, a second money type, or currency conversion.
- **Decision:**
  - ADR-128 and ADR-129 remain Accepted and are not superseded. ADR-001, ADR-008, and ADR-012 remain Accepted: application owns forecasting ports; future `energy_trading.ml` adapters structurally implement them; LLMs must not calculate the numeric forecast. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot.
  - Chunk 120 introduces one narrow Protocol, `DAMPriceForecastModelPort`, in `energy_trading.application.ports`. It is DAM-specific. There is no generic `ModelPort`, `ForecastModelPort`, `MLPort`, predictor hierarchy, registry, or factory. The authorized domain-specific model-port set is exactly `ConsumerLoadForecastModelPort` and `DAMPriceForecastModelPort`.
  - The request DTO is frozen/slots `DAMPriceForecastModelRequest` with exactly `market_id: EntityId`, `currency: CurrencyCode`, `history: tuple[MarketPriceRecord, ...]`, and explicit `target_timestamps: tuple[UtcDateTime, ...]`. Canonical `EntityId` identifies the target market independently of whether historical observations are supplied. Canonical `CurrencyCode` — the same constrained type used by `EnergyPrice.currency` — identifies the target forecast currency independently of history. Empty history remains structurally permitted. When history is present, every `MarketPriceRecord.market_id` must match the request market and every `MarketPriceRecord.price.currency` must match the request currency; mixed-market or mixed-currency history fails closed. Market identity and currency are never inferred from an arbitrary first observation. An integer `horizon=24` is not a substitute. This boundary does not convert currencies or normalize one currency into another.
  - Historical observations reuse `MarketPriceRecord`. Forecast points reuse `PriceForecastPoint`. No duplicate market-price observation class, price-forecast point class, or currency abstraction is introduced.
  - The only public operation is keyword-only `async forecast(*, request) -> tuple[PriceForecastPoint, ...]`. An empty result tuple is a valid successful outcome. Concrete CPU scheduling (`asyncio.to_thread`) is deferred until a production adapter exists.
  - DataFrames, ndarrays, sklearn/LightGBM/XGBoost types, pickle/ONNX, `Any`, `dict`, `Mapping`, and `TypedDict` payloads must not appear on the application/domain side of this boundary. A future adapter may use those types internally.
  - Concrete ML technology, `DAMPriceForecastAgent`, feature preparation, workflow context, LangGraph Phase-3 wiring, API composition, persistence, and `WorkflowState` expansion are deferred.
- **Consequences:** Application can type-check DAM Price Forecast inference without owning a model or an agent. Phase 3 is not complete. The DAM agent is not implemented. ML vendor remains unspecified. Currency conversion remains out of scope for this boundary.

---

## ADR-131 — DAM Price Forecast Agent Delegates Only Through the Typed Model Port

- **Status:** Accepted
- **Context:** ADR-130 published `DAMPriceForecastModelPort` and `DAMPriceForecastModelRequest` without an application agent. Phase 3 still needed a typed application invocation seam that could call that port without importing LightGBM/XGBoost, inventing a second request DTO, converting currencies, expanding `WorkflowState`, or creating a generic forecast-agent framework.
- **Decision:**
  - ADR-130 remains Accepted and is not superseded. ADR-036 (`AgentName` / `AgentPort`) and ADR-037 (`WorkflowState` as a frozen seven-field snapshot) remain Accepted.
  - Chunk 121 adds application-owned `DAMPriceForecastAgent` in `application/agents`. It satisfies existing `AgentPort[DAMPriceForecastModelRequest, tuple[PriceForecastPoint, ...]]` structurally. No DAM-specific Protocol, generic `ForecastAgentPort`, `AgentFactory`, or `AgentRegistry` is introduced.
  - Canonical identity is existing `AgentName.DAM_PRICE_FORECAST`. Constructor injection is exactly `DAMPriceForecastModelPort` with no default, factory, or concrete ML type.
  - `async run(request)` awaits `model.forecast(request=request)` exactly once and returns that `tuple[PriceForecastPoint, ...]` unchanged. The published Chunk 120 request and canonical `PriceForecastPoint` result types are reused. There is no reconstruction, sorting, filtering, currency conversion, missing-timestamp fill, retry, fallback, or exception translation.
  - Concrete ML adapter, feature preparation, model lifecycle, workflow context, LangGraph Phase-3 wiring, API composition, and `WorkflowState` expansion remain deferred.
- **Consequences:** Application can invoke DAM Price Forecast through the existing agent contract without owning a model. Phase 3 is not complete. Numerical forecasting and currency conversion remain outer ML concerns.

---

## ADR-132 — Forecasting Plan Composes Existing Typed Requests Without Choosing Execution Order

- **Status:** Accepted
- **Context:** ADR-128 through ADR-131 published two agent-specific forecast model request DTOs and two application agents that delegate through those ports. Phase 3 still lacked the smallest typed application contract that could say the prepared inputs belonging to one future forecasting-phase execution. Copying Phase 2's execution port, success aggregate, concurrent executor, or workflow wiring would have implied either parallelism or Consumer → DAM sequencing that has not been justified. A generic `ForecastModelPort` / `ModelPort` / `MLPort` would hide those agent-specific request contracts.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, and ADR-131 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 122 adds application-owned frozen/slots `ForecastingPlan` in `application/orchestration/forecasting_plan.py`. Fields are exactly `consumer_load_request: ConsumerLoadForecastModelRequest` and `dam_price_request: DAMPriceForecastModelRequest`. The published Chunk 118 and Chunk 120 request DTOs remain the semantic authorities for their own inputs.
  - Requests remain agent/model-specific. The plan does not introduce a generic forecast/model abstraction, `ForecastingExecutionPort`, success aggregate, executor, workflow context, workflow step, or LangGraph node.
  - Supplied request objects are retained by identity. The plan does not reconstruct, normalize, copy, convert, or otherwise transform either request. It introduces no cross-request timestamp/horizon invariant, no shared-identity rule, and no dependency ordering.
  - The plan does not execute either agent. It does not imply concurrency. It does not imply Consumer → DAM sequential dependency either. It stays outside `WorkflowState`.
  - Execution boundary, success aggregate, workflow context, workflow step, LangGraph wiring, ML implementations, features, training, and runtime composition remain deferred.
- **Consequences:** Application can type-check one forecasting-phase input pair without choosing how those requests will later run. Phase 3 is not complete. Neither forecasting agent is ML-backed in production.

---

## ADR-133 — Forecasting Success Aggregates Existing Canonical Forecast Points Without Choosing Execution Semantics

- **Status:** Accepted
- **Context:** ADR-128 through ADR-132 published two agent-specific forecast model request DTOs, two application agents that delegate through those ports, and an unwired `ForecastingPlan` that pairs those requests. Phase 3 still lacked the smallest typed application contract that could say both forecasting operations had successfully produced their canonical output tuples. Copying Phase 2's execution port, concurrent executor, workflow context, or LangGraph wiring would have implied either parallelism or Consumer → DAM sequencing that has not been justified. Inventing duplicate load/price result DTOs would hide the existing canonical `LoadForecastPoint` and `PriceForecastPoint` contracts.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, and ADR-132 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 123 adds application-owned frozen/slots `ForecastingSuccess` in `application/orchestration/forecasting_success.py`. Fields are exactly `consumer_load_forecast: tuple[LoadForecastPoint, ...]` and `dam_price_forecast: tuple[PriceForecastPoint, ...]`. Canonical domain forecast points remain the semantic authorities for their own outputs.
  - Empty tuples remain valid successful outputs. Supplied tuples are retained by identity. The aggregate does not reconstruct, copy, map, sort, deduplicate, fill timestamps, convert MW/MWh, or convert currencies. It introduces no cross-result length, timestamp, horizon, identity, currency, or ordering invariant.
  - The aggregate does not execute either agent. It does not imply concurrency. It does not imply Consumer → DAM sequential dependency either. It stays outside `WorkflowState`.
  - There is no duplicate result schema, generic forecast/model abstraction, `ForecastingExecutionPort`, executor, workflow context, workflow step, or LangGraph node in this module.
  - Execution boundary, executor, workflow context, workflow step, LangGraph wiring, ML implementations, features, training, and runtime composition remain deferred.
- **Consequences:** Application can type-check one forecasting-phase success pair without choosing how those forecasts will later run. Phase 3 is not complete. Neither forecasting agent is ML-backed in production.

---

## ADR-134 — Forecasting Execution Uses a Phase-Specific Async Application Port Without Choosing Execution Strategy

- **Status:** Accepted
- **Context:** ADR-128 through ADR-133 published two agent-specific forecast model request DTOs, two application agents that delegate through those ports, an unwired `ForecastingPlan` that pairs those requests, and an unwired `ForecastingSuccess` that pairs the canonical output tuples. Phase 3 still lacked the smallest typed application seam that could say a prepared plan may be executed asynchronously into that success aggregate. Copying Phase 2's concurrent executor, sequential ordering, workflow context, or LangGraph wiring would have implied either parallelism or Consumer → DAM sequencing that has not been justified. A generic `ExecutionPort[TPlan, TResult]` / `WorkflowExecutionPort` / `ForecastExecutionPort[T]` would hide those Phase-3-specific contracts.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, and ADR-133 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 124 adds application-owned `ForecastingExecutionPort` in `application/orchestration/forecasting_execution.py`. It is a non-generic `typing.Protocol` whose only public operation is keyword-only `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. There is no default for `plan`, no `*args` / `**kwargs`, no overloads, and no provider/runtime/model arguments.
  - The port is Phase-3-specific. It does not introduce a generic execution abstraction, concurrency decision, sequential-order decision, or Consumer → DAM dependency decision. It does not encode retry, failure, degraded, timeout, or cancellation semantics.
  - There is no concrete executor in this chunk. The protocol is satisfied structurally. It stays outside `WorkflowState`.
  - Concrete executor, workflow context, workflow step, LangGraph wiring, ML implementations, features, training, and runtime composition remain deferred.
- **Consequences:** Application can type-check one forecasting-phase execution seam without choosing how those forecasts will later run. Phase 3 is not complete. Neither forecasting agent is ML-backed in production.

---

## ADR-135 — Forecasting Workflow Context Keeps Phase-3 Payloads Outside WorkflowState

- **Status:** Accepted
- **Context:** ADR-128 through ADR-134 remain Accepted and are not superseded. They published two agent-specific forecast model request DTOs, two application agents that delegate through those ports, an unwired `ForecastingPlan`, an unwired `ForecastingSuccess`, and an unwired `ForecastingExecutionPort` as `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. Phase 3 still lacked the smallest typed application seam that could obtain a prepared plan from workflow control state and publish successful output without expanding `WorkflowState`. A generic `WorkflowContextPort` / `ContextPort[TPlan, TResult]` / `ExecutionContext` would hide those Phase-3-specific contracts and reintroduce a payload bag. Copying Phase 2's `workflow_id: str` identity would ignore the already-established Regulatory keyword-only `state: WorkflowState` signature for later context ports.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, and ADR-134 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 125 adds application-owned `ForecastingWorkflowContextPort` in `application/orchestration/forecasting_context.py`. It is a non-generic `typing.Protocol` whose only public operations are keyword-only `async resolve_plan(*, state: WorkflowState) -> ForecastingPlan` and keyword-only `async record_success(*, state: WorkflowState, success: ForecastingSuccess) -> None`. There are no defaults, no `*args` / `**kwargs`, and no provider/storage/runtime arguments.
  - The port is Phase-3-specific. Method names follow the existing Phase-2 Plan/Success verbs (`resolve_plan` / `record_success`). Signatures follow the existing Regulatory context convention of keyword-only `state: WorkflowState`.
  - Plan retrieval maps workflow control state to `ForecastingPlan`. Success publication accepts `WorkflowState` plus `ForecastingSuccess` and returns `None`. Both operations are async. Payloads remain outside `WorkflowState`.
  - The protocol does not choose Redis vs PostgreSQL vs memory, serialization, TTL, locking, transactions, retry, fallback, degraded/partial success, model selection, or provider selection.
  - There is no concrete context adapter, executor, workflow step, LangGraph wiring, or ML/runtime composition in this chunk. The protocol is satisfied structurally. It does not import or invoke `ForecastingExecutionPort`.
- **Consequences:** Application can type-check Phase-3 payload ownership outside the control snapshot without choosing storage or execution strategy. Phase 3 is not complete. Neither forecasting agent is ML-backed in production.

---

## ADR-136 — Forecasting Workflow Step Composes Typed Context and Execution Ports Without Choosing Execution Strategy

- **Status:** Accepted
- **Context:** ADR-128 through ADR-135 remain Accepted and are not superseded. They published two agent-specific forecast model request DTOs, two application agents that delegate through those ports, an unwired `ForecastingPlan`, an unwired `ForecastingSuccess`, an unwired `ForecastingExecutionPort` as `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess`, and an unwired `ForecastingWorkflowContextPort` as `async resolve_plan(*, state: WorkflowState) -> ForecastingPlan` and `async record_success(*, state: WorkflowState, success: ForecastingSuccess) -> None`. Phase 3 still lacked the smallest executable application composition over those already-published seams. Direct agent or model-port invocation would choose an execution strategy. A generic `WorkflowStep[T]` would hide the Phase-3-specific ports.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, and ADR-135 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 126 adds application-owned `ForecastingWorkflowStep` in `application/orchestration/forecasting_workflow.py`. Constructor injects `ForecastingWorkflowContextPort` and `ForecastingExecutionPort`. The only public operation is `async run(self, state: WorkflowState) -> WorkflowState`.
  - `run` calls `resolve_plan(*, state)` once, then `execute(*, plan)` once with that exact plan, then `record_success(*, state, success)` once with that exact success, and returns the original `WorkflowState` object unchanged.
  - The step does not reconstruct, copy, or map those typed objects. It does not mutate `phase` or `status`. It does not invoke `ConsumerLoadForecastAgent`, `DAMPriceForecastAgent`, or their model ports. It does not choose concurrency, sequential order, or Consumer → DAM dependency.
  - There is no concrete executor, context adapter, retry/fallback, Phase-3 transition, LangGraph wiring, or ML/runtime composition in this chunk. Failures from resolve, execute, or record propagate with their original identity. Failed execution does not record success.
- **Consequences:** Application can compose Phase-3 context and execution without choosing how forecasting is implemented. Phase 3 is not complete. Neither forecasting agent is ML-backed in production.

---

## ADR-137 — Forecasting Success Advances Through a Separate Pure State Transition

- **Status:** Accepted
- **Context:** ADR-128 through ADR-136 remain Accepted and are not superseded. They published two agent-specific forecast model request DTOs, two application agents that delegate through those ports, an unwired `ForecastingPlan`, an unwired `ForecastingSuccess`, an unwired `ForecastingExecutionPort`, an unwired `ForecastingWorkflowContextPort`, and an unwired `ForecastingWorkflowStep` that composes resolve → execute → record and returns the original `WorkflowState` unchanged. A successful workflow step therefore still leaves control state at `FORECASTING`/`RUNNING`. Embedding the next-phase mutation inside that step would mix payload orchestration with control-state policy. A generic `Transition[T]` or workflow state machine would hide the Phase-3-specific source and destination.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, ADR-135, and ADR-136 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads or transition metadata.
  - `ForecastingWorkflowStep` remains responsible only for resolve → execute → record. It does not mutate phase or status.
  - Chunk 127 adds application-owned `advance_after_forecasting(state: WorkflowState) -> WorkflowState` in `application/orchestration/forecasting_transition.py`. The function is synchronous, pure, and not a service class.
  - Valid source is exactly `WorkflowPhase.FORECASTING` / `WorkflowStatus.RUNNING`. Destination is `WorkflowPhase.RISK_AND_BID` / `WorkflowStatus.RUNNING`, matching the current five-phase workflow model.
  - The function returns a new immutable `WorkflowState` via `dataclasses.replace`. Control identity (`workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`) and diagnostics are preserved, diagnostics by identity. The input snapshot is not mutated.
  - Invalid source phase or status raises the existing `InvalidRequestError` with a static message. There is no Phase-3 failure transition, retry, fallback, or degraded state.
  - There is no LangGraph wiring, concrete executor, context adapter, ML adapter, or API/runtime composition in this chunk. Forecast payloads stay outside `WorkflowState`.
- **Consequences:** Application can advance a successful forecasting control snapshot to the next canonical phase without executing forecasts or expanding workflow state. Phase 3 is not complete. Graph routing of this transition is owned by Chunk 129.

---

## ADR-138 — Forecasting LangGraph invocation does not choose execution order or apply the success transition

- **Status:** Accepted
- **Context:** ADR-128 through ADR-137 remain Accepted and are not superseded. They published two agent-specific forecast model request DTOs, two application agents that delegate through those ports, an unwired `ForecastingPlan`, an unwired `ForecastingSuccess`, an unwired `ForecastingExecutionPort`, an unwired `ForecastingWorkflowContextPort`, an application-owned `ForecastingWorkflowStep` that composes resolve → execute → record and returns the original `WorkflowState` unchanged, and a separate pure success transition `advance_after_forecasting` from `FORECASTING`/`RUNNING` to `RISK_AND_BID`/`RUNNING`. Phase 2 previously separated workflow-step invocation from success-transition wiring. Embedding execution-order choice, Consumer → DAM sequencing, or the next-phase mutation inside the graph node would mix routing with forecasting strategy and control-state policy. A generic node wrapper, router registry, or `WorkflowStep` hierarchy would hide the Phase-3-specific injected type.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, ADR-135, ADR-136, and ADR-137 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 128 extends existing `build_workflow_graph` with one additional required keyword-only dependency: `forecasting_step: ForecastingWorkflowStep`. There is no default. The factory does not construct the step.
  - Entry routing now recognizes `FORECASTING` / `RUNNING` → node `forecasting`. Contract/running and ingestion/running routes are unchanged. Every other phase/status combination still fails closed as `InvalidRequestError`.
  - Node `forecasting` awaits the injected `forecasting_step.run(state)` exactly once and returns that `WorkflowState`. There is no `try/except`, retry, fallback, payload inspection, or `WorkflowState` reconstruction.
  - Execution strategy remains behind `ForecastingExecutionPort`. The graph does not import `ForecastingPlan`, `ForecastingSuccess`, `ForecastingExecutionPort`, `ForecastingWorkflowContextPort`, forecast agents, or forecast model ports. It does not use `asyncio.gather`, `TaskGroup`, or any forecasting concurrency primitive.
  - `advance_after_forecasting` remains a separate published function and is not imported or invoked by `graph.py` in this chunk. A successful Phase-3 graph run therefore terminates still at `FORECASTING` / `RUNNING`.
  - There is no forecasting failure policy, Risk & Bid node, Settlement node, CONTRACT→INGESTION transition, or five-phase end-to-end graph in this chunk.
- **Consequences:** LangGraph can invoke the already-composed Phase-3 workflow step on the all-success path without choosing how forecasts execute or advancing control state. Phase 3 is not complete. There is still no concrete forecasting executor or context implementation. Graph wiring of `advance_after_forecasting` is owned by Chunk 129.

---

## ADR-139 — Forecasting success transition is wired after the forecasting workflow step

- **Status:** Accepted
- **Context:** ADR-128 through ADR-138 remain Accepted and are not superseded. Chunk 126 published `ForecastingWorkflowStep` as resolve → execute → record returning the original `WorkflowState`. Chunk 127 published `advance_after_forecasting` as the pure `FORECASTING`/`RUNNING` → `RISK_AND_BID`/`RUNNING` replacement. Chunk 128 injected that already-composed step on `FORECASTING`/`RUNNING` (`workflow_entry` → `forecasting` → `END`) without applying the success transition. Embedding `dataclasses.replace`, `RISK_AND_BID`, or execution-order choice inside the graph would mix routing with transition policy and forecasting strategy. A generic transition protocol or state machine would hide the Phase-3-specific function.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, ADR-135, ADR-136, ADR-137, and ADR-138 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads.
  - Chunk 129 adds LangGraph node `forecasting_success_transition` after the existing `forecasting` node. The thin async boundary calls already-published `advance_after_forecasting(state)` exactly once and returns that `WorkflowState`.
  - Successful Phase-3 topology is `workflow_entry` → `forecasting` → `forecasting_success_transition` → `END`. There is no conditional routing after successful forecasting in this chunk.
  - `advance_after_forecasting` remains the sole owner of `FORECASTING`/`RUNNING` → `RISK_AND_BID`/`RUNNING`. The graph does not reconstruct that replacement, does not use `dataclasses.replace`, and does not construct `WorkflowState`.
  - Execution strategy remains unresolved behind `ForecastingExecutionPort`. The graph still does not import `ForecastingPlan`, `ForecastingSuccess`, `ForecastingExecutionPort`, `ForecastingWorkflowContextPort`, forecast agents, or forecast model ports.
  - There is no forecasting failure policy, Risk & Bid workflow step, `RISK_AND_BID` entry routing, Settlement node, or API/production graph composition in this chunk.
- **Consequences:** A successful Phase-3 graph run now ends at `RISK_AND_BID`/`RUNNING` without choosing how forecasts execute. Phase 3 is not complete. There is still no concrete forecasting executor, forecasting context adapter, or forecasting failure handling.

---

## ADR-140 — In-memory forecasting workflow context is a local/dev reference adapter

- **Status:** Accepted
- **Context:** ADR-128 through ADR-139 remain Accepted and are not superseded. Chunk 125 published `ForecastingWorkflowContextPort` without choosing storage. Chunk 126 published `ForecastingWorkflowStep` as resolve → execute → record. Chunks 128–129 wired LangGraph to inject that already-composed step and apply `advance_after_forecasting`. Fixture-driven Phase-3 tests and local/dev orchestration still needed a deterministic context adapter before Redis or PostgreSQL is reviewed. Putting that adapter in application would mix a storage choice into the port owner. Wiring it into LangGraph or `create_app()` would freeze composition before a production store and a concrete `ForecastingExecutionPort` implementation are chosen. Encoding Consumer → DAM sequencing or `asyncio.gather`/`TaskGroup` forecast execution would decide the still-unresolved execution-order question.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, ADR-135, ADR-136, ADR-137, ADR-138, and ADR-139 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads. ADR-054 remains Accepted for the Phase-2 in-memory precedent and is not superseded.
  - `ForecastingWorkflowContextPort` remains the application-facing contract. Chunk 130 adds infrastructure `InMemoryForecastingWorkflowContext` in `infrastructure/orchestration/forecasting_context.py`. It structurally implements the published port and does not inherit it, an ABC, or a generic repository/UoW/`WorkflowContextPort`.
  - The constructor accepts `plans: Mapping[str, ForecastingPlan]`, copies that mapping, and keeps the supplied plan objects by identity. Lookup and success recording key only on `WorkflowState.workflow_id`. Diagnostics, phase, status, portfolio, delivery date, and correlation ID are not part of the key. Plans are not derived from those fields or from providers.
  - `resolve_plan(*, state)` returns the stored plan for a known workflow ID. An unknown identity fails closed as existing `ResourceNotFoundError` with a stable sanitized message that does not echo workflow identity or plan contents. No default plan is invented.
  - `record_success(*, state, success)` stores the first `ForecastingSuccess` for a workflow ID. Equal retries, compared by value, are idempotent no-ops and retain the originally stored object. A different success for the same identity is existing `ConflictError` with a stable sanitized message. There is no last-write-win and no merge.
  - An infrastructure-local `asyncio.Lock` serializes check-and-write inside one process, matching the Chunk 44 Phase-2 adapter. This is not threading, multiprocessing, Redis locking, or database CAS. There is no durability or cross-process guarantee.
  - The adapter does not execute Consumer Load or DAM Price agents, does not import forecast model ports or ML, does not import LangGraph or FastAPI, does not choose forecast execution order, and does not perform a phase transition. Public operations remain only `resolve_plan` and `record_success`.
  - Graph still receives only the already-constructed `ForecastingWorkflowStep`. The graph, `create_app()`, Redis, and PostgreSQL remain unwired to this adapter. Redis/Postgres forecasting-context adapters are not authorized.
- **Consequences:** Local/dev and offline tests can resolve prepared Phase-3 plans and record all-two-success output without a database. Phase 3 remains incomplete without a concrete `ForecastingExecutionPort` implementation and production composition. Production still has no durable forecasting workflow-context implementation and no Chief Orchestrator composition root.

---

## ADR-141 — Consumer load inference identity is explicit at the model-request boundary

- **Status:** Accepted
- **Context:** ADR-128 through ADR-140 remain Accepted and are not superseded. A proposed Consumer Load previous-day persistence baseline could copy MW history at exact `T − 24 hours` into `LoadForecastPoint.value_mw` without unit invention. Canonical `LoadForecastPoint` also requires `forecast_run_id` and `generated_at`. Published `ConsumerLoadForecastModelRequest` carried only `consumer_id`, `history`, and `target_timestamps`. Emitting a complete forecast point would have required a UUID, `datetime.now()`, a constant, or another hidden dependency. That is forbidden. Adding a generic `ForecastRunContext`, clock port, or UUID factory would invent abstractions beyond this specific request.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, ADR-135, ADR-136, ADR-137, ADR-138, ADR-139, and ADR-140 remain Accepted and are not superseded. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot and is not expanded with forecast payloads. `forecast_run_id` is not assumed equal to `workflow_id`.
  - Chunk 131 extends application-owned frozen/slots `ConsumerLoadForecastModelRequest` with exactly two new required fields: `forecast_run_id: EntityId` and `generated_at: UtcDateTime`. The request now has exactly `forecast_run_id`, `generated_at`, `consumer_id`, `history`, and `target_timestamps`. There are no defaults, optionality, clock, UUID factory, provider, model-version, or generic metadata fields.
  - The caller owns supplying those identity values. The request DTO, `ConsumerLoadForecastAgent`, and future ML adapters must not generate them. `generated_at` is not inferred from target timestamps or historical observation timestamps.
  - `async forecast(*, request: ConsumerLoadForecastModelRequest) -> tuple[LoadForecastPoint, ...]` is unchanged. `LoadForecastPoint` is unchanged. `DAMPriceForecastModelRequest` is unchanged; Consumer Load and DAM do not share a run identity by this chunk.
  - No concrete baseline adapter, `energy_trading.ml` package, previous-day lookup, `ForecastingExecutionPort` implementation, or Phase-3 execution-order decision is introduced.
- **Consequences:** A future Consumer Load model implementation can construct every required `LoadForecastPoint` field from published request data without invented metadata. MW history remains sufficient for a later persistence baseline. That baseline is still not implemented. Phase 3 remains incomplete.

---

## ADR-142 — First Consumer Load numerical baseline is exact previous-day persistence

- **Status:** Accepted
- **Context:** ADR-128 through ADR-141 remain Accepted and are not superseded. Chunk 131 made `forecast_run_id` and `generated_at` caller-supplied on `ConsumerLoadForecastModelRequest`, so a Consumer Load model can emit complete `LoadForecastPoint` values without invented identity. The first numerical Consumer Load implementation should be a simple, auditable baseline rather than a trained tree model. Nearest-neighbor, interpolation, weekly lag, calendar-day, and rolling-average rules would hide missing data and invent load.
- **Decision:**
  - ADR-128, ADR-129, ADR-130, ADR-131, ADR-132, ADR-133, ADR-134, ADR-135, ADR-136, ADR-137, ADR-138, ADR-139, ADR-140, and ADR-141 remain Accepted and are not superseded. ADR-008 remains Accepted: numerical forecasting belongs to `ml`, not to LLMs or application agents. ADR-037 remains Accepted: `WorkflowState` stays the seven-field snapshot.
  - Chunk 132 adds ML-owned `PreviousDayPersistenceConsumerLoadForecastModel` under `energy_trading.ml.consumer_load`. It structurally implements existing `ConsumerLoadForecastModelPort` without inheriting a Protocol, generic `ModelPort`, registry, factory, or service locator.
  - For each requested target timestamp `T`, the baseline copies canonical MW from the unique `ConsumptionRecord` whose timestamp is exactly `T - 24 hours`. The rule is exact elapsed 24-hour persistence, not previous local calendar day, nearest timestamp, previous available observation, same weekday, one-week lag, rolling average, interpolation, or resampling.
  - Output order matches `request.target_timestamps`. Duplicate requested targets are not silently deduplicated. `forecast_run_id`, `generated_at`, and `consumer_id` pass through from the request. `value_mw` is copied unchanged with no MW↔MWh conversion.
  - Missing exact lag and duplicate exact lag observations fail closed as existing application-owned `InvalidRequestError`. Partial tuples are not returned. There is no retry or fallback in this adapter.
  - The baseline is a benchmark/reference implementation, not a production-trained champion model and not Armenia-specific load behavior. It remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`. No Phase-3 execution-order decision is made.
- **Consequences:** Consumer Load now has one concrete, unwired numerical implementation that can be compared later against trained models. Feature pipelines, LightGBM/XGBoost, DAM baselines, shared `ml/common`, and Phase 3 execution remain future work. Phase 3 remains incomplete.

---

## ADR-143 — Previous-day persistence backtest cases use exact historical pairs

- **Status:** Accepted
- **Context:** ADR-142 remains Accepted and is not superseded. Chunk 132 published an unwired exact `T - 24h` Consumer Load inference baseline that fails closed when a requested target lacks a unique exact lag. Offline evaluation of that baseline needs deterministic historical cases without turning missing early-history observations into inference failures, and without introducing a generic ML evaluation framework.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-142 remain Accepted and are not superseded.
  - Chunk 133 adds ML-owned `PreviousDayPersistenceBacktestCase` and `build_previous_day_persistence_backtest_cases` under `energy_trading.ml.consumer_load`. The builder consumes canonical `ConsumptionRecord` history and returns ML evaluation cases, not workflow state and not `LoadForecastPoint`.
  - A case exists only for an exact pair: actual at `T` and predicted MW copied from the unique observation at exactly `T - 24 hours`. Output is sorted by `target_timestamp` ascending. Input history order does not control output. Canonical MW values are copied unchanged with no MW↔MWh conversion and no residual/MAE/MSE/RMSE/MAPE calculation.
  - A historical candidate whose exact lag is missing is skipped, not imputed and not raised. This differs from Chunk 132 live inference, where an explicit requested target missing exact lag fails closed.
  - Mixed-consumer history and any duplicate historical timestamp fail closed as existing `InvalidRequestError` before any case is returned. Empty history returns `()`.
  - No generic `ml/common` framework, evaluator, metric interface, model registry, or dataset repository is introduced. The builder remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** The Chunk 132 baseline can later be scored against these exact-pair cases. Metrics, training, feature engineering, DAM backtests, and Phase 3 execution remain future work.

---

## ADR-144 — First Consumer Load baseline metric is MW MAE over exact-pair cases

- **Status:** Accepted
- **Context:** ADR-142 and ADR-143 remain Accepted and are not superseded. Chunk 132 published an unwired exact `T - 24h` Consumer Load inference baseline. Chunk 133 published chronological exact-pair backtest cases. Offline scoring of that baseline needs one deterministic metric without introducing a generic ML metrics framework, additional error measures, or runtime wiring.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-143 remain Accepted and are not superseded.
  - Chunk 134 adds ML-owned `PreviousDayPersistenceMAEResult` and `evaluate_previous_day_persistence_mae` under `energy_trading.ml.consumer_load`. The evaluator consumes already-built `PreviousDayPersistenceBacktestCase` values and returns ML evaluation results, not workflow state and not `LoadForecastPoint`.
  - MAE is the first baseline metric: `MAE = mean(|predicted_value_mw - actual_value_mw|)`. The result fields are exactly `case_count` and `mae_mw`. MAE remains in MW with no MW↔MWh conversion, weighting, rounding, or residual report.
  - An empty case tuple is invalid and fails closed as existing `InvalidRequestError`. There is no zero, NaN, infinity, optional, or sentinel MAE.
  - No generic `ml/common` metrics module, evaluator interface, RMSE, MSE, MAPE, training, or feature engineering is introduced. The evaluator remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Exact-pair persistence cases can be scored as MW MAE offline. RMSE/MAPE, generic metrics frameworks, DAM metrics, and Phase 3 execution remain future work.

---

## ADR-145 — First Consumer Load supervised feature is exact 24-hour load lag

- **Status:** Accepted
- **Context:** ADR-142, ADR-143, and ADR-144 remain Accepted and are not superseded. Chunk 132 published an unwired exact `T - 24h` Consumer Load inference baseline. Chunk 133 published chronological exact-pair backtest cases. Chunk 134 published MW MAE over those cases. A future trained Consumer Load model needs an explicit supervised feature representation without inventing a generic feature framework, calendar/timezone features, or additional lags.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-144 remain Accepted and are not superseded.
  - Chunk 135 adds ML-owned `ConsumerLoadLag24hFeatureRow` and `build_consumer_load_lag_24h_feature_rows` under `energy_trading.ml.consumer_load`. The builder consumes canonical `ConsumptionRecord` history and returns ML supervised rows, not workflow state and not `LoadForecastPoint`.
  - The first explicit numerical feature is exact elapsed 24-hour load lag: `lag_24h_mw` is copied from the unique observation at exactly `T - 24 hours`. The supervised label is canonical target MW: `target_value_mw` is copied from the observation at `T`. Output is sorted by `target_timestamp` ascending. Input history order does not control output. Canonical MW values are copied unchanged with no MW↔MWh conversion.
  - A historical candidate whose exact lag is missing is skipped, not imputed and not raised. Mixed-consumer history and any duplicate historical timestamp fail closed as existing `InvalidRequestError` before any row is returned. Empty history returns `()`.
  - No calendar, time-of-day, weekday, holiday, weather, hydro, generation, news, price, weekly, rolling, or additional lag features are introduced. No generic `ml/common` framework, `Feature`/`FeatureVector`/`FeatureSet`/`FeatureRegistry`/`FeaturePipeline`/`TrainingRow` abstraction, training, or LightGBM/XGBoost is introduced. The builder does not depend on Chunk 132 inference, Chunk 133 backtest cases, or Chunk 134 MAE evaluation. It remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Consumer Load now has one explicit supervised feature row for later training experiments. Wider feature engineering, shared ML utilities, trained models, DAM features, and Phase 3 execution remain future work.

---

## ADR-146 — Consumer Load feature rows split at an explicit UTC cutoff

- **Status:** Accepted
- **Context:** ADR-145 remains Accepted and is not superseded. Chunk 135 published chronological exact 24-hour lag supervised feature rows. A future trained Consumer Load model needs a leakage-safe training/evaluation boundary. Ratio splits, random shuffles, sklearn `train_test_split`, and `TimeSeriesSplit` would move later timestamps into training or hide the cutoff. A generic `Dataset`/`Splitter`/`ml/common` framework would invent abstractions this repository does not own.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-145 remain Accepted and are not superseded.
  - Chunk 136 adds ML-owned `ConsumerLoadChronologicalFeatureSplit` and `split_consumer_load_feature_rows_chronologically` under `energy_trading.ml.consumer_load`. The splitter consumes already-built `ConsumerLoadLag24hFeatureRow` values and returns ML preparation tuples, not workflow state and not `LoadForecastPoint`.
  - The cutoff is an explicit caller-supplied canonical UTC timestamp. It is not derived from percentages, row counts, random seeds, clocks, delivery date, or workflow state.
  - `training_rows` contain only rows whose `target_timestamp < cutoff`. `evaluation_rows` contain only rows whose `target_timestamp >= cutoff`. A row equal to the cutoff is evaluation, never training. Original row order is preserved. The function does not sort, shuffle, sample, or stratify.
  - Input must be strictly chronological: each adjacent pair satisfies `rows[i].target_timestamp < rows[i + 1].target_timestamp`. Duplicate or decreasing timestamps fail closed as existing `InvalidRequestError`. Mixed consumer identities fail closed. Empty input and either empty partition fail closed. There is no silent repair, first-win/last-win, or optional/sentinel split.
  - No generic `Dataset`/`DatasetSplit`/`Splitter`/`ml/common` framework, training, LightGBM/XGBoost/sklearn, or DAM split is introduced. The splitter remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Already-built Consumer Load feature rows can be partitioned into a usable chronological training/evaluation boundary without temporal leakage. Model fitting, wider feature engineering, cross-validation, champion selection, and Phase 3 execution remain future work.

---

## ADR-147 — Consumer Load lag-24h ordinary least squares is a one-feature ML fit, not a runtime predictor

- **Status:** Accepted
- **Context:** ADR-146 remains Accepted and is not superseded. Chunk 135 published chronological exact 24-hour lag supervised feature rows. Chunk 136 published an explicit UTC chronological split. The first learned Consumer Load numerical artifact should stay a narrow, dependency-free OLS fit over those already-built training rows. sklearn/NumPy/pandas, a generic `Model`/`Trainer`/`Estimator`/`ml/common` framework, and coupling fit to prediction or MAE comparison would invent abstractions this repository does not own.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-146 remain Accepted and are not superseded.
  - Chunk 137 adds ML-owned `ConsumerLoadLag24hLinearRegressionFit` and `fit_consumer_load_lag_24h_linear_regression` under `energy_trading.ml.consumer_load`. The fitter consumes already-built `ConsumerLoadLag24hFeatureRow` training rows only. It does not consume `ConsumerLoadChronologicalFeatureSplit` and does not import the Chunk 136 splitter.
  - The single feature is `lag_24h_mw`. The target is `target_value_mw`. Ordinary least squares uses `x_mean`, `y_mean`, `slope = numerator / denominator`, and `intercept_mw = y_mean - slope * x_mean`. Parameters are not rounded, scaled, regularized, or clamped.
  - `intercept_mw` is a signed `float`, not `NonNegativeMW`. A negative intercept is mathematically valid and is preserved.
  - At least two training rows are required. Zero `lag_24h_mw` variance (`denominator == 0.0`) fails closed. Mixed consumers and duplicate/out-of-order target timestamps fail closed as existing `InvalidRequestError`. The function does not sort, deduplicate, or group automatically.
  - Non-finite computed slope or intercept fails closed. There is no prediction, MAE/RMSE/R², persistence comparison, model registry, or runtime wiring.
  - No sklearn/NumPy/pandas/scipy/statsmodels, LightGBM/XGBoost, generic trainer/model framework, or `ml/common` is introduced. The fitter remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Consumer Load now has an offline one-feature OLS parameter fit independent of split ownership, prediction, and evaluation. Applying those parameters to evaluation rows is a later accepted decision (ADR-148). Trained-model MAE, persistence-versus-trained comparison, wider feature engineering, LightGBM/XGBoost, and Phase 3 execution remain future work.

---

## ADR-148 — Consumer Load lag-24h OLS prediction is an offline evaluation artifact, not live inference

- **Status:** Accepted
- **Context:** ADR-147 remains Accepted and is not superseded. Chunk 137 published a one-feature OLS parameter fit. Applying those parameters to evaluation rows is a separate offline experiment from live `ConsumerLoadForecastModelPort` inference. Clamping negative predictions to zero, wrapping them as `NonNegativeMW`, or emitting `LoadForecastPoint` would hide model evidence and mix evaluation artifacts with application forecasts. Coupling prediction to MAE or persistence comparison would invent a later chunk.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-147 remain Accepted and are not superseded.
  - Chunk 138 adds ML-owned `ConsumerLoadLag24hLinearRegressionPrediction` and `predict_consumer_load_lag_24h_linear_regression` under `energy_trading.ml.consumer_load`. The predictor consumes an already-constructed `ConsumerLoadLag24hLinearRegressionFit` plus already-built `ConsumerLoadLag24hFeatureRow` evaluation rows. It does not rebuild history, import the Chunk 136 splitter, or call the Chunk 137 fitter.
  - The formula is exactly `predicted_value_mw = fit.slope * row.lag_24h_mw + fit.intercept_mw`. Evaluation identity (`consumer_id`, `target_timestamp`) and `actual_value_mw` from `row.target_value_mw` are copied. Input order is preserved.
  - `predicted_value_mw` is a signed finite `float`. A negative finite prediction is valid experimental evidence and is not clamped, discarded, or converted to `NonNegativeMW`. This artifact is not a live `LoadForecastPoint`.
  - Empty evaluation input, mixed consumers, duplicate/out-of-order target timestamps, non-finite slope or intercept, and non-finite calculated predictions fail closed as existing `InvalidRequestError`. The function does not sort, group, or silently repair input.
  - Metrics, persistence-versus-trained comparison, model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic `Predictor`/`Model`/`ml/common` framework, or live inference adapter is introduced. The predictor remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Already-fitted Consumer Load OLS parameters can be applied to an evaluation partition without becoming live application inference. Scoring those prediction artifacts as MAE is a later accepted decision (ADR-149). Persistence-versus-trained comparison, LightGBM/XGBoost, and Phase 3 execution remain future work.

---

## ADR-149 — Consumer Load lag-24h OLS MAE scores prediction artifacts and is not persistence comparison

- **Status:** Accepted
- **Context:** ADR-148 remains Accepted and is not superseded. Chunk 138 published offline OLS evaluation predictions. Scoring those artifacts as MAE is a separate offline experiment from Chunk 134 persistence MAE, from live `ConsumerLoadForecastModelPort` inference, and from persistence-versus-trained comparison or model selection. Reusing `PreviousDayPersistenceMAEResult`, depending on Chunk 134, or introducing a generic `Metric`/`Evaluator`/`ml/common` framework would invent abstractions this repository does not own. Refitting or repredicting inside the evaluator would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-148 remain Accepted and are not superseded.
  - Chunk 139 adds ML-owned `ConsumerLoadLag24hLinearRegressionMAEResult` and `evaluate_consumer_load_lag_24h_linear_regression_mae` under `energy_trading.ml.consumer_load`. The evaluator consumes already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values only. It does not import the Chunk 135 feature builder, Chunk 136 splitter, Chunk 137 fitter, Chunk 138 predictor function, or Chunk 134 persistence MAE.
  - The metric is exactly MAE: `mae_mw = sum(|predicted_value_mw - actual_value_mw|) / case_count`, with `case_count = len(predictions)`. Values are not rounded, clamped, or converted. A negative finite prediction is valid and is scored with the ordinary absolute difference.
  - Empty prediction input, mixed consumers, duplicate/out-of-order target timestamps, non-finite predicted or actual values, and non-finite computed MAE fail closed as existing `InvalidRequestError`. The function does not sort, group, skip malformed cases, or return `case_count=0`.
  - RMSE/MSE/MAPE/R²/bias, persistence-versus-trained comparison, champion selection, model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic `Metric`/`Evaluator`/`ml/common` framework, or live inference adapter is introduced. The evaluator remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Already-produced Consumer Load OLS predictions can be scored as MW MAE without becoming live application inference and without comparing against persistence. Fair aligned comparison against persistence MAE is a later accepted decision (ADR-150). LightGBM/XGBoost and Phase 3 execution remain future work.

---

## ADR-150 — Consumer Load persistence-versus-trained OLS MAE comparison requires aligned artifacts, not aggregate shortcuts

- **Status:** Accepted
- **Context:** ADR-149 remains Accepted and is not superseded. Chunk 134 published persistence MAE over backtest cases. Chunk 139 published trained OLS MAE over prediction artifacts. Comparing those two aggregate MAE result objects alone does not prove they were scored over the same consumer, the same target timestamps, and the same actual MW labels. Introducing a generic `Comparator`/`Metric`/`ml/common` framework, a winner/champion field, or percentage improvement would invent model-selection policy this repository does not own. Recalculating MAE inside the comparison would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-149 remain Accepted and are not superseded.
  - Chunk 140 adds ML-owned `ConsumerLoadPersistenceVsTrainedOLSMAEComparison` and `compare_consumer_load_persistence_vs_trained_ols_mae` under `energy_trading.ml.consumer_load`. The comparison consumes already-produced `PreviousDayPersistenceBacktestCase` values and already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values. It does not import the Chunk 132 live inference adapter, Chunk 135 feature builder, Chunk 136 splitter, Chunk 137 fitter, or Chunk 138 predictor function.
  - Fair comparison requires a non-empty equal-length cohort, exactly one shared consumer, strictly increasing target timestamps, pairwise timestamp identity, and pairwise actual-MW identity. Predicted values are intentionally allowed to differ, including a negative finite trained prediction. The function does not sort, truncate with `zip`, intersect timestamps, apply tolerances, or drop unmatched cases.
  - After alignment succeeds, scoring is delegated to published `evaluate_previous_day_persistence_mae` and `evaluate_consumer_load_lag_24h_linear_regression_mae`. Chunk 140 does not reimplement MAE. The result fields are exactly `case_count`, `persistence_mae_mw`, and `trained_ols_mae_mw`.
  - Winner/champion selection, percentage improvement, acceptance thresholds, RMSE/MSE/MAPE/R², model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic comparison/`ml/common` framework, or live inference adapter is introduced. The comparison remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Persistence and trained OLS MAE can be reported side by side only after identity and actual-label alignment. The comparison is evidence machinery, not a production-model choice and not empirical proof from Armenian data. LightGBM/XGBoost and Phase 3 execution remain future work.

---

## ADR-151 — Consumer Load weekly lag is a separate exact `T-168h` feature row

- **Status:** Accepted
- **Context:** ADR-145 remains Accepted and is not superseded. Chunk 135 published a one-feature exact `T - 24h` supervised row. Extending that published DTO with `lag_168h_mw`, routing the richer row through the Chunk 135 builder, or treating “same weekday” as weekly lag would rewrite an already-published experiment contract or substitute calendar labels for elapsed time. Coupling this construction to Chunk 136 splitting or later training would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-150 remain Accepted and are not superseded.
  - Chunk 141 adds ML-owned `ConsumerLoadLag24h168hFeatureRow` and `build_consumer_load_lag_24h_168h_feature_rows` under `energy_trading.ml.consumer_load`. The builder consumes canonical `ConsumptionRecord` history directly and returns ML supervised rows, not workflow state and not `LoadForecastPoint`.
  - The published Chunk 135 one-feature contract remains unchanged. Chunk 141 does not add `lag_168h_mw` to `ConsumerLoadLag24hFeatureRow` and does not call `build_consumer_load_lag_24h_feature_rows`.
  - A row exists only when exact observations exist at `T`, `T - 24 hours`, and `T - 168 hours`. Weekly lag means 168 elapsed hours, not a weekday label. Canonical MW values are copied unchanged. Output is sorted by `target_timestamp` ascending.
  - Missing either required lag omits that target. There is no imputation, interpolation, nearest-neighbor substitution, 167/169-hour substitute, or averaging. Mixed-consumer history and any duplicate historical timestamp fail closed as existing `InvalidRequestError` before any row is returned. Empty history returns `()`.
  - Feature construction remains independent from chronological splitting, OLS fitting, prediction, MAE evaluation, and persistence-versus-trained comparison. No calendar/weather/rolling features, generic `ml/common` framework, or live inference adapter is introduced. The builder remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Consumer Load now has a richer two-lag supervised row without rewriting the published one-feature contract. Splitting, two-feature regression, live inference, and Phase 3 execution remain future work.

---

## ADR-152 — Consumer Load 24h+168h rows split on a separate chronological contract

- **Status:** Accepted
- **Context:** ADR-146 and ADR-151 remain Accepted and are not superseded. Chunk 136 published an explicit UTC chronological split for one-feature `ConsumerLoadLag24hFeatureRow` values. Chunk 141 published a richer exact `T-24h` plus `T-168h` row. Routing those richer rows through the Chunk 136 splitter, widening `ConsumerLoadChronologicalFeatureSplit`, or introducing a generic `DatasetSplit`/`FeatureSplit`/`ml/common` splitter would rewrite a published experiment contract or invent an abstraction this repository does not own. Random, ratio, and sklearn `train_test_split` / `TimeSeriesSplit` partitions would hide the cutoff or move later timestamps into training.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-151 remain Accepted and are not superseded.
  - Chunk 142 adds ML-owned `ConsumerLoadLag24h168hChronologicalFeatureSplit` and `split_consumer_load_lag_24h_168h_feature_rows_chronologically` under `energy_trading.ml.consumer_load`. The splitter consumes already-built `ConsumerLoadLag24h168hFeatureRow` values and returns ML preparation tuples, not workflow state and not `LoadForecastPoint`.
  - The published Chunk 136 one-feature split contract remains unchanged. Chunk 142 does not call `split_consumer_load_feature_rows_chronologically` and does not reuse `ConsumerLoadChronologicalFeatureSplit`.
  - The cutoff is an explicit caller-supplied canonical UTC timestamp. It is not stored on the result and is not derived from percentages, row counts, random seeds, clocks, delivery date, or workflow state.
  - `training_rows` contain only rows whose `target_timestamp < cutoff`. `evaluation_rows` contain only rows whose `target_timestamp >= cutoff`. A row equal to the cutoff is evaluation, never training. Original row order is preserved. The function does not sort, shuffle, sample, stratify, rebuild features, or inspect `ConsumptionRecord` history.
  - Input must already be strictly chronological. Duplicate or decreasing timestamps fail closed as existing `InvalidRequestError`. Mixed consumer identities fail closed. Empty input and either empty partition fail closed. There is no silent repair.
  - No generic `Dataset`/`DatasetSplit`/`Splitter`/`ml/common` framework, training, prediction, MAE, persistence comparison, LightGBM/XGBoost/sklearn, or DAM split is introduced. The splitter remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Already-built two-lag Consumer Load feature rows can be partitioned into a usable chronological training/evaluation boundary without temporal leakage and without rewriting the published one-feature split. Two-feature regression fitting, live inference, and Phase 3 execution remain future work.

---

## ADR-153 — Consumer Load 24h+168h OLS is a separate two-feature fit, not a reuse of Chunk 137

- **Status:** Accepted
- **Context:** ADR-147 and ADR-152 remain Accepted and are not superseded. Chunk 137 published a one-feature OLS fit over `ConsumerLoadLag24hFeatureRow` training rows. Chunk 141 published richer exact `T-24h` plus `T-168h` rows, and Chunk 142 published a separate chronological split of those rows. Routing the richer training rows through `fit_consumer_load_lag_24h_linear_regression`, widening `ConsumerLoadLag24hLinearRegressionFit`, or introducing a generic `Model`/`Trainer`/`Estimator`/`ml/common` regression framework would rewrite a published experiment contract or invent an abstraction this repository does not own. sklearn/NumPy/pandas, ridge/pseudo-inverse fallback, and coupling fit to prediction or MAE would mix later ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-152 remain Accepted and are not superseded.
  - Chunk 143 adds ML-owned `ConsumerLoadLag24h168hLinearRegressionFit` and `fit_consumer_load_lag_24h_168h_linear_regression` under `energy_trading.ml.consumer_load`. The fitter consumes already-built `ConsumerLoadLag24h168hFeatureRow` training rows only. It does not consume `ConsumerLoadLag24h168hChronologicalFeatureSplit` and does not import the Chunk 142 splitter.
  - The published Chunk 137 one-feature contract remains unchanged. Chunk 143 does not call `fit_consumer_load_lag_24h_linear_regression` and does not reuse `ConsumerLoadLag24hLinearRegressionFit`.
  - The two features are `lag_24h_mw` and `lag_168h_mw`. The target is `target_value_mw`. Ordinary least squares uses the centered two-feature normal equations with intercept: `determinant = s11 * s22 - s12 * s12`, then `lag_24h_coefficient = (t1 * s22 - t2 * s12) / determinant`, `lag_168h_coefficient = (t2 * s11 - t1 * s12) / determinant`, and `intercept_mw = y_mean - lag_24h_coefficient * x1_mean - lag_168h_coefficient * x2_mean`. Parameters are not rounded, scaled, regularized, or forced non-negative.
  - All three parameters are signed `float` values, not `NonNegativeMW`. Negative coefficients and a negative intercept are mathematically valid and are preserved.
  - At least three training rows are required. A non-positive centered determinant fails closed. Mixed consumers and duplicate/out-of-order target timestamps fail closed as existing `InvalidRequestError`. The function does not sort, deduplicate, drop a feature, add epsilon, or fall back to Chunk 137.
  - Non-finite intermediate OLS aggregates, computed coefficients, or intercept fail closed. There is no prediction, MAE/RMSE/R², persistence or one-feature comparison, model registry, or runtime wiring.
  - No sklearn/NumPy/pandas/scipy/statsmodels, LightGBM/XGBoost, generic trainer/model/matrix framework, or `ml/common` is introduced. The fitter remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Consumer Load now has an offline two-feature OLS parameter fit independent of split ownership, prediction, and evaluation, without rewriting the published one-feature fit. Applying those parameters to evaluation rows is a later accepted decision (ADR-154). Two-lag versus one-lag or persistence comparison, live inference, and Phase 3 execution remain future work.

---

## ADR-154 — Consumer Load 24h+168h OLS prediction is a separate offline artifact, not Chunk 138 reuse

- **Status:** Accepted
- **Context:** ADR-148 and ADR-153 remain Accepted and are not superseded. Chunk 138 published a one-feature OLS evaluation predictor over `ConsumerLoadLag24hFeatureRow` values. Chunk 143 published a two-feature OLS fit over `ConsumerLoadLag24h168hFeatureRow` training rows. Routing the richer fit through `predict_consumer_load_lag_24h_linear_regression`, widening `ConsumerLoadLag24hLinearRegressionPrediction`, clamping negative predictions, or introducing a generic `Predictor`/`Model`/`ml/common` inference framework would rewrite a published experiment contract or invent an abstraction this repository does not own. Coupling prediction to MAE, persistence comparison, or live `ConsumerLoadForecastModelPort` inference would mix later ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-153 remain Accepted and are not superseded.
  - Chunk 144 adds ML-owned `ConsumerLoadLag24h168hLinearRegressionPrediction` and `predict_consumer_load_lag_24h_168h_linear_regression` under `energy_trading.ml.consumer_load`. The predictor consumes an already-constructed `ConsumerLoadLag24h168hLinearRegressionFit` plus already-built `ConsumerLoadLag24h168hFeatureRow` evaluation rows. It does not rebuild history, import the Chunk 142 splitter, or call the Chunk 143 fitter.
  - The published Chunk 138 one-feature prediction contract remains unchanged. Chunk 144 does not call `predict_consumer_load_lag_24h_linear_regression` and does not reuse `ConsumerLoadLag24hLinearRegressionPrediction`.
  - The formula is exactly `predicted_value_mw = fit.intercept_mw + fit.lag_24h_coefficient * row.lag_24h_mw + fit.lag_168h_coefficient * row.lag_168h_mw`. Evaluation identity (`consumer_id`, `target_timestamp`) and `actual_value_mw` from `row.target_value_mw` are copied. Input order is preserved.
  - `predicted_value_mw` is a signed finite `float`. A negative finite prediction is valid experimental evidence and is not clamped, discarded, or converted to `NonNegativeMW`. This artifact is not a live `LoadForecastPoint`.
  - Empty evaluation input, mixed consumers, duplicate/out-of-order target timestamps, non-finite fit parameters, and non-finite calculated predictions fail closed as existing `InvalidRequestError`. The function does not sort, group, return a partial tuple, or silently repair input.
  - Metrics, persistence or one-feature comparison, model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic `Predictor`/`Model`/`ml/common` framework, or live inference adapter is introduced. The predictor remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Already-fitted two-feature Consumer Load OLS parameters can be applied to an evaluation partition without becoming live application inference and without rewriting the published one-feature predictor. Scoring those prediction artifacts as MAE, comparing them with persistence or one-feature OLS, live inference, and Phase 3 execution remain future work.

---

## ADR-155 — Consumer Load 24h+168h OLS MAE scores prediction artifacts and is not model comparison

- **Status:** Accepted
- **Context:** ADR-154 remains Accepted and is not superseded. Chunk 144 published offline two-feature OLS evaluation predictions. Scoring those artifacts as MAE is a separate offline experiment from Chunk 139 one-feature MAE, from live `ConsumerLoadForecastModelPort` inference, and from persistence or one-feature comparison or model selection. Reusing `ConsumerLoadLag24hLinearRegressionMAEResult`, depending on Chunk 139, or introducing a generic `Metric`/`Evaluator`/`ml/common` framework would rewrite a published experiment contract or invent an abstraction this repository does not own. Refitting or repredicting inside the evaluator would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-154 remain Accepted and are not superseded.
  - Chunk 145 adds ML-owned `ConsumerLoadLag24h168hLinearRegressionMAEResult` and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae` under `energy_trading.ml.consumer_load`. The evaluator consumes already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values only. It does not import the Chunk 141 feature builder, Chunk 142 splitter, Chunk 143 fitter, Chunk 144 predictor function, or Chunk 139 one-feature MAE.
  - The published Chunk 139 one-feature evaluation contract remains unchanged. Chunk 145 does not call `evaluate_consumer_load_lag_24h_linear_regression_mae` and does not reuse `ConsumerLoadLag24hLinearRegressionMAEResult`.
  - The metric is exactly MAE: `mae_mw = sum(|predicted_value_mw - actual_value_mw|) / case_count`, with `case_count = len(predictions)`. Values are not rounded, clamped, or converted. A negative finite prediction is valid and is scored with the ordinary absolute difference.
  - Empty prediction input, mixed consumers, duplicate/out-of-order target timestamps, non-finite predicted or actual values, and non-finite computed MAE fail closed as existing `InvalidRequestError`. The function does not sort, group, skip malformed cases, or return `case_count=0`.
  - RMSE/MSE/MAPE/R²/bias, persistence or one-feature comparison, champion selection, model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic `Metric`/`Evaluator`/`ml/common` framework, or live inference adapter is introduced. The evaluator remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Already-produced two-feature Consumer Load OLS predictions can be scored as MW MAE without becoming live application inference and without comparing against persistence or one-feature OLS. LightGBM/XGBoost and Phase 3 execution remain future work.

---

## ADR-156 — Consumer Load one-feature versus two-feature OLS MAE comparison requires aligned artifacts, not aggregate shortcuts

- **Status:** Accepted
- **Context:** ADR-149, ADR-150, and ADR-155 remain Accepted and are not superseded. Chunk 139 published one-feature OLS MAE over prediction artifacts. Chunk 145 published two-feature OLS MAE over prediction artifacts. Comparing those two aggregate MAE result objects alone does not prove they were scored over the same consumer, the same target timestamps, and the same actual MW labels. Widening the published Chunk 140 persistence comparison, introducing a generic `Comparator`/`Metric`/`ml/common` framework, a winner field, or a relative-change field would rewrite a published experiment contract or invent model-selection policy this repository does not own. Recalculating MAE inside the comparison would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-155 remain Accepted and are not superseded.
  - Chunk 146 adds ML-owned `ConsumerLoadLag24hVsLag24h168hOLSMAEComparison` and `compare_consumer_load_lag_24h_vs_lag_24h_168h_ols_mae` under `energy_trading.ml.consumer_load`. The comparison consumes already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values and already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values. It does not import feature builders, splitters, fitters, prediction functions, or the Chunk 140 persistence comparison.
  - Fair comparison requires a non-empty equal-length cohort, exactly one shared consumer, strictly increasing target timestamps, pairwise timestamp identity, and pairwise actual-MW identity. Predicted values are intentionally allowed to differ, including a negative finite prediction. The function does not sort, truncate with `zip`, intersect timestamps, apply tolerances, or drop unmatched cases.
  - After alignment succeeds, scoring is delegated to published `evaluate_consumer_load_lag_24h_linear_regression_mae` and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae`. Chunk 146 does not reimplement MAE. The result fields are exactly `case_count`, `lag_24h_mae_mw`, and `lag_24h_168h_mae_mw`.
  - Winner selection, relative change, acceptance thresholds, RMSE/MSE/MAPE/R², persistence comparison, three-way comparison, model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic comparison/`ml/common` framework, or live inference adapter is introduced. The comparison remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** One-feature and two-feature OLS MAE can be reported side by side only after identity and actual-label alignment. The comparison is evidence machinery, not a production-model choice and not empirical proof that the richer model is better. LightGBM/XGBoost and Phase 3 execution remain future work.

---

## ADR-157 — Consumer Load persistence versus two-feature OLS MAE comparison requires aligned artifacts, not aggregate shortcuts

- **Status:** Accepted
- **Context:** ADR-149, ADR-150, ADR-155, and ADR-156 remain Accepted and are not superseded. Chunk 134 published persistence MAE over backtest cases. Chunk 145 published two-feature OLS MAE over prediction artifacts. Chunk 140 already established aligned persistence-versus-one-feature comparison using `PreviousDayPersistenceBacktestCase` and `evaluate_previous_day_persistence_mae`. Comparing persistence and two-feature aggregate MAE result objects alone does not prove they were scored over the same consumer, the same target timestamps, and the same actual MW labels. Widening the published Chunk 140 or Chunk 146 comparisons, introducing a generic `Comparator`/`Metric`/`ml/common` framework, a winner field, a relative-change field, one-feature participation, or a three-way comparison would rewrite a published experiment contract or invent model-selection policy this repository does not own. Recalculating MAE inside the comparison would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-156 remain Accepted and are not superseded.
  - Chunk 147 adds ML-owned `ConsumerLoadPersistenceVsLag24h168hOLSMAEComparison` and `compare_consumer_load_persistence_vs_lag_24h_168h_ols_mae` under `energy_trading.ml.consumer_load`. The comparison consumes already-produced `PreviousDayPersistenceBacktestCase` values and already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values. It reuses the published Chunk 140 persistence-side artifact type and Chunk 134 evaluator. It does not import feature builders, splitters, fitters, prediction functions, one-feature OLS prediction/evaluation, the Chunk 140 comparison, or the Chunk 146 comparison.
  - Fair comparison requires a non-empty equal-length cohort, exactly one shared consumer, strictly increasing target timestamps, pairwise timestamp identity, and pairwise actual-MW identity. Predicted values are intentionally allowed to differ, including a negative finite two-feature prediction. The function does not sort, truncate with `zip`, intersect timestamps, apply tolerances, or drop unmatched cases.
  - After alignment succeeds, scoring is delegated to published `evaluate_previous_day_persistence_mae` and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae`. Chunk 147 does not reimplement MAE. The result fields are exactly `case_count`, `persistence_mae_mw`, and `lag_24h_168h_mae_mw`.
  - Winner selection, relative change, acceptance thresholds, RMSE/MSE/MAPE/R², one-feature participation, three-way comparison, model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic comparison/`ml/common` framework, or live inference adapter is introduced. The comparison remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Persistence and two-feature OLS MAE can be reported side by side only after identity and actual-label alignment. The comparison is evidence machinery, not a production-model choice and not empirical proof that either model is better. LightGBM/XGBoost and Phase 3 execution remain future work.

---

## ADR-158 — Consumer Load three-way persistence versus one-feature versus two-feature OLS MAE comparison requires aligned artifacts, not pairwise composition

- **Status:** Accepted
- **Context:** ADR-150, ADR-156, and ADR-157 remain Accepted and are not superseded. Chunk 134 published persistence MAE over backtest cases. Chunk 139 published one-feature OLS MAE over prediction artifacts. Chunk 145 published two-feature OLS MAE over prediction artifacts. Chunks 140, 146, and 147 each prove only a pairwise aligned cohort. Comparing three aggregate MAE result objects, or composing those pairwise comparison functions, does not prove that persistence, one-feature OLS, and two-feature OLS were scored over the same consumer, the same target timestamps, and the same actual MW labels as a single three-way artifact. Widening the published pairwise comparisons, introducing a generic `Comparator`/`Metric`/`ml/common` framework, a winner field, a relative-change field, or a ranking would rewrite a published experiment contract or invent model-selection policy this repository does not own. Recalculating MAE inside the comparison would mix transformation ownership.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-157 remain Accepted and are not superseded.
  - Chunk 148 adds ML-owned `ConsumerLoadPersistenceVsLag24hVsLag24h168hOLSMAEComparison` and `compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae` under `energy_trading.ml.consumer_load`. The comparison consumes already-produced `PreviousDayPersistenceBacktestCase` values, already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values, and already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values. It does not import feature builders, splitters, fitters, prediction functions, or the published Chunk 140, Chunk 146, or Chunk 147 comparison functions.
  - Fair comparison requires a non-empty equal-length cohort, exactly one shared consumer across all three tuples, strictly increasing target timestamps in each tuple, positional timestamp identity across all three tuples, and positional actual-MW identity across all three tuples. Predicted values are intentionally allowed to differ, including a negative finite OLS prediction. The function does not sort, truncate with `zip`, intersect timestamps, apply tolerances, or drop unmatched cases.
  - After alignment succeeds, scoring is delegated to published `evaluate_previous_day_persistence_mae`, `evaluate_consumer_load_lag_24h_linear_regression_mae`, and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae`. Chunk 148 does not reimplement MAE. The result fields are exactly `case_count`, `persistence_mae_mw`, `lag_24h_mae_mw`, and `lag_24h_168h_mae_mw`.
  - Winner selection, ranking, relative change, acceptance thresholds, RMSE/MSE/MAPE/R², model serialization, and runtime wiring are not introduced. No sklearn/NumPy/pandas, LightGBM/XGBoost, generic comparison/`ml/common` framework, or live inference adapter is introduced. The comparison remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** Persistence, one-feature OLS, and two-feature OLS MAE can be reported side by side only after identity and actual-label alignment of all three cohorts. The comparison is evidence machinery, not a production-model choice and not empirical proof that any model is better. LightGBM/XGBoost and Phase 3 execution remain future work.

---

## ADR-159 — Consumer Load OLS live inference preserves offline signed predictions but rejects negative values at the canonical live-output boundary

- **Status:** Accepted
- **Context:** ADR-142 remains Accepted for the unwired previous-day persistence live baseline. ADR-153 remains Accepted: offline two-feature OLS evaluation predictions may be negative finite floats and must not be clamped. Canonical `LoadForecastPoint.value_mw` remains `NonNegativeMW`. Chunk 148 did not select a production model. A candidate live adapter can apply already-fitted Chunk 143 parameters to exact `T - 24h` and `T - 168h` history on the existing `ConsumerLoadForecastModelPort` without widening that port. Silently clamping a negative OLS result, leaking Pydantic `ValidationError`, widening `NonNegativeMW`, or treating the candidate as champion would hide the offline/live contract distinction or invent model-selection policy.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-158 remain Accepted and are not superseded.
  - Chunk 149 adds ML-owned `Lag24h168hOLSConsumerLoadForecastModel` under `energy_trading.ml.consumer_load`. It structurally implements existing `ConsumerLoadForecastModelPort` without modifying the application port, `LoadForecastPoint`, or `NonNegativeMW`. Construction consumes already-fitted `ConsumerLoadLag24h168hLinearRegressionFit`. Inference does not fit, retrain, or load a model registry.
  - Live lookup uses exact `target - 24h` and exact `target - 168h` `ConsumptionRecord` observations from the existing request history. Missing or duplicate required timestamps fail closed. There is no interpolation, nearest-neighbor substitution, persistence fallback, or partial success.
  - Raw prediction uses published Chunk 144 mathematics: `intercept_mw + lag_24h_coefficient * lag_24h_mw + lag_168h_coefficient * lag_168h_mw`. Non-finite fitted parameters fail at construction. Non-finite raw predictions fail closed. A finite raw prediction `< 0` fails closed with sanitized `InvalidRequestError` before `LoadForecastPoint` construction. A finite raw prediction `>= 0`, including exact `0.0`, is admitted. Clamping, `abs`, rounding up, and silent omission are forbidden.
  - Chunk 144 offline `predicted_value_mw` remains an unconstrained finite float. Negative offline experimental evidence remains valid and unclamped. This live-output admissibility rule is not altered OLS mathematics, not fallback policy, and not model selection. The candidate adapter remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`.
- **Consequences:** The architecture now has a concrete trained two-feature OLS candidate that can satisfy the existing Consumer Load inference port when the numerical result is representable as `NonNegativeMW`. Offline signed evaluation evidence is unchanged. No production model is selected. Phase 3 execution remains future work.

---

## ADR-160 — Phase 3 Consumer Load and DAM forecasts execute concurrently behind ForecastingExecutionPort

- **Status:** Accepted
- **Context:** `ForecastingPlan` already contains two complete, independently prepared requests. Neither request consumes the other branch's result. Published DAM Price forecasting does not consume `LoadForecastPoint`. No published domain dependency requires Consumer Load → DAM sequencing. Imposing sequential order would create an artificial dependency. `ForecastingWorkflowStep` already owns resolve → execute → record composition over `ForecastingWorkflowContextPort` and `ForecastingExecutionPort`. A second context-backed execution service would duplicate that composition. Chunk 149 remains an unwired OLS candidate and must not be selected by a Phase 3 executor.
- **Decision:**
  - ADR-008, ADR-037, ADR-128 through ADR-159 remain Accepted and are not superseded.
  - Consumer Load forecasting and DAM price forecasting are independent parallel Phase 3 branches. This concurrency rule is owned by the concrete `ForecastingExecutionPort` implementation, not by widening `ForecastingPlan`.
  - Chunk 150 adds application-owned `ParallelForecastingExecutionService` under `application.orchestration`. It structurally implements existing `ForecastingExecutionPort` without modifying that Protocol. Constructor dependencies are the published `ConsumerLoadForecastAgent` and `DAMPriceForecastAgent`.
  - `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess` starts both `run` calls concurrently with `asyncio.TaskGroup`. `ForecastingSuccess` is constructed only after both branches complete successfully, preserving the returned tuples exactly. Empty tuples remain valid successful data.
  - `ForecastingWorkflowStep` continues to own resolve → execute → record composition. The executor does not inject `ForecastingWorkflowContextPort`, receive `WorkflowState`, resolve plans, or record success.
  - If either branch raises, the executor does not return `ForecastingSuccess`, does not create a partial result, and does not translate the failure into a workflow transition. Native `asyncio.TaskGroup` structured cancellation and exception aggregation may propagate outward. There is no branch-priority or winner rule. `ForecastingWorkflowStep` therefore never reaches `record_success` on that path. Forecasting failure-transition handling remains a separate architecture concern.
  - The executor is model-neutral. It does not import or select `PreviousDayPersistenceConsumerLoadForecastModel`, `Lag24h168hOLSConsumerLoadForecastModel`, or any DAM concrete implementation. Chunk 149 remains an unwired candidate. There is no champion, fallback, registry, scoring, or MAE at this boundary.
  - `WorkflowState` remains the seven-field snapshot. LangGraph/`create_app()` remain unwired to the executor.
- **Consequences:** Phase 3 now has an explicit published concurrency rule and a concrete application executor that fits the existing execution port. Production Phase 3 composition, model selection, forecasting failure transitions, and durable context remain future work.

---

## ADR-161 — Forecasting terminal failure transition is application-owned and state-only

- **Status:** Accepted
- **Context:** Chunk 150 published `ParallelForecastingExecutionService`, which concurrently executes Consumer Load and DAM agents and lets native `asyncio.TaskGroup` exception aggregation propagate. Chunk 127 already published `advance_after_forecasting` as the success replacement `forecasting`/`running` → `risk_and_bid`/`running`. Chunk 45 published `fail_parallel_ingestion` as a Phase-2-specific terminal replacement that consumes only `WorkflowState`, preserves diagnostics, and does not accept an exception argument. Putting failure methods on `WorkflowState`, catching executor exceptions inside `ForecastingWorkflowStep`, appending `AdapterDiagnostic` values from raw TaskGroup leaves, or inventing Consumer Load versus DAM precedence would freeze diagnostic authorship, classification, and branch-winner policy before those concerns are reviewed. Reusing `ParallelIngestionFailureFact` for Phase 3 would mix Phase-2 identity into forecasting. A second generic failure-policy hierarchy would duplicate ADR-029.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-128 through ADR-160 remain Accepted and are not superseded.
  - Application owns `fail_after_forecasting(state: WorkflowState) -> WorkflowState` in `forecasting_failure_transition.py`. It is one Phase-3-specific function, not a method on `WorkflowState`, not a Protocol, not a factory, and not a generic state machine. It stays separate from `advance_after_forecasting`. It consumes only an already-valid forecasting/running `WorkflowState` and performs the terminal control-state replacement. It does not consume a sanitized failure fact, a forecasting failure fact, or classified branch-failure information.
  - The function is valid only when `state.phase is WorkflowPhase.FORECASTING` and `state.status is WorkflowStatus.RUNNING`. Any other phase or status fails closed as existing `InvalidRequestError` with a stable sanitized message that does not include workflow identity, correlation ID, diagnostics, or exception internals. A previously failed snapshot cannot be failed again through this function.
  - A valid call returns a **new** frozen `WorkflowState` with `phase = WorkflowPhase.FORECASTING` and `status = WorkflowStatus.FAILED`. Phase remains forecasting because this is a terminal outcome of the current Phase 3 attempt, not a progression into risk and bid. Replacement uses `dataclasses.replace`. The input object is not mutated. `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, and `diagnostics` are preserved exactly.
  - Diagnostics remain untouched because converting runtime failures into canonical diagnostics is a separate orchestration concern and has not been specified for Phase 3. The function does not accept an exception, TaskGroup, `ExceptionGroup`, or error argument. Raw TaskGroup/exception objects do not enter `WorkflowState`.
  - Chunk 150 executor semantics remain intact: it continues to propagate failures and does not call this transition. `ForecastingWorkflowStep` continues to own resolve → execute → record and does not catch executor failures. There is no branch-precedence rule and no Consumer Load versus DAM winner.
  - No forecasting-specific failure-fact DTO is introduced. Phase 2 already owns sanitized `ParallelIngestionFailureFact` for attributed ingestion leaves. Classification of forecasting TaskGroup failures, failure-policy decision, retry/fallback, context write, and LangGraph wiring remain separately reviewed chunks.
  - `WorkflowState` remains the published seven-field snapshot. `WorkflowPhase` and `WorkflowStatus` members are unchanged. LangGraph remains `forecasting` → `forecasting_success_transition` → `END` on the success path and does not import or call `fail_after_forecasting`.
- **Consequences:** Application callers can apply a terminal Phase 3 failure snapshot without a graph runtime. Production still has no LangGraph forecasting-failure handling, no forecasting failure classification, no retry/fallback execution, and no complete Phase 3 failure workflow.

---

## ADR-162 — Forecasting branch failure attribution is application-owned at the concurrent executor boundary

- **Status:** Accepted
- **Context:** Chunk 150 published `ParallelForecastingExecutionService`, which concurrently executes Consumer Load and DAM agents and lets native `asyncio.TaskGroup` exception aggregation propagate unattributed. Chunk 151 published `fail_after_forecasting` as a state-only terminal replacement. The published Phase 2 analogue attributes ordinary agent failures as `ParallelIngestionAgentFailure` at the concurrent executor boundary before TaskGroup aggregation. Reusing `ParallelIngestionAgentFailure` for Phase 3 would mix Phase-2 identity into forecasting. Catching `BaseExceptionGroup` in LangGraph or `ForecastingWorkflowStep` and calling `fail_after_forecasting` would skip attribution, classification, and `FailurePolicyPort`. ExceptionGroup extraction, sanitized facts, selection, policy, and graph routing remain separately reviewed.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-128 through ADR-161 remain Accepted and are not superseded.
  - Application owns `ForecastingAgentFailure` in `forecasting_agent_failure.py`. It is a Phase-3-specific `Exception`, not a generic orchestration-failure hierarchy, not a field on `WorkflowState`, and not a reuse of `ParallelIngestionAgentFailure`.
  - Constructor input is only canonical `AgentName`. The wrapper stores `agent_name` and a sanitized message that identifies that agent. It does not store traceback text, cause text, error codes, diagnostics, retry state, or arbitrary metadata.
  - Attribution belongs at the concurrent forecasting executor boundary. `ParallelForecastingExecutionService` awaits each branch through `_run_attributed`. Ordinary `Exception` is wrapped as `ForecastingAgentFailure(agent_name) from exc`. Consumer Load uses `AgentName.CONSUMER_LOAD_FORECAST`. DAM uses `AgentName.DAM_PRICE_FORECAST`.
  - Original exception identity survives only through standard Python `__cause__` chaining. The executor does not inspect `ApplicationError.code`, classify leaves, or invent Consumer Load versus DAM precedence.
  - `asyncio.TaskGroup` continues to own sibling cancellation and `ExceptionGroup` aggregation. `CancelledError` / `BaseException` is not wrapped. `execute` does not catch `ExceptionGroup` or `BaseExceptionGroup`.
  - This ADR does **not** authorize ExceptionGroup extraction, failure classification, failure-fact DTOs, selection, attempt tracking, `FailurePolicyContext`, `FailurePolicyPort` runtime composition, `FailureAction` execution, `fail_after_forecasting` wiring, LangGraph failure handling, retry/fallback, or diagnostics mutation.
  - `ForecastingWorkflowStep`, `fail_after_forecasting`, graph topology, and `WorkflowState` remain unchanged.
- **Consequences:** Ordinary forecasting TaskGroup leaves can now carry canonical agent identity without putting raw exception text on `WorkflowState`. Phase 3 still has no extraction, classification, policy decision, action execution, terminal runtime routing, or retry/fallback.

---

## ADR-163 — Forecasting ExceptionGroup attributed-leaf extraction is application-owned and fail-closed

- **Status:** Accepted
- **Context:** Chunk 152 published `ForecastingAgentFailure` attribution at the concurrent forecasting executor boundary. Native `asyncio.TaskGroup` aggregation can still present those leaves inside a nested `ExceptionGroup` / `BaseExceptionGroup`. The published Phase 2 analogue extracts already-attributed `ParallelIngestionAgentFailure` leaves through `extract_parallel_ingestion_agent_failures` before classification or policy. Reusing that Phase-2 extractor or `ParallelIngestionAgentFailure` for Phase 3 would mix ingestion identity into forecasting. Classification, selection, `FailurePolicyPort`, `fail_after_forecasting` wiring, and LangGraph catching remain separately reviewed. Catching groups in the workflow step or graph and calling the terminal transition would skip this extraction seam.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-128 through ADR-162 remain Accepted and are not superseded.
  - Application owns `extract_forecasting_agent_failures(failure: BaseExceptionGroup[BaseException]) -> tuple[ForecastingAgentFailure, ...]` in `forecasting_exception_group.py`. It is one synchronous Phase-3-specific function, not a DTO, service class, Protocol, visitor, registry, or generic exception framework.
  - Input is an already-formed `BaseExceptionGroup`. Nested `BaseExceptionGroup` / `ExceptionGroup` members are traversed recursively in depth-first left-to-right encounter order. Exact original `ForecastingAgentFailure` objects are returned by identity. Duplicates are retained. There is no Consumer versus DAM ranking and no primary-failure selection.
  - The function does not inspect or transform `__cause__`, does not classify `ApplicationError`, does not generate error codes, does not alter wrapper messages, and does not construct new `ForecastingAgentFailure` instances.
  - Any leaf that is not a `ForecastingAgentFailure` fails closed as existing `InvalidRequestError` with a stable sanitized message. Unattributed `Exception` and unattributed `BaseException` leaves, including `CancelledError`, are rejected. No partial tuple is returned. The outward message does not include raw exception text, repr, class name, traceback, or provider/model details.
  - There is no runtime `try/except` handling. The function receives a group as data and inspects `.exceptions`. Native Chunk 152 TaskGroup cancellation behavior is not reinterpreted.
  - This ADR does **not** authorize failure classification, failure-fact DTOs, selection, attempt tracking, `FailurePolicyContext`, `FailurePolicyPort` runtime composition, `FailureAction` execution, `fail_after_forecasting` invocation, LangGraph wiring, retry/fallback, diagnostics mutation, or `WorkflowState` expansion.
  - `ParallelForecastingExecutionService`, `ForecastingWorkflowStep`, `fail_after_forecasting`, graph topology, and `WorkflowState` remain unchanged.
- **Consequences:** Callers can extract attributed forecasting TaskGroup leaves without putting raw exception text on `WorkflowState`. Phase 3 still has no classification, policy decision, action execution, terminal runtime routing, or retry/fallback.

---

## ADR-164 — Forecasting single-agent failure classification produces a sanitized application-owned fact

- **Status:** Accepted
- **Context:** Chunk 152 published `ForecastingAgentFailure` attribution at the concurrent forecasting executor boundary. Chunk 153 published `extract_forecasting_agent_failures` for nested `ExceptionGroup` / `BaseExceptionGroup` traversal. Downstream `FailurePolicyContext` requires a stable sanitized `error_code` plus canonical agent identity, but exception text, class names, and tracebacks must never become policy facts. The published Phase 2 analogue owns frozen `ParallelIngestionFailureFact` and `classify_parallel_ingestion_agent_failure` in one module. Reusing that Phase-2 DTO or classifier for Phase 3 would mix ingestion identity into forecasting. Folding one-leaf classification together with tuple classification, selection, attempt tracking, `FailurePolicyContext` construction, or LangGraph catch/conditional routing would freeze independently reviewable concerns.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-128 through ADR-163 remain Accepted and are not superseded.
  - Application owns frozen `ForecastingFailureFact` and synchronous `classify_forecasting_agent_failure(failure: ForecastingAgentFailure) -> ForecastingFailureFact` in `forecasting_failure_fact.py`. This is one Phase-3-specific DTO plus one classifier, not a generic exception framework, registry, factory, or policy service.
  - Chunk 152 remains the owner of task→agent attribution. Chunk 153 remains the owner of ExceptionGroup attributed-leaf extraction. Chunk 154 owns only sanitized classification of exactly one already-attributed leaf.
  - The fact fields are exactly canonical `AgentName` and a stable `error_code`. There is no exception object, message, traceback, attempt number, workflow state, diagnostic, retryable flag, severity, timestamp, or provider/vendor field.
  - When `failure.__cause__` is an `ApplicationError`, the published application error `code` is reused unchanged. There is no second mapping table for existing application errors.
  - Non-application causes and a missing `__cause__` collapse to one stable sanitized code: `forecasting_unexpected_failure`. Codes are never derived from Python exception class names, module names, messages, repr, traceback, or vendor type names.
  - The classifier inspects only `failure.__cause__`. It does not mutate the attribution wrapper or the chained cause. Exception text never appears on the fact. Agent identity comes exclusively from `ForecastingAgentFailure.agent_name`. There is no Consumer versus DAM ranking.
  - Tuple classification, multi-failure selection, attempt tracking, `FailurePolicyContext` construction, policy decision, action execution, `fail_after_forecasting` invocation, diagnostics mutation, and LangGraph routing remain deferred.
  - `ParallelForecastingExecutionService`, `extract_forecasting_agent_failures`, `ForecastingWorkflowStep`, `fail_after_forecasting`, graph topology, and `WorkflowState` remain unchanged.
- **Consequences:** Callers can turn one attributed forecasting leaf into a sanitized `AgentName` + `error_code` fact without selecting among failures or invoking policy. Phase 3 still has no tuple classification, selection, policy decision, action execution, terminal runtime routing, or retry/fallback.

---

## ADR-165 — Forecasting tuple classification delegates each attributed failure independently

- **Status:** Accepted
- **Context:** Chunk 152 attributes ordinary Phase 3 Consumer Load and DAM failures as `ForecastingAgentFailure`. Chunk 153 extracts those already-attributed leaves from a possibly nested exception group. Chunk 154 classifies exactly one extracted leaf into sanitized `ForecastingFailureFact`. Downstream multi-failure policy, if later approved, needs a sanitized fact tuple rather than raw exceptions. Reusing `classify_parallel_ingestion_agent_failures` for Phase 3 would mix ingestion identity into forecasting. Folding tuple composition together with primary-failure selection, ranking, aggregation, attempt tracking, `FailurePolicyContext` construction, action execution, `fail_after_forecasting` invocation, or LangGraph catch/conditional routing would freeze independently reviewable concerns.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-128 through ADR-164 remain Accepted and are not superseded.
  - Application owns synchronous `classify_forecasting_agent_failures(failures: tuple[ForecastingAgentFailure, ...]) -> tuple[ForecastingFailureFact, ...]` in `forecasting_failure_classification.py`. This is one Phase-3-specific composition helper, not a policy service, registry, factory, generic shared Phase 2/Phase 3 classifier, or exception framework.
  - Chunk 152 remains the owner of task→agent attribution. Chunk 153 remains the owner of ExceptionGroup attributed-leaf extraction. Chunk 154 remains the owner of one-leaf error-code classification. Chunk 155 owns only tuple-level composition of already-attributed forecasting failures.
  - Each input element is classified by delegating to the existing `classify_forecasting_agent_failure`. Encounter order, cardinality, and duplicate agent identities are preserved. An empty input tuple is valid and returns an empty output tuple. No failure is fabricated.
  - The composer does not inspect `__cause__`, `ApplicationError`, `.code`, messages, repr, traceback, `BaseExceptionGroup`, `ExceptionGroup`, or `.exceptions`. It does not duplicate `forecasting_unexpected_failure` mapping, `ApplicationError` mapping, `AgentName` mapping, or Consumer/DAM logic.
  - There is no sorting, deduplication, grouping, ranking, aggregation, or primary-failure selection. Attempt tracking, `FailurePolicyContext` construction/resolution, policy decision, action execution, `fail_after_forecasting` invocation, diagnostics mutation, LangGraph routing, and retry/fallback remain deferred.
  - `ParallelForecastingExecutionService`, `extract_forecasting_agent_failures`, `classify_forecasting_agent_failure`, `ForecastingWorkflowStep`, `fail_after_forecasting`, graph topology, and `WorkflowState` remain unchanged.
- **Consequences:** Callers can turn an attributed forecasting failure tuple into a sanitized fact tuple without selecting among failures or invoking policy. Phase 3 still has no selection, attempt tracking, policy decision, action execution, terminal runtime routing, or retry/fallback.

---

## ADR-166 — Forecasting failure selection contract is application-owned and implementation-neutral

- **Status:** Accepted
- **Context:** Concurrent Phase 3 can yield multiple sanitized `ForecastingFailureFact` values. Chunk 155 can produce that tuple from already-attributed leaves. Existing single-failure `FailurePolicyContext` later needs one fact, but no Phase 3 winner rule is approved. Embedding a selector algorithm, exact-one fail-closed rule, ranking, AgentName preference, or error-code priority into classification, context construction, exception handling, or LangGraph would couple independently reviewable concerns. Reusing `ParallelIngestionFailureSelectionPort` would mix Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-064, ADR-128 through ADR-165 remain Accepted and are not superseded.
  - Application owns a Phase-3-specific, LangGraph-free, non-generic Protocol `ForecastingFailureSelectionPort` in `forecasting_failure_selection.py`.
  - The only public operation is synchronous `select(facts: tuple[ForecastingFailureFact, ...]) -> ForecastingFailureFact`.
  - The port accepts already-sanitized `ForecastingFailureFact` values only. Concrete winner semantics, exact-one fail-closed behavior, ranking, AgentName priority, and error-code priority are not defined here.
  - Chunk 156 introduces no concrete implementation, no ABC, no registry, no factory, no `InvalidRequestError` selection behavior, and no empty-tuple production default.
  - No first-element, last-element, Consumer-vs-DAM, error-code, retryability, severity, frequency, majority, or aggregation winner rule is approved. Concrete selection semantics require separate architectural review.
  - Attempt tracking, `FailurePolicyContext` construction/resolution, policy/action execution, `fail_after_forecasting` invocation, and LangGraph routing remain deferred.
  - `ParallelForecastingExecutionService`, `extract_forecasting_agent_failures`, `classify_forecasting_agent_failure`, `classify_forecasting_agent_failures`, `ForecastingWorkflowStep`, `fail_after_forecasting`, graph topology, and `WorkflowState` remain unchanged.
- **Consequences:** Runtime composition gains a stable Phase 3 selection seam. Tests can use structural fakes without inheriting a production base. Production cannot silently choose among simultaneous forecasting failures until a later concrete-policy chunk.

---

## ADR-167 — Forecasting strict-single failure selection is deterministic and fail-closed

- **Status:** Accepted
- **Context:** Concurrent Phase 3 can yield zero, one, or multiple sanitized `ForecastingFailureFact` values. Chunk 156 published `ForecastingFailureSelectionPort` without a concrete selector or winner rule. Existing single-failure `FailurePolicyContext` later needs one fact, but no Phase 3 business rule for choosing among simultaneous Consumer Load and DAM failures is approved. Allowing first/last/native TaskGroup order, AgentName preference, or error-code priority to determine that fact would introduce accidental semantics.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-067, ADR-128 through ADR-166 remain Accepted and are not superseded.
  - Application owns LangGraph-free `StrictSingleForecastingFailureSelector` in `forecasting_strict_single_failure_selector.py`.
  - The class implements the published `ForecastingFailureSelectionPort` structurally and does not inherit the Protocol.
  - Exactly one sanitized fact is returned as the same instance. Zero facts fail closed. Multiple facts fail closed.
  - Empty and multi-fact inputs raise the same sanitized `InvalidRequestError` with the stable message `Forecasting failure selection requires exactly one failure fact.`
  - Duplicate agent identities and value-equal facts remain multiple facts. There is no ranking, sorting, deduplication, aggregation, first/last winner, AgentName priority, or error-code priority.
  - Attempt tracking, `FailurePolicyContext` construction/resolution, policy/action execution, `fail_after_forecasting` invocation, and LangGraph routing remain deferred.
  - `ForecastingFailureSelectionPort`, `ParallelForecastingExecutionService`, `extract_forecasting_agent_failures`, `classify_forecasting_agent_failure`, `classify_forecasting_agent_failures`, `ForecastingWorkflowStep`, `fail_after_forecasting`, graph topology, and `WorkflowState` remain unchanged.
- **Consequences:** The prepared Phase 3 failure pipeline can proceed for unambiguous single-agent failure cases. Multiple simultaneous forecasting failures remain unsupported and explicit. A future multi-failure policy requires separate architectural review and is not defined here. Attempt tracking and LangGraph failure routing remain later work.

---

## ADR-168 — Forecasting attempt number is read through an explicit application boundary

- **Status:** Accepted
- **Context:** Existing Phase 3 failure classification and strict single-failure selection can produce one sanitized `ForecastingFailureFact`, but current runtime orchestration has no approved source for the 1-based forecasting attempt that a later `FailurePolicyContext` would need. Attempt storage and retry mechanics must not leak into `WorkflowState`, failure classification, failure selection, context construction, or LangGraph nodes.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-065, ADR-128 through ADR-167 remain Accepted and are not superseded.
  - Application owns a Phase-3-specific, LangGraph-free, non-generic Protocol `ForecastingAttemptNumberPort` in `forecasting_attempt_number.py`.
  - The only public operation is async `get_attempt_number(self, workflow_id: str) -> int`.
  - The port accepts only workflow identity and returns the current 1-based Phase 3 forecasting execution attempt. It is read-only, implementation-free, and storage-neutral.
  - Chunk 158 introduces no concrete implementation, no ABC, no registry, no factory, and no increment/reset/set/record/begin/complete write API.
  - Chunk 158 defines no mutation semantics, concurrency policy, maximum attempts, or durable backend. Concrete tracking requires separate architectural review.
  - The port does not construct `FailurePolicyContext`, invoke policy or action, call `fail_after_forecasting`, or wire LangGraph.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** Future runtime composition has an explicit seam for the forecasting attempt number. Later infrastructure may read from an appropriate store without changing application consumers. How attempts are initialized, when increment occurs, concurrency, reset, retry ownership, and durable implementation remain deferred. This contract is Phase-3-specific and does not alias `ParallelIngestionAttemptNumberPort`.

---

## ADR-169 — Phase 3 failure-policy context construction stays separate from selection, attempt lookup, and policy decision

- **Status:** Accepted
- **Context:** Chunk 29 published `FailurePolicyContext` as a frozen sanitized DTO. Phase 3 now has attributed failures, ExceptionGroup extraction, sanitized facts, a selection contract, a strict single-failure selector, and an attempt-number source contract. Existing single-failure policy later needs that published context, but folding selection, attempt lookup, exception objects, `WorkflowState`, and policy decision into one mapper would freeze independently reviewable concerns. Reusing `build_parallel_ingestion_failure_policy_context` as the production Phase 3 function would mix Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-057, ADR-128 through ADR-168 remain Accepted and are not superseded.
  - Application owns `build_forecasting_failure_policy_context` in `forecasting_failure_context.py`. It is one synchronous Phase-3-specific function, not a service class, Protocol, factory, registry, generic mapper, or Phase 2 alias.
  - Keyword-only parameters are a one-for-one source for the published `FailurePolicyContext` fields: `phase: WorkflowPhase`, `error_code: str`, `attempt_number: int`, and `agent_name: AgentName | None = None`. The published optional default for `agent_name` is preserved; omitting it yields `None` rather than a fabricated identity.
  - The function calls the published `FailurePolicyContext(...)` constructor once and returns that object. Existing `__post_init__` validation remains authoritative. The builder does not duplicate strip/type/range checks, does not enforce `phase == FORECASTING`, and does not strip, normalize, map, increment, clamp, rank, default, or infer caller-supplied values.
  - The caller supplies the already-sanitized error code, the attempt number, and the optional canonical agent identity. The function does not accept `Exception`, `BaseException`, traceback, `ExceptionGroup`, `ForecastingFailureFact`, `WorkflowState`, or a selector/attempt-number port.
  - The function does not select among failures, look up an attempt number, invoke `FailurePolicyPort`, execute a `FailureAction`, call `fail_after_forecasting`, or wire LangGraph.
  - Chunk 157 still owns selection. Chunk 158 still owns attempt-number reading. Existing `FailurePolicyContext` validation remains the only validation. Retry/fallback remain absent. Later context-resolution composition remains separately reviewed.
  - `WorkflowState` remains the existing seven-field snapshot. The Phase 2 builder is unchanged.
- **Consequences:** Application callers can construct a published Phase 3 failure-policy context from typed facts without selecting failures, looking up attempts, or executing policy. Production still has no forecasting context-resolution service, no concrete attempt source, no policy/action runtime, and no LangGraph failure routing.

---

## ADR-170 — Phase 3 failure-policy context resolution composes selection, attempt lookup, and context construction

- **Status:** Accepted
- **Context:** Chunk 159 published `build_forecasting_failure_policy_context` as a one-for-one constructor of existing `FailurePolicyContext`. Phase 3 already has sanitized facts, a selection contract, a strict single-failure selector, and an attempt-number source contract. Folding those independently reviewed seams, exception objects, `WorkflowState`, and policy decision into one mapper would freeze separately reviewable concerns. Reusing `ParallelIngestionFailureContextResolutionService` as the production Phase 3 service would mix Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-057, ADR-128 through ADR-169 remain Accepted and are not superseded.
  - Application owns `ForecastingFailureContextResolutionService` in `forecasting_failure_context_resolution.py`. It is one Phase-3-specific concrete class, not a Protocol, ABC, dataclass, registry, factory, generic resolver, or Phase 2 alias.
  - Constructor injects exactly `ForecastingFailureSelectionPort` and `ForecastingAttemptNumberPort`. It does not inject `StrictSingleForecastingFailureSelector` or any concrete attempt source.
  - Keyword-only `async resolve(*, workflow_id: str, phase: WorkflowPhase, facts: tuple[ForecastingFailureFact, ...]) -> FailurePolicyContext` selects once, awaits attempt lookup once, then delegates construction to existing `build_forecasting_failure_policy_context`.
  - Incoming `facts` are passed unchanged to selection. Incoming `workflow_id` is passed unchanged to attempt lookup and is not stripped or normalized. Incoming `phase`, the selected `error_code`, the returned attempt number, and the selected `agent_name` are forwarded unchanged to the published builder.
  - Selection occurs before attempt-number lookup. If selection raises, attempt lookup is not called. If attempt lookup raises, context construction does not proceed. Existing failures propagate naturally. The service does not catch, wrap, translate, retry, suppress, aggregate, or inspect exceptions.
  - The service does not duplicate validation owned by the selector, attempt-number source, `ForecastingFailureFact`, `FailurePolicyContext`, or the published builder. It does not enforce `phase == FORECASTING`.
  - The service does not inspect exceptions, mutate attempts, invoke `FailurePolicyPort`, execute a `FailureAction`, call `fail_after_forecasting`, or wire LangGraph. Retry/fallback remain absent. The Phase 2 resolver remains separate. Later exception-to-context preparation remains separately reviewed.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** Application callers can resolve a published Phase 3 failure-policy context from sanitized facts without implementing a selector, tracking attempts, or executing policy. Production still has no retry-capable attempt tracking and no LangGraph failure routing. Exception-to-context preparation is owned by a later Phase-3-specific service.

---

## ADR-171 — Phase 3 failure-policy context preparation composes extraction, classification, and context resolution

- **Status:** Accepted
- **Context:** Chunk 160 published `ForecastingFailureContextResolutionService` as selection + attempt lookup + context construction. Phase 3 already has ExceptionGroup extraction and tuple-level sanitized classification. Folding those independently reviewed seams into one mapper, or reusing `ParallelIngestionFailureContextPreparationService` as the production Phase 3 service, would mix separately reviewable concerns and Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-057, ADR-128 through ADR-170 remain Accepted and are not superseded.
  - Application owns `ForecastingFailureContextPreparationService` in `forecasting_failure_context_preparation.py`. It is one Phase-3-specific concrete class, not a Protocol, ABC, dataclass, generic, registry, factory, selector, classifier, policy, tracker, or framework adapter.
  - Constructor injects exactly `ForecastingFailureContextResolutionService`. It does not inject selection or attempt-number dependencies again and does not instantiate the resolver internally.
  - Keyword-only `async prepare(*, workflow_id: str, phase: WorkflowPhase, error: BaseException) -> FailurePolicyContext` extracts once, classifies the extracted tuple once, then awaits existing resolution once.
  - Incoming `error` is forwarded unchanged to extraction. The extraction result is forwarded unchanged to tuple classification. The classifier result is forwarded unchanged to resolution together with the original `workflow_id` and `phase`.
  - Order, cardinality, and duplicates remain owned by the published extractor and classifier. The service does not copy, sort, deduplicate, rank, slice, index, filter, mutate, or otherwise transform extracted failures or facts.
  - No validation is duplicated. The service does not implement selection, attempt lookup, policy decision, action execution, state mutation, graph coupling, retries, or fallback. If extraction, classification, or resolution raises, the same exception propagates and later steps do not run.
  - The Phase 2 preparation service remains separate. Runtime integration remains a later chunk.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** Application callers can prepare a published Phase 3 failure-policy context from a `BaseException` without reimplementing extraction, classification, selection, or attempt lookup. Production still has no retry-capable attempt tracking and no LangGraph forecasting-failure routing.

---

## ADR-172 — The no-retry Phase 3 runtime resolves the initial attempt as one

- **Status:** Accepted
- **Context:** `FailurePolicyContext` requires an attempt number. The application now has a Phase 3 attempt-number port, but runtime retry execution and attempt tracking do not exist. Introducing mutable or persistent tracking before retries exist would design unsupported semantics. Reusing `InitialParallelIngestionAttemptNumberSource` as the production Phase 3 class would mix Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-057, ADR-068, ADR-128 through ADR-171 remain Accepted and are not superseded.
  - Application owns LangGraph-free `InitialForecastingAttemptNumberSource` in `forecasting_initial_attempt_number_source.py`.
  - The class satisfies existing `ForecastingAttemptNumberPort` structurally and does not inherit the Protocol.
  - The method remains async `get_attempt_number(self, workflow_id: str) -> int`.
  - The source is stateless and returns exactly `1` for every workflow identity.
  - The workflow ID remains opaque: it is not stripped, normalized, validated, hashed, stored, or mapped.
  - There is no increment, reset, persistence, per-workflow map, or retry ownership.
  - The Phase 2 source remains a separately named class.
- **Consequences:** The existing single-failure Phase 3 application pipeline can construct a real `FailurePolicyContext` using concrete selection and concrete initial-attempt resolution when a caller injects this source behind the published port. This source is intentionally insufficient for future retry execution. Retry-capable attempt tracking requires separate architectural review.

---

## ADR-173 — The current no-retry Phase 3 failure policy always terminates

- **Status:** Accepted
- **Context:** Phase 3 can now prepare a real `FailurePolicyContext`. Retry execution does not exist, fallback execution does not exist, retry-capable attempt tracking does not exist, and retryability semantics are not approved. Reusing `InitialParallelIngestionFailurePolicy` as the production Phase 3 class would mix Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-057, ADR-068, ADR-070, ADR-128 through ADR-172 remain Accepted and are not superseded.
  - Application owns LangGraph-free `InitialForecastingFailurePolicy` in `forecasting_initial_failure_policy.py`.
  - The class satisfies existing `FailurePolicyPort` structurally and does not inherit the Protocol.
  - The method remains async `decide(self, context: FailurePolicyContext) -> FailureAction`.
  - The policy is stateless and returns exactly `FailureAction.FAIL` for every valid context.
  - It does not branch on phase, error code, attempt number, or agent.
  - No retry or fallback mechanics exist in this policy. No retryability semantics are approved.
  - It does not execute an action, mutate state, or couple to LangGraph.
  - The Phase 2 policy remains a separately named class.
- **Consequences:** The current no-retry/no-fallback Phase 3 runtime has an honest initial policy decision. The system does not silently pretend retries or fallback are supported. Future RETRY/FALLBACK behavior requires separate architectural review plus supporting runtime mechanics. Outer application raw-runtime composition now exists independently of LangGraph. LangGraph forecasting-failure routing remains deferred.

---

## ADR-174 — Phase 3 failure-policy decision stays separate from context preparation and action execution

- **Status:** Accepted
- **Context:** Chunk 29 published `FailureAction`, `FailurePolicyContext`, and `FailurePolicyPort.decide`. Chunk 161 published Phase 3 exception-to-context preparation. Chunk 163 published an always-`FAIL` initial policy. Nothing yet composed those seams for Phase 3 decision delegation. Folding context construction, exception inspection, policy decision, and action execution into one service would freeze independently reviewable concerns. Reusing `ParallelIngestionFailureDecisionService` as the production Phase 3 class would mix Phase 2 identity into forecasting. Constructing `InitialForecastingFailurePolicy` inside the decision service would couple the seam to one concrete policy.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-056, ADR-057, ADR-128 through ADR-173 remain Accepted and are not superseded.
  - Application owns `ForecastingFailureDecisionService` in `forecasting_failure_decision.py`. It is one Phase-3-specific concrete class, not a Protocol, ABC, dataclass, generic, registry, factory, policy implementation, or Phase 2 alias.
  - Constructor injects exactly `FailurePolicyPort`. It does not construct or depend directly on `InitialForecastingFailurePolicy`.
  - The only public operation is `async decide(self, context: FailurePolicyContext) -> FailureAction`. The caller must supply an already-valid published context object. The service does not accept `Exception`, `BaseException`, error strings, or `WorkflowState` for derivation, and it does not construct `FailurePolicyContext`.
  - `decide` forwards the exact supplied context object to the injected `FailurePolicyPort.decide(...)`, awaits that operation exactly once, and returns the exact resulting `FailureAction` unchanged. `RETRY`, `FALLBACK`, and `FAIL` all pass through without branching, remapping, retry counters, delays, fallback targets, or a call to `fail_after_forecasting`.
  - The service does not inspect `context.phase`, `context.error_code`, `context.attempt_number`, or `context.agent_name`. It does not mutate `WorkflowState`, append diagnostics, or track attempts.
  - If the injected policy raises, that exception propagates unchanged. The service does not catch, wrap, translate, retry, or return a default action. No new exception class is introduced.
  - The Phase 2 decision service remains a separately named class. LangGraph, FastAPI, infrastructure, and ML remain unwired.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** Phase 3 can obtain a policy decision from a prepared context. Production still lacks LangGraph forecasting-failure routing, RETRY execution, FALLBACK execution, and retry-capable attempt tracking.

---

## ADR-175 — Phase 3 terminal FAIL action execution stays separate from decision and runtime routing

- **Status:** Accepted
- **Context:** Chunk 29 published `FailureAction` as a closed decision set. Chunk 151 published `fail_after_forecasting` as the terminal control-state replacement. Chunk 164 published `ForecastingFailureDecisionService`, which returns an already-decided `FailureAction` without executing it. Folding action execution into the decision service, context preparation, or LangGraph would freeze independently reviewable concerns: which action the policy chooses, how that action is applied, and when graph catch/conditional routing exists. Silently treating `RETRY` or `FALLBACK` as a no-op would hide missing mechanics. Duplicating `fail_after_forecasting` inside an executor would split terminal-transition ownership. Reusing `execute_parallel_ingestion_failure_action` as the production Phase 3 function would mix Phase 2 identity into forecasting.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-058, ADR-128 through ADR-174 remain Accepted and are not superseded.
  - Application owns `execute_forecasting_failure_action(*, state: WorkflowState, action: FailureAction) -> WorkflowState` in `forecasting_failure_action.py`. It is one synchronous Phase-3-specific function, not a service class, Protocol, registry, command bus, handler hierarchy, or generic action executor.
  - The function receives an already-decided `FailureAction`. It does not accept `FailurePolicyContext`, does not inject `FailurePolicyPort`, does not call `ForecastingFailureDecisionService` or construct policy context, and does not inspect `error_code`, `attempt_number`, `agent_name`, exceptions, or diagnostics.
  - `FailureAction.FAIL` returns `fail_after_forecasting(state)` unchanged. Chunk 151 remains the owner of phase/status preconditions, `dataclasses.replace`, identity/diagnostic preservation, and the sanitized invalid-state `InvalidRequestError`. This slice does not reimplement that transition.
  - `FailureAction.RETRY` fails closed as existing `InvalidRequestError` with the stable sanitized message `Forecasting retry action is not implemented.` because retry mechanics do not exist. It does not retry forecasting, call an executor, increment attempts, sleep, schedule work, return the input state, or silently convert `RETRY` to `FAIL`.
  - `FailureAction.FALLBACK` fails closed as existing `InvalidRequestError` with the stable sanitized message `Forecasting fallback action is not implemented.` because fallback mechanics do not exist. It does not choose another agent or model, execute fallback, return the input state, or silently convert `FALLBACK` to `FAIL`.
  - Every currently published `FailureAction` member is handled explicitly. There is no silent default that returns success or original state. An unreachable assertion may exist only as a typing exhaustiveness guard.
  - The function does not consult policy, build context, inspect exceptions, mutate diagnostics, implement retry tracking, or couple to LangGraph.
  - The Phase 2 action executor remains a separately named function. LangGraph, FastAPI, infrastructure, and ML remain unwired.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** Application callers can apply a terminal Phase 3 `FAIL` decision in application code without a graph runtime. Production still lacks LangGraph forecasting-failure routing, RETRY execution, FALLBACK execution, and retry-capable attempt tracking.

---

## ADR-176 — Prepared Phase 3 failure handling is composed before runtime exception routing

- **Status:** Accepted
- **Context:** Chunk 164 published `ForecastingFailureDecisionService`, which returns an already-decided `FailureAction` from a prepared `FailurePolicyContext`. Chunk 165 published `execute_forecasting_failure_action`, which applies terminal `FAIL` and rejects `RETRY`/`FALLBACK`. Folding those two steps into context preparation, raw-exception routing, or LangGraph would freeze independently reviewable concerns: how a prepared context is decided, how that action is applied, and when graph catch/conditional routing exists. Reusing `ParallelIngestionFailureHandlingService` as the production Phase 3 class would mix Phase 2 identity into forecasting. Injecting `FailurePolicyPort` or constructing `InitialForecastingFailurePolicy` inside the handling service would couple composition to one concrete policy and skip the published decision seam.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-058, ADR-128 through ADR-175 remain Accepted and are not superseded.
  - Application owns `ForecastingFailureHandlingService` in `forecasting_failure_handling.py`. It is one Phase-3-specific concrete class, not a Protocol, ABC, dataclass, generic, registry, factory, policy implementation, or Phase 2 alias.
  - Constructor injects exactly `ForecastingFailureDecisionService`. It does not inject `FailurePolicyPort`, does not construct `InitialForecastingFailurePolicy`, and does not own an action-executor object.
  - The only public operation is `async handle(self, *, state: WorkflowState, context: FailurePolicyContext) -> WorkflowState`. The caller must supply an already-prepared published context and a `WorkflowState`. The service does not construct `FailurePolicyContext`, inspect raw exceptions or `BaseExceptionGroup`, or inspect `context.phase`, `context.error_code`, `context.attempt_number`, or `context.agent_name`.
  - `handle` awaits the injected `ForecastingFailureDecisionService.decide(context)` exactly once, forwards the returned `FailureAction` unchanged to `execute_forecasting_failure_action(state=state, action=action)` together with the exact supplied state, and returns the exact resulting `WorkflowState`. There is no action branching, no direct `fail_after_forecasting` call, no diagnostics mutation, and no retry/fallback mechanics.
  - Decision-service exceptions propagate unchanged. Action-execution errors propagate unchanged. The service does not catch, wrap, translate, retry, or return a default action.
  - The Phase 2 handling service remains a separately named class. LangGraph, FastAPI, infrastructure, and ML remain unwired.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** Phase 3 now supports complete handling of an already-prepared context through decision and terminal action execution. Production still lacks LangGraph forecasting-failure capture/routing, RETRY execution, FALLBACK execution, and retry-capable attempt tracking. Composition from a raw forecasting exception group through context preparation into handling is owned separately from this prepared-context seam.

---

## ADR-177 — Phase 3 raw failure handling is composed inside application before LangGraph routing

- **Status:** Accepted
- **Context:** Chunk 161 published `ForecastingFailureContextPreparationService`, which maps a `BaseException` into `FailurePolicyContext`. Chunk 166 published `ForecastingFailureHandlingService`, which maps an already-prepared context plus `WorkflowState` through decision and terminal action execution. Folding raw exception-group capture into those inner seams, or into LangGraph, would freeze independently reviewable concerns: how a group becomes a context, how a prepared context becomes a state replacement, and when graph catch/conditional routing exists. Reusing `ParallelIngestionFailureRuntimeHandlingService` as the production Phase 3 class would mix Phase 2 identity into forecasting. Injecting policy, selector, attempt source, or action-executor objects into the outer composer would skip the published preparation and handling seams.
- **Decision:**
  - ADR-008, ADR-037, ADR-055, ADR-058, ADR-071, ADR-128 through ADR-176 remain Accepted and are not superseded.
  - Application owns `ForecastingFailureRuntimeHandlingService` in `forecasting_failure_runtime_handling.py`. It is one Phase-3-specific concrete class, not a Protocol, ABC, dataclass, generic, registry, factory, policy implementation, or Phase 2 alias.
  - Constructor injects exactly `ForecastingFailureContextPreparationService` and `ForecastingFailureHandlingService`. It does not inject `FailurePolicyPort`, a selector, an attempt source, a concrete policy, or an action-executor object, and it does not depend on LangGraph.
  - The only public operation is `async handle(self, *, state: WorkflowState, failure_group: BaseExceptionGroup) -> WorkflowState`.
  - `handle` awaits the injected preparation service exactly once with `workflow_id=state.workflow_id`, `phase=state.phase`, and `error=failure_group`, forwards the exact original `state` plus the exact returned `FailurePolicyContext` to the injected handling service, and returns the exact resulting `WorkflowState`.
  - The service does not extract forecasting failures, classify failures, inspect nested groups, inspect `__cause__`, inspect exception text or class names, select facts, resolve attempt numbers, construct `FailurePolicyContext`, invoke `FailurePolicyPort` or `ForecastingFailureDecisionService`, call `execute_forecasting_failure_action` or `fail_after_forecasting`, branch on `FailureAction`, mutate diagnostics, mutate or replace state, implement RETRY/FALLBACK, implement retry counters, or catch/wrap/translate exceptions.
  - Preparation exceptions propagate unchanged. Handling exceptions propagate unchanged. There is no retry, default state, or fallback state.
  - The Phase 2 runtime handler remains a separately named class. LangGraph, FastAPI, infrastructure, and ML remain unwired.
  - `WorkflowState` remains the existing seven-field snapshot.
- **Consequences:** The currently supported single-attributed-failure terminal Phase 3 path is now executable entirely inside application code. Chunk 168 injects this outer runtime handler into LangGraph for `BaseExceptionGroup` capture and terminal `FORECASTING`/`FAILED` routing. Production still lacks RETRY execution, FALLBACK execution, retry-capable attempt tracking, and approved multi-failure winner semantics beyond strict-single fail-closed behavior.

---

## ADR-178 — LangGraph captures Phase 3 exception groups at the forecasting workflow-step boundary and delegates terminal failure handling

- **Status:** Accepted for the implemented local Chunk 168 state.
- **Context:** Chunk 167 published `ForecastingFailureRuntimeHandlingService` as the outer application composition for Phase 3 `BaseExceptionGroup` handling. Without a narrow graph catch and route, successful Phase 3 still reached `RISK_AND_BID` / `RUNNING`, while exception groups still escaped the graph. Duplicating extraction, classification, selection, policy, or `fail_after_forecasting` inside `graph.py` would violate the already-published application ownership of those seams. ADR-071, ADR-072, and ADR-177 remain Accepted and are not superseded.
- **Decision:**
  - `build_workflow_graph` injects the published `ForecastingFailureRuntimeHandlingService` through keyword-only dependency injection alongside `ForecastingWorkflowStep`.
  - The graph factory does not construct the handler or any of its dependencies.
  - Node `forecasting` awaits the injected step and catches only `BaseExceptionGroup`. The exact group object and the original current `WorkflowState` are forwarded to `handle` exactly once.
  - Ordinary non-group exceptions continue to propagate and are not sent through the Phase 3 ExceptionGroup pipeline.
  - A Phase-3-specific conditional edge after `forecasting` routes `FORECASTING` / `RUNNING` to `forecasting_success_transition` and `FORECASTING` / `FAILED` to `END`.
  - Unexpected post-forecasting phase/status combinations fail closed as `InvalidRequestError`.
  - Lower-level failure interpretation stays outside `graph.py`. There is no RETRY/FALLBACK graph routing, no multi-failure winner semantics, no retry-capable attempt tracking, no Risk & Bid execution, and no `WorkflowState` expansion.
- **Consequences:** The currently supported one-attributed-failure path can terminate at `FORECASTING` / `FAILED` through LangGraph without expanding `WorkflowState` or adding a checkpointer, store, retry/fallback execution, multi-failure selector, diagnostics mapping, or Risk & Bid node. Direct non-group failures retain existing propagation. Successful Phase 3 still ends at `RISK_AND_BID` / `RUNNING` through the existing success-transition node. Multi-failure selection and retry/fallback remain deferred.

---

## ADR-179 — DAM price inference identity is explicit at the model-request boundary

- **Status:** Accepted for the implemented local Chunk 169 state.
- **Context:** Canonical `PriceForecastPoint` requires `forecast_run_id`, `market_id`, `generated_at`, `target_timestamp`, and `price`. The published application-owned `DAMPriceForecastModelRequest` carried only `market_id`, `currency`, `history`, and `target_timestamps`. A future DAM Price ML implementation therefore could not emit a complete canonical forecast point without inventing a UUID, a clock value, or another hidden dependency — which is forbidden. ADR-141 resolved the identical mismatch for Consumer Load by extending the request DTO rather than generating metadata inside ML; the DAM side needs the same resolution and must not be solved by inventing identity in the ML layer.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-177, and ADR-178 remain Accepted and are not superseded. ADR-141 remains the accepted Consumer Load precedent and is not rewritten.
  - Chunk 169 extends application-owned frozen/slots `DAMPriceForecastModelRequest` with exactly two new required fields, placed first: `forecast_run_id: EntityId` and `generated_at: UtcDateTime`. The request now has exactly `forecast_run_id`, `generated_at`, `market_id`, `currency`, `history`, and `target_timestamps`, in that order.
  - All six fields are required. There are no defaults, no optionality, no clock, no UUID generation, no random or secrets usage, no provider or model-version metadata, and no generic forecast-run context object.
  - `forecast_run_id` is validated as a non-empty string with whitespace stripped. `generated_at` requires a timezone-aware `datetime` and is normalized through the canonical `to_utc` conversion; naive values are rejected. Existing market, currency, homogeneous-history, and explicit-target validation is preserved unchanged.
  - The caller owns both identity values. The request DTO does not derive `forecast_run_id` from `workflow_id`, `market_id`, currency, history, or target timestamps, and does not derive `generated_at` from a clock, history timestamps, target timestamps, or workflow state.
  - Consumer Load and DAM Price are not declared to share a forecast-run identity. A caller may choose equal values later; the contract does not impose that relationship, and `ForecastingPlan` gains no cross-request synchronization.
  - `async forecast(*, request: DAMPriceForecastModelRequest) -> tuple[PriceForecastPoint, ...]` is unchanged. `PriceForecastPoint` is unchanged. `WorkflowState` is unchanged.
  - `DAMPriceForecastAgent` production semantics are unchanged: it still injects only `DAMPriceForecastModelPort`, forwards the exact request, reconstructs no points, and generates no identity. No concrete ML adapter is introduced; `energy_trading.ml.dam_price` remains absent.
- **Consequences:** A future DAM Price ML implementation can construct every required `PriceForecastPoint` field from published request data without invented metadata, so a benchmark persistence baseline is now expressible as a pure ML-layer adapter. No numerical DAM baseline, feature pipeline, LightGBM/XGBoost adapter, champion model, model registry, serialization, or production runtime wiring exists. DAM Price numerical forecasting remains unimplemented. Phase 3 remains incomplete.

---

## ADR-180 — First DAM price numerical baseline is exact previous-day persistence

- **Status:** Accepted for the implemented local Chunk 170 state.
- **Context:** ADR-179 made DAM inference identity explicit by adding caller-supplied `forecast_run_id` and `generated_at` to `DAMPriceForecastModelRequest`, so every required `PriceForecastPoint` field can now be sourced from the request plus matched history without invention. The first numerical DAM candidate should be deliberately simple and auditable rather than a trained tree model, and it should not encode unverified Armenian market structure. Nearest-timestamp matching, previous-available carry-forward, interpolation, resampling, weekly lag, same-weekday, market-session inference, or interval inference would each hide an unproven assumption inside a baseline that is supposed to be transparent. ADR-142 established the same reasoning for Consumer Load. Generating or deriving identity inside ML, or applying currency conversion or price transformation, would violate ADR-179 and the canonical price contract.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-178, ADR-179, and ADR-141 remain Accepted and are not superseded. ADR-142 remains the accepted Consumer Load baseline precedent and is not rewritten.
  - ML owns concrete `PreviousDayPersistenceDAMPriceForecastModel` in `energy_trading.ml.dam_price.previous_day_persistence`. It structurally implements `DAMPriceForecastModelPort` without inheriting it, is not a Protocol, ABC, dataclass, generic, registry, factory, policy, or selector, and requires no constructor dependency. Its only public operation is `async forecast(*, request: DAMPriceForecastModelRequest) -> tuple[PriceForecastPoint, ...]`.
  - For each requested target timestamp `T`, the baseline computes the exact elapsed lag `T - timedelta(hours=24)` and requires exactly one `MarketPriceRecord` whose `timestamp` equals that instant. The rule is exact elapsed 24-hour persistence, not previous local calendar day, previous trading day, nearest historical timestamp, previous available observation, forward or backward fill, interpolation, resampling, rolling average, moving median, `T - 168h` fallback, same weekday, or same hour from any earlier day.
  - Exactly one output `PriceForecastPoint` is emitted per requested target, with `target_timestamp = T`, `price` copied unchanged from the matched record's canonical `EnergyPrice`, and `forecast_run_id`, `generated_at`, and `market_id` passed through from the request. Output order follows `request.target_timestamps` exactly. Duplicate requested targets are not silently deduplicated.
  - The canonical `EnergyPrice` is copied without currency conversion, FX, `Decimal`-to-float conversion, rounding, clamping, `abs()`, sign forcing, unit conversion, or volume weighting. Canonical negative prices remain admissible and are preserved exactly. Historical market/currency consistency remains owned by the application request contract and is not re-validated or reinterpreted here.
  - Missing exact lag and ambiguous (multiple) exact lag observations both fail closed as existing application-owned `InvalidRequestError` with sanitized messages that name no market, run, price, or timestamp. There is no retry, fallback, degraded forecast, default price, or partial result tuple.
  - The adapter reads no clock, UUID, random, or secrets source, and depends on no workflow state. It exposes no I/O, provider, cache, or persistence behavior.
  - The adapter remains completely unwired: `DAMPriceForecastAgent` does not import, inject, or construct it; `ParallelForecastingExecutionService`, `ForecastingPlan`, `ForecastingWorkflowStep`, `ForecastingWorkflowContextPort`, `InMemoryForecastingWorkflowContext`, LangGraph, `create_app()`, lifespans, and API composition are unchanged and unaware of it. No generic ML framework, model registry, or selector is introduced.
  - This baseline is a benchmark/reference implementation. It is not an Armenia-specific market-behavior claim and not a production-selected champion.
- **Consequences:** DAM Price now has a first concrete, deterministic, auditable numerical candidate whose behavior is fully explained by exact elapsed 24-hour persistence. A production model still does not exist: there is no DAM feature pipeline, LightGBM/XGBoost adapter, champion selection, model registry, serialization, backtest framework, or runtime composition, and the agent remains the only production consumer of `DAMPriceForecastModelPort`. DAM Price production forecasting and Phase 3 remain incomplete.

---

## ADR-181 — DAM price previous-day persistence backtest uses exact historical pairs

- **Status:** Accepted for the implemented local Chunk 171 state.
- **Context:** ADR-180 published the exact `T - 24h` live persistence baseline, which receives explicit requested targets and fails closed when a requested target lacks a unique exact lag. Offline evaluation needs a different shape: historical evaluation cases derived from observed history rather than from caller-requested targets. Reusing the live adapter for that purpose would require fabricating a `DAMPriceForecastModelRequest` — inventing `forecast_run_id` and `generated_at` that no historical observation actually has — which ADR-179 explicitly forbids. ADR-143 established the same separation for Consumer Load. A builder that emitted approximate or interpolated pairs, or that scored them, would also hide unverified assumptions or pre-empt a later architect-selected metrics chunk.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-179, and ADR-180 remain Accepted and are not superseded. ADR-143 remains the accepted Consumer Load backtest precedent and is not rewritten.
  - ML owns frozen/slots `PreviousDayPersistenceBacktestCase` and synchronous keyword-only `build_previous_day_persistence_backtest_cases(*, history: tuple[MarketPriceRecord, ...]) -> tuple[PreviousDayPersistenceBacktestCase, ...]` in `energy_trading.ml.dam_price.previous_day_persistence_backtest`. There is no class-based backtester, Protocol, registry, factory, or service locator.
  - A case has exactly four fields: `market_id`, `target_timestamp`, `predicted_price`, `actual_price`. There is no `forecast_run_id`, `generated_at`, volume, residual, error, MAE, MSE, RMSE, MAPE, weight, model name, or model version.
  - A case exists only for an exact historical pair: the target instant `T` and the observed lag instant `T - timedelta(hours=24)`. Near timestamps, tolerance windows, interpolation, resampling, forward or backward fill, rolling statistics, weekly lag, local calendar day, previous business day, same weekday, and market-session or interval inference are not used. Canonical timestamp equality is the only pairing rule, and no Armenian timezone or trading-session assumption is encoded.
  - Candidate targets are derived from historical observations, so a candidate whose exact lag is absent is skipped rather than raising. The first historical day therefore yields no case. This intentionally differs from Chunk 170 live inference, where a requested target without a unique exact lag fails closed.
  - Output is sorted chronologically by `target_timestamp`; caller input order does not determine output order, and reversed or shuffled valid history produces value-equivalent chronological cases.
  - Duplicate historical timestamps fail closed as `InvalidRequestError` rather than selecting, averaging, or deduplicating a winner — including when the duplicate instant would not otherwise become an evaluation target. Mixed market identity and mixed currency likewise fail closed. Messages are sanitized and name no market, currency, or price value.
  - Canonical `EnergyPrice` values are copied unchanged into `predicted_price` and `actual_price`: no subtraction, residual, percentage change, float conversion, rounding, clamping, `abs()`, sign forcing, currency conversion, FX, volume weighting, or `volume_mwh` inspection. Negative canonical prices remain valid on both sides.
  - The builder does not import `PreviousDayPersistenceDAMPriceForecastModel`, `DAMPriceForecastModelRequest`, `DAMPriceForecastModelPort`, or `DAMPriceForecastAgent`, invokes no live inference, and fabricates no forecast identity.
  - No metric or generic framework is introduced: there is no `ml/common`, generic `BacktestCase`, `Backtester`, `Dataset`, metric port, registry, or model catalog. Scoring these cases is deferred to a later architect-selected chunk.
  - The builder remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct it, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** Offline historical evaluation of the DAM previous-day persistence baseline is now expressible over already-canonical price history without fabricated inference identity, and without committing to a scoring rule. Historical backtest cases are evaluation artifacts only and are not production forecasts. DAM Price still has no metric or evaluator, trained price model, feature pipeline, LightGBM/XGBoost adapter, champion selection, serialization, or runtime wiring. DAM Price production forecasting and Phase 3 remain incomplete.

---

## ADR-182 — First DAM price persistence metric is currency-preserving MAE per MWh

- **Status:** Accepted for the implemented local Chunk 172 state.
- **Context:** ADR-180 published the exact `T - 24h` live persistence baseline, and ADR-181 published exact-pair historical backtest cases. Evaluation cases exist but nothing scores them, and the first metric should be the simplest defensible one so that baseline quality is not conflated with scoring complexity. A metric that silently accepted mixed currencies, mixed markets, or malformed chronology would produce a number that looks meaningful while averaging incommensurable or mis-ordered data. Currency-preserving arithmetic matters because canonical `EnergyPrice` carries its own `CurrencyCode` and `FiniteDecimal` amount, and converting to `float` or to another currency would discard exactly the guarantees the canonical contract provides. ADR-144 established the same consumer-side reasoning for Consumer Load.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-181 all remain Accepted and are not superseded. ADR-144 and later Consumer Load evaluation chunks remain accepted precedents and are not rewritten.
  - ML owns frozen/slots `PreviousDayPersistenceMAEResult` and synchronous keyword-only `evaluate_previous_day_persistence_mae(*, cases: tuple[PreviousDayPersistenceBacktestCase, ...]) -> PreviousDayPersistenceMAEResult` in `energy_trading.ml.dam_price.previous_day_persistence_evaluation`. There is no class-based evaluator, Protocol, generic metric interface, registry, factory, or service locator.
  - The result has exactly three fields: `case_count: int`, `currency: CurrencyCode`, and `mae_amount_per_mwh: FiniteDecimal`. There is no `market_id`, residual tuple, MSE, RMSE, MAPE, SMAPE, R², bias, median or maximum error, percentage error, directional accuracy, standard deviation, model or provider metadata, or total currency amount.
  - The metric is exactly mean absolute error over `EnergyPrice.amount_per_mwh`: for each case, `abs(predicted_price.amount_per_mwh - actual_price.amount_per_mwh)`, summed and divided by `case_count`. Arithmetic stays in canonical `Decimal`; there is no `float` conversion, rounding, quantizing, clamping, or weighting.
  - `abs` is used only for the error difference required by MAE. It never mutates or normalises a price input. Canonical prices may be negative, and negative predicted or actual prices are scored with ordinary absolute differences rather than being rejected or clamped.
  - The evaluator scores already-built cases only. It does not consume raw `MarketPriceRecord` history, rebuild historical pairs, calculate forecasts from timestamps, or call the Chunk 170 live adapter. It imports `PreviousDayPersistenceBacktestCase` but never `build_previous_day_persistence_backtest_cases`, `PreviousDayPersistenceDAMPriceForecastModel`, `DAMPriceForecastModelRequest`, `DAMPriceForecastModelPort`, or `DAMPriceForecastAgent`.
  - An empty case tuple is undefined and fails closed as `InvalidRequestError`. No zero, NaN, infinity, or optional sentinel result is returned.
  - The cohort must belong to exactly one market. Mixed markets fail closed rather than being grouped, averaged, dropped, or split into several results. The result deliberately carries no `market_id`.
  - Currency must be coherent both within each case (predicted and actual share one currency) and across the cohort (one shared currency, which becomes `result.currency`). Mixed currency fails closed; there is no FX conversion, normalisation, dominant-currency choice, or case skipping.
  - Target timestamps must be strictly increasing and unique in supplied order. Duplicate and out-of-order timestamps fail closed. The evaluator never sorts, deduplicates, groups, truncates, or skips cases, so ownership stays clear: Chunk 171 builds a chronological cohort and Chunk 172 scores exactly what it is given.
  - All failure messages are sanitized and name no market, currency, or price value.
  - No generic metrics framework is introduced: there is no `ml/common`, generic `Metric`, `Evaluator`, `Scorer`, metric port, or currency metric abstraction.
  - The evaluator remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the evaluator or its result, and `WorkflowState` remains the seven-field snapshot.
  - This is evaluation machinery. It is not evidence that the baseline performs well, not a market-behaviour claim, and not a champion-selection decision.
- **Consequences:** The DAM previous-day persistence baseline now has one deterministic, currency-preserving, reproducible score over an already-built coherent cohort. DAM Price still has no engineered price features, no train/evaluation splitter for price features, no trained price model, no LightGBM/XGBoost adapter, no model comparison, no champion selection, no serialization, and no production runtime wiring. DAM Price production forecasting and Phase 3 remain incomplete.

---

## ADR-183 — First DAM price supervised feature is exact 24-hour price lag

- **Status:** Accepted for the implemented local Chunk 173 state.
- **Context:** Chunks 170–172 established the DAM previous-day persistence inference adapter, its historical backtest cases, and its MAE evaluator. A trained model, if pursued, needs a supervised feature representation, and that representation must not be built on top of the persistence artifacts: reusing them would couple an independent model family to a specific baseline and would require fabricating forecast identity that historical observations do not have. Reusing the Chunk 171 case contract would also conflate an evaluation cohort with a training row. The first feature must be deliberately minimal so that any later model's behaviour is attributable, and it must preserve the canonical currency-qualified price representation rather than discarding currency or converting to `float`. ADR-146 established the analogous Consumer Load reasoning.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-182 all remain Accepted and are not superseded. ADR-146 remains the accepted Consumer Load feature-row precedent and is not rewritten.
  - ML owns frozen/slots `DAMPriceLag24hFeatureRow` and synchronous keyword-only `build_dam_price_lag_24h_feature_rows(*, history: tuple[MarketPriceRecord, ...]) -> tuple[DAMPriceLag24hFeatureRow, ...]` in `energy_trading.ml.dam_price.lag_24h_features`. There is no class-based feature builder, Protocol, feature factory, registry, or service locator.
  - A row has exactly five fields: `market_id`, `currency`, `target_timestamp`, `lag_24h_amount_per_mwh`, and `target_amount_per_mwh`. There are no defaults.
  - The only numerical feature is the exact 24-hour price lag: `lag_24h_amount_per_mwh` is the canonical `EnergyPrice.amount_per_mwh` observed at exactly `T - timedelta(hours=24)`. The supervised label is `target_amount_per_mwh`, the canonical amount observed at `T`.
  - The builder consumes canonical `MarketPriceRecord` history directly. It does not import or call the Chunk 170 live persistence adapter, the Chunk 171 backtest-case builder or case contract, or the Chunk 172 MAE evaluator, and it does not produce `PriceForecastPoint`, `DAMPriceForecastModelRequest`, `forecast_run_id`, or `generated_at`. A row is an offline supervised artifact, not a forecast.
  - Candidate targets are derived from historical observations, so a target whose exact lag is absent is omitted rather than raising. Near timestamps, tolerance windows, interpolation, resampling, forward or backward fill, weekly lag, local-calendar previous day, previous trading day, nearest earlier observation, same weekday, and market-session predecessor are not used. Canonical UTC timestamp equality is the only pairing rule, and no Armenian-specific timezone or session assumption is encoded.
  - Output rows are sorted chronologically by `target_timestamp`; input order does not determine output order, and shuffled or reversed equivalent history produces value-equivalent rows. Caller history is never mutated.
  - Duplicate historical timestamps fail closed as `InvalidRequestError` rather than selecting, averaging, or deduplicating a winner, including when the duplicate would not otherwise form a row. Mixed market identity and mixed currency likewise fail closed, and messages name no market or currency value. The single shared currency is copied into every row.
  - Canonical `FiniteDecimal` amounts are copied unchanged: no `float` conversion, rounding, quantization, normalization, standardization, scaling, clipping, `abs`, or other transformation. Negative prices remain valid on both the feature and label side.
  - `volume_mwh` is ignored. There is no volume feature, lagged volume, VWAP, revenue, liquidity, or volume-price interaction; those remain separate later decisions.
  - No generic feature framework is introduced: there is no `ml/common`, `Feature`, `FeatureVector`, `FeatureSet`, `FeatureRegistry`, `FeaturePipeline`, generic `TrainingRow`, or generic dataset object.
  - No dataset split, model fit, prediction, trained-model evaluation, metric, or persistence-versus-model comparison is implemented in this chunk.
  - The builder remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the row or builder, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** DAM Price now has the first supervised exact 24-hour price-lag feature representation, built independently of the persistence artifacts so a future model family can be evaluated on its own terms. DAM Price still has no chronological feature split, no fitted model, no prediction artifact, no trained-model MAE, no model comparison, no LightGBM/XGBoost adapter, no champion selection, no serialization, and no production runtime wiring. DAM Price trained forecasting and Phase 3 remain incomplete.

---

## ADR-184 — DAM price feature rows split at an explicit UTC cutoff

- **Status:** Accepted for the implemented local Chunk 174 state.
- **Context:** ADR-183 published chronological exact `T - 24h` supervised DAM Price feature rows. A future trained model needs leakage-safe training and evaluation separation, and that separation must not be chosen by a ratio, a shuffle, or any statistic computed from the data itself, because each of those either leaks future information into training or makes the boundary depend on the dataset it is meant to evaluate against. Deriving the boundary inside the splitter would also hide an experimental choice that a reviewer should be able to read directly from the caller. Rebuilding features at split time would duplicate Chunk 173 ownership. ADR-147 established the same consumer-side reasoning for Consumer Load.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-183 all remain Accepted and are not superseded. ADR-147 remains the accepted Consumer Load split precedent and is not rewritten.
  - ML owns frozen/slots `DAMPriceChronologicalFeatureSplit` and synchronous keyword-only `split_dam_price_feature_rows_chronologically(*, rows: tuple[DAMPriceLag24hFeatureRow, ...], cutoff: UtcDateTime) -> DAMPriceChronologicalFeatureSplit` in `energy_trading.ml.dam_price.chronological_feature_split`. There is no class-based splitter, Protocol, generic dataset abstraction, registry, factory, or service locator.
  - The result has exactly two fields: `training_rows` and `evaluation_rows`. There are no defaults and no stored cutoff, ratio, row counts, percentages, or model metadata.
  - The cutoff is an explicit caller-supplied canonical `UtcDateTime`. It is never derived from a ratio, percentage, row count, timestamp statistic, `datetime.now`, a clock port, a workflow or market date, or a random seed, and no default cutoff exists. The splitter only compares against it and never rebinds it.
  - Training is exactly `row.target_timestamp < cutoff`. Evaluation is exactly `row.target_timestamp >= cutoff`. A row whose timestamp equals the cutoff belongs to evaluation, never training.
  - Supplied rows must already be strictly chronological: each adjacent pair must satisfy `rows[i].target_timestamp < rows[i + 1].target_timestamp`. Duplicate and decreasing timestamps fail closed. The splitter never sorts, reverses, deduplicates, groups, or otherwise repairs malformed input, and original row order is preserved inside both partitions.
  - Empty input fails closed. Both partitions must be non-empty, so an all-training or all-evaluation cohort fails closed with a sanitized message rather than silently returning an empty partition.
  - All rows must share exactly one `market_id` and exactly one `currency`. Mixed markets and mixed currencies fail closed rather than being grouped, dropped, converted, or split into several cohorts, and messages name no market or currency value.
  - Only `target_timestamp`, `market_id`, and `currency` are inspected. `lag_24h_amount_per_mwh` and `target_amount_per_mwh` are opaque: there is no normalization, standardization, scaling, rounding, clamping, recalculation, or value comparison, and negative prices require no special handling.
  - Existing row objects are placed into the partitions unchanged. No `DAMPriceLag24hFeatureRow` is reconstructed, cloned, or mutated inside the splitter.
  - The splitter consumes already-built feature rows only. It does not import or call `build_dam_price_lag_24h_feature_rows`, does not consume `MarketPriceRecord`, and does not import or call the Chunk 170 live adapter, the Chunk 171 backtest builder, or the Chunk 172 MAE evaluator.
  - No ratio-based, shuffled, randomized, seeded, or sklearn split tooling is used, and no cross-validation framework is introduced.
  - The splitter remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the split type or splitter, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** DAM Price feature rows can now be separated into leakage-safe training and evaluation cohorts at a boundary the caller states explicitly and a reviewer can read directly. DAM Price still has no fitted model, no regression parameters, no prediction artifact, no trained-model metric, no model comparison, no LightGBM/XGBoost adapter, no champion selection, no serialization, and no production runtime wiring. DAM Price trained forecasting and Phase 3 remain incomplete.

---

## ADR-185 — First learned DAM price artifact is one-feature Decimal OLS fit

- **Status:** Accepted for the implemented local Chunk 175 state.
- **Context:** ADR-183 published chronological exact `T - 24h` supervised DAM Price feature rows, and ADR-184 published explicit-cutoff chronological separation into training and evaluation cohorts. A first learned artifact is now possible, and it should be the least surprising estimator available so that later comparisons with the persistence baseline are attributable to the model rather than to feature engineering or hyperparameter choices. Fitting must stay in canonical `Decimal`, because the canonical price contract is currency-qualified `FiniteDecimal` and converting to `float` would discard the arithmetic guarantees the platform relies on elsewhere. The fitter must consume the caller's chosen training rows rather than the split object, so split policy and estimation policy stay independently reviewable and the fitter cannot silently re-derive the boundary.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-184 all remain Accepted and are not superseded.
  - ML owns frozen/slots `DAMPriceLag24hLinearRegressionFit` and synchronous keyword-only `fit_dam_price_lag_24h_linear_regression(*, training_rows: tuple[DAMPriceLag24hFeatureRow, ...]) -> DAMPriceLag24hLinearRegressionFit` in `energy_trading.ml.dam_price.lag_24h_linear_regression`. There is no class-based trainer, Protocol, generic estimator interface, regression registry, model factory, or service locator.
  - The result has exactly two fields: `slope: FiniteDecimal` and `intercept_amount_per_mwh: FiniteDecimal`. There are no defaults and no market ID, currency, row count, metric, model metadata, timestamp, or provider/version fields. The intercept is an ML parameter on a currency-qualified price scale, not a canonical market-price observation, so it is not wrapped as `EnergyPrice`.
  - The estimator is ordinary least squares with one feature and one intercept: `x_i = lag_24h_amount_per_mwh`, `y_i = target_amount_per_mwh`, `slope = numerator / denominator`, and `intercept_amount_per_mwh = y_mean - slope * x_mean`, where the numerator is the summed cross-deviation and the denominator is the summed squared x-deviation around the means.
  - All arithmetic stays in canonical `Decimal`. There is no float conversion, rounding, quantization, scaling, standardization, normalization, regularization, or shrinkage, and no NumPy, pandas, scipy, sklearn, statsmodels, LightGBM, or XGBoost usage.
  - At least two training rows are required; empty and single-row cohorts fail closed rather than producing a sentinel fit. Identical feature values make the denominator zero, so a zero-variance cohort fails closed rather than returning a zero slope, NaN, a default, or an epsilon-perturbed fit. Partially repeated feature values remain valid whenever overall variance is non-zero.
  - Slope and intercept are signed. Negative slopes, negative intercepts, and zero values are all valid and are never clamped.
  - All rows must share exactly one `market_id` and exactly one `currency`. Mixed markets and mixed currencies fail closed rather than being grouped, dropped, converted, or fitted separately, and messages name no market or currency value. The fit result itself carries neither identity.
  - Training rows must already be strictly chronological by `target_timestamp`. Duplicate and decreasing timestamps fail closed. The fitter never sorts, deduplicates, reverses, or repairs input, and row position is never used as a numerical feature, so there is no recency weighting.
  - Feature and target values must be finite. A non-finite value fails closed, and computed parameters are checked for finiteness with the Decimal-native predicate before being returned. Decimal arithmetic signals raised while accumulating or dividing are translated into the same sanitized `InvalidRequestError` family rather than leaking a raw `DecimalException` or a non-finite parameter; only `DecimalException` is translated, so no broad exception handling is introduced.
  - Only `lag_24h_amount_per_mwh` participates as the feature and only `target_amount_per_mwh` as the target. There is no timestamp encoding, hour, weekday, `T - 168h` lag, volume, weather, hydro, generation, news, rolling statistic, price difference, or percentage change.
  - The fitter does not import or call `DAMPriceChronologicalFeatureSplit` or `split_dam_price_feature_rows_chronologically`, and it does not import or call the Chunk 170 live adapter, the Chunk 171 backtest builder, the Chunk 172 MAE evaluator, or the Chunk 173 feature builder. It consumes supplied training rows directly.
  - No prediction, no metric, no persistence comparison, and no model selection is implemented. The fitted parameters are not yet applied to anything.
  - The fitter remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the fitter or its result, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** DAM Price now has its first learned numerical artifact: a reproducible, currency-scale-preserving OLS parameter pair estimated purely from supplied training rows. DAM Price still has no evaluation prediction, no trained-model MAE, no persistence-versus-trained comparison, no live OLS adapter, no richer price features, no LightGBM/XGBoost adapter, no champion selection, no serialization, and no production runtime wiring. DAM Price trained forecasting and Phase 3 remain incomplete.

---

## ADR-186 — DAM Price lag-24h OLS prediction is an offline evaluation artifact, not live inference

- **Status:** Accepted for the implemented local Chunk 176 state.
- **Context:** ADR-185 published the first learned DAM Price artifact as one-feature Decimal OLS parameters, and deliberately stopped at estimation. A fitted parameter pair is not evidence about the model's behaviour until it is applied to data the fit never saw, so the smallest justified next transformation is to apply those parameters to already-built evaluation rows and emit an offline experimental prediction. That artifact must stay clearly separated from live inference: canonical `PriceForecastPoint` requires calendar and forecast-run identity that historical evaluation observations do not have, and fabricating that identity would misrepresent an experiment as a forecast. The artifact must also keep the currency-qualified Decimal semantics the platform relies on elsewhere, because converting to `float` or converting currency would discard the arithmetic guarantees that make the offline comparison meaningful later. ADR-138 established the analogous Consumer Load reasoning, but DAM Price additionally carries currency and admits negative prices.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-185 all remain Accepted and are not superseded. ADR-138 remains the accepted Consumer Load prediction precedent and is not rewritten; DAM Price numerical types are not copied from it.
  - ML owns frozen/slots `DAMPriceLag24hLinearRegressionPrediction` and synchronous keyword-only `predict_dam_price_lag_24h_linear_regression(*, fit: DAMPriceLag24hLinearRegressionFit, evaluation_rows: tuple[DAMPriceLag24hFeatureRow, ...]) -> tuple[DAMPriceLag24hLinearRegressionPrediction, ...]` in `energy_trading.ml.dam_price.lag_24h_linear_regression_prediction`. There is no class-based predictor, Protocol, generic estimator interface, model factory, registry, or service locator.
  - The result has exactly five required fields and no defaults: `market_id: EntityId`, `currency: CurrencyCode`, `target_timestamp: UtcDateTime`, `predicted_amount_per_mwh: FiniteDecimal`, and `actual_amount_per_mwh: FiniteDecimal`. There is no `forecast_run_id`, `generated_at`, model name or version, provider, residual or error, metric, row index, confidence interval, metadata bag, feature vector, or prediction timestamp.
  - Inputs are exactly an already-constructed Chunk 175 fit and already-built Chunk 173 evaluation rows. The predictor does not fit, split, rebuild history, call the feature builder, call the splitter, consume `DAMPriceChronologicalFeatureSplit`, or consume `MarketPriceRecord`.
  - The numerical prediction is exactly `predicted_amount_per_mwh = fit.slope * row.lag_24h_amount_per_mwh + fit.intercept_amount_per_mwh`. All arithmetic stays in canonical `Decimal`: no float conversion, rounding, quantization, scaling, standardization, normalization, or regularization, and no NumPy, pandas, scipy, sklearn, statsmodels, LightGBM, or XGBoost usage.
  - The prediction is an ML evaluation value on a currency-qualified price scale, not a canonical market-price observation. It is not wrapped as `EnergyPrice`, is not a `PriceForecastPoint`, and is not a forecast-run result.
  - `market_id`, `currency`, `target_timestamp`, and the actual target amount from `row.target_amount_per_mwh` are copied unchanged into each prediction. Input evaluation-row order is preserved exactly, and no value is derived from a timestamp, calendar position, or row index.
  - Negative finite predictions are valid and are never clamped, floored, or replaced by zero. Negative lag features, negative actual prices, negative fitted slopes, and negative fitted intercepts all remain valid. Zero predictions are valid.
  - Currency is carried as identity and semantic context only: the arithmetic never inspects it, there is no FX or exchange-rate conversion, no base-currency normalization, and no unit conversion. Equivalent numerical cohorts in different valid currencies produce equivalent numeric predictions.
  - Empty evaluation input fails closed rather than returning an empty tuple. All rows must share exactly one `market_id` and exactly one `currency`; mixed markets and mixed currencies fail closed rather than being grouped, converted, or split, and messages name no market or currency value. Evaluation rows must already be strictly chronological; duplicate and decreasing timestamps fail closed, and the predictor never sorts, deduplicates, reverses, or repairs input.
  - Fitted parameters and row feature/target values must be finite. Non-finite fitted parameters and defensively forged non-finite row values fail closed, and each computed prediction is checked with the Decimal-native `.is_finite()` predicate before being returned. Decimal arithmetic signals raised while multiplying or adding are translated into the same sanitized `InvalidRequestError` family with causal chaining rather than leaking a raw `DecimalException` or a non-finite value; only `DecimalException` is translated, so no broad exception handling is introduced.
  - No metric is calculated, no persistence-versus-trained comparison is implemented, and no model selection, champion, winner, or improvement logic exists. A successful prediction does not prove the model is empirically superior to the previous-day persistence baseline.
  - The predictor remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the predictor or its prediction artifact, the Chunk 170–175 modules remain unaware of it, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** DAM Price now has an offline trained-model prediction artifact that applies the Chunk 175 Decimal OLS parameters to evaluation rows while preserving currency identity, signed prices, and evaluation-row order. Trained-model MAE is still absent and is not authorized by this chunk, and neither is persistence-versus-trained comparison, a live DAM OLS adapter, richer price features, LightGBM/XGBoost, champion selection, serialization, or production runtime wiring. DAM Price trained forecasting and Phase 3 remain incomplete.

---

## ADR-187 — DAM trained lag-24h OLS evaluation uses currency-preserving MAE

- **Status:** Accepted for the implemented local Chunk 177 state.
- **Context:** ADR-185 published the first learned DAM Price artifact as one-feature Decimal OLS parameters, and ADR-186 applied them to already-built evaluation rows without scoring the result. A prediction artifact is not evidence until it is scored, so the smallest justified next transformation is to score those already-produced Chunk 176 predictions with one deterministic metric. The DAM persistence baseline already has a currency-preserving MAE evaluator (ADR-182), and the trained-model path should use the same metric semantics so that a later persistence-versus-trained comparison is attributable to the model rather than to a difference in scoring rules. DAM prices are currency-qualified and may be negative, so scoring must preserve canonical `Decimal` arithmetic, keep the cohort's currency, and never degrade to `float`. ADR-144 and ADR-146 established the analogous Consumer Load reasoning, but Consumer Load MAE is expressed in MW and does not carry currency, so DAM Price follows the Chunk 172 persistence evaluator as the primary semantic precedent.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-186 all remain Accepted and are not superseded. ADR-186 remains the accepted DAM prediction precedent and is not rewritten. ADR-182 remains the accepted DAM persistence MAE precedent and is not rewritten.
  - ML owns frozen/slots `DAMPriceLag24hLinearRegressionMAEResult` and synchronous keyword-only `evaluate_dam_price_lag_24h_linear_regression_mae(*, predictions: tuple[DAMPriceLag24hLinearRegressionPrediction, ...]) -> DAMPriceLag24hLinearRegressionMAEResult` in `energy_trading.ml.dam_price.lag_24h_linear_regression_evaluation`. There is no class-based evaluator, Protocol, generic metric interface, registry, factory, or service locator.
  - The result has exactly three required fields and no defaults: `case_count: int`, `currency: CurrencyCode`, and `mae_amount_per_mwh: FiniteDecimal`. There is no `market_id`, MSE, RMSE, MAPE, SMAPE, R², bias, median or maximum error, percentage error, directional accuracy, standard deviation, residual tuple, model name or version, provider, timestamp, forecast identity, metadata bag, or sample weights. The shape deliberately parallels `PreviousDayPersistenceMAEResult`.
  - The metric is exactly mean absolute error over supplied prediction artifacts: for each prediction, `abs(predicted_amount_per_mwh - actual_amount_per_mwh)`, summed and divided by `case_count`. `case_count` equals exactly the number of supplied prediction artifacts, and every supplied prediction participates in the denominator, including zero-error predictions.
  - Inputs are exactly already-produced Chunk 176 prediction artifacts. The evaluator does not import or call `predict_dam_price_lag_24h_linear_regression`, does not accept the Chunk 175 fit, does not accept Chunk 173 feature rows, does not accept a Chunk 174 split, does not reconstruct predictions, and does not consume raw `MarketPriceRecord` history.
  - All arithmetic stays in canonical `Decimal`: no `float` conversion, rounding, quantization, clamping, clipping, normalization, standardization, scaling, or weighting, and no NumPy, pandas, scipy, sklearn, statsmodels, LightGBM, or XGBoost usage.
  - `abs` is used only for the error difference required by MAE. It never mutates or sanitizes a price input. Negative DAM prices are valid, so positive-predicted with negative-actual, negative-predicted with positive-actual, both-negative, and zero values are all scored with ordinary absolute differences rather than being rejected or clamped.
  - The cohort's existing `CurrencyCode` is returned unchanged as `result.currency`. Currency is identity only and never enters the arithmetic. There is no FX conversion, no base-currency normalization, no dominant-currency choice, and no case skipping.
  - The cohort must belong to exactly one `market_id`. Mixed markets fail closed rather than being grouped, averaged, dropped, or split into several results. The result deliberately carries no `market_id`, and messages name no market value.
  - All predictions must carry exactly one currency. Mixed currency fails closed, and messages name no currency value.
  - Target timestamps must be strictly increasing and unique in supplied order. Duplicate and out-of-order timestamps fail closed. The evaluator never sorts, deduplicates, groups, truncates, or skips predictions, so ownership stays clear: Chunk 176 builds a chronological prediction cohort and Chunk 177 scores exactly what it is given.
  - An empty prediction tuple is undefined and fails closed as `InvalidRequestError`. No zero, NaN, infinity, or optional sentinel result is returned.
  - Defensively forged or malformed prediction artifacts with non-finite `predicted_amount_per_mwh` or `actual_amount_per_mwh` fail closed. Finiteness is checked with the Decimal-native `.is_finite()` predicate, and the computed MAE is checked for finiteness before being returned.
  - Decimal arithmetic signals raised while subtracting, accumulating, or dividing are translated into the same sanitized `InvalidRequestError` family with causal chaining rather than leaking a raw `DecimalException` or a non-finite MAE; only `DecimalException` is translated, so no broad exception handling is introduced. Messages leak no raw prices, market IDs, currency codes, timestamps, or exception text.
  - No generic metrics framework is introduced: there is no `ml/common`, generic `Metric`, `Evaluator`, `Scorer`, metric port, or currency metric abstraction.
  - No other metric is calculated and no persistence-versus-trained comparison exists. There is no champion, winner, improvement, or model-selection logic. A successful score does not prove the trained model is empirically superior to the previous-day persistence baseline.
  - The evaluator remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the evaluator or its result, the Chunk 169–176 modules remain unaware of it, and `WorkflowState` remains the seven-field snapshot.
  - This is evaluation machinery only. It is not evidence that the trained model performs well, not a market-behaviour claim, and not production model selection.
- **Consequences:** The DAM trained lag-24h OLS path now has one deterministic, currency-preserving, reproducible score over an already-built coherent prediction cohort. Persistence-versus-trained comparison is still absent and remains unauthorized by this chunk, and so are RMSE/MSE/MAPE, richer DAM price features, a `T - 168h` path, LightGBM/XGBoost, a live trained-model DAM adapter, serialization, and production runtime wiring. DAM Price still has no selected model, and trained forecasting and Phase 3 remain incomplete.

---

## ADR-188 — DAM persistence-versus-trained OLS MAE comparison requires aligned price artifacts

- **Status:** Accepted for the implemented local Chunk 178 state.
- **Context:** ADR-182 published DAM previous-day persistence MAE over Chunk 171 backtest cases, and ADR-187 published DAM trained lag-24h OLS MAE over Chunk 176 prediction artifacts. Comparing those two aggregate MAE result objects alone does not prove they were scored over the same market, the same currency, the same target timestamps, the same actual price observations, or the same number of cases; an aggregate shortcut could therefore report a difference produced entirely by incoherent cohorts. Recalculating MAE inside the comparison would duplicate published transformation ownership, and deriving a winner, percentage improvement, or acceptance threshold would invent model-selection policy this repository does not own. ADR-150 established the same Consumer Load reasoning, but DAM Price additionally carries currency and admits negative prices.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-187 all remain Accepted and are not superseded. ADR-150 remains the accepted Consumer Load comparison precedent and is not rewritten.
  - ML owns frozen/slots `DAMPricePersistenceVsTrainedOLSMAEComparison` and synchronous keyword-only `compare_dam_price_persistence_vs_trained_ols_mae(*, persistence_cases: tuple[PreviousDayPersistenceBacktestCase, ...], trained_predictions: tuple[DAMPriceLag24hLinearRegressionPrediction, ...]) -> DAMPricePersistenceVsTrainedOLSMAEComparison` in `energy_trading.ml.dam_price.persistence_vs_trained_ols_comparison`. There is no class-based comparator, Protocol, generic comparison interface, registry, factory, or service locator.
  - The result has exactly four required fields and no defaults: `case_count: int`, `currency: CurrencyCode`, `persistence_mae_amount_per_mwh: FiniteDecimal`, and `trained_ols_mae_amount_per_mwh: FiniteDecimal`. Currency is required because both MAE values are currency-denominated amounts per MWh. There is no `market_id`, winner, champion, preferred model, boolean comparison, percentage or absolute improvement, ratio, threshold, status, confidence, RMSE/MSE/MAPE/SMAPE/R², residual, model or provider metadata, or forecast identity.
  - Inputs are exactly already-produced Chunk 171 `PreviousDayPersistenceBacktestCase` values and already-produced Chunk 176 `DAMPriceLag24hLinearRegressionPrediction` values. The comparison does not accept raw `MarketPriceRecord` history, feature rows, a chronological split, an OLS fit, either aggregate MAE result object, application forecast DTOs, or live model requests, and it does not call the backtest builder, feature builder, splitter, fitter, or predictor function.
  - Fair comparison requires non-empty cohorts with equal cardinality; the comparison never truncates and never compares only the shorter cohort.
  - Both sides must belong to exactly one market, and the persistence market must equal the trained market. Mixed markets and cross-cohort market mismatch fail closed rather than being grouped, split, or dropped, and messages name no market value. The result carries no `market_id`.
  - Persistence currency must be coherent within each case (`predicted_price.currency == actual_price.currency`) and across the cohort, trained predictions must share one currency, and the persistence currency must equal the trained currency. All currency failure families fail closed with no FX conversion, no base-currency normalization, and no currency code in the message.
  - Each side must already be strictly increasing by `target_timestamp`. Duplicate and out-of-order timestamps fail closed independently per side. The comparison never sorts, reverses, deduplicates, or otherwise repairs either cohort.
  - Positions must align: for every index, `persistence_cases[i].target_timestamp == trained_predictions[i].target_timestamp`, and the canonical actual amount must be exactly equal (`persistence_cases[i].actual_price.amount_per_mwh == trained_predictions[i].actual_amount_per_mwh`). Timestamp sets are never intersected, timestamps are never looked up or re-paired, no dictionary realignment is built, no tolerance is applied, and no offset is tolerated. Negative and zero actual DAM prices remain valid, and the mismatch message exposes no numeric price or index.
  - Predicted values are intentionally allowed to differ, because permitting different predictions while holding the cohort and actual observations constant is the entire purpose of the comparison. Negative persistence predictions and negative trained predictions are both valid.
  - Alignment is proven with an equal-length check plus an explicit positional index loop. `zip` is deliberately not used, so there is no shortest-cohort truncation semantic and no opportunity to silently pair mismatched positions.
  - Only after alignment succeeds is scoring delegated to the published `evaluate_previous_day_persistence_mae(cases=persistence_cases)` and `evaluate_dam_price_lag_24h_linear_regression_mae(predictions=trained_predictions)`. Chunk 178 does not reimplement MAE: there is no `abs(predicted - actual)` metric calculation, no absolute-error accumulation, and no division by case count. The result is constructed from the aligned cohort count, the aligned shared currency, and the two published evaluator outputs.
  - Only exact canonical `Decimal` equality checks required for alignment are performed. There is no float conversion, rounding, quantization, clamping, clipping, scaling, normalization, sign forcing, FX, revenue, P&L, or volume weighting.
  - Published evaluator exceptions propagate unchanged; the comparison does not catch them. All failure families raise existing `InvalidRequestError` with centralized sanitized message constants and no interpolation of market ID, currency code, timestamp, price, index, or exception text. No new exception hierarchy and no broad exception handling are introduced.
  - No generic comparison framework is introduced: there is no `ml/common`, generic `Comparator`, `Metric`, `Evaluator`, `Ranking`, or champion/selector abstraction.
  - No winner, champion, preferred model, ranking, acceptance threshold, or percentage improvement is computed. The two metric values are reported side by side only.
  - The comparison remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the comparison or its result, the Chunk 169–177 modules remain unaware of it, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** DAM persistence MAE and DAM trained OLS MAE can now be reported side by side, but only after market, currency, chronology, target-timestamp, and actual-price alignment have been proven over the underlying artifacts. This permits fair side-by-side evidence only: it is not a production-model choice, not a champion or winner declaration, and not empirical proof that either model performs better on Armenian market data. Production-model selection, percentage-improvement thresholds, RMSE/MSE/MAPE, richer DAM price features, a `T - 168h` DAM path, LightGBM/XGBoost, a live trained-model DAM adapter, serialization, and production runtime wiring all remain absent and unauthorized. DAM Price trained forecasting and Phase 3 remain incomplete.
---

## ADR-189 — DAM weekly lag is a separate exact T-168h feature experiment

- **Status:** Accepted for the implemented local Chunk 179 state.
- **Context:** ADR-183 published the first supervised DAM Price representation as chronological exact `T - 24h` rows built directly from canonical `MarketPriceRecord` history, and ADR-184 through ADR-188 then established the split, fit, prediction, MAE, and aligned-comparison path over that one-feature experiment. A richer supervised representation is now the smallest useful next experiment, but widening the published Chunk 173 row or routing richer rows through the published Chunk 173 builder would rewrite a published experiment contract and would silently change the meaning of already-recorded results. Reusing the Chunk 171 persistence artifacts or the Chunk 178 comparison would couple feature construction to evaluation machinery it does not own. A weekly lag is also a semantic trap: "last week" could be read as the same weekday, a calendar week, the previous trading week, or a market-session predecessor, none of which are defined by canonical observation history.
- **Decision:**
  - ADR-037, ADR-120, ADR-128 through ADR-188 all remain Accepted and are not superseded. ADR-183 remains the accepted one-feature DAM Price feature precedent and is not rewritten or widened. ADR-151 remains the accepted Consumer Load two-lag precedent.
  - ML owns frozen/slots `DAMPriceLag24h168hFeatureRow` and synchronous keyword-only `build_dam_price_lag_24h_168h_feature_rows(*, history: tuple[MarketPriceRecord, ...]) -> tuple[DAMPriceLag24h168hFeatureRow, ...]` in `energy_trading.ml.dam_price.lag_24h_168h_features`. There is no class-based feature builder, Protocol, generic feature interface, registry, factory, or service locator.
  - The row has exactly six required fields and no defaults: `market_id: EntityId`, `currency: CurrencyCode`, `target_timestamp: UtcDateTime`, `lag_24h_amount_per_mwh: FiniteDecimal`, `lag_168h_amount_per_mwh: FiniteDecimal`, and `target_amount_per_mwh: FiniteDecimal`. There is no volume, price difference, percentage change, return, spread, rolling or volatility statistic, calendar or time-of-day encoding, weather/hydro/generation/news field, market-session field, forecast identity, generated timestamp, model or provider metadata, metric, or feature vector/list/dict.
  - A row exists only for an exact triple: canonical observations must exist at exactly `T`, exactly `T - timedelta(hours=24)`, and exactly `T - timedelta(hours=168)`. The 168-hour lag is exactly 168 elapsed hours, not the same weekday, not a calendar week, not the previous trading week, and not a market-session predecessor.
  - The three amounts are copied unchanged from the exact `T - 24h` record's `price.amount_per_mwh`, the exact `T - 168h` record's `price.amount_per_mwh`, and the exact `T` record's `price.amount_per_mwh`. Market identity and currency come from the target record. No `EnergyPrice` object is constructed for the row amounts.
  - Timestamp matching is exact canonical UTC equality only. Near timestamps, tolerance windows, interpolation, resampling, forward or backward fill, 167-hour or 169-hour substitution, nearest-earlier observation, local-calendar interpretation, Armenian timezone rules, and market-session inference are not used.
  - A candidate target whose exact 24-hour or exact 168-hour observation is absent is omitted, and no partial row is produced. Missing lags are omission, not malformed-input failure. Empty or insufficient history yields an empty tuple rather than raising.
  - Any duplicate historical `timestamp` fails closed as `InvalidRequestError` rather than selecting, averaging, deduplicating, or silently overwriting an entry, including when the duplicate would not otherwise form a feature row.
  - All history records must share exactly one `market_id` and exactly one price currency. Mixed markets and mixed currencies fail closed rather than being grouped, converted, or selected, and messages name no market or currency value. There is no FX conversion and no dominant-currency choice.
  - Output rows are sorted ascending by `target_timestamp`, so input order does not determine output order and reversed or shuffled equivalent history produces value-equivalent output. One deterministic chronological sort is permitted because raw history is the input and the builder owns canonical feature-row output; there is no second sort or repair phase. Caller history and records are never mutated.
  - Canonical `FiniteDecimal` amounts are copied unchanged with no float conversion, rounding, quantization, normalization, standardization, scaling, clamping, clipping, absolute value, sign forcing, difference, percentage change, return, spread, revenue, or P&L calculation. Negative and zero prices are valid on all three amount fields.
  - `volume_mwh` is ignored and is not inspected for feature construction; there is no lagged volume, VWAP, liquidity, or price-volume interaction.
  - The builder consumes canonical `MarketPriceRecord` history only. It does not import or call the Chunk 173 row or builder, the Chunk 174 splitter, the Chunk 175 fitter, the Chunk 176 predictor, the Chunk 177 evaluator, the Chunk 178 comparison, the Chunk 170 live adapter, the Chunk 171 case contract or builder, or the Chunk 172 persistence evaluator. The richer experiment is independent and is not implemented by widening or chaining the published one-feature experiment.
  - No generic feature framework is introduced: there is no `ml/common`, generic `Feature`, `FeatureVector`, `FeatureSet`, `FeatureRegistry`, `FeaturePipeline`, `Dataset`, `TrainingRow`, trainer, or model abstraction.
  - No split, model fit, prediction, metric, or comparison is implemented in this chunk. The builder remains completely unwired: application agents, orchestration, LangGraph, `create_app()`, lifespans, and API composition neither import nor construct the row or builder, the Chunk 169-178 modules remain unaware of it, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** DAM Price now has a richer supervised representation - exact `T - 24h` plus exact `T - 168h` price lags - built independently of the published one-feature experiment and of every evaluation artifact. A richer representation now exists, but no conclusion is made that it is better than the one-feature model. Splitting the richer rows, two-feature fitting, two-feature prediction, two-feature MAE, comparisons involving the two-feature model, richer calendar/weather/hydro/generation/volume features, LightGBM/XGBoost, champion or production-model selection, a live trained DAM adapter, serialization, and production Phase-3 runtime wiring all remain absent and unauthorized. DAM Price trained forecasting and Phase 3 remain incomplete.

## ADR-190 — DAM 24h+168h rows split on a separate chronological contract

- **Status:** Accepted for the implemented local Chunk 180 state.
- **Context:** ADR-189 published the richer DAM Price supervised representation as exact `T` / `T - 24h` / `T - 168h` rows built directly from canonical `MarketPriceRecord` history. Before any two-feature model can be estimated or scored, those rows need a leakage-safe chronological train/evaluation partition. ADR-184 already defines that partition for the one-feature experiment, but its published Chunk 174 result type is annotated over `DAMPriceLag24hFeatureRow`; widening or reusing it would rewrite a published experiment contract. ADR-152 is the accepted Consumer Load precedent for a separate two-lag split.
- **Decision:**
  - ADR-189 remains Accepted and is not superseded. ADR-184 and the published Chunk 174 one-feature splitter remain unchanged; `DAMPriceChronologicalFeatureSplit` is not reused, widened, or imported.
  - ML owns a distinct frozen/slots `DAMPriceLag24h168hChronologicalFeatureSplit` with exactly two required fields and no defaults: `training_rows: tuple[DAMPriceLag24h168hFeatureRow, ...]` and `evaluation_rows: tuple[DAMPriceLag24h168hFeatureRow, ...]`. There is no cutoff, ratio, percentage, count, market, currency, timestamp, model, feature, seed, or diagnostics metadata.
  - ML owns synchronous keyword-only `split_dam_price_lag_24h_168h_feature_rows_chronologically(*, rows: tuple[DAMPriceLag24h168hFeatureRow, ...], cutoff: UtcDateTime) -> DAMPriceLag24h168hChronologicalFeatureSplit` in `energy_trading.ml.dam_price.lag_24h_168h_chronological_feature_split`, with no defaults.
  - The caller supplies an explicit canonical UTC cutoff. Training is exactly `row.target_timestamp < cutoff`; evaluation is exactly `row.target_timestamp >= cutoff`; a row equal to the cutoff belongs to evaluation. The cutoff is never derived from a percentage, row count, ratio, timestamp statistics, a clock, a workflow delivery date, a market date, or a seed.
  - Input must already be strictly increasing by `target_timestamp`. Duplicate and out-of-order timestamps fail closed; rows are never sorted, reversed, deduplicated, reordered, or repaired. Chunk 179 owns chronological construction from raw history; Chunk 180 only consumes already-built rows.
  - All rows must share exactly one `market_id` and exactly one currency; mixed markets and mixed currencies fail closed without grouping, dropping, choosing a dominant identity, or FX conversion, and messages name no market or currency value.
  - Empty input fails closed, and both partitions must be non-empty, so a single row can never produce a valid split. All failures use the existing `InvalidRequestError`.
  - Existing row objects are placed into the result tuples by identity and in input order; no `DAMPriceLag24h168hFeatureRow` is reconstructed, cloned, or replaced, and caller input is never mutated.
  - Only `target_timestamp`, `market_id`, and `currency` are inspected. `lag_24h_amount_per_mwh`, `lag_168h_amount_per_mwh`, and `target_amount_per_mwh` remain opaque: they are not read, compared, normalized, scaled, rounded, quantized, clamped, or converted, and negative prices need no special handling.
  - No random, shuffled, ratio, percentage, stratified, k-fold, cross-validation, `train_test_split`, or `TimeSeriesSplit` partitioning is used, and no generic `Dataset`, `DatasetSplit`, `Splitter`, `FeatureSplit`, `TrainingDataset`, `ValidationDataset`, or `ml/common` abstraction is introduced.
  - Production imports are limited to `dataclasses`, `InvalidRequestError`, `UtcDateTime`, and `DAMPriceLag24h168hFeatureRow`. The splitter does not import `MarketPriceRecord`, `EnergyPrice`, the Chunk 179 builder, the Chunk 173 row or builder, the Chunk 174 split, the Chunk 175-178 fit/prediction/evaluation/comparison modules, Chunk 170-172 persistence artifacts, Consumer Load, application, infrastructure, API, orchestration, LangGraph, FastAPI, or any external ML/data library.
  - No training, prediction, metric, or comparison is implemented. The splitter is completely unwired: application agents, orchestration, LangGraph, API composition, and `create_app()` neither import nor construct it, Chunks 169-179 remain unaware of it, and `WorkflowState` remains the seven-field snapshot.
- **Consequences:** Two-lag DAM rows can now be partitioned leakage-safely, but no two-feature model has been fit. Two-feature OLS fitting, prediction, MAE, comparisons, LightGBM/XGBoost, live inference, serialization, model selection, and Phase-3 production wiring remain future work. DAM Price trained forecasting and Phase 3 remain incomplete.

## ADR-191 — DAM 24h+168h OLS is a separate Decimal two-feature fit

- **Status:** Accepted for the implemented local Chunk 181 state.
- **Context:** ADR-189 published exact `T` / `T - 24h` / `T - 168h` DAM Price supervised rows and ADR-190 published a separate leakage-safe chronological split over them. The smallest next responsibility is a separate two-feature parameter fit over already-built training rows, without prediction, metrics, or comparison.
- **Decision:**
  - ADR-190 remains Accepted and is not superseded. ADR-185 and the published Chunk 175 one-feature fit remain unchanged; `DAMPriceLag24hLinearRegressionFit` and `fit_dam_price_lag_24h_linear_regression` are not reused, widened, imported, or called.
  - ML owns a distinct frozen/slots `DAMPriceLag24h168hLinearRegressionFit` with exactly three required `FiniteDecimal` fields and no defaults: `lag_24h_coefficient`, `lag_168h_coefficient`, and `intercept_amount_per_mwh`. Both coefficients are signed dimensionless parameters; the intercept is a signed parameter on the amount-per-MWh scale and is not wrapped as `EnergyPrice`. The fit carries no market, currency, count, timestamp, cutoff, metric, residual, or model metadata.
  - ML owns synchronous keyword-only `fit_dam_price_lag_24h_168h_linear_regression(*, training_rows: tuple[DAMPriceLag24h168hFeatureRow, ...]) -> DAMPriceLag24h168hLinearRegressionFit` in `energy_trading.ml.dam_price.lag_24h_168h_linear_regression`. It consumes supplied Chunk 179 training rows only; it does not consume `DAMPriceLag24h168hChronologicalFeatureSplit`, call the Chunk 180 splitter, or call the Chunk 179 builder.
  - Ordinary least squares with intercept over `x1 = lag_24h_amount_per_mwh`, `x2 = lag_168h_amount_per_mwh`, `y = target_amount_per_mwh`: Decimal means `x1_mean`, `x2_mean`, `y_mean`; centered `s11 = Σ(dx1 * dx1)`, `s22 = Σ(dx2 * dx2)`, `s12 = Σ(dx1 * dx2)`, `t1 = Σ(dx1 * dy)`, `t2 = Σ(dx2 * dy)`; `determinant = s11 * s22 - s12 * s12`; `lag_24h_coefficient = (t1 * s22 - t2 * s12) / determinant`; `lag_168h_coefficient = (t2 * s11 - t1 * s12) / determinant`; `intercept_amount_per_mwh = y_mean - lag_24h_coefficient * x1_mean - lag_168h_coefficient * x2_mean`. Only these three values participate numerically; row position does not.
  - All arithmetic stays in canonical `Decimal`: no float conversion, rounding, quantization, normalization, standardization, scaling, clipping, clamping, regularization, shrinkage, or epsilon stabilization. Negative and zero coefficients and intercepts are valid.
  - At least three training rows are required. A determinant `<= 0` fails closed; zero variance in either feature and perfect collinearity are therefore rejected. There is no pseudo-inverse, ridge, feature dropping, one-feature fallback, default coefficient, or zero result. Partially repeated feature values are valid while the design stays full-rank.
  - All rows must share exactly one `market_id` and exactly one currency; mixed markets and currencies fail closed without grouping, dropping, dominant-identity selection, or FX, and messages leak no raw IDs or codes.
  - Rows must already be strictly increasing by `target_timestamp`; duplicate and out-of-order timestamps fail closed and rows are never sorted, reversed, deduplicated, repaired, or recency-weighted.
  - Every feature and target value must be finite (Decimal-native `.is_finite()`); Decimal signals during summation, means, centered aggregates, determinant, coefficient division, and intercept calculation are translated to sanitized `InvalidRequestError` by catching only `DecimalException`; non-finite aggregates and fitted parameters fail closed before return.
  - Production imports are limited to `dataclasses`, `Decimal`/`DecimalException`, `InvalidRequestError`, `FiniteDecimal`, and `DAMPriceLag24h168hFeatureRow`. No generic model, trainer, estimator, regressor, design matrix, dataset, registry, factory, or `ml/common` abstraction is introduced, and no external numerical/ML library is used.
  - No prediction, metric, or comparison is implemented. The fitter is completely unwired: application agents, orchestration, LangGraph, API composition, and `create_app()` neither import nor call it, Chunk 169-180 modules remain unaware of it, and `WorkflowState` is unchanged.
- **Consequences:** DAM now has an offline two-feature OLS fit, but no conclusion is made that it is better than one-feature OLS or persistence. Prediction, MAE, aligned comparisons, live inference, LightGBM/XGBoost, serialization, production-model selection, and Phase-3 runtime wiring remain future work.

## ADR-192 — DAM 24h+168h OLS prediction is a separate offline Decimal artifact

- **Status:** Accepted for the implemented local Chunk 182 state.
- **Context:** ADR-191 published a separate Decimal two-feature OLS fit over already-built Chunk 179 two-lag training rows. The smallest next responsibility is applying already-fitted two-feature parameters to already-built two-lag evaluation rows, without metrics, comparison, model selection, or live inference.
- **Decision:**
  - ADR-191 remains Accepted and is not superseded. ADR-186 and the published Chunk 176 one-feature prediction remain unchanged; `DAMPriceLag24hLinearRegressionPrediction` and `predict_dam_price_lag_24h_linear_regression` are not reused, widened, imported, or called.
  - ML owns a distinct frozen/slots `DAMPriceLag24h168hLinearRegressionPrediction` with exactly five required fields and no defaults: `market_id: EntityId`, `currency: CurrencyCode`, `target_timestamp: UtcDateTime`, `predicted_amount_per_mwh: FiniteDecimal`, and `actual_amount_per_mwh: FiniteDecimal`. It carries no forecast run ID, generated-at, model/provider name, residual, error, metric, row index, confidence interval, feature values, fit parameters, or metadata. The scalar prediction is a signed offline amount-per-MWh artifact and is not wrapped as `EnergyPrice`, because currency is already preserved as a separate field; it is not a `PriceForecastPoint`.
  - ML owns synchronous keyword-only `predict_dam_price_lag_24h_168h_linear_regression(*, fit: DAMPriceLag24h168hLinearRegressionFit, evaluation_rows: tuple[DAMPriceLag24h168hFeatureRow, ...]) -> tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]` in `energy_trading.ml.dam_price.lag_24h_168h_linear_regression_prediction`. It imports the Chunk 181 fit DTO but never calls the Chunk 181 fitter, does not consume the Chunk 180 split object, does not call the Chunk 179 builder, and does not consume raw `MarketPriceRecord` history.
  - For every row exactly `predicted_amount_per_mwh = fit.lag_24h_coefficient * row.lag_24h_amount_per_mwh + fit.lag_168h_coefficient * row.lag_168h_amount_per_mwh + fit.intercept_amount_per_mwh`; feature roles are never swapped. `market_id`, `currency`, `target_timestamp`, and `target_amount_per_mwh` (as `actual_amount_per_mwh`) are copied unchanged from the row, and supplied evaluation-row order is preserved exactly.
  - All arithmetic stays in canonical `Decimal`: no float conversion, rounding, quantization, normalization, standardization, scaling, clipping, clamping, absolute-value transformation, floor/ceil, epsilon, regularization, or FX conversion. Negative and zero predictions, negative actual prices, negative lag features, and negative coefficients or intercepts are valid; negative predictions are not clamped.
  - Empty evaluation rows, mixed markets, mixed currencies, duplicate or out-of-order target timestamps (strict supplied chronology; rows are never sorted, deduplicated, grouped, repaired, truncated, skipped, or realigned), non-finite fitted coefficients or intercept, non-finite lag-24h, lag-168h, or target values, Decimal arithmetic signals (only `DecimalException` is caught, translated to the existing `InvalidRequestError` with a static message and causal chaining), and a computed non-finite prediction all fail closed. Messages are static and leak no raw IDs, codes, prices, lag values, parameters, predictions, or Decimal internals. A failure on any row returns no partial tuple, and inputs are never mutated.
  - Production imports are limited to `dataclasses`, `Decimal`/`DecimalException`, `InvalidRequestError`, `EntityId`/`CurrencyCode`/`FiniteDecimal`, `UtcDateTime`, `DAMPriceLag24h168hFeatureRow`, and `DAMPriceLag24h168hLinearRegressionFit`. No generic predictor, model, trainer, registry, or `ml/common` abstraction is introduced, and no external numerical/ML library is used.
  - No metric or comparison is implemented and no winner/champion is selected. The predictor is completely unwired: application agents, orchestration, LangGraph, API composition, and `create_app()` neither import nor call it, existing DAM ML modules remain unaware of it, and `WorkflowState` is unchanged.
- **Consequences:** The richer DAM branch now reaches feature construction → chronological split → two-feature Decimal OLS fit → offline two-feature prediction. No empirical superiority over one-feature OLS or persistence is claimed. Two-feature MAE, one-feature-versus-two-feature, persistence-versus-two-feature, and three-way comparisons, model selection, a trained live DAM adapter, LightGBM/XGBoost, serialization, and production Phase-3 wiring remain future work.

## ADR-193 — DAM 24h+168h OLS MAE evaluates already-produced offline predictions

- **Status:** Accepted for the implemented local Chunk 183 state.
- **Context:** ADR-192 published (Chunk 182, `802282b570282b3e58b66008c7588c1ee44f637d`) a separate offline Decimal two-feature OLS prediction artifact. The smallest next responsibility is scoring those already-produced prediction artifacts with mean absolute error, without prediction, training, comparison, model selection, or live inference.
- **Decision:**
  - ADR-192 and ADR-187 (Chunk 177 one-feature MAE) remain Accepted and unchanged; the Chunk 177 result type and evaluator are not reused, widened, imported, or called, and no shared metric utility is extracted.
  - ML owns a distinct frozen/slots `DAMPriceLag24h168hLinearRegressionMAEResult` with exactly three required fields and no defaults: `case_count: int`, `currency: CurrencyCode`, and `mae_amount_per_mwh: FiniteDecimal`. It carries no market ID, timestamps, model/provider name, residuals, other metric, percentage improvement, winner/champion state, forecast identity, or metadata.
  - ML owns synchronous keyword-only `evaluate_dam_price_lag_24h_168h_linear_regression_mae(*, predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]) -> DAMPriceLag24h168hLinearRegressionMAEResult` in `energy_trading.ml.dam_price.lag_24h_168h_linear_regression_evaluation`. It consumes only Chunk 182 prediction artifacts: the dependency direction is Chunk 182 prediction DTO → Chunk 183 evaluator, and the Chunk 182 predictor function is never imported or called. It does not consume feature rows, fitted parameters, the chronological split, or raw market history.
  - Exactly `mae_amount_per_mwh = sum(abs(predicted_amount_per_mwh - actual_amount_per_mwh)) / case_count` with `case_count = len(predictions)`; zero-error cases remain in the denominator. Arithmetic stays in canonical `Decimal` under the active context: no float conversion, rounding, quantization, normalization, scaling, clamping, or integer division. Negative and zero predicted and actual DAM prices are scored normally.
  - The cohort's existing `CurrencyCode` is copied unchanged as descriptive identity; it never enters arithmetic and no FX conversion occurs.
  - Empty input, mixed markets, mixed currencies, duplicate or out-of-order target timestamps (supplied chronology is validated and never sorted or repaired), forged non-finite predicted or actual amounts, Decimal arithmetic signals (only `DecimalException` is caught, translated to the existing `InvalidRequestError` with a static message and causal chaining), and a non-finite accumulated total or final MAE all fail closed with no result. Messages leak no market IDs, currency codes, timestamps, prices, Decimal text, or indices.
  - The published Chunk 182 architecture test's over-broad DAM-module awareness invariant is narrowed: this exact evaluator module is explicitly allowlisted as the sole downstream consumer of the Chunk 182 prediction type/module, remains forbidden from referencing the predictor function, and every other DAM Price ML module keeps the original full prohibition.
  - No comparison (one-feature-versus-two-feature, persistence-versus-two-feature, three-way), winner/champion, relative improvement, threshold, other metric, or model selection is implemented. The evaluator is completely unwired: application agents, orchestration, LangGraph, API composition, infrastructure, and `create_app()` neither import nor call it, existing DAM ML modules remain unaware of it, and `WorkflowState` is unchanged.
- **Consequences:** The richer DAM branch now reaches feature construction → chronological split → two-feature Decimal OLS fit → offline prediction → MAE evaluation. No empirical superiority of the two-feature model over one-feature OLS or persistence is claimed. Aligned comparisons involving the two-feature model, model selection, a trained live DAM adapter, LightGBM/XGBoost, serialization, and production Phase-3 wiring remain future work and are not authorized.

## ADR-194 — DAM one-feature versus two-feature OLS comparison requires exact aligned cohorts and reports MAE side-by-side

- **Status:** Accepted for the implemented local Chunk 184 state.
- **Context:** ADR-193 published (Chunk 183, `99c7b864e386bfce591a42b3524f5815ae54df37`) a two-feature DAM OLS MAE evaluator, and ADR-187 published the one-feature DAM OLS MAE evaluator. Aggregate MAE values from two separate evaluations are not comparable unless they were computed over the same observations. The smallest next responsibility is an aligned comparison of the two already-produced prediction cohorts, without model selection.
- **Decision:**
  - ADR-186, ADR-187, ADR-188, ADR-192, and ADR-193 remain Accepted and unchanged. No existing production module is modified and no shared comparison or metric utility is extracted.
  - ML owns frozen/slots `DAMPriceLag24hVsLag24h168hOLSMAEComparison` with exactly four required fields and no defaults: `case_count: int`, `currency: CurrencyCode`, `lag_24h_mae_amount_per_mwh: FiniteDecimal`, and `lag_24h_168h_mae_amount_per_mwh: FiniteDecimal`. It carries no market ID, winner, champion, preferred model, delta, ratio, percentage, threshold, rank, score, confidence, significance, other metric, or metadata.
  - ML owns synchronous keyword-only `compare_dam_price_lag_24h_vs_lag_24h_168h_ols_mae(*, lag_24h_predictions: tuple[DAMPriceLag24hLinearRegressionPrediction, ...], lag_24h_168h_predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]) -> DAMPriceLag24hVsLag24h168hOLSMAEComparison` in `energy_trading.ml.dam_price.lag_24h_vs_lag_24h_168h_ols_comparison`. It consumes already-produced Chunk 176 and Chunk 182 prediction artifacts only.
  - Before either evaluator is called, alignment requires: both cohorts non-empty; equal cardinality; exactly one market per side and the same market across sides; exactly one currency per side and the same currency across sides; unique, strictly increasing target timestamps on each side independently; and exact positional pairwise equality of `target_timestamp` and canonical Decimal `actual_amount_per_mwh`. Predicted amounts may differ; that is what is compared. Feature values and fitted parameters are not compared. Alignment is an explicit index loop (consistent with Chunk 178): no sorting, reordering, truncation, timestamp intersection, tolerance window, deduplication, grouping, dict-based realignment, or skipping. The same timestamps in a different supplied order fail closed.
  - After alignment the comparison calls `evaluate_dam_price_lag_24h_linear_regression_mae` exactly once and `evaluate_dam_price_lag_24h_168h_linear_regression_mae` exactly once and copies their MAE values unchanged. `case_count` is the aligned cohort size and `currency` is the validated shared cohort currency, as in Chunk 178. It reimplements no MAE: no `abs`, accumulator, division, or other metric. No FX occurs.
  - Dependency rule: offline evaluation/comparison modules may consume published upstream artifact DTOs, and this comparison may call the two published MAE evaluators. Predictor functions remain separate and are never imported or invoked by the comparison. The direction is prediction DTO → evaluator/comparison, never comparison → predictor execution.
  - Failures raise existing `InvalidRequestError` with static messages that leak no market IDs, currency codes, timestamps, prices, or indices. No exception is caught; evaluator failures propagate unchanged.
  - The published Chunk 182 prediction boundary test now allowlists exactly the Chunk 183 evaluator and this comparison as prediction-artifact consumers (both still forbidden from referencing the predictor function), and the published Chunk 183 evaluator boundary test now allowlists exactly this comparison as the sole evaluator consumer. Every other DAM ML module keeps the original prohibitions. These are test-boundary corrections, not runtime behavior.
  - No winner, champion, ranking, threshold, relative improvement, significance test, persistence comparison, or three-way comparison is implemented. The comparison is completely unwired: agents, orchestration, LangGraph, API composition, infrastructure, and `create_app()` neither import nor call it, and `WorkflowState` is unchanged.
- **Consequences:** The richer DAM branch now reaches feature construction → chronological split → two-feature Decimal OLS fit → offline prediction → MAE evaluation → aligned one-feature-versus-two-feature MAE comparison. Side-by-side MAE values are descriptive evidence only and do not prove Armenia-specific model superiority. Persistence-versus-two-feature and three-way comparisons, winner/champion logic, production-model selection, a live trained DAM adapter, LightGBM/XGBoost, serialization, and production Phase-3 wiring remain future work and are not authorized.

## ADR-195 — DAM persistence versus two-feature OLS comparison requires exact aligned observations and delegated MAE

- **Status:** Accepted for the implemented local Chunk 185 state.
- **Context:** ADR-194 published (Chunk 184, `f1e036cf2207da0b77aa6665e54376a4e7e99585`) an aligned one-feature-versus-two-feature DAM OLS MAE comparison. ADR-182 published the previous-day persistence MAE evaluator and ADR-193 the two-feature OLS MAE evaluator. Aggregate MAE values from those two evaluations are not comparable unless they were computed over the same observations. The smallest next responsibility is an aligned comparison of already-produced persistence cases with already-produced two-feature predictions, without model selection.
- **Decision:**
  - ADR-181, ADR-182, ADR-188, ADR-192, ADR-193, and ADR-194 remain Accepted and unchanged. No existing production module is modified and no shared comparison or metric utility is extracted.
  - ML owns frozen/slots `DAMPricePersistenceVsLag24h168hOLSMAEComparison` with exactly four required fields and no defaults: `case_count: int`, `currency: CurrencyCode`, `persistence_mae_amount_per_mwh: FiniteDecimal`, and `lag_24h_168h_mae_amount_per_mwh: FiniteDecimal`. It carries no market ID, winner, champion, preferred or best model, tie, delta, improvement, percentage, ratio, threshold, rank, score, confidence, significance, other metric, or metadata.
  - ML owns synchronous keyword-only `compare_dam_price_persistence_vs_lag_24h_168h_ols_mae(*, persistence_cases: tuple[PreviousDayPersistenceBacktestCase, ...], lag_24h_168h_predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]) -> DAMPricePersistenceVsLag24h168hOLSMAEComparison` in `energy_trading.ml.dam_price.persistence_vs_lag_24h_168h_ols_comparison`. It consumes already-produced Chunk 171 persistence cases and Chunk 182 prediction artifacts only.
  - Before either evaluator is called, alignment requires: both cohorts non-empty; equal cardinality; exactly one market per side and the same market across sides; matching predicted and actual `EnergyPrice` currency inside every persistence case; exactly one currency per side and the same currency across sides; unique, strictly increasing target timestamps on each side independently; and exact positional pairwise equality of `target_timestamp` and the canonical Decimal actual amount (persistence `actual_price.amount_per_mwh` versus two-feature `actual_amount_per_mwh`). Predicted values may differ; that is what is compared. Fitted parameters, lag features, and volume are not compared. Alignment is an explicit index loop (consistent with Chunk 178 and Chunk 184): no sorting, reordering, truncation, timestamp intersection, tolerance window, deduplication, grouping, dict-based realignment, or skipping. The same timestamps in a different supplied order fail closed. No new `EnergyPrice` is constructed and no FX occurs.
  - After alignment the comparison calls the published Chunk 172 `evaluate_previous_day_persistence_mae` exactly once and the published Chunk 183 `evaluate_dam_price_lag_24h_168h_linear_regression_mae` exactly once and copies their MAE values unchanged. `case_count` is the aligned cohort size and `currency` is the validated shared cohort currency, as in Chunk 178. It reimplements no MAE: no `abs`, accumulator, division, or other metric, and no aggregate MAE result type is imported.
  - It does not rebuild persistence cases, call the persistence live model, call the two-feature predictor, fit, build or split features, compare against one-feature OLS, or perform the three-way comparison.
  - Failures raise existing `InvalidRequestError` with static messages that leak no market IDs, currency codes, timestamps, prices, amounts, or indices. No exception is caught; evaluator failures propagate unchanged.
  - The published Chunk 182 prediction boundary test's exact prediction-artifact consumer allowlist now names the Chunk 183 evaluator, the Chunk 184 comparison, and this comparison (all still forbidden from importing or calling the predictor function), and the published Chunk 183 evaluator boundary test's exact evaluator-consumer allowlist now names the Chunk 184 and Chunk 185 comparisons. Every other DAM ML module keeps the original prohibitions. This narrow allowlist evolution is test-boundary maintenance, not runtime behavior.
  - No winner, champion, ranking, improvement threshold, relative improvement, or significance test is implemented. The comparison is completely unwired: agents, orchestration, LangGraph, API composition, infrastructure, and `create_app()` neither import nor call it, and `WorkflowState` is unchanged.
- **Consequences:** Offline DAM evidence now includes aligned persistence-versus-one-feature (Chunk 178), one-feature-versus-two-feature (Chunk 184), and persistence-versus-two-feature (Chunk 185) MAE comparisons. Side-by-side MAE values are descriptive evidence only and make no Armenia-specific superiority claim. The three-way persistence-versus-one-feature-versus-two-feature comparison, winner/champion logic, production-model selection, a live trained DAM adapter, LightGBM/XGBoost, serialization, and production Phase-3 wiring remain future work and are not authorized.

## ADR-196 — DAM three-way persistence/one-feature/two-feature comparison aligns one observation cohort and delegates all MAE scoring

- **Status:** Accepted; published with Chunk 186 at `61ef1048d2daaddcdee6b2158226c62d9876df49`.
- **Context:** ADR-195 published (Chunk 185, `b2f71629dce51521fbfb7a55c05e3f2dec1b2c2d`) the last of three pairwise DAM comparisons: persistence-versus-one-feature (Chunk 178), one-feature-versus-two-feature (Chunk 184), and persistence-versus-two-feature (Chunk 185). Three pairwise results do not by themselves prove that all three MAE values were computed over one identical observation cohort, because each pairwise comparison validates only its own pair. The smallest next responsibility is one side-by-side comparison that aligns all three already-produced cohorts at once, mirroring the published Consumer Load three-way precedent (Chunk 148), without model selection.
- **Decision:**
  - ADR-181, ADR-182, ADR-186, ADR-187, ADR-188, ADR-192, ADR-193, ADR-194, and ADR-195 remain Accepted and unchanged. No existing production module is modified and no shared comparison or metric utility is extracted.
  - ML owns frozen/slots `DAMPricePersistenceVsLag24hVsLag24h168hOLSMAEComparison` with exactly five required fields and no defaults: `case_count: int`, `currency: CurrencyCode`, `persistence_mae_amount_per_mwh: FiniteDecimal`, `lag_24h_mae_amount_per_mwh: FiniteDecimal`, and `lag_24h_168h_mae_amount_per_mwh: FiniteDecimal`. It carries no market ID, winner, champion, selected/preferred/best model, tie, rank, delta, improvement, percentage, ratio, threshold, confidence, significance, other metric, or model metadata.
  - ML owns synchronous keyword-only `compare_dam_price_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae(*, persistence_cases: tuple[PreviousDayPersistenceBacktestCase, ...], lag_24h_predictions: tuple[DAMPriceLag24hLinearRegressionPrediction, ...], lag_24h_168h_predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]) -> DAMPricePersistenceVsLag24hVsLag24h168hOLSMAEComparison` in `energy_trading.ml.dam_price.persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison`. It consumes already-produced Chunk 171 persistence cases, Chunk 176 one-feature prediction artifacts, and Chunk 182 two-feature prediction artifacts only.
  - Before any evaluator is called, alignment requires: all three cohorts non-empty; equal cardinality across all three (never truncated to the shortest); exactly one market per cohort and one shared market across all three; matching predicted and actual `EnergyPrice` currency inside every persistence case; exactly one currency per cohort and one shared `CurrencyCode` across all three; unique, strictly increasing target timestamps in each cohort independently; and exact positional equality, at every index, of `target_timestamp` and of the canonical Decimal actual amount across all three pairs (persistence `actual_price.amount_per_mwh`, one-feature `actual_amount_per_mwh`, and two-feature `actual_amount_per_mwh`). Predicted values may differ across all three models; that is what is compared. Alignment is an explicit `for index in range(len(persistence_cases))` loop: no `zip`, sorting, reversing, shuffling, truncation, set/intersection or dict alignment, grouping, deduplication, tolerance or nearest matching, or row skipping. The same timestamps in a different supplied order fail closed. No input is mutated, no new `EnergyPrice` is constructed, and no FX occurs.
  - After alignment the comparison calls the published Chunk 172 `evaluate_previous_day_persistence_mae`, Chunk 177 `evaluate_dam_price_lag_24h_linear_regression_mae`, and Chunk 183 `evaluate_dam_price_lag_24h_168h_linear_regression_mae` exactly once each and directly, and copies their MAE values unchanged. `case_count` is the aligned cohort size and `currency` is the validated shared cohort currency. It reimplements no MAE: no `abs`, accumulator, division, square/root, residual aggregation, or other metric, and no aggregate MAE result type is imported.
  - It does not call, compose, or derive results from the Chunk 178, Chunk 184, or Chunk 185 pairwise comparison functions. It does not rebuild persistence cases, call the persistence live model, call either predictor, fit, or build or split features.
  - Failures raise existing `InvalidRequestError` with static messages that leak no market IDs, currency codes, timestamps, prices, predictions, or indices. No exception is caught and no `DecimalException` handling is needed; evaluator failures propagate unchanged.
  - The published Chunk 182 prediction boundary test's exact prediction-artifact consumer allowlist now names the Chunk 183 evaluator and the Chunk 184, Chunk 185, and Chunk 186 comparisons (all still forbidden from importing, referencing, or calling the predictor function), and the published Chunk 183 evaluator boundary test's exact evaluator-consumer allowlist now names the Chunk 184, Chunk 185, and Chunk 186 comparisons. Every other DAM ML module keeps the original prohibitions, and no third existing architecture test required modification. This narrow allowlist evolution is architecture-test maintenance, not runtime behavior.
  - No winner, champion, ranking, tie policy, improvement threshold, relative or percentage improvement, or significance test is implemented. The comparison is completely unwired: agents, orchestration, LangGraph, API composition, infrastructure, and `create_app()` neither import nor call it, and `WorkflowState` is unchanged.
- **Consequences:** Offline DAM evidence now includes persistence, one-feature, and two-feature MAE evaluators, the three pairwise aligned comparisons, and one three-way side-by-side aligned MAE comparison over a single shared observation cohort. Side-by-side MAE values are descriptive evidence only and make no Armenia-specific superiority claim. Winner/champion logic, production-model selection, acceptance thresholds, a production trained DAM adapter, serialization/model persistence, LightGBM/XGBoost, and production Phase-3 wiring remain future work and are not authorized.

## ADR-197 — DAM 24h+168h OLS live candidate applies already-fitted Decimal parameters to exact lag history

- **Status:** Accepted; published with Chunk 187 at `26b2655a34e598815c9029f426f255b137c0a427` (tag `chunk-187`).
- **Context:** ADR-191 (Chunk 181) published an offline Decimal two-feature OLS fit, and ADR-192 through ADR-196 (Chunks 182–186; Chunk 186 published at `61ef1048d2daaddcdee6b2158226c62d9876df49`) added offline prediction, MAE evaluation, and aligned comparisons. The only concrete DAM live model was the Chunk 170 `PreviousDayPersistenceDAMPriceForecastModel`. The architecture was technically capable of applying an already-fitted two-feature parameter set to a live `DAMPriceForecastModelRequest`, mirroring the published Consumer Load Chunk 149 candidate, but no such outer ML adapter existed.
- **Decision:**
  - Earlier DAM ADRs (including the Chunk 169 request identity, Chunk 170 persistence baseline, and Chunks 181–186 offline decisions) remain Accepted and unchanged. No application, domain, or existing ML production module is modified.
  - ML owns exactly one public class, `Lag24h168hOLSDAMPriceForecastModel`, in `energy_trading.ml.dam_price.lag_24h_168h_ols_forecast`. It is an outer ML candidate that structurally implements the existing application `DAMPriceForecastModelPort` without inheriting it and introduces no Protocol, ABC, base/generic model class, registry, factory, selector, champion abstraction, or service locator.
  - The constructor is keyword-only over exactly one required already-fitted Chunk 181 `DAMPriceLag24h168hLinearRegressionFit`. All three parameters (`lag_24h_coefficient`, `lag_168h_coefficient`, `intercept_amount_per_mwh`) must be finite Decimal values; forged `NaN`/`Infinity`/`-Infinity` fail closed at construction with sanitized `InvalidRequestError`. The constructor never fits or re-fits and does not call `fit_dam_price_lag_24h_168h_linear_regression`; the module imports the Chunk 181 fit DTO only.
  - The only public operation is the existing structural `async forecast(*, request: DAMPriceForecastModelRequest) -> tuple[PriceForecastPoint, ...]` over the current six-field Chunk 169 request (`forecast_run_id`, `generated_at`, `market_id`, `currency`, `history`, `target_timestamps`).
  - Live features are exact elapsed UTC instants: for each requested target `T`, exactly one history observation at `T - timedelta(hours=24)` and exactly one at `T - timedelta(hours=168)`. There is no previous calendar/trading day, same-weekday, calendar-week, nearest/previous observation, fill, interpolation, resampling, tolerance, or market-session semantics. The live adapter owns this exact-lag lookup because it receives a live request, not offline rows; it does not reuse the Chunk 179 builder or Chunk 182 offline predictor, does not call the Chunk 180 split, Chunk 181 fitter, Chunk 183 evaluator, or Chunk 184–186 comparisons, and does not use persistence or one-feature OLS as a fallback.
  - Prediction is exactly `lag_24h_coefficient * lag_24h_price + lag_168h_coefficient * lag_168h_price + intercept_amount_per_mwh` over canonical `MarketPriceRecord.price.amount_per_mwh`, entirely in canonical Decimal: no float conversion, rounding, quantization, normalization, scaling, clipping, clamping, `abs`, floor/ceil, regularization, FX, or volume weighting. Only `DecimalException` is translated (with causal chaining), and a non-finite computed result is explicitly rejected.
  - Caller identity and currency pass through: each prediction becomes one canonical `EnergyPrice(amount_per_mwh=..., currency=request.currency)` inside one canonical `PriceForecastPoint` carrying `request.forecast_run_id`, `request.market_id`, `request.generated_at`, and the requested target. Currency is never inferred from history. No identity, timestamps, model metadata, confidence, or interval is invented; no clock, UUID, or randomness is used.
  - DAM prices are signed: finite negative and zero predictions are valid and are not clamped, unlike the Consumer Load `NonNegativeMW` candidate.
  - Output is one point per requested target in exactly `request.target_timestamps` order, with no sorting or deduplication. The existing request contract rejects an empty target tuple, so no empty-target branch exists. Missing, near-but-not-exact, or duplicate exact lags at either instant fail closed with static sanitized messages; any failure fails the whole call with no partial tuple, fallback, or retry.
  - The published DAM model-port and agent boundary tests evolve narrowly so the authorized concrete DAM model inventory is exactly `PreviousDayPersistenceDAMPriceForecastModel` and `Lag24h168hOLSDAMPriceForecastModel`, with no preferred candidate encoded. No other published test required modification.
  - The adapter is completely unwired: the application port and agent import and construct neither concrete model, and orchestration, LangGraph, API composition, infrastructure, and `create_app()` are unaware of it. `WorkflowState` is unchanged at seven fields.
- **Consequences:** The DAM Price Forecast port now has two structural ML candidates — previous-day persistence and lag-24h+168h OLS. The OLS candidate's existence is a technical capability, not a claim that it performs better: offline MAE comparisons are not interpreted, no model is selected, the persistence baseline remains separately available and is not deprecated, and no Armenia-specific superiority claim is made. Model selection, acceptance thresholds, production composition/wiring, serialization/model persistence, and LightGBM/XGBoost remain future work and are not authorized.

## ADR-198 — Forecasting execution composition constructs agents and the parallel executor from injected model ports

- **Status:** Accepted; Chunk 188 published at `5b75c59e1e84694faa47d896d7807ed61df35de5` (tag `chunk-188`).
- **Context:** ADR-197 (Chunk 187, published at `26b2655a34e598815c9029f426f255b137c0a427`) left the repository with application-owned `ConsumerLoadForecastAgent`, `DAMPriceForecastAgent`, and `ParallelForecastingExecutionService`, plus two structural ML candidates for each forecasting model port, but no outer composition that turned caller-supplied model port implementations into a wired executor. The application layer must not import concrete ML, and choosing between candidates is not yet justified by evidence.
- **Decision:**
  - The API composition root owns exactly one new synchronous public function, `build_parallel_forecasting_execution_service`, in `energy_trading.api.composition.forecasting_execution`. Its parameters are keyword-only and required: `consumer_load_model: ConsumerLoadForecastModelPort` and `dam_price_model: DAMPriceForecastModelPort`. It returns `ParallelForecastingExecutionService`.
  - The builder constructs exactly one `ConsumerLoadForecastAgent(consumer_load_model)`, exactly one `DAMPriceForecastAgent(dam_price_model)`, and exactly one `ParallelForecastingExecutionService(consumer_load_forecast, dam_price_forecast)` from those two exact agent instances, and returns that executor. Model and agent objects are forwarded by identity; nothing is copied, wrapped, proxied, or reconstructed. Existing constructors are unchanged.
  - The builder is construction-only: it calls no `forecast`, `run`, or `execute`, is not `async`, and contains no control flow, exception policy, retry, fallback, workflow context, `ForecastingPlan` / `ForecastingSuccess` construction, or `WorkflowState`.
  - The builder is model-agnostic: it imports no `energy_trading.ml` module or concrete model, and contains no selection, champion, MAE, threshold, registry, model-name factory, service locator, generic DI container, settings, or environment access. Which concrete model implementations are supplied remains the caller's explicit choice.
  - The builder is not exported from `api/composition/__init__.py` and is unwired: `create_app()`, HTTP routers/dependencies, lifespans, and LangGraph do not import or invoke it. LangGraph continues to consume the already-composed `ForecastingWorkflowStep`.
  - Five historical architecture assertions evolve narrowly by exact path only: the Consumer Load and DAM model-port and agent boundary tests skip only `api/composition/forecasting_execution.py` in their whole-API unawareness loops, and the Chunk-era forecasting-execution-port boundary test exempts only that path from its raw-text `forecasting_execution` substring check (its import-level and `ForecastingExecutionPort` checks still apply to every API file). The forecasting executor boundary test is unchanged. A dedicated Chunk 188 boundary test pins the module's exact imports and construction chain.
- **Consequences:** Phase 3 forecasting can now be assembled into a concrete executor from any caller-supplied model port implementations without application or graph code touching ML. No production model is selected, neither persistence nor OLS is preferred, and Phase 3 runtime execution, `create_app()` wiring, and LangGraph wiring of this builder remain absent.

## ADR-199 — Forecasting workflow-step composition constructs the step from injected context and execution ports

- **Status:** Accepted; Chunk 189 published at `e32cb7a0f2843ba3234c6eff7497373fdcff080f` (tag `chunk-189`).
- **Context:** ADR-198 (Chunk 188, published at `5b75c59e1e84694faa47d896d7807ed61df35de5`) added an API-owned builder from caller-supplied model ports to `ParallelForecastingExecutionService`. The application-owned `ForecastingWorkflowStep(context, executor)` still had no outer composition seam, while LangGraph's `build_workflow_graph` already accepts an already-composed step.
- **Decision:**
  - The API composition root owns exactly one new synchronous public function, `build_forecasting_workflow_step`, in `energy_trading.api.composition.forecasting_workflow`. Its parameters are keyword-only and required: `context: ForecastingWorkflowContextPort` and `executor: ForecastingExecutionPort`. It returns `ForecastingWorkflowStep`.
  - The builder constructs exactly one `ForecastingWorkflowStep(context, executor)` and returns it. Both dependencies are forwarded by identity; the existing application constructor is unchanged. Context and executor implementation choice and lifetime ownership stay with the caller.
  - The builder is construction-only: it calls no `resolve_plan`, `record_success`, `execute`, `run`, or `forecast`, is not `async`, and contains no control flow, exception policy, retry, fallback, failure policy, state transition, or `ForecastingPlan` / `ForecastingSuccess` / `WorkflowState` construction.
  - The builder does not duplicate Chunk 188: it accepts no model ports, constructs no forecasting agent or `ParallelForecastingExecutionService`, does not call `build_parallel_forecasting_execution_service`, and imports nothing from `energy_trading.ml` or `energy_trading.infrastructure`. The two builders are not chained; combining them in an outer runtime composition requires separate authorization.
  - The builder is not exported from `api/composition/__init__.py` and is unwired: `create_app()`, HTTP routers/dependencies, lifespans, `app.state`, and LangGraph do not import or invoke it.
  - Two historical architecture assertions evolve narrowly by exact path only: the forecasting context-port and execution-port boundary tests exclude only `api/composition/forecasting_workflow.py` from their API import-level and whole-API unawareness checks; HTTP transport checks, `graph.py` checks, and every other API file remain constrained. The forecasting workflow-step boundary test is unchanged. A dedicated Chunk 189 boundary test pins the module's exact imports and single construction.
- **Consequences:** A `ForecastingWorkflowStep` can now be assembled outside application from caller-supplied ports. No model is selected, no forecasting executes, and Phase 3 production runtime composition, `create_app()` wiring, and LangGraph wiring of this builder remain absent.

## ADR-200 — Forecasting stack composition chains the published builders from injected model and context ports

- **Status:** Accepted; Chunk 190 published at `5c0be9a87b44a2b65204712a0f583c11c173bc26` (tag `chunk-190`, subject `feat: add chunk 190 forecasting stack composition`).
- **Context:** ADR-198 (Chunk 188, published at `5b75c59e1e84694faa47d896d7807ed61df35de5`) added an API-owned builder from caller-supplied model ports to `ParallelForecastingExecutionService`, and ADR-199 (Chunk 189, published at `e32cb7a0f2843ba3234c6eff7497373fdcff080f`) added a separate API-owned builder from caller-supplied context and execution ports to `ForecastingWorkflowStep`. The two builders were deliberately not chained, so assembling a workflow step from model ports still required callers to know both builders.
- **Decision:**
  - The API composition root owns exactly one new synchronous public function, `build_forecasting_workflow_step_from_model_ports`, in `energy_trading.api.composition.forecasting_stack`. Its parameters are keyword-only and required: `consumer_load_model: ConsumerLoadForecastModelPort`, `dam_price_model: DAMPriceForecastModelPort`, and `context: ForecastingWorkflowContextPort`. It returns `ForecastingWorkflowStep`.
  - It reuses the published builders without duplicating their construction logic: it calls `build_parallel_forecasting_execution_service` exactly once with the two exact model ports, then `build_forecasting_workflow_step` exactly once with the exact context and the exact executor returned by the first call, and returns the exact step returned by the second. It never constructs `ConsumerLoadForecastAgent`, `DAMPriceForecastAgent`, `ParallelForecastingExecutionService`, or `ForecastingWorkflowStep` directly and never imports an agent module. Builder exceptions propagate unchanged; a Chunk 188 failure prevents the Chunk 189 call.
  - It is construction-only and explicit: no `forecast`, `run`, `execute`, `resolve_plan`, or `record_success`; not `async`; no control flow, exception handling, cache, or singleton. It imports no `energy_trading.ml` or `energy_trading.infrastructure` module, performs no concrete model selection (persistence vs OLS, champion, MAE, registry, configuration), and performs no production context selection (no in-memory or durable context is constructed). Both choices remain with the caller.
  - It is not exported from `api/composition/__init__.py` and is unwired: `create_app()`, HTTP routers/dependencies, lifespans, `app.state`, and LangGraph do not import or invoke it. The Chunk 188 and Chunk 189 production modules are unchanged.
  - Eight historical architecture assertions evolve narrowly by exact path `api/composition/forecasting_stack.py` only, with no directory or wildcard exemptions: the Consumer Load and DAM agent boundary tests subtract only the corresponding model-port name (agent-name, request-name, and agent-module checks still apply to the module); the Consumer Load and DAM model-port boundary tests subtract only that model-port name and port module; the forecasting context-port test adds the module to its exact-path exclusions alongside Chunk 189; the forecasting execution-port test exempts the module only from its raw `forecasting_execution` substring check, keeping its import-level and `ForecastingExecutionPort` checks; and the Chunk 188 and Chunk 189 composition boundary tests each permit this module as the only other composition consumer of their builder. HTTP transport, `create_app()`, `graph.py`, concrete-ML, and application-to-API prohibitions are unchanged. A dedicated Chunk 190 boundary test pins the module's exact imports, delegation order, identity forwarding, and the absence of agent imports or construction.
- **Consequences:** A complete `ForecastingWorkflowStep` can now be assembled from caller-supplied model and context ports in one explicit opt-in call while construction ownership stays with Chunks 188 and 189. No model or context implementation is selected, nothing executes, and Phase 3 production runtime composition, `create_app()` wiring, and LangGraph wiring remain absent.

## ADR-201 — Forecasting failure runtime composition constructs the published failure services from injected policy ports

- **Status:** Accepted; Chunk 191 published at `46fc1c9198c6842e5e1e7e7a663503d694d0f51d` (tag `chunk-191`, subject `feat: add chunk 191 forecasting failure runtime composition`).
- **Context:** ADR-198 through ADR-200 (Chunks 188–190, Chunk 190 published at `5c0be9a87b44a2b65204712a0f583c11c173bc26`) made the successful Phase 3 forecasting path constructible from caller-supplied ports. The complementary failure path already consists of five published application services — `ForecastingFailureContextResolutionService`, `ForecastingFailureContextPreparationService`, `ForecastingFailureDecisionService`, `ForecastingFailureHandlingService`, and `ForecastingFailureRuntimeHandlingService` — that `build_workflow_graph` receives only as one already-composed `ForecastingFailureRuntimeHandlingService`. No outer construction root joined them.
- **Decision:**
  - The API composition root owns exactly one new synchronous public function, `build_forecasting_failure_runtime_handler`, in `energy_trading.api.composition.forecasting_failure_runtime`. Its parameters are keyword-only and required: `selector: ForecastingFailureSelectionPort`, `attempt_number_source: ForecastingAttemptNumberPort`, and `policy: FailurePolicyPort`. It returns `ForecastingFailureRuntimeHandlingService`.
  - It reuses the existing application services unchanged, constructing each exactly once with positional arguments matching their current constructors: resolution from the exact selector and attempt-number source; preparation from that exact resolution service; decision from the exact policy; handling from that exact decision service; runtime handler from the exact preparation and handling services. It returns that exact runtime handler. Constructor exceptions propagate unchanged.
  - Selector, attempt-number source, and failure policy remain explicit caller-supplied dependencies. The builder never constructs `StrictSingleForecastingFailureSelector`, `InitialForecastingAttemptNumberSource`, `InitialForecastingFailurePolicy`, or any other concrete implementation; their existence does not make them production defaults. There is no default failure-policy selection, registry, factory-by-name, or container.
  - It is construction-only: no `select`, `get_attempt_number`, `resolve`, `prepare`, `decide`, `handle`, or `execute`; not `async`; no control flow, exception handling, logging, settings/env access, cache, or singleton. It adds no multi-failure winner rule, ranking, attempt tracking, retry execution, fallback execution, diagnostics rewriting, or state mutation; failure semantics remain owned by the existing application services. It imports no `energy_trading.ml` or `energy_trading.infrastructure` module and performs no model selection.
  - It is not exported from `api/composition/__init__.py` and is unwired: `create_app()`, HTTP routers/dependencies, lifespans, `app.state`, and LangGraph do not import or invoke it, and `build_workflow_graph` still requires a caller-supplied `ForecastingFailureRuntimeHandlingService`. Application orchestration modules and the Chunk 188–190 production modules are unchanged.
  - No historical architecture assertion needed to evolve: all eight conditionally authorized forecasting failure boundary tests passed unchanged with the new module in place.
- **Consequences:** Phase 3 forecasting now has independently constructible success-path and failure-handling dependency graphs, both assembled in the API composition root from caller-supplied ports. No selector, attempt source, policy, or model is selected, nothing executes, and Phase 3 production runtime composition, `create_app()` wiring, and LangGraph wiring remain absent.

## ADR-202 — Phase 3 cross-layer interoperability is verified by deterministic offline tests of the published builders and graph

- **Status:** Accepted; Chunk 192 published at `6ac7cd48ed902cffe334e23062c1b7cb98acac01` (tag `chunk-192`, subject `test: add chunk 192 offline phase-3 forecasting vertical slice`).
- **Context:** ADR-198 through ADR-201 (Chunks 188–191, Chunk 191 published at `46fc1c9198c6842e5e1e7e7a663503d694d0f51d`) made both the successful Phase 3 forecasting path (`ForecastingWorkflowStep`) and the failure-handling path (`ForecastingFailureRuntimeHandlingService`) constructible in the API composition root from caller-supplied ports, and `build_workflow_graph` already receives both as injected dependencies. Each builder was tested in isolation with constructor spies; no test proved that the real builders, application services, and compiled LangGraph work together end to end.
- **Decision:**
  - Interoperability is verified by one offline integration-style test module, `tests/unit/api/test_forecasting_phase3_vertical_slice.py`, not by a new production builder, service, adapter, registry, CLI, endpoint, or lifespan. No production source file, existing test, architecture test, dependency, or lock file changes.
  - The tests call the real Chunk 190 `build_forecasting_workflow_step_from_model_ports` and Chunk 191 `build_forecasting_failure_runtime_handler`, pass their results to the real `build_workflow_graph`, and invoke the compiled graph with `ainvoke`. The real `ParallelForecastingExecutionService`, both forecasting agents, `ForecastingWorkflowStep`, transitions, and the Phase 3 failure-processing chain execute unmocked.
  - Test doubles exist only at genuine port boundaries: deterministic structural Consumer Load and DAM Price model fakes, unused Regulatory and Phase 2 graph collaborators, and narrow forwarding/recording wrappers around the real `InMemoryForecastingWorkflowContext`, `InitialForecastingAttemptNumberSource`, and `InitialForecastingFailurePolicy` that delegate unchanged.
  - Covered behavior: the two-model success path to `risk_and_bid`/`running` with exactly one recorded success; single Consumer Load and single DAM Price attributed failures through a real TaskGroup `BaseExceptionGroup` to `forecasting`/`failed` with terminal `FAIL`, attempt `1`, and no recorded success; missing-plan `ResourceNotFoundError` propagation without policy invocation; and invalid-entry `InvalidRequestError` fail-closed routing. Canonical seven-field `WorkflowState` metadata and diagnostics are preserved, and no forecast payload or error text enters it.
  - Selecting `StrictSingleForecastingFailureSelector`, `InitialForecastingAttemptNumberSource`, `InitialForecastingFailurePolicy`, or any model fake inside test fixtures is not a production decision. No production preference for persistence, OLS, selector, attempt source, or failure policy is introduced.
- **Consequences:** The published Phase 3 object graph is proven interoperable offline through the real compiled graph without live services. Production runtime composition, a selected forecasting model, a selected failure policy, durable workflow context, `create_app()` wiring, retry/fallback, and multi-failure resolution remain absent; offline end-to-end verification is not production readiness, and Phase 3 remains production-incomplete.

## ADR-203 — Forecasting results are read through a separate application-owned read port keyed by explicit workflow identity

- **Status:** Accepted; Chunk 193 published at `065f27680683aec4c84958204b2e4c049314b6a9` (tag `chunk-193`, subject `feat: add chunk 193 forecasting success read port`).
- **Context:** ADR-202 (Chunk 192, published at `6ac7cd48ed902cffe334e23062c1b7cb98acac01`) proved offline that a successful Phase 3 run records one canonical `ForecastingSuccess` through `ForecastingWorkflowContextPort.record_success` and advances control state to `risk_and_bid`/`running`. The seven-field `WorkflowState` intentionally carries no forecast payload, so future Portfolio & Risk and Trading Strategy application consumers need a typed way to obtain the validated forecasts without reading LangGraph internals or importing a concrete storage adapter.
- **Decision:**
  - Application owns exactly one new non-generic `Protocol`, `ForecastingSuccessReadPort`, in `energy_trading.application.orchestration.forecasting_success_read`, with exactly one operation: `async get_success(self, *, workflow_id: str) -> ForecastingSuccess`. Workflow identity is explicit, required, keyword-only, and uses the published `WorkflowState.workflow_id` type (`str`); there is no default identity.
  - The existing canonical `ForecastingSuccess` is returned unchanged. No new result DTO, `Optional` result, `Any`, mapping, or serialized payload is introduced, and `WorkflowState` and `ForecastingSuccess` are not extended.
  - Reads are separated from writes. `ForecastingWorkflowContextPort` keeps exactly its published `resolve_plan` / `record_success` responsibilities and gains no method; `InMemoryForecastingWorkflowContext` is unchanged and does not implement the read port. Combining read and write responsibilities in one adapter is left to a future, separately authorized implementation.
  - A missing success must never be manufactured. The Protocol contains no handling itself and prescribes no new exception type; a future concrete reader is expected to fail closed using established application errors (for example the existing `ResourceNotFoundError`).
  - The module imports only `typing.Protocol` and `ForecastingSuccess`. No concrete reader, storage technology, cache, lock, retry/fallback, model selection, workflow transition, or graph construction exists. `create_app()`, API modules, `graph.py`, and `WorkflowState` do not import the port, and no Risk & Bid consumer exists.
  - One historical architecture assertion evolves narrowly: the exact ordered orchestration class inventory in `tests/architecture/test_orchestration_state_boundary.py` inserts `ForecastingSuccessReadPort` between `ForecastingSuccess` and `ForecastingWorkflowStep`. Its discovery logic and all other entries are unchanged.
- **Consequences:** Future Risk & Bid application code has a typed, storage-neutral boundary for canonical forecasting results. No production reader, durable storage, Risk & Bid plan, Portfolio & Risk Agent, Trading Strategy Agent, FastAPI wiring, or LangGraph wiring exists; Phase 3 production runtime and Risk & Bid remain incomplete.

## ADR-204 — The first forecasting-success reader serves caller-supplied in-memory snapshots, separate from the forecasting write context

- **Status:** Accepted; Chunk 194 published at `85074f7eb6e30f9906d220244cdef20b5e50705b` (tag `chunk-194`, subject `feat: add chunk 194 in-memory forecasting success snapshot reader`).
- **Context:** ADR-203 (Chunk 193, published at `065f27680683aec4c84958204b2e4c049314b6a9`) added `ForecastingSuccessReadPort` with no concrete implementation. Offline development and tests of future Risk & Bid consumers need a deterministic reader, but the ownership and consistency contract of a shared write/read store has not been designed, and no production storage technology has been chosen.
- **Decision:**
  - Infrastructure owns exactly one new concrete class, `InMemoryForecastingSuccessReader`, in `energy_trading.infrastructure.orchestration.forecasting_success_reader`. It structurally implements `ForecastingSuccessReadPort` without inheriting it or any ABC/repository base, and imports only `collections.abc.Mapping`, `ForecastingSuccess`, and `ResourceNotFoundError`.
  - It serves caller-supplied, already-completed snapshots: the constructor takes required keyword-only `successes: Mapping[str, ForecastingSuccess]` and copies the mapping once. A snapshot is the smallest honest source available today: it invents no storage semantics, makes test data explicit, and prevents later caller-side mapping changes from silently changing the reader's entries.
  - Results are returned by identity. The canonical, frozen `ForecastingSuccess` objects are neither deep-copied nor serialized, so consumers receive exactly the validated aggregate that was supplied, with tuple and point identity preserved.
  - Unknown workflow identities fail closed with the existing `ResourceNotFoundError` and a fixed sanitized message that does not echo the workflow ID or forecast content. The reader never fabricates an empty success, never falls back to another workflow, and performs no retry, model selection, diagnostics mutation, or transition.
  - The reader is separate from `InMemoryForecastingWorkflowContext`. It does not import it, read its private attributes, or share its storage, and the context gains no method; recording a success through the context does not make it readable through this reader. Joining writes and reads requires an explicitly designed backing-store ownership and consistency contract in a future chunk.
  - No production storage technology, durability, TTL, or consistency policy is selected. The reader is not exported from `energy_trading.infrastructure.orchestration`, and `create_app()`, API modules, application modules, and `graph.py` do not import it. No Risk & Bid consumer exists.
  - No historical architecture assertion needed to evolve.
- **Consequences:** Future Risk & Bid application code can be exercised offline against a concrete `ForecastingSuccessReadPort` implementation. Production forecasting-result storage, a shared write/read store, Portfolio & Risk / Trading Strategy agents, and FastAPI/LangGraph wiring remain absent; Phase 3 production runtime and Risk & Bid remain incomplete.

## ADR-205 — Forecasting read-after-write in local memory is an opt-in wrapper that delegates writes to the existing context and publishes only after acceptance

- **Status:** Accepted; Chunk 195 published at `a73de301b041161e1eabd136d5c80d9dd1e8d062` (tag `chunk-195`, subject `feat: add chunk 195 in-memory forecasting read-after-write context`).
- **Context:** ADR-204 (Chunk 194, published at `85074f7eb6e30f9906d220244cdef20b5e50705b`) added `InMemoryForecastingSuccessReader`, which serves caller-supplied snapshots and deliberately does not observe writes recorded through `InMemoryForecastingWorkflowContext`. Offline composition of a Phase 3 step with a future consumer needs a local scenario in which a success recorded by the workflow step can be read back, without changing the existing context, the snapshot reader, the application ports, or `WorkflowState`, and without choosing production storage.
- **Decision:**
  - Infrastructure owns exactly one new class, `InMemoryForecastingReadAfterWriteContext`, in `energy_trading.infrastructure.orchestration.forecasting_read_after_write_context`. It structurally satisfies both `ForecastingWorkflowContextPort` and `ForecastingSuccessReadPort` without inheriting either Protocol or any base class, and exposes exactly three public async operations: `resolve_plan`, `record_success`, and `get_success`, with the published keyword-only signatures.
  - It is opt-in: the constructor requires an explicitly supplied `InMemoryForecastingWorkflowContext` (keyword-only `context`), stored by identity. It never constructs a context, never instantiates the Chunk 194 reader, and accepts no seed successes.
  - Write validation is delegated, not duplicated. `resolve_plan` and `record_success` forward the exact arguments to the wrapped context, which remains the sole authority for missing-plan behavior, recording validity, equality-based idempotency, and conflict rejection. No second business-validation policy, error hierarchy, retry, or fallback is introduced.
  - Publish-after-success ordering: under one instance-owned `asyncio.Lock` shared by reads and writes, the wrapper awaits the delegate first and only then makes the success visible under `state.workflow_id`. A read cannot observe a success whose delegated record has not finished.
  - Equal-retry identity retention: once a success is visible for a workflow ID, later accepted equal retries do not replace it; consumers keep receiving the first published object by identity.
  - Failure atomicity within this local wrapper: a `ConflictError` or any other delegate exception propagates unchanged and leaves the visible view exactly as it was; nothing partial is published.
  - Visibility is limited to writes made through the wrapper. Writes made directly on the wrapped context are not hydrated, because the wrapper does not read the context's private attributes; separate wrapper instances do not share records; the Chunk 194 snapshot reader stays independent. Missing reads fail closed with the existing `ResourceNotFoundError` and a fixed sanitized message, `from None`.
  - No shared production storage, durability, TTL/eviction, distributed consistency, or default runtime selection. The wrapper is not exported from `energy_trading.infrastructure.orchestration`, and `create_app()`, API modules, application modules, and `graph.py` do not import it.
  - No historical architecture assertion needed to evolve.
- **Consequences:** A caller can compose `ForecastingWorkflowStep` with this wrapper and read the exact recorded `ForecastingSuccess` back offline. Production forecasting-result storage, a durable read/write store, Portfolio & Risk / Trading Strategy consumers, and FastAPI/LangGraph wiring remain absent; Phase 3 production runtime and Risk & Bid remain incomplete.

## ADR-206 — The complete forecasting graph read-after-write contract is verified offline before production storage or Risk & Bid consumers

- **Status:** Accepted; Chunk 196 published at `d891942885a088adb1c7e4e885bd174697a2d500` (tag `chunk-196`, subject `test: add chunk 196 forecasting graph read-after-write verification`).
- **Context:** ADR-205 (Chunk 195, published at `a73de301b041161e1eabd136d5c80d9dd1e8d062`) added `InMemoryForecastingReadAfterWriteContext` and proved read-after-write only through a direct `ForecastingWorkflowStep` integration with a test-only executor. Chunk 192 proved the real compiled graph offline but without a read boundary. Before selecting production forecasting-result storage or introducing Portfolio & Risk / Trading Strategy consumers, the end-to-end contract — compiled graph → workflow step → real executor → wrapper write → `ForecastingSuccessReadPort` read — should be shown to hold, including its failure and idempotency visibility boundaries, so later storage or consumer chunks inherit a verified contract rather than an assumed one.
- **Decision:**
  - Verify the contract with exactly one offline integration-style test module, `tests/unit/api/test_forecasting_phase3_graph_read_after_write.py`, composed from the published Chunk 190 and Chunk 191 builders, the real `build_workflow_graph`, and one real `InMemoryForecastingReadAfterWriteContext` injected as the workflow-context port and read as the success-read port (same instance).
  - Model ports, the failure selector, attempt source, and failure policy are explicit test-selected fixtures, not production defaults; Regulatory and Phase 2 collaborators are inert doubles.
  - Existing semantics are verified unchanged: publication only after accepted recording; exact-identity reads; no publication on branch failure, missing plan, or invalid entry; first-object retention on equal re-execution; `ConflictError` propagation on conflicting re-execution with the original success kept.
  - This ADR authorizes no new production abstraction, composition root, runtime factory, storage mechanism, read abstraction, retry/fallback/conflict policy, model selection, or business behavior. No production module, existing test, or architecture test changes.
- **Consequences:** The full local forecasting graph read-after-write contract is now evidenced offline. Production forecasting-result storage, durable read/write semantics, Portfolio & Risk / Trading Strategy agents, and FastAPI/LangGraph production wiring remain absent; Phase 3 production runtime and Risk & Bid remain incomplete.

## ADR-207 — Portfolio & Risk assessment starts as a scoped, canonical, asynchronous application port over explicit inputs

- **Status:** Accepted; Chunk 197 published at `58b61091dbf18948c0e746f4d3181b9ddfb21640` (tag `chunk-197`, subject `feat: add chunk 197 portfolio risk assessment request and port boundary`).
- **Context:** ADR-206 (Chunk 196, published at `d891942885a088adb1c7e4e885bd174697a2d500`, tag `chunk-196`) verified offline that a successful Phase 3 run is readable through `ForecastingSuccessReadPort` by explicit workflow identity. The Portfolio & Risk Agent specified in `AGENTS.md` has no typed application boundary yet, and future Risk & Bid work needs one that does not couple risk assessment to forecasting storage, LangGraph, or `WorkflowState`. Portfolio positions, commercial constraints, risk limits, and an assessment methodology have not been verified or selected.
- **Decision:**
  - Application owns exactly two new public types in `energy_trading.application.ports.portfolio_risk_assessment`: `PortfolioRiskAssessmentRequest` and `PortfolioRiskAssessmentPort`.
  - `PortfolioRiskAssessmentRequest` is a frozen, slotted, keyword-only dataclass with exactly seven required fields and no defaults: `workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `forecasting_success: ForecastingSuccess`, `generation_availability: tuple[GenerationAvailabilityRecord, ...]`, `hydro_resources: tuple[HydroRecord, ...]`, and `regulatory_constraints: tuple[RegulatoryConstraint, ...]`. Existing canonical contracts are reused; no forecast-point, risk, position, or commercial DTO is introduced. Construction fails closed on wrong types and blank identifiers but never strips, sorts, aggregates, normalizes, serializes, or reconstructs inputs; supplied objects and tuples are preserved by identity.
  - `PortfolioRiskAssessmentPort` is a non-generic `typing.Protocol` whose sole operation is `async assess(self, *, request: PortfolioRiskAssessmentRequest) -> RiskAssessment`, with no default argument. Implementations satisfy it structurally. There is no `Any`, `dict`, or `Mapping` payload, sync alternative, callback registry, or generic assessment framework.
  - Forecast retrieval remains separate. The request accepts an already-obtained `ForecastingSuccess`; the port does not call `ForecastingSuccessReadPort.get_success`, depend on `WorkflowState`, or own a workflow context. A future caller or use case — not introduced here — obtains forecasts and assembles the other inputs.
  - Representation is not completeness, acceptance, or computation. The request represents currently available typed inputs only; it does not certify that enough inputs exist to calculate or approve risk. Empty tuples remain representable and never mean risk is zero, complete, or acceptable. No matching-horizon, cross-forecast currency, or market-interval rule is imposed without a verified domain requirement.
  - No assessment methodology is selected. No risk formula, probability model, VaR or exposure calculation, MW/MWh or currency conversion, scenario assumption, threshold, or bid construction exists, and no concrete implementation is constructed or selected.
  - The port is not exported from `application/ports/__init__.py`; `create_app()`, API modules, `graph.py`, `WorkflowState`, and the read port do not import it. No Risk & Bid LangGraph node is added.
  - No historical architecture assertion needed to evolve.
- **Consequences:** Future Portfolio & Risk work has a typed, storage-neutral, framework-neutral boundary that returns canonical `RiskAssessment`. The Portfolio & Risk Agent, a quantitative engine, portfolio position / commercial-constraint / risk-policy contracts, the Risk & Bid caller, the Trading Strategy Agent, and FastAPI/LangGraph wiring remain absent; Phase 3 production runtime, Risk & Bid, and the full five-phase workflow remain incomplete.

## ADR-208 — Portfolio & Risk Agent is a thin application delegate over the published asynchronous assessment port

- **Status:** Accepted; published with Chunk 198 at `9df9913d2b4ec4e3eeaaf70dc9dc4561d9c12e11`, tag `chunk-198`.
- **Context:** ADR-207 (Chunk 197, published at `58b61091dbf18948c0e746f4d3181b9ddfb21640`, tag `chunk-197`) added `PortfolioRiskAssessmentRequest` and `PortfolioRiskAssessmentPort` with no consumer. `AgentName.PORTFOLIO_AND_RISK` already exists, and every other concrete agent satisfies `AgentPort` structurally. Orchestration needs an agent identity it can later invoke through `AgentPort`, but no assessment methodology, completeness rule, position model, or commercial limit has been verified.
- **Decision:**
  - Application owns exactly one new class, `PortfolioRiskAgent`, in `energy_trading.application.agents.portfolio_risk`. It structurally satisfies `AgentPort[PortfolioRiskAssessmentRequest, RiskAssessment]` without inheriting it; `name` returns the existing `AgentName.PORTFOLIO_AND_RISK`. No enum value, alias, base class, registry, or factory is introduced.
  - The constructor takes exactly one keyword-only dependency, `assessment_port: PortfolioRiskAssessmentPort`, stored by identity. This chunk's explicit keyword-only requirement intentionally differs from the positional constructors of the forecasting agents, which are unchanged.
  - `run(request)` awaits `assess(request=request)` exactly once and returns that exact `RiskAssessment`. There is no reconstruction, copy, defaulting, unit or currency change, risk-status inference, retry, fallback, exception translation, logging, concurrency, or LLM use; errors propagate unchanged.
  - The agent does not call `ForecastingSuccessReadPort`, resolve workflow plans, or inspect `WorkflowState`; callers assemble the request and the injected port owns any future quantitative implementation.
  - The agent is not exported from `application/agents/__init__.py`, and `graph.py`, `create_app()`, and API modules do not import it.
  - Two historical architecture assertions evolved narrowly with Architect approval: the Chunk 197 boundary test now permits exactly the agent module (and nothing else) to import the assessment contract, and the orchestration-state concrete-agent inventory lists `portfolio_risk.py`.
- **Consequences:** The Portfolio & Risk Agent identity is invocable through `AgentPort` in tests only. Numerical assessment methodology, completeness rules, portfolio positions, commercial (Pricing & Sales) limits, risk policy, a concrete assessment implementation, the Risk & Bid caller, Trading Strategy, and production LangGraph/FastAPI wiring are deferred; the Portfolio & Risk parent capability, Risk & Bid, and the five-phase workflow remain incomplete.

## ADR-209 — Portfolio & Risk execution reads the forecasting success by exact workflow identity and delegates once to the agent

- **Status:** Accepted; published with Chunk 199 at `8fb8bf163f8789b7268e1aa00ddff0fb9089aa28`, tag `chunk-199`.
- **Context:** ADR-208 (Chunk 198, published at `9df9913d2b4ec4e3eeaaf70dc9dc4561d9c12e11`, tag `chunk-198`) added `PortfolioRiskAgent` with no caller. Chunk 193 published `ForecastingSuccessReadPort`, Chunk 195 published a local read-after-write implementation, and Chunk 196 proved graph-driven recording becomes readable by exact workflow identity. No application use case yet connected a published Phase 3 result to the Portfolio & Risk agent.
- **Decision:**
  - Application owns exactly one new class, `PortfolioRiskExecutionService`, in `energy_trading.application.orchestration.portfolio_risk_execution`. It has no base class, registry, or factory.
  - The constructor takes exactly two keyword-only dependencies stored by identity: `forecast_reader: ForecastingSuccessReadPort` and `risk_agent: AgentPort[PortfolioRiskAssessmentRequest, RiskAssessment]`. The generic `AgentPort` is used instead of the concrete `PortfolioRiskAgent`, which is accepted structurally.
  - `execute` takes keyword-only `workflow_id`, `portfolio_id`, `delivery_date`, `generation_availability`, `hydro_resources`, and `regulatory_constraints`, and runs exactly: await `get_success(workflow_id=workflow_id)` once → construct one published `PortfolioRiskAssessmentRequest` from the caller-supplied values and the exact returned `ForecastingSuccess` → await `risk_agent.run(request)` once → return that exact `RiskAssessment`.
  - Published contracts are reused; no new forecast, assessment, or storage DTO, workflow context, read-after-write wrapper, retry strategy, or risk policy is introduced. The request constructor alone enforces contract-shape validation.
  - Failures propagate unchanged and fail closed: no request is constructed and no agent is called after a failed read; no agent is called after request validation fails; agent errors are not retried, rewritten, or replaced. No local `try/except`, logging, or fabricated forecast or assessment exists.
  - `WorkflowState` is not an input and is unchanged. The service is not exported from `application/orchestration/__init__.py`, and `graph.py`, `create_app()`, and API modules do not import it. It does not import the assessment Protocol; the injected agent owns that delegation.
  - Three historical architecture assertions evolved narrowly as pre-authorized: the Chunk 197 assessment boundary now permits exactly the execution module to import `PortfolioRiskAssessmentRequest` (and explicitly forbids it importing or mentioning `PortfolioRiskAssessmentPort`) while still forbidding all other unauthorized modules; the Chunk 193 read boundary now permits exactly the execution module to import `ForecastingSuccessReadPort` and positively asserts it does; the orchestration-state class inventory gains `PortfolioRiskExecutionService` in file order.
- **Consequences:** Phase 3 forecasting results now have one callable, typed, framework-neutral application consumer in tests. A quantitative risk engine, durable forecasting-success storage, production composition that assembles generation/hydro/regulatory inputs, portfolio position / commercial-constraint / risk-policy contracts, Trading Strategy, and Risk & Bid LangGraph/FastAPI wiring remain absent; Phase 3 production runtime, Risk & Bid, and the five-phase workflow remain incomplete.

## ADR-210 — The Phase 3-to-Portfolio Risk application handoff is verified offline before quantitative risk methodology or production graph wiring

- **Status:** Accepted; published with Chunk 200 at `25efd7688e25ee8690a9e734f504be7d0af332fb`, tag `chunk-200`.
- **Context:** ADR-209 (Chunk 199, published at `8fb8bf163f8789b7268e1aa00ddff0fb9089aa28`, tag `chunk-199`) added `PortfolioRiskExecutionService`, which reads a published `ForecastingSuccess` by exact workflow identity and delegates once to `PortfolioRiskAgent`. Chunk 196 had separately proved that the real compiled forecasting graph publishes a readable success through `InMemoryForecastingReadAfterWriteContext`, and Chunk 199's unit tests exercised the service over that wrapper with directly recorded successes. No test yet joined the two: a success produced by the compiled graph had never been consumed by the risk use case. Introducing a risk methodology or a Risk & Bid graph node first would bury handoff defects under unverified numerical and routing behavior.
- **Decision:**
  - Verify the handoff with one offline test module only, `tests/unit/api/test_forecasting_to_portfolio_risk_vertical_slice.py`. No production source, builder, abstraction, package export, storage decision, LangGraph topology, FastAPI route or lifespan, configuration, or dependency changes, and no new production abstraction is authorized by this decision.
  - The test composes only published public components: the Chunk 190 and Chunk 191 builders, the real `build_workflow_graph`, one real `InMemoryForecastingReadAfterWriteContext` around one real `InMemoryForecastingWorkflowContext`, the real `PortfolioRiskExecutionService`, and the real `PortfolioRiskAgent`. The same wrapper instance serves as the graph's forecasting context and as the service's `ForecastingSuccessReadPort`; no extra reader, wrapper, or composition helper is introduced.
  - Test doubles are limited to the two forecast model ports, the `PortfolioRiskAssessmentPort` (returning Pydantic-validated `RiskAssessment` fixtures), recording forwarders over the published initial attempt source and terminal-fail policy, and inert Regulatory and Phase 2 collaborators. The final assessment is therefore fixture data, not a risk result.
  - The Portfolio & Risk stage is invoked explicitly by the caller after the graph reaches `risk_and_bid`/`running`. The graph has no Portfolio & Risk node, and this decision does not wire Phase 4 into the production graph.
  - Boundary between forecast publication and downstream assessment: a terminal forecasting failure publishes nothing, so the handoff fails closed with the existing sanitized `ResourceNotFoundError` and never calls the assessment port; a downstream assessment failure propagates unchanged and never retracts, mutates, or re-runs the already published forecasting result or the completed graph state. No retry, fallback, or substitute assessment exists on either side.
  - No historical architecture assertion needed to evolve.
- **Consequences:** The application-level Phase 3-to-Portfolio Risk path has end-to-end offline evidence for success, terminal forecasting failure, exact identity isolation, downstream assessment failure, and stage separation. This proves no risk-model accuracy, market-rule correctness, or production readiness. A quantitative risk engine, portfolio position / commercial-constraint / risk-policy contracts, durable forecasting storage, production composition, Trading Strategy, and Risk & Bid LangGraph/FastAPI wiring remain absent; Phase 4 production runtime, Risk & Bid, and the five-phase workflow remain incomplete.

## ADR-211 — Portfolio & Risk execution is assembled by an API-owned construction-only builder from caller-supplied ports

- **Status:** Accepted; published with Chunk 201 at `33a143c54265d7b4535ea1f948d8bb05fd33be51`, tag `chunk-201`.
- **Context:** ADR-208 and ADR-209 added `PortfolioRiskAgent` and `PortfolioRiskExecutionService`, and ADR-210 (Chunk 200, published at `25efd7688e25ee8690a9e734f504be7d0af332fb`, tag `chunk-200`) proved offline that the published chain works when a test composes it by hand. Every other assembled application stack (for example Chunks 188–191 for Phase 3) has an API composition-root builder so callers do not hand-wire application objects. No such composition root existed for Portfolio & Risk.
- **Decision:**
  - The API composition root owns exactly one new synchronous public function, `build_portfolio_risk_execution_service`, in `energy_trading.api.composition.portfolio_risk_stack`, with exactly two required keyword-only dependencies, `forecast_reader: ForecastingSuccessReadPort` and `assessment_port: PortfolioRiskAssessmentPort`, returning `PortfolioRiskExecutionService`.
  - It constructs exactly one `PortfolioRiskAgent(assessment_port=assessment_port)` and exactly one `PortfolioRiskExecutionService(forecast_reader=forecast_reader, risk_agent=<that agent>)`, forwards both caller objects by identity, and returns that service unchanged. No new application abstraction, port, DTO, or wrapper is introduced, and the agent, service, and both ports are unchanged.
  - Implicit selection is explicitly rejected: the builder chooses no forecasting model, no concrete forecasting-success reader (in-memory or durable), no concrete assessment implementation or risk policy, no storage technology, no portfolio, market, or threshold, and loads no configuration. Callers supply already-constructed ports and keep their lifetime.
  - Import-time construction authorization is distinct from production runtime wiring. The builder calls no reader, assessment, agent, or service method, performs no I/O, calculation, conversion, retry, fallback, logging, or caching, is not exported from `api/composition/__init__.py`, and is not invoked by `create_app()`, HTTP routes, lifespans, or LangGraph.
  - The builder imports the `ForecastingSuccessReadPort` interface but not the `ForecastingSuccess` aggregate module or class; it never constructs, reads, or transforms forecasts.
  - Five historical architecture-test modules evolved narrowly with Architect approval (`test_portfolio_risk_assessment_boundary.py`, `test_forecasting_success_read_boundary.py`, `test_portfolio_risk_agent_boundary.py`, `test_portfolio_risk_execution_boundary.py`, and `test_forecasting_success_boundary.py`). Each exempts only the exact path `src/energy_trading/api/composition/portfolio_risk_stack.py` from the earlier API-wide or production-wide negative scans, adds a positive check that the builder imports the expected published type, and keeps the original scans for `create_app()` and every other module. In `test_forecasting_success_boundary.py`, the API-wide import-violation checks still cover the builder; only the broad substring scan (which falsely matched `ForecastingSuccessReadPort` / `forecasting_success_read`) is replaced for that one file by exact AST checks that it imports the read port and not the aggregate module or class. The builder gains no permission to import `PortfolioRiskAssessmentRequest`, call `assess` or `get_success`, or run the agent.
- **Consequences:** Portfolio & Risk execution now has an explicit, testable composition root mirroring the Phase 3 builders. A quantitative risk engine, a concrete assessment implementation, a durable forecasting-success reader, production composition that selects them, portfolio position / commercial-constraint / risk-policy contracts, Trading Strategy, and Risk & Bid LangGraph/FastAPI wiring remain absent; the Portfolio & Risk parent capability, Phase 4 production runtime, Risk & Bid, and the five-phase workflow remain incomplete.

## ADR-212 — Trading Strategy bid proposals use a typed canonical request and an asynchronous tuple-returning port

- **Status:** Accepted; Chunk 202 published at `7ca2c3688b39ae3a245740b3231eafef58c35a3e`, tag `chunk-202`.
- **Context:** ADR-206 through ADR-211 established a typed Portfolio & Risk assessment boundary, a thin agent, an execution use case, offline handoff evidence, and an API composition builder, all producing the existing canonical `RiskAssessment`. AGENTS.md specifies a Trading Strategy Agent whose canonical inputs include `RiskAssessment`, forecasts, generation availability, and regulatory constraints and whose canonical output is a `MarketBid` set, but no typed application seam existed for requesting bid proposals. Commercial constraints, portfolio positions, verified market rules, bid eligibility, and risk-acceptance policy remain unmodeled or unverified.
- **Decision:**
  - The application owns `TradingStrategyBidRequest` and `TradingStrategyBidPort` in `energy_trading.application.ports.trading_strategy_bid`. The module imports only published canonical contracts (`RiskAssessment`, `MarketBid`, `GenerationAvailabilityRecord`, `RegulatoryConstraint`, `EntityId`) and the published application `ForecastingSuccess` aggregate; no duplicate bid, risk, or forecast DTO is introduced.
  - `TradingStrategyBidRequest` is a frozen, slotted, keyword-only dataclass with exactly seven required fields and no defaults: `workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `risk_assessment: RiskAssessment`, `forecasting_success: ForecastingSuccess`, `generation_availability: tuple[GenerationAvailabilityRecord, ...]`, and `regulatory_constraints: tuple[RegulatoryConstraint, ...]`. Validation follows the published `PortfolioRiskAssessmentRequest` convention: non-string or blank identifiers, a non-`date` (including `datetime`) delivery date, non-canonical assessment or forecasting objects, mutable lists, and foreign tuple elements fail closed; nothing is stripped, normalized, defaulted, reconstructed, or cross-validated.
  - The request carries an already-obtained `RiskAssessment` and an already-obtained `ForecastingSuccess`. It does not read forecasts, run an assessment, or depend on `WorkflowState`.
  - `TradingStrategyBidPort` is a non-generic `typing.Protocol` with exactly one operation, `async propose_bids(self, *, request: TradingStrategyBidRequest) -> tuple[MarketBid, ...]`. A tuple is used because Trading Strategy may produce a set of proposals; requiring exactly one bid would encode an unsupported assumption. Tuple order is the implementation's own and carries no contract meaning.
  - Proposal is distinct from authorization, submission, clearing, and settlement. The port does not decide whether returned bids may be submitted, accepted, or settled, and no market gateway is introduced.
  - Market rule selection (bid side, product, interval length, gate rules), bid eligibility, portfolio-position sufficiency, risk-threshold acceptance, inferred currency or interval alignment, and commercial constraints are deferred to a future, separately authorized implementation that owns proposal generation and every verified eligibility rule. No retry, fallback, safe-default bid, or empty-bid policy is defined.
  - A structurally valid empty proposal tuple is representable. It is not evidence of risk completeness, regulatory approval, risk acceptance, or an approved trading decision. Likewise, empty generation-availability or regulatory-constraint tuples are representable but are not evidence that inputs are sufficient for trading, and a supplied `RiskAssessment` is not a declaration that risk is approved or complete.
  - No concrete implementation, agent, adapter, package export, or wiring is added. `WorkflowState`, LangGraph, `create_app()`, API modules, and the Portfolio & Risk agent and execution service are unchanged and do not import the module.
- **Consequences:** Trading Strategy now has a typed, canonical, application-owned request/port seam that a future agent or use case can depend on without importing concrete implementations. The Trading Strategy Agent, any bid-generation algorithm, a quantitative risk engine, commercial-constraint and risk-policy contracts, market gateway submission, clearing, settlement, Risk & Bid graph wiring, and the five-phase workflow remain absent or incomplete.

## ADR-213 — Trading Strategy Agent delegates bid proposals through the published async port

- **Status:** Accepted; published at `ff23382d95193f9cabc8f92649b3bef07f46d5cb`, tag `chunk-203`.
- **Context:** ADR-212 published `TradingStrategyBidRequest` and `TradingStrategyBidPort` as the typed Trading Strategy bid proposal seam, with no consumer. AGENTS.md names a Trading Strategy Agent whose numerical bid construction must not be performed by an LLM or hidden in orchestration. ADR-208 established the thin-delegate pattern for the Portfolio & Risk Agent.
- **Decision:**
  - The application owns `TradingStrategyAgent` in `energy_trading.application.agents.trading_strategy`, the tenth concrete application agent. It imports only `AgentName`, the published bid port and request, and canonical `MarketBid`.
  - The constructor takes exactly one required keyword-only `bid_port: TradingStrategyBidPort` and preserves it by identity. Keyword-only injection mirrors the existing agents and prevents positional mis-wiring; no concrete implementation is constructed or selected.
  - `name` returns the existing `AgentName.TRADING_STRATEGY`; `AgentName`, `AgentPort`, and `WorkflowState` are unchanged.
  - `async run(request: TradingStrategyBidRequest) -> tuple[MarketBid, ...]` awaits `propose_bids(request=request)` exactly once and returns that exact tuple. The agent structurally satisfies `AgentPort[TradingStrategyBidRequest, tuple[MarketBid, ...]]` without inheriting the Protocol.
  - Errors propagate unchanged: no retry, fallback, translation, synthetic bid, empty-tuple substitution, or logging. Retry and fallback belong to later orchestration.
  - An empty proposal tuple is returned unchanged. It does not imply risk approval, regulatory approval, commercial success, or permission to submit; the agent does not interpret why proposals are empty.
  - Bid construction, MW/price calculation, side/product/interval selection, eligibility and risk-acceptance policy, and verified market rules remain owned by a future concrete `TradingStrategyBidPort` implementation. The agent reads no forecasts, runs no risk assessment, inspects no `WorkflowState`, and submits or persists nothing.
  - The agent is not exported from `application/agents/__init__.py` and is not wired into LangGraph, `create_app()`, or API modules.
  - Two historical architecture tests were narrowly amended: `tests/architecture/test_trading_strategy_bid_boundary.py` now recognizes exactly `application/agents/trading_strategy.py` as the sole authorized agents-package and production consumer of the bid port (with a positive import check), keeping every other prohibition; `tests/architecture/test_orchestration_state_boundary.py` adds `"trading_strategy.py"` to its exhaustive, sorted agent-module inventory.
- **Consequences:** Trading Strategy now has a concrete application agent that future orchestration can invoke through the shared `AgentPort` verb. A bid-generation implementation, commercial-constraint contracts, a market gateway, persistence, Phase 4 / Risk & Bid graph wiring, and production composition remain absent, so Trading Strategy is not operational.

## ADR-214 — Trading Strategy bid proposal execution assembles explicit inputs and delegates through the generic agent port

- **Status:** Accepted; published with Chunk 204 at `4d9a2540d728d45057adbd26b364aa151d1ed8bf`, tag `chunk-204`.
- **Context:** ADR-212 published `TradingStrategyBidRequest` and `TradingStrategyBidPort`; ADR-213 published the thin `TradingStrategyAgent` over that port. ADR-209 established `PortfolioRiskExecutionService` as the application use case that reads forecasts and invokes the Portfolio & Risk agent. Trading Strategy needs an equivalent application seam that assembles its request without inventing risk, eligibility, or market policy that has not been verified.
- **Decision:**
  - The application owns `TradingStrategyExecutionService` in `energy_trading.application.orchestration.trading_strategy_execution`. It is a service, not an agent; `AgentName` still has exactly thirteen members and no agent count changes.
  - The constructor takes exactly one required keyword-only `bid_agent: AgentPort[TradingStrategyBidRequest, tuple[MarketBid, ...]]`, the existing generic agent contract, and preserves it by identity. The real `TradingStrategyAgent` satisfies it structurally; the service does not import or construct the concrete agent and does not depend on `TradingStrategyBidPort`.
  - `async execute` takes exactly seven required keyword-only canonical inputs — `workflow_id`, `portfolio_id`, `delivery_date`, `risk_assessment: RiskAssessment`, `forecasting_success: ForecastingSuccess`, `generation_availability`, and `regulatory_constraints` — constructs exactly one `TradingStrategyBidRequest` with every value forwarded by identity, awaits `bid_agent.run(request)` exactly once, and returns that exact `tuple[MarketBid, ...]` unchanged.
  - The risk assessment and forecasting success are explicitly supplied by the caller. The service does not inject `ForecastingSuccessReadPort` or `PortfolioRiskExecutionService`, does not retrieve forecasts, and does not run a risk assessment. Sequencing forecast → risk → bid belongs to future orchestration once a risk policy and bid-eligibility contract exist.
  - The proposal result is passed through. An empty tuple is returned unchanged and is not approval, commercial success, or permission to submit; no default bid is generated.
  - Failures propagate unchanged: published request validation fails before the agent is called, and agent exceptions propagate as the same instance with no `try`/`except`, retry, fallback, translation, or logging.
  - Implicit eligibility, bid approval, and market-policy assumptions are explicitly rejected. A valid `RiskAssessment` is not treated as trading authorization, no risk-approval gate is built on unverified domain fields (such as `risk_score`), no new risk status or eligibility enum is introduced, and no bid MW/price, side, product, interval, exposure, unit, or currency logic is added.
  - The service is not exported from `application/orchestration/__init__.py` and is not wired into LangGraph, `create_app()`, API composition, or `WorkflowState`.
  - Two historical architecture tests were narrowly amended: `tests/architecture/test_trading_strategy_bid_boundary.py` gains an exact path constant for `application/orchestration/trading_strategy_execution.py`, a positive test requiring that module to import `TradingStrategyBidRequest` and forbidding it from importing or naming `TradingStrategyBidPort`, calling `propose_bids`, or constructing `MarketBid`, and excludes only that exact file from the production-import check (the agent exception and all other prohibitions are unchanged); `tests/architecture/test_orchestration_state_boundary.py` adds `"TradingStrategyExecutionService"` to its exact, path-sorted orchestration-class inventory with the discovery mechanism unchanged.
- **Consequences:** Trading Strategy can now be invoked as an application use case from explicit canonical inputs through the shared `AgentPort` verb. A bid-generation implementation, risk-approval and eligibility policy, commercial-constraint contracts, a market gateway, persistence, an end-to-end Risk & Bid caller, Phase 4 graph wiring, and production composition remain absent, so Trading Strategy is not operational and this service does not authorize trading.

## ADR-215 — The forecast-to-risk-to-bid application handoff is verified end-to-end offline before any Risk & Bid runtime composition

- **Status:** Accepted; published with Chunk 205 at `0941bec11e01259bcd828775631e22a4b758ed05`, tag `chunk-205`.
- **Context:** ADR-210 (Chunk 200) proved offline that a compiled-graph forecasting success reaches `PortfolioRiskExecutionService`; ADR-211 (Chunk 201) added the API-owned `build_portfolio_risk_execution_service`; ADR-213 and ADR-214 (Chunks 203 and 204, the latter published at `4d9a2540d728d45057adbd26b364aa151d1ed8bf`, tag `chunk-204`) added `TradingStrategyAgent` and `TradingStrategyExecutionService`, which deliberately takes an already-obtained `RiskAssessment` and `ForecastingSuccess` from its caller. No evidence yet showed that these published pieces compose from forecasting through risk to bid proposals, and no Risk & Bid risk-acceptance or bid-eligibility policy exists on which a production coordinator could be based.
- **Decision:**
  - Verify the complete handoff with one offline test module only, `tests/unit/api/test_forecasting_to_trading_strategy_vertical_slice.py`, before introducing any runtime composition. No production source, coordinator, builder, abstraction, package export, LangGraph node or topology, FastAPI route or lifespan, configuration, or dependency changes.
  - Shared read-after-write identity is a requirement: the exact same `InMemoryForecastingReadAfterWriteContext` instance is the compiled graph's forecasting context and the `forecast_reader` passed to the real Chunk 201 builder, and the test reads the forecast it hands to Trading Strategy back through that same instance. No second forecast store is built, and the `ForecastingSuccess` seen by the assessment port and by the bid port must be the same object.
  - Real components are the compiled graph, the read-after-write wrapper, `PortfolioRiskExecutionService` (via the published builder), `PortfolioRiskAgent`, `TradingStrategyExecutionService`, and `TradingStrategyAgent`. Test doubles are limited to the two model ports, the assessment port, the bid port, recording forwarders over the published initial attempt source and terminal-fail policy, and inert Regulatory and Phase 2 collaborators. Fakes return Pydantic-validated canonical fixtures; no `model_construct`.
  - The forecast → risk → bid order is owned by test code. It is not promoted to a production coordinator, because sequencing, cross-step error policy, and the decision whether an assessment permits bidding require a verified risk policy that does not exist.
  - Treating a deterministic fake's `RiskAssessment` or `MarketBid` tuple as commercial approval is explicitly rejected. The fixtures demonstrate identity-preserving delegation only; they are not risk approval, trading eligibility, profitability, exchange acceptance, or authorization to submit, and an empty proposal tuple is not approval or market success.
  - Failure isolation is asserted as the published behavior: terminal forecasting failure blocks both downstream stages; an assessment failure blocks Trading Strategy; a bid-port failure propagates unchanged after one call without retry or default proposals and does not alter the published forecast or the produced assessment.
  - No historical architecture assertion needed to evolve.
- **Consequences:** The application-level Phase 3 → Portfolio & Risk → Trading Strategy path has end-to-end offline evidence for success, failure isolation, empty proposals, workflow isolation, and stage separation. Quantitative risk, bid generation, real market eligibility, a Risk & Bid coordinator, Phase 4 graph wiring, market gateway submission, and settlement remain absent, so the evidence does not authorize trading.

## ADR-216 — Trading Strategy execution is assembled by an API-owned construction-only builder from one caller-supplied bid port

- **Status:** Accepted; Chunk 206 published at `d6b98148f51322f43cfaf655d0598ee00950afd5`, tag `chunk-206`.
- **Context:** ADR-212, ADR-213, and ADR-214 (Chunks 202–204) added `TradingStrategyBidPort`, `TradingStrategyAgent`, and `TradingStrategyExecutionService`, and ADR-215 (Chunk 205, published at `0941bec11e01259bcd828775631e22a4b758ed05`, tag `chunk-205`) proved offline that they compose with the real forecasting graph and Portfolio & Risk chain when a test assembles the Trading Strategy objects by hand. ADR-211 (Chunk 201) already established the API-owned construction-only builder pattern for Portfolio & Risk. Trading Strategy had no equivalent explicit construction boundary, so every caller would repeat the agent → service wiring.
- **Decision:**
  - Add exactly one synchronous API composition function, `build_trading_strategy_execution_service` in `energy_trading.api.composition.trading_strategy_stack`, with exactly one required keyword-only dependency `bid_port: TradingStrategyBidPort` and return annotation `TradingStrategyExecutionService`.
  - A single required keyword-only port is the complete dependency set: `TradingStrategyExecutionService` reads no forecasts and runs no assessment (its caller supplies the already-obtained `RiskAssessment` and forecasting result at `execute` time), so the only collaborator the agent needs is the bid port. Keyword-only, default-free, and positional-rejecting signatures keep the caller's choice explicit; no optional gateway, configuration, policy, or settings parameter is added speculatively.
  - The builder constructs exactly one `TradingStrategyAgent(bid_port=bid_port)` and exactly one `TradingStrategyExecutionService(bid_agent=agent)`, forwards both by identity without wrapping or copying, and returns that service unchanged. It never calls `propose_bids`, `run`, or `execute`, and does not import or construct `TradingStrategyBidRequest`, `MarketBid`, `RiskAssessment`, or the forecasting result, because requests and proposals belong to execution time.
  - The builder imports only the three published application types. It is not exported from `api/composition/__init__.py`, not invoked by `create_app()`, HTTP routes, or LangGraph, and does not import or call the Chunk 201 Portfolio & Risk builder.
  - Implicit selection is explicitly rejected: the builder does not choose a concrete bidding engine, bid MW or price algorithm, trading-eligibility or commercial-limit rule, market policy, market gateway, persistence, retry, fallback, cache, registry, or singleton, and it adds no runtime wiring. A future concrete bid port is supplied by its caller.
  - Three historical architecture tests were narrowly amended because their API-wide and production-wide no-consumer scans necessarily rejected the builder. Each adds an exact path constant for `api/composition/trading_strategy_stack.py`, exempts only that file from those scans, and adds one positive test: `tests/architecture/test_trading_strategy_bid_boundary.py` requires the builder to import `TradingStrategyBidPort` and forbids it from importing or naming `TradingStrategyBidRequest`, naming `propose_bids`, or naming `MarketBid` (the agent and execution-service exceptions are unchanged); `tests/architecture/test_trading_strategy_agent_boundary.py` requires the builder to import `TradingStrategyAgent`, requires it to be the only API module that constructs the agent, and forbids `run` in it, while `app.py` is still checked; `tests/architecture/test_trading_strategy_execution_boundary.py` requires the builder to import `TradingStrategyExecutionService`, requires it to be the only API module that constructs the service, and forbids `execute` in it. No package, other API module, or unrelated rule was exempted.
- **Consequences:** Trading Strategy now has a deterministic, I/O-free construction boundary parallel to Portfolio & Risk. A concrete bid-port implementation, the bid-construction algorithm, risk-acceptance and eligibility policy, commercial-constraint contracts, a market gateway, persistence, a Risk & Bid coordinator, Phase 4 graph wiring, and production composition remain absent, so the builder does not make Trading Strategy operational or authorize trading.

## ADR-217 — Risk & Bid proposal output is an immutable application handoff record separate from risk approval, bid eligibility, and market submission

- **Status:** Accepted; Chunk 207 published at `d04fdf4dbc14ad5b9072100dd2837bc46a1eda13`, tag `chunk-207`.
- **Context:** ADR-207 through ADR-216 (Chunks 197–206) let a caller obtain, by explicit sequencing, an already-published `ForecastingSuccess`, a `RiskAssessment` from the Portfolio & Risk chain, and a `tuple[MarketBid, ...]` proposal from the Trading Strategy chain. No typed record carried those outputs together, so a future Risk & Bid proposal coordinator would have to invent an ad-hoc shape, and an untyped shape invites implicit "approved", "ready", or "submitted" semantics.
- **Decision:**
  - Add exactly one application-owned frozen, slotted, keyword-only dataclass, `RiskAndBidProposalHandoff` in `energy_trading.application.orchestration.risk_and_bid_proposal_handoff`, with exactly six required fields and no defaults: `workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `forecasting_success: ForecastingSuccess`, `risk_assessment: RiskAssessment`, and `bid_proposals: tuple[MarketBid, ...]`.
  - It lives in application orchestration beside `ForecastingSuccess` and the two execution services because it is a workflow-level aggregate of already-produced canonical outputs, not a port request (no port consumes it) and not a domain entity. It imports only `ForecastingSuccess`, `RiskAssessment`, `MarketBid`, and `EntityId`, so the dependency direction is unchanged, and no parallel domain model is introduced.
  - Validation mirrors the published Chunk 197 and Chunk 202 request dataclasses: nonblank string identifiers (not stripped), an exact `date` (excluding `datetime`), `isinstance` checks for the canonical forecasting aggregate and risk assessment, and an actual tuple of `MarketBid` (lists and foreign elements fail closed). An empty proposal tuple is structurally valid. `EntityId` keeps its existing constraints; no market-specific identity rule is added.
  - Every supplied value is preserved exactly: the original identifier strings, delivery date, forecasting object, risk assessment, proposal tuple, and each bid by identity and order. Nothing is copied, reconstructed, sorted, filtered, deduplicated, or aggregated, and no unverified cross-object consistency rule (for example delivery date versus `RiskAssessment.delivery_timestamp`, currencies, or horizons) is imposed.
  - The record is a data handoff only. Fabricated authorization flags (`approved`, `is_trade_authorized`), readiness or eligibility status, a fabricated market-status enum, submission or exchange-acceptance identifiers, settlement status, an implied success/failure policy, and any default eligibility rule are explicitly rejected. A present `RiskAssessment` is not risk approval, a present `MarketBid` is not submission eligibility, and an empty tuple is not risk acceptance, trading success, or regulatory clearance.
  - Excluded: a coordinator or execution service; invoking either agent, any forecasting reader, the assessment port, or the bid port; constructing canonical objects; exposure, profit, risk-limit, quantity, or price calculation; Armenian DAM or PSRC assumptions; commercial constraints; serialization, persistence, or I/O; retry, fallback, logging, cache, or singleton state; `WorkflowState`, `AgentName`, `AgentPort`, or graph changes; and any package export or runtime wiring.
  - Constraint discovered during implementation: `tests/architecture/test_orchestration_state_boundary.py::test_orchestration_package_does_not_introduce_concrete_agents` enforces an exact, ordered inventory of every class defined in `application/orchestration/`, so any new orchestration class fails it. With Architect approval, exactly one entry, `"RiskAndBidProposalHandoff"`, was inserted between `"RegulatoryIntelligenceWorkflowStep"` and `"WorkflowPhase"`, matching deterministic sorted-file discovery order. Exact equality, the traversal logic, every other entry, and the concrete-agent module inventory are unchanged, so the amendment recognizes a data contract without introducing a new agent or loosening the inventory assertion. The earlier production-wide text scans for the published agents, ports, and execution services pass unchanged because the new module does not name them.
- **Consequences:** A future Risk & Bid proposal coordinator has a typed, identity-preserving output shape that cannot silently carry approval or submission state. The concrete-agent count remains 10 of 13 and all thirteen canonical identities are unchanged. Quantitative risk, bid generation, verified eligibility, risk-acceptance policy, market submission, settlement, the coordinator itself, Phase 4 graph wiring, and production composition remain absent, so the record does not authorize trading.

## ADR-218 — Trading Strategy proposals are wrapped into the Risk & Bid handoff by an application service over explicit upstream results

- **Status:** Accepted; Chunk 208 published at `8c71a22f0e1513c8981583170c2ce9026cbeecd8`, tag `chunk-208`.
- **Context:** ADR-214 (Chunk 204) added `TradingStrategyExecutionService`, which returns a bare `tuple[MarketBid, ...]`, and ADR-217 (Chunk 207, published at `d04fdf4dbc14ad5b9072100dd2837bc46a1eda13`, tag `chunk-207`) added the immutable `RiskAndBidProposalHandoff` record, but nothing produced that record from a Trading Strategy result. Every caller would otherwise repeat the execute-then-wrap step and could drift on identity preservation or invent defaults on failure.
- **Decision:**
  - Add exactly one application-owned class, `TradingStrategyProposalHandoffService` in `energy_trading.application.orchestration.trading_strategy_proposal_handoff`, with exactly one required keyword-only constructor dependency `trading_strategy_service: TradingStrategyExecutionService` and one async `execute` taking exactly seven required keyword-only canonical inputs (`workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `risk_assessment: RiskAssessment`, `forecasting_success: ForecastingSuccess`, `generation_availability: tuple[GenerationAvailabilityRecord, ...]`, `regulatory_constraints: tuple[RegulatoryConstraint, ...]`) and return annotation `RiskAndBidProposalHandoff`.
  - Flow: `Caller-supplied RiskAssessment + ForecastingSuccess → TradingStrategyProposalHandoffService → TradingStrategyExecutionService → RiskAndBidProposalHandoff`. `execute` awaits the injected service exactly once with every input unchanged, then constructs exactly one handoff from the original workflow identity, portfolio identity, delivery date, `ForecastingSuccess`, `RiskAssessment`, and the exact returned proposal tuple, and returns it unchanged. The service does not construct a `TradingStrategyBidRequest` (the execution service owns that), an agent, or a bid port.
  - The forecast and risk assessment are explicitly caller-supplied rather than read or computed here: the published execution service already accepts them as inputs, reading forecasts would duplicate `ForecastingSuccessReadPort` responsibility, and calling `PortfolioRiskExecutionService` would make this a Risk & Bid coordinator, which is not authorized. Keeping both upstream results explicit preserves stage separation and leaves sequencing to a future coordinator.
  - Failures propagate unchanged: request-validation errors (before the bid port), bid-port exceptions (exact instance, one invocation), and the published handoff's own `TypeError` for nonconforming proposal data. No retry, fallback, default or empty proposal, partial handoff, logging, or persistence is introduced. An empty proposal tuple is carried as-is because the Chunk 207 contract allows it.
  - Implicit approval, risk acceptance, market eligibility inference, bid selection or optimization, pricing or volume calculation, submission, trade or settlement status, and any numerical policy are explicitly rejected. The returned handoff is a proposal result, not an authorized trading decision.
  - Excluded: `WorkflowState` fields, LangGraph nodes/edges/transitions, FastAPI, infrastructure, persistence, caching, singleton state, package exports, API composition, and runtime wiring. `AgentName`, `AgentPort`, and all domain contracts are unchanged; the service is not an agent.
  - Three historical architecture tests were narrowly amended because their exact inventories or production-wide no-consumer scans necessarily rejected the new service: `tests/architecture/test_orchestration_state_boundary.py` gains exactly one `"TradingStrategyProposalHandoffService"` entry after `"TradingStrategyExecutionService"` (sorted-file discovery order) with exact equality and the concrete-agent inventory unchanged; `tests/architecture/test_trading_strategy_execution_boundary.py` exempts only `application/orchestration/trading_strategy_proposal_handoff.py` from its production-wide import scan (the Chunk 206 API exception is unchanged) and adds one positive test requiring that module to import the service, await `self.<attr>.execute` exactly once, construct neither the service nor `TradingStrategyAgent`, never name `propose_bids` or the bid port, and be the only application importer; `tests/architecture/test_risk_and_bid_proposal_handoff_boundary.py` exempts only the same module from its no-consumer scan and adds one positive test requiring it to import the handoff, construct it exactly once with keyword-only fields in contract order, only after its single `await`, and be the only production constructor. No package or other module was exempted, and every original immutability and no-approval assertion is unchanged.
- **Consequences:** Trading Strategy now has an application path that returns a canonical `RiskAndBidProposalHandoff` from externally supplied risk and forecast results. The concrete-agent count remains 10 of 13. Quantitative risk, a concrete bid-port implementation, bid algorithms, verified eligibility and risk-acceptance policy, the Risk & Bid coordinator, Phase 4 graph wiring, production composition, market submission, and settlement remain absent, so the service does not authorize trading.

## ADR-219 — The Trading Strategy proposal handoff stack is composed by an API-owned builder that reuses the published execution-stack builder

- **Status:** Accepted; Chunk 209 published at `926c0dd2d2632433cc94b4db8076a8d5ca04cda3`, tag `chunk-209`.
- **Context:** ADR-218 (Chunk 208, published at `8c71a22f0e1513c8981583170c2ce9026cbeecd8`, tag `chunk-208`) added `TradingStrategyProposalHandoffService` with no composition path, and ADR-216 (Chunk 206) already owns construction of `TradingStrategyAgent` and `TradingStrategyExecutionService` from one caller-supplied bid port. A caller wanting the handoff service would otherwise repeat that agent and execution-service construction.
- **Decision:**
  - Add exactly one API-owned synchronous function, `build_trading_strategy_proposal_handoff_service` in `energy_trading.api.composition.trading_strategy_proposal_handoff_stack`, with exactly one required keyword-only `bid_port: TradingStrategyBidPort` and return annotation `TradingStrategyProposalHandoffService`.
  - Flow: `Caller-supplied TradingStrategyBidPort → Chunk 209 builder → Chunk 206 builder → TradingStrategyExecutionService + TradingStrategyAgent → TradingStrategyProposalHandoffService`. The builder calls `build_trading_strategy_execution_service(bid_port=bid_port)` exactly once, passes the exact returned execution service into exactly one `TradingStrategyProposalHandoffService(trading_strategy_service=...)`, and returns it unchanged.
  - The Chunk 206 builder is reused rather than duplicated: reconstructing `TradingStrategyAgent` and `TradingStrategyExecutionService` here would create a second owner of the same assembly, let the two stacks drift, and widen the set of API modules that import the agent and execution service. Nesting keeps one assembly owner per layer of the stack.
  - Construction only: no `execute`, `run`, or `propose_bids` call; no request, bid, risk, forecast, or handoff construction. A `RiskAndBidProposalHandoff` exists only after a separate caller executes the returned service.
  - Rejected: implicit bidding-engine or bid-port selection, environment- or configuration-driven dependencies, registries, singletons, caches, retry, fallback, error translation, logging, background tasks, a Risk & Bid coordinator, and runtime wiring into `create_app()`, HTTP routes, or LangGraph. Package exports, `WorkflowState`, `AgentName`, `AgentPort`, domain contracts, and the published application services are unchanged.
  - Four historical architecture tests were narrowly amended because their exact-path consumer scans necessarily rejected the new module, each exempting only `api/composition/trading_strategy_proposal_handoff_stack.py` and adding one positive test: `tests/architecture/test_trading_strategy_bid_boundary.py` (the module imports `TradingStrategyBidPort` only, never `TradingStrategyBidRequest`, `propose_bids`, or a `MarketBid` construction; Chunk 203, 204, and 206 exceptions preserved); `tests/architecture/test_trading_strategy_proposal_handoff_boundary.py` (the module imports and constructs the service exactly once, never names `execute`, `run`, `propose_bids`, or `RiskAndBidProposalHandoff`, and is the sole production constructor); `tests/architecture/test_trading_strategy_stack_boundary.py` (the module calls the Chunk 206 builder exactly once with `bid_port=bid_port`, constructs neither the agent nor the execution service, and is the sole production importer of the builder; the original builder's construction-only assertions are unchanged); and, with separate Architect approval after the initial scope was exceeded, `tests/architecture/test_trading_strategy_execution_boundary.py`.
  - The execution-boundary amendment addresses a false positive: its API-wide raw-text scan for `trading_strategy_execution` matched part of the legitimate builder identifier `build_trading_strategy_execution_service`. The new module calls that existing API composition builder and does not depend directly on the underlying execution service. The exception is constrained to that one exact file: AST checks require exactly one non-aliased import of the builder from `energy_trading.api.composition.trading_strategy_stack` and exactly one keyword call forwarding `bid_port`, and only those two verified source spans are blanked before the unchanged raw-text check runs, so any other occurrence still fails. The module must still not import `energy_trading.application.orchestration.trading_strategy_execution` or name `TradingStrategyExecutionService`, and one positive test verifies this. The original protection against direct execution-service construction inside the API layer (`test_only_the_trading_strategy_stack_constructs_the_service_inside_api`) is unchanged. No package or directory was exempted.
- **Consequences:** The Trading Strategy proposal handoff stack is constructible from one caller-supplied bid port through a single entry point. The concrete-agent count remains 10 of 13. A concrete bid-port implementation, bid algorithms, quantitative risk, verified eligibility and risk-acceptance policy, the Risk & Bid coordinator, Phase 4 graph wiring, production composition, market submission, and settlement remain absent, so the builder does not authorize trading.

## ADR-220 — The forecasting-to-Risk-and-Bid proposal handoff is verified offline with test-owned sequencing, and cross-read forecast identity is treated as an in-memory property only

- **Status:** Accepted; Chunk 210 published at `befb3d02f86f895e492761a9b65dbc52b41ff297`, tag `chunk-210`.
- **Context:** ADR-219 (Chunk 209, published at `926c0dd2d2632433cc94b4db8076a8d5ca04cda3`, tag `chunk-209`) made the Trading Strategy proposal handoff stack constructible from one bid port, and ADR-211 (Chunk 201) does the same for Portfolio & Risk execution. No evidence yet showed the real compiled forecasting graph, both published stacks, and the published `RiskAndBidProposalHandoff` contract working together. `PortfolioRiskExecutionService` reads its own forecast, while `TradingStrategyProposalHandoffService` receives an already-obtained one, so the path contains two independent forecast reads.
- **Decision:**
  - Add exactly one test module, `tests/unit/api/test_forecasting_to_risk_and_bid_proposal_handoff_vertical_slice.py`, and no production code, port, abstraction, configuration, dependency, architecture test, or graph change.
  - Use the real compiled graph, the real Chunk 190/191/201/209 builders, both real execution services, both real agents, the real proposal handoff service, the real in-memory read-after-write wrapper, and the real handoff contract. Deterministic fakes are confined to the two model ports, the assessment port, and the bid port (plus inert unrelated graph collaborators and recording forwarders over the published initial attempt source and failure policy).
  - The graph and the Portfolio & Risk reader use the same wrapper instance; the risk reader is a test-only recording forwarder whose delegate is that exact instance. The test makes a second, separate read for the snapshot it supplies to Trading Strategy. Critical handoff assertions use object identity, never value equality, and the forecast aggregate is never reconstructed or re-forecast.
  - The test owns the forecast → risk → bid order; production does not. Failure isolation expectations: forecasting failure blocks every downstream stage through the published missing-success error; assessment and bid-port failures propagate as the same exception instance with no retry, fallback, synthetic assessment, default bids, or partial handoff; nonconforming bid-port output is rejected by the unchanged handoff contract; an unknown workflow identity fails closed rather than selecting another workflow's result.
  - Snapshot consistency limitation: identity across the two reads holds only because the in-memory wrapper keeps the first published object. It does not establish atomic, versioned, or consistent reads from a future mutable durable store. Rejected in this chunk: caches, snapshot registries, version tokens, new ports, modified execution-service signatures, transaction managers, locks, and a production coordinator.
- **Consequences:** The full local Phase 3 → Phase 4 proposal path has integration evidence ending in the published `RiskAndBidProposalHandoff`. The concrete-agent count remains 10 of 13. Production snapshot consistency, a Risk & Bid coordinator, Phase 4 graph wiring, a quantitative risk engine, a concrete bid-port implementation, risk-approval and bid-eligibility policy, market submission, and settlement remain absent; the fixture assessment and bids are not risk approval or authorization to trade. Before automatic Risk & Bid coordination, a separate decision must bind assessment and bid proposal to the same immutable forecast snapshot.

## ADR-221 — Portfolio & Risk execution gains an explicit-forecast entry point while the legacy reader API is preserved

- **Status:** Accepted. Chunk 211 was published at `8915d88f24dc9d8a5412135081742ac715ffff32`, tag `chunk-211`.
- **Context:** ADR-220 (Chunk 210, published at `befb3d02f86f895e492761a9b65dbc52b41ff297`, tag `chunk-210`) recorded that `PortfolioRiskExecutionService.execute` reads its own forecast through `ForecastingSuccessReadPort`, while `TradingStrategyProposalHandoffService` already accepts an explicitly supplied `ForecastingSuccess`. A future Risk & Bid coordinator would therefore have to perform two independent reads and could observe different snapshots if a durable store changed between them. ADR-220 required a separate decision before automatic coordination binds assessment and bid proposal to one forecast.
- **Decision:**
  - Add exactly one public async method, `execute_with_forecast`, to the existing `PortfolioRiskExecutionService` in `energy_trading.application.orchestration.portfolio_risk_execution`, with seven required keyword-only parameters (`workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `forecasting_success: ForecastingSuccess`, `generation_availability: tuple[GenerationAvailabilityRecord, ...]`, `hydro_resources: tuple[HydroRecord, ...]`, `regulatory_constraints: tuple[RegulatoryConstraint, ...]`) and return annotation `RiskAssessment`. It constructs exactly one published `PortfolioRiskAssessmentRequest` from the exact supplied values, awaits the injected generic risk agent's `run(request)` exactly once, returns the exact assessment, and never calls `ForecastingSuccessReadPort`.
  - Preserve the legacy reader API: the class, constructor, injected dependencies, and public `execute` signature are unchanged. `execute` awaits `get_success(workflow_id=workflow_id)` exactly once and forwards that exact object with every caller input to `self.execute_with_forecast(...)` exactly once. Existing callers (the Chunk 201 builder's consumers and the Chunk 200/205/210 vertical slices) need no change.
  - Request assembly has a single owner: the request-construction and agent-delegation logic moved into `execute_with_forecast` rather than being duplicated, so the two entry points cannot drift.
  - Failures propagate unchanged: missing or unavailable forecasts in the legacy path before the explicit path is entered, published request validation (including a non-`ForecastingSuccess` forecast) before agent invocation, and agent errors as the same instance. No retry, fallback, synthetic assessment, partial success, logging, or exception translation is added. The service keeps no per-execution forecast state on `self`, so concurrent executions remain independent.
  - The caller is responsible for obtaining the intended forecast for the workflow; no forecast-to-workflow identity validation is invented from `forecast_run_id`, model timestamps, or other unrelated fields.
  - Rejected: new application ports or domain DTOs, a second Portfolio Risk execution service, snapshot registries, mutable caches, version tokens or generated forecast identifiers, persistence or transaction support, a durable forecasting store, a Risk & Bid coordinator, LangGraph nodes or phase transitions, risk-approval or bid-eligibility gates, quantitative risk, exposure or VaR calculation, bid algorithms, market submission, settlement, configuration, dependencies, and environment variables. `PortfolioRiskAgent`, `PortfolioRiskAssessmentRequest`, `ForecastingSuccessReadPort`, `WorkflowState`, the Trading Strategy services, and API composition are unchanged.
  - The historical `tests/architecture/test_portfolio_risk_execution_boundary.py` was narrowly amended because its exact method inventory, exact `execute` body shape, and exact import allowlist necessarily rejected the change: the allowlists gain only `energy_trading.application.orchestration.forecasting_success` / `ForecastingSuccess`; the method inventory gains `execute_with_forecast`; the single read-construct-delegate body test is replaced by tests asserting `execute` reads once and forwards once to `self.execute_with_forecast` with the exact seven keywords, `execute_with_forecast` constructs the request once and runs the agent once with no reader or `get_success` reference, exactly one `PortfolioRiskAssessmentRequest` construction exists in the class, and neither method writes to `self`. All forbidden-import prefixes, forbidden identifiers and type names, control-flow and arithmetic prohibitions, and production-wiring restrictions are unchanged.
- **Consequences:** A future Risk & Bid caller can read one forecast and reuse that exact `ForecastingSuccess` object for both risk assessment and bid proposal, so the in-memory identity coincidence ADR-220 relied on is no longer required for that pattern. Chunk 212 verifies this pattern offline. A production coordinator and durable-store snapshot guarantees remain future work. The concrete-agent count remains 10 of 13. Quantitative risk, a concrete assessment or bid-port implementation, risk-approval and bid-eligibility policy, Phase 4 graph wiring, production composition, market submission, and settlement remain absent.

## ADR-222 — Verify caller-owned single-read Risk & Bid proposal sequencing offline

- **Status:** Accepted. Chunk 212 was published at `cae3db005c3288956dacb6ff1eec6f757df0a134`, tag `chunk-212`.
- **Decision:** Add one integration scenario around the compiled forecasting graph and existing risk and proposal handoff stacks. The test caller reads once, reuses the returned forecast for both requests, and passes the exact returned assessment into the proposal handoff. Assert the complete recorded read, assessment, and bid sequence and object identity at the handoff.
- **Consequences:** This evidence covers caller-owned sequencing with the in-memory reader and deterministic ports. Production orchestration and durable-store snapshot guarantees remain open.

## ADR-223 — Own the single-read Risk & Bid proposal sequence in an application service

- **Status:** Accepted. Chunk 213 was published at `a5b0effaf29f116076dbc2b32c6fce976a66e438`, tag `chunk-213`.
- **Decision:** Inject `ForecastingSuccessReadPort`, `PortfolioRiskExecutionService`, and `TradingStrategyProposalHandoffService` into one unwired service. `RiskAndBidProposalExecutionService` owns one workflow-keyed forecast read, then explicit Portfolio Risk execution, then Trading Strategy proposal handoff execution. It passes the same forecast to both services, passes the returned assessment into the proposal call, and returns the exact handoff. Hydro resources go only to risk. Each failure propagates unchanged and stops the sequence. The reader owns workflow-key lookup, and the downstream services own request assembly and validation.
- **Consequences:** The service is unwired. The handoff carries proposals only and confers no risk approval, bid eligibility, or authorization to submit to the market. Object reuse applies to one call. Durable-store snapshot guarantees remain open. The Architect authorized five historical test amendments. Four add only `risk_and_bid_proposal_execution.py` to the respective import scans and verify the typed read, explicit assessment, handoff return annotation, and directly returned awaited proposal result. The fifth adds the class to the exact orchestration inventory. Reader implementation checks and the exclusive construction checks for the two downstream services and the handoff still apply.
- **Verification (Chunk 214, published at `d9a41edf1e2ee776a63f5896c44d89feb33ec704`, tag `chunk-214`).** One offline success scenario exercises the coordinator with both real downstream services, a shared recording reader, and deterministic assessment and bid ports. It verifies the single workflow-keyed read and object identity through the handoff.
- **Verification (Chunk 219, published at `b97baf742258792ca4f319fc4ecaf2b472f76848`, tag `chunk-219`).** `tests/unit/api/test_recorded_inputs_to_risk_and_bid_proposal_handoff.py` verifies the test-owned caller with workflow-keyed reads of results written by the real ingestion workflow step and regulatory node and step. Both reads succeed before coordinator invocation, with no required order between them. The caller forwards the returned state's identity and canonical tuples and returns the exact proposal handoff, while the coordinator retains one forecast read. The test covers distinguishable workflows, missing records blocking coordinator invocation, and recorded empty regulatory constraints reaching both requests.

## ADR-224 — Read recorded parallel ingestion success through a separate workflow-keyed application port

- **Status:** Accepted. Chunk 215 is published at `e999d6c9c6852c064b90d73323399b6514c39708`, tag `chunk-215`.
- **Context:** The future application-level workflow continuation after forecasting owns the Risk & Bid proposal call and receives its proposal handoff. It needs the generation-availability and hydro records for the same workflow. `ParallelIngestionWorkflowContextPort.record_success` records the existing all-five-success aggregate outside `WorkflowState`. ADR-203 establishes a separate read contract for recorded forecasting success.
- **Decision:** Application owns `ParallelIngestionSuccessReadPort` in `energy_trading.application.orchestration.parallel_ingestion_success_read`. This non-generic `Protocol` defines only `async get_success(self, *, workflow_id: str) -> ParallelIngestionSuccess`. An implementation must look up the explicitly named workflow, return its recorded canonical aggregate, and fail closed with the existing `ResourceNotFoundError` when that result is missing. Missing success must never become fabricated empty records. Recording remains with the existing write context, and the published aggregate and `WorkflowState` keep their current shapes.
- **Consequences:** The future continuation has a storage-neutral ingestion read contract. The test-only structural fake checks workflow isolation and missing-result behavior. Production retrieval, regulatory result reading, continuation execution, coordinator composition, and graph wiring remain open.

## ADR-225 — The local ingestion context reads the success it recorded

- **Status:** Accepted. Chunk 216 is published at `71e19846a81ff6c6f894bf18da7ef44fba4213fc`, tag `chunk-216`.
- **Context:** ADR-224 defines the separate application read contract. The local/dev ingestion context owns the accepted aggregate and resolves plans independently of success records.
- **Decision:** The same `InMemoryParallelIngestionWorkflowContext` instance structurally serves `ParallelIngestionWorkflowContextPort` and `ParallelIngestionSuccessReadPort`. Its keyword-only `get_success` reads the exact workflow ID from the mapping used by `record_success`, under the existing lock. It returns the accepted object directly. A missing success raises `ResourceNotFoundError` with a fixed message and suppressed key-error context.
- **Consequences:** The guarantee is same-instance, in-process retrieval. An equivalent retry and a rejected conflict preserve the first accepted object. The real workflow-step round trip exercises this contract offline. Production storage and runtime composition remain open.

## ADR-226 — Read the recorded regulatory result by exact workflow ID

- **Status:** Accepted and published at `52719f5266d0874eca1191f3b812bd9e0d3c31e4`, tag `chunk-217`.
- **Context:** The future Risk & Bid continuation needs the regulatory constraints recorded for its workflow. The existing regulatory node records the canonical result through the snapshot-based workflow context.
- **Decision:** Within the context shared by the regulatory writer and the continuation, `workflow_id` is the sole lookup key for one authoritative `RegulatoryIntelligenceResult`. The application-owned `RegulatoryIntelligenceResultReadPort` exposes only `async get_result(*, workflow_id: str) -> RegulatoryIntelligenceResult` and uses the exact supplied ID. A recorded result may contain an empty constraints tuple. An absent record raises `ResourceNotFoundError`. A recorded empty result carries no regulatory clearance.
- **Consequences:** A shared test-only recorder and reader exercises the contract with the real regulatory node and step. ADR-227 defines the subsequent local/dev implementation. Production retrieval and runtime wiring remain open.

## ADR-227 — Retain the first regulatory result in the offline workflow context

- **Status:** Accepted and published at `ee877367f6320b2acc9a9e7d7298a9855947beb4`, tag `chunk-218`.
- **Context:** ADR-226 defines an exact workflow-ID read. An offline caller needs to provide a prepared request and retrieve the result recorded by the real node.
- **Decision:** The offline caller supplies prepared requests with explicit query text and limits, keyed by exact workflow ID. `InMemoryRegulatoryIntelligenceWorkflowContext` copies the request mapping and serves reads and writes on the same process-local instance. It retains the first result object, accepts value-equal repeats, and rejects differing repeats with `ConflictError`. A recorded empty result conveys no regulatory clearance. Under one lock, the adapter uses canonical result equality, including constraint tuple order. Missing requests and missing results independently raise `ResourceNotFoundError`.
- **Consequences:** The read returns the retained object for the lifetime of the same instance in the same process. A repeated node invocation still executes the step before recording. Production storage and runtime composition remain open.

## ADR-228 — The recorded-input proposal continuation owns its eligibility check

- **Status:** Accepted. Chunk 220 is published at `b933bf621d22296e4336c751cef3983ff6018ee3`, tag `chunk-220`.
- **Context:** Chunk 219 verified an offline test caller after the forecasting transition. The graph ends at that transition, so direct callers of a public application entry point need an eligibility boundary before recorded-input access.
- **Decision:** Application owns the standalone async function `continue_to_proposals`. It requires `WorkflowPhase.RISK_AND_BID` and `WorkflowStatus.RUNNING` and raises the existing `InvalidRequestError` before either reader or the coordinator is called if the state is ineligible. It uses the caller-supplied ingestion and regulatory read ports for the exact workflow ID, awaits both successful reads before invoking the supplied coordinator, and leaves read order unspecified. It forwards the identity and original canonical tuples and returns the exact handoff. Missing-record errors propagate, and a recorded empty regulatory result passes through.
- **Consequences:** The coordinator owns the single forecast read, and the proposal handoff service owns handoff construction. The four historical architecture checks permit the exact module's typed references and delegated calls. The orchestration class inventory stays unchanged. Offline coverage calls the public function directly. The graph still ends after forecasting, and the handoff conveys no regulatory clearance, risk approval, bid eligibility, or authority to submit to the market.

## ADR-229 — The offline proposal walkthrough owns contexts for one invocation

- **Status:** Accepted. Chunk 221 is published at `34283211f0522139937ee1d173a6cd47bf8eea66`, tag `chunk-221`.
- **Context:** ADR-228 established the guarded continuation, and Chunk 220 exercised it through a test-owned caller. An explicit fixture walkthrough needs a caller that preserves the instances used to record the three results.
- **Decision:** `scripts/run_proposal_walkthrough.py` owns the process-local contexts from assembly through the returned handoff. It supplies the two upstream write contexts as the continuation's readers and shares one forecasting read-after-write wrapper between the forecasting step and the coordinator. Assembly uses the published Portfolio Risk and proposal-handoff builders and the coordinator's existing constructor. The caller runs the existing steps and graph with deterministic fixture ports and awaits `continue_to_proposals` once with the graph-returned state.
- **Consequences:** One explicit invocation returns the exact fixture proposal handoff. The coordinator remains responsible for the single forecast read. The guarantee is limited to that invocation, and the graph still ends after forecasting. Production orchestration and durable result storage remain open.

## ADR-230 — The offline walkthrough enters forecasting with the ingestion graph result

- **Status:** Accepted. Chunk 222 is published at `2e1759e37d10023e66fef4c778cb4827c170c69e`, tag `chunk-222`.
- **Context:** Chunk 221 called ingestion directly and synthesized the forecasting entry from the initial snapshot. The existing ingestion graph route already applies the success transition or returns terminal failure.
- **Decision:** The caller runs the regulatory node directly and invokes the existing graph at `ingestion/running`. For a returned `forecasting/running` state, it invokes the same graph again with the entire reconstructed snapshot. It raises `InvalidRequestError` for any other first result and includes the expected and actual phase/status. Exceptions raised by either invocation propagate unchanged. The existing continuation checks eligibility for the second result.
- **Consequences:** A handled `ingestion/failed` result stops the walkthrough before forecasting or proposals. The success path exercises the existing ingestion transition and preserves the exact proposal handoff.

## ADR-231 — Application caller owns entry into ingestion

- **Status:** Accepted design. Documentation-only Chunk 223 is published at `eaf6f3915b9fb1c9318a62830068ea7a9df81dbf`, tag `chunk-223`. Published Chunk 245 implements standalone offline enforcement. Production integration remains open.
- **Context:** ADR-127 makes the current CONTRACT graph route terminal. It runs the Regulatory Intelligence node and ends at `CONTRACT/RUNNING`. ADR-230 documents how the published Chunk 222 walkthrough explicitly selects `INGESTION/RUNNING` for its prepared offline fixture. Both behaviors remain valid.
- **Decision:** A future application-layer caller responsible for completing CONTRACT owns the business transition from `CONTRACT/RUNNING` to `INGESTION/RUNNING`. Regulatory Intelligence supplies its recorded regulatory result, and Pricing & Sales supplies a typed commercial result. The caller requires both results and a separate, explicit positive phase-completion decision for the same `workflow_id`. Successful execution or storage of the results alone does not supply that decision.

| Evidence or outcome | Caller behavior |
| --- | --- |
| The regulatory result has populated constraints, the required typed commercial result is present, and the completion decision is explicitly positive, all for the same `workflow_id` | Permit entry into INGESTION. |
| Both results are present and the completion decision is absent or negative | Stop before ingestion. |
| The recorded regulatory result has `constraints=()` | Preserve the successful read and stop before ingestion, even with the other inputs present. Criteria that could later make an empty result acceptable remain open. |
| A required result is absent or belongs to another workflow, or the completion decision belongs to another workflow | Stop before ingestion. Evidence or a decision from another workflow cannot authorize this workflow. |
| Obtaining or recording a required result raises an error | Propagate the error and stop before ingestion. |

“Stop before ingestion” specifies only the control outcome. Retry policy, persistence, and any terminal workflow status remain open. A positive completion decision authorizes ingestion entry only and conveys no regulatory clearance, risk approval, bid eligibility, or market submission authority.

The [commercial result](DATA_CONTRACTS.md#planned-pricing--sales-commercial-result) and [acceptance cases](TESTING_STRATEGY.md#planned-contract-completion-acceptance-cases) are design references for future implementation.

## ADR-232 — Pricing & Sales uses evidence available before bidding

- **Status:** Accepted design awaiting implementation. Documentation-only Chunk 224 is published at `878be8ef7992cb526781b17a947a644f15b56e3f`, tag `chunk-224`.
- **Context:** The [official source notes](DATA_CONTRACTS.md#armenian-wholesale-market-source-evidence) distinguish a DAM order from the transaction concluded after clearing and describe confirmation in the separate direct-contract segment.
- **Decision:** When Aram prepares a proposal for a given DAM auction, Pricing & Sales may use an existing commercial position only to the extent that evidence already available supports the applicable participant, buy or sell direction, quantity, and delivery period. A previously confirmed position may qualify when its source establishes its meaning and applicability at decision time. The accepted quantity for the same auction becomes available after clearing, so it is ineligible as prior evidence for the order that went into that auction. Public aggregate results and a synthetic `MarketBid` cannot establish a specific participant’s commitment.
- **Consequences:** The commercial result provides evidence for the workflow. [ADR-231](#adr-231--application-caller-owns-entry-into-ingestion) separately requires an explicit positive CONTRACT-completion decision. The result schema, time representation, and contract-specific units and intervals remain open. The [future acceptance case](TESTING_STRATEGY.md#planned-pre-bid-commercial-evidence-acceptance-case) exercises the evidence timing rule.

---

## ADR-233 — The offline walkthrough selects previous-day load persistence

- **Status:** Accepted. Chunk 225 is published at `fed4adeace322387065ce44f1875bf31aa93ca6d`, tag `chunk-225`.
- **Context:** The standalone caller from ADR-229 supplied a fixed consumer-load value. [ADR-142](#adr-142--first-consumer-load-numerical-baseline-is-exact-previous-day-persistence) provides a deterministic model through the existing Consumer Load Forecast port.
- **Decision:** The standalone script selects `PreviousDayPersistenceConsumerLoadForecastModel` at its existing injection point. Its default 3.0 MW load observation is at 2026-09-30 16:00 UTC for delivery at 2026-10-01 16:00 UTC. The generation time is 2026-10-01 10:00 UTC.
- **Consequences:** The handoff carries the exact-lag forecast computed from fixture history. Ingestion outputs, regulatory provider outputs, DAM price forecast, risk assessment, and bid proposals come from deterministic fixtures. The acceptance case checks selection for the fixed horizon. Forecast accuracy and generation-time coverage for arbitrary horizons remain unverified.


---

## ADR-234 — The offline walkthrough selects previous-day DAM price persistence

- **Status:** Accepted. Chunk 226 is published at `cdcbffa84164765d037f9a3f3645c6e4e9eef45c`, tag `chunk-226`.
- **Context.** [ADR-180](#adr-180--first-dam-price-numerical-baseline-is-exact-previous-day-persistence) established the exact-lag DAM baseline and left it unwired. [ADR-198](#adr-198--forecasting-execution-composition-constructs-agents-and-the-parallel-executor-from-injected-model-ports) leaves the model choice with the caller. [ADR-233](#adr-233--the-offline-walkthrough-selects-previous-day-load-persistence) records this walkthrough's existing Consumer Load model choice.
- **Decision.** The standalone script injects the existing `PreviousDayPersistenceDAMPriceForecastModel` through `dam_price_model`. The default synthetic `fixture-market` observation is 42.00 AMD/MWh at 2026-09-30 16:00 UTC. Generation is 2026-10-01 10:00 UTC and delivery is 2026-10-01 16:00 UTC. This approval applies only to the standalone caller. The historical decisions in ADR-180, ADR-198, and ADR-233 are preserved.
- **Consequences.** The returned handoff carries the selected fixture price. The two-run acceptance case exercises exact-lag selection from synthetic history at this fixed horizon. Real-time price availability and forecast accuracy remain unverified. The bid limit remains a separate 46.00 AMD/MWh fixture.


---

## ADR-235 — Synthetic pre-bid position for one delivery interval

- **Status:** Example accepted and published in Chunk 227 at `65ef54b344d4693e77d2159ac0055447eda6eeac`, tag `chunk-227`. Alex approved the standalone implementation, which is published in Chunk 228 at `da5c9f47026aae94d6247c9d2773ed6ab247d770`, tag `chunk-228`.
- **Decision.** Use one caller-supplied, explicitly [synthetic position](DATA_CONTRACTS.md#synthetic-pre-bid-position) to specify the inputs and expected gross margin for a fixed-price sale whose full volume still needs to be purchased for one delivery interval. Use it only as an offline example. It supplies no verified commercial evidence. [ADR-232](#adr-232--pricing--sales-uses-evidence-available-before-bidding) governs pre-bid evidence, and [ADR-231](#adr-231--application-caller-owns-entry-into-ingestion) still requires a separate, explicit positive CONTRACT-completion decision for the same workflow.
- **Consequences.** The position and its matching rules describe the example without selecting a Python schema, extending the assessment request, or changing the semantics of `RiskAssessment.expected_margin`. The [acceptance cases](TESTING_STRATEGY.md#acceptance-cases-for-the-synthetic-pre-bid-position) describe the expected eligibility and calculation outcomes. Chunk 228 implements this example in the standalone caller's assessment fixture with an independently supplied cutoff. The existing proposal path carries the assessment and its optional margin into the handoff. Published Chunk 229 exposes the returned values in the offline CLI. The margin still describes the synthetic purchase exposure, and the independent proposal still comes from the fixture. Production commercial input and risk policy remain open.

---

## ADR-236 — Explicit synthetic position evidence for purchase-shortfall coverage

**Status.** Accepted and published in documentation-only Chunk 230 at `972a89431671826e40fe36329654460b4b72c7de` (tag `chunk-230`). Published Chunk 231 exercises all three examples in the standalone walkthrough.

**Context.** At decision time the walkthrough shared one fixture object across the assessment and proposal ports. The assessment used its privately held position. `TradingStrategyBidRequest` carries the forecast and assessment.

**Decision.** The offline caller owns supplying explicit synthetic position evidence to a future strategy considering purchase-shortfall coverage. The evidence must let the strategy identify the obligation, outstanding purchase energy in MWh, workflow, seller's association with the assessed portfolio, delivery interval, and whether the terms were available by the proposal cutoff. Use the [ADR-235](#adr-235--synthetic-pre-bid-position-for-one-delivery-interval) [fixture, matching rules, and timestamps](DATA_CONTRACTS.md#synthetic-pre-bid-position).

1. Explicitly supplied matching evidence establishes the synthetic need to purchase 2 MWh for 2026-10-01 16:00–17:00 UTC. The strategy may consider coverage. This outcome produces no order and grants no order authorization.
2. Absent or nonmatching evidence leaves the strategy without a basis for a coverage proposal for that position. This conclusion applies only to coverage of that position. The existing independent SELL 5.0 MW fixture proposal can still be returned.

**Scope.** ADR-235 limits this decision to the offline fixture. [ADR-231](#adr-231--application-caller-owns-entry-into-ingestion) still requires a separate, explicit positive CONTRACT-completion decision for the same workflow. At the time of this decision, the Python schema, transport mechanism, bid sizing, MW conversion policy, limit-price rule, margin-sign policy, and submission authority remained open. See the [executed offline examples](TESTING_STRATEGY.md#chunk-231-offline-purchase-shortfall-coverage) and the subsequent [ADR-237](#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval) for sizing this one example.

---

## ADR-237 — Size the synthetic purchase shortfall over its delivery interval

**Status.** Approved by Alex in published documentation-only Chunk 232. Published Chunk 233 implements the calculation for display in the standalone `--show-coverage` CLI.

**Decision.** The offline caller supplies the explicit [ADR-235 synthetic position](#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). [ADR-236](#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage) establishes whether that evidence identifies a matching purchase need. For this one example, a future offline coverage proposal would cover all outstanding energy at constant power over the position's explicit UTC delivery interval. Absent evidence or the existing wrong-workflow evidence yields no coverage quantity.

- Obligation `fixture-sale-obligation` has 2 MWh of outstanding purchase energy.
- The position starts at 16:00 UTC and ends at 17:00 UTC on 2026-10-01. Its endpoints give 3,600 seconds of elapsed time, or 1 hour.
- The future coverage quantity in `MarketBid.quantity_mw` is `2 MWh / 1 h = 2 MW`.
- The energy check is `2 MW × 1 h = 2 MWh`.

**Scope.** This decision applies only to this synthetic position and interval. Bid-limit selection, coverage bid creation, production sizing, and submission authority remain open. See the [Chunk 232 acceptance criteria](TESTING_STRATEGY.md#chunk-232-future-acceptance-criteria-for-synthetic-purchase-coverage-sizing) and [Chunk 233 CLI checks](TESTING_STRATEGY.md#chunk-233-opt-in-purchase-coverage-display).

---

## ADR-238 — Caller supplies the synthetic purchase ceiling

**Status.** Approved by Alex. Documentation-only Chunk 234 was published at `863a4b29246e5c81375df1d85a9092b685c0b010` (tag `chunk-234`).

**Decision.** The offline caller explicitly supplies a synthetic maximum purchase price of 44.00 AMD/MWh for `fixture-sale-obligation` and its 2026-10-01 16:00–17:00 UTC delivery interval. Apply the ceiling only when the cap evidence matches the obligation, the full delivery interval, and the currency (AMD). The evidence must first be available at or before the 2026-10-01 10:30 UTC proposal-preparation cutoff. With missing, nonmatching, or late cap evidence, the maximum purchase price is undetermined.

**Consequences.** A change in the DAM forecast can change the expected margin under [ADR-235](#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). The applicable ceiling comes from the caller and stays 44.00 AMD/MWh when only the forecast changes. Matching position evidence still establishes the 2 MWh need under [ADR-236](#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage) and the 2 MW sizing under [ADR-237](#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval), even when the maximum is undetermined.

**Scope.** This decision applies only to the [synthetic purchase price ceiling](DATA_CONTRACTS.md#synthetic-purchase-price-ceiling) for the offline fixture. Selecting a BUY limit, deciding whether to create or suppress a proposal, and authorizing submission require separate decisions. Production policy, execution, and market integration remain open. See the [original acceptance cases](TESTING_STRATEGY.md#chunk-234-future-acceptance-cases-for-the-synthetic-purchase-ceiling).

**Offline implementation.** Chunk 235 (published at `8c19a46064c19209d4f527869cbb343469fdc997`, tag `chunk-235`) checks separately supplied cap evidence and exposes the applicable `EnergyPrice` through the standalone Python coverage callback. At that checkpoint, the opt-in CLI displayed coverage sizing. See the [Chunk 235 checks](TESTING_STRATEGY.md#chunk-235-offline-synthetic-purchase-ceiling). Chunk 236 (published at `defea3ceb7e11a3ad04305adf93525da3840e070`, tag `chunk-236`) supplies the cap evidence in `--show-coverage` mode and displays the ceiling reported by that callback. See the [CLI checks](TESTING_STRATEGY.md#chunk-236-opt-in-purchase-ceiling-display). At the Chunk 236 checkpoint, selection of a BUY limit remained open.

---

## ADR-239 — Use the applicable purchase ceiling as the synthetic BUY limit

**Status.** Approved by Alex. Documentation-only Chunk 237 was published at `fc0c12f5d6ef1c77652bae9bf28a8ee49aa427de` (tag `chunk-237`).

**Context.** [ADR-236](#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage) and [ADR-237](#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval) establish the matching purchase need and sizing. [ADR-238](#adr-238--caller-supplies-the-synthetic-purchase-ceiling) governs which caller-supplied ceiling applies.

**Decision.** For the qualifying synthetic position, the hypothetical BUY limit takes the amount and currency of the applicable caller-supplied purchase ceiling under ADR-238. If no ceiling applies, the hypothetical BUY limit is undetermined.

**Consequences.** The matching evidence for `fixture-sale-obligation` supplies 44.00 AMD/MWh over 2026-10-01 16:00–17:00 UTC. The DAM forecast still determines expected purchase cost under [ADR-235](#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). Changing only the forecast from 42.00 to 49.00 AMD/MWh changes expected margin from +6.00 to −8.00 AMD. Coverage, the applicable ceiling, and the hypothetical BUY limit retain their values. See the [future acceptance cases](TESTING_STRATEGY.md#chunk-237-future-acceptance-cases-for-the-synthetic-buy-limit).

**Scope.** This [rule](DATA_CONTRACTS.md#synthetic-buy-limit) applies to one offline fixture. Chunk 237 adds no selected-limit output or BUY proposal. The limit implies no fill price, execution, submission authority, or production policy. Creating or suppressing a proposal remains a separate decision at either margin.

**Offline consumer.** Chunk 238 (local/unpublished pending Architect review) applies this rule in the existing `--show-coverage` display to calculate the hypothetical cost of buying the entire outstanding energy at the limit. See the [Chunk 238 checks](TESTING_STRATEGY.md#chunk-238-opt-in-hypothetical-full-coverage-cost).

---

## ADR-240 — Append the offline coverage BUY in both approved forecast cases

**Status.** Approved by Alex. Documentation-only Chunk 239 was published at `fae39d410f833692b86d41c83e1a7aaa127b80c8`, tag `chunk-239`.

**Context.** [ADR-236](#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage) establishes the explicit position evidence, [ADR-237](#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval) establishes sizing, and [ADR-238](#adr-238--caller-supplies-the-synthetic-purchase-ceiling) and [ADR-239](#adr-239--use-the-applicable-purchase-ceiling-as-the-synthetic-buy-limit) establish the applicable caller-supplied ceiling and hypothetical limit. Chunk 238 was published at `c05f9df9f6bc4ce7203f936c76b241f4bbf84c07` (tag `chunk-238`). It displays the hypothetical cost at that limit in the opt-in CLI. Both qualifying forecast runs at that base return only the independent SELL.

**Decision.** For the qualifying synthetic `fixture-sale-obligation` for 2026-10-01 16:00–17:00 UTC with explicit matching position evidence and an applicable caller-supplied ceiling, the future offline strategy returns the existing independent SELL first and appends one distinct hypothetical BUY second in each of the two cases below. Preserve the SELL's identity and terms, `fixture-bid-proposal` at 5.0 MW and 46.00 AMD/MWh. The BUY covers all 2 MWh over one hour at 2.0 MW with a 44.00 AMD/MWh limit. Both proposals use the 16:00 UTC delivery timestamp. Leave the literal BUY ID to implementation.

| DAM forecast | Sale revenue | Forecast purchase cost | Expected margin | Hypothetical cost at BUY limit | Future proposal order |
| --- | ---: | ---: | ---: | ---: | --- |
| 42.00 AMD/MWh | 90.00 AMD | 84.00 AMD | +6.00 AMD | 88.00 AMD | SELL, BUY |
| 49.00 AMD/MWh | 90.00 AMD | 98.00 AMD | −8.00 AMD | 88.00 AMD | SELL, BUY |

**Responsibilities.** Alex owns this policy decision. The offline caller supplies evidence, the assessment computes expected margin from the forecast, the strategy returns the proposal tuple, the immutable handoff carries it, and the CLI renders it. The coverage callback reports one finding independently of the two proposals. The [future acceptance criteria](TESTING_STRATEGY.md#chunk-239-future-acceptance-for-the-offline-coverage-buy) distinguish the actual opt-in CLI's 42.00 AMD/MWh forecast from the paired Python walkthrough and renderer checks.

**Scope.** Neither margin sign nor the forecast crossing the cap suppresses the BUY in these two cases. Other forecasts, positions, and markets remain outside this decision. Absent or nonmatching position evidence leaves no basis for this coverage BUY under ADR-236. A qualifying position without an applicable cap retains its sizing and has an undetermined limit and full-coverage cost. Fallback pricing and missing-cap creation policy were open at this checkpoint. [ADR-241](#adr-241--omit-the-offline-coverage-buy-without-an-applicable-purchase-ceiling) later resolved whether to create the coverage BUY for this fixture when no ceiling applies. This decision grants no submission, execution, fill, or settlement authority.

**Offline implementation.** Chunk 240 (published at `fd092be29307e5e2321e5a2898a0b6f7dda4400b`, tag `chunk-240`) appends the coverage BUY only for the two approved examples. Other inputs retain the independent SELL and existing coverage evidence semantics. See [Chunk 240 validation](TESTING_STRATEGY.md#chunk-240-offline-coverage-buy-validation).

---

## ADR-241 — Omit the offline coverage BUY without an applicable purchase ceiling

**Status.** Approved by Alex. Documentation-only Chunk 241 is published at `234e15776b71e4111b700283651f179020dfc20a`, tag `chunk-241`. The published Chunk 240 walkthrough and regression tests already exhibit the approved behavior.

**Decision.** For the synthetic `fixture-sale-obligation` over 2026-10-01 16:00–17:00 UTC, when position evidence qualifies under [ADR-236](#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage) and no purchase ceiling applies under [ADR-238](#adr-238--caller-supplies-the-synthetic-purchase-ceiling), the offline strategy omits the coverage BUY. It returns the existing independent `fixture-bid-proposal`, SELL 5.0 MW at 46.00 AMD/MWh for 16:00 UTC. A registered observer receives one present coverage finding with `purchase_ceiling=None`. The 2 MWh outstanding over one hour still imply 2 MW. The hypothetical BUY limit and full-coverage cost are undetermined under [ADR-239](#adr-239--use-the-applicable-purchase-ceiling-as-the-synthetic-buy-limit). This decision authorizes no substitute price.

**Evidence cases.** The rule covers an absent cap, a cap with the wrong obligation, wrong interval start, wrong interval end, or wrong currency, and a cap first available after the inclusive 2026-10-01 10:30 UTC cutoff. Absent or nonmatching position evidence produces no coverage finding under ADR-236. An applicable 43.00 AMD/MWh cap produces a known 86.00 AMD full-coverage cost for 2 MWh and a SELL-only tuple outside the approved BUY examples. An applicable 44.00 AMD/MWh cap produces 88.00 AMD and the ordered `(SELL, BUY)` tuple in the two [ADR-240](#adr-240--append-the-offline-coverage-buy-in-both-approved-forecast-cases) cases.

**Offline walkthrough.** Pass matching position evidence, omit the cap, and register an observer in the [Python walkthrough](scripts/run_proposal_walkthrough.py#L463). Render the returned handoff and observed finding with the [handoff renderer](scripts/run_proposal_walkthrough.py#L548) and [coverage renderer](scripts/run_proposal_walkthrough.py#L570). The stock 42.00 AMD/MWh forecast gives an 84.00 AMD forecast purchase cost and +6.00 AMD expected margin even though the full-coverage cost at the hypothetical BUY limit is undetermined. The stock `--show-coverage` CLI supplies the 44.00 AMD/MWh cap.

**Scope.** This decision applies only to the documented offline fixture. Runtime code, tests, shared contracts, production policy, and submission authority are outside this documentation change. See [Chunk 241 validation](TESTING_STRATEGY.md#chunk-241-offline-missing-ceiling-validation).

---

## ADR-242 — Minimum Pricing & Sales result for one synthetic sale

**Status.** Approved by Alex. Documentation-only Chunk 242 is published at `bf1addfbf6e91c68dda6451d6790246fc064e179`, tag `chunk-242`.

**Decision.** Define the [minimum result](DATA_CONTRACTS.md#minimum-result-for-one-synthetic-sale) for one explicitly synthetic, previously confirmed sale. Carry the workflow ID, seller participant, `SELL` direction, committed energy in MWh, UTC delivery start and end, a reference to the synthetic source record, and the UTC instant when its terms first became available. `SELL` describes the participant's side of the existing commitment.

Use workflow `fixture-proposal-workflow`, seller `fixture-seller`, synthetic source `fixture-sale-obligation`, and 2 MWh committed for 2026-10-01 16:00–17:00 UTC. The caller separately supplies 2026-10-01 10:30 UTC as the proposal-preparation cutoff, and the evidence check includes that instant. The synthetic prior-confirmation case has a first-available instant equal to that cutoff. Under [ADR-232](#adr-232--pricing--sales-uses-evidence-available-before-bidding), later clearing from the same auction remains ineligible during replay. The check uses the original cutoff and the evidence's first-available instant. See the [two future acceptance cases](TESTING_STRATEGY.md#chunk-242-future-acceptance-for-the-synthetic-commercial-result).

**Scope.** This decision settles the minimum contents for this synthetic example. The standalone walkthrough retains [ADR-230's explicit fixture sequencing](#adr-230--the-offline-walkthrough-enters-forecasting-with-the-ingestion-graph-result). Its private `_SyntheticPosition` supplies the assessment and strategy fixtures with the [downstream example](DATA_CONTRACTS.md#synthetic-pre-bid-position) involving outstanding purchase energy, forecast margin, purchase ceilings, and `MarketBid` proposals.

**CONTRACT completion.** Under [ADR-231](#adr-231--application-caller-owns-entry-into-ingestion), ingestion entry still requires the populated recorded regulatory result, the typed commercial result, and a separate explicit positive CONTRACT-completion decision for the same workflow. Receipt of the commercial result supplies one required input. The Python type, producer, storage, decision representation, and application caller remain open.

**Offline implementation.** Chunk 243 (published at `a08afd43caaf5351c8e1deb45e76d11e453c233a`, tag `chunk-243`) implements the [Python types and direct-call producer](DATA_CONTRACTS.md#offline-python-interface) for the synthetic sale. [Validation](TESTING_STRATEGY.md#chunk-243-offline-pricing--sales-qualification) covers both acceptance cases and two regression controls. Storage, the CONTRACT-completion decision representation, and the enforcing application entry point remain open.

---

## ADR-244 — The scenario operator issues the offline CONTRACT-completion decision

**Status.** Approved by Alex for the first offline workflow. Documentation-only Chunk 244 is published at `60fafddf6c339635acb5cb83cf8d3d52a2c0f654`, tag `chunk-244`.

**Issuer.** The scenario operator issues an explicit positive or negative CONTRACT-completion decision with the decision's own `workflow_id`. An automated acceptance fixture supplies a predetermined operator decision. An absent decision remains distinguishable from an explicit negative decision. The Python representation, delivery mechanism, production issuer, and authentication policy remain open.

**Enforcement.** The application caller owns enforcement under [ADR-231](#adr-231--application-caller-owns-entry-into-ingestion). For a target workflow in `CONTRACT/RUNNING`, the caller may permit entry into `INGESTION/RUNNING` only when all three conditions hold.

1. The regulatory result read using the target `workflow_id` contains populated constraints. The exact-key read associates the record with the workflow under [ADR-226](#adr-226--read-the-recorded-regulatory-result-by-exact-workflow-id).
2. A qualifying `PricingAndSalesResult` carries the target `workflow_id`.
3. An explicitly positive operator decision carries the target `workflow_id`.

Successful evidence production and `WorkflowStatus.RUNNING` cannot supply the operator decision. Its authority is limited to ingestion entry. ADR-231's outcomes for absent or negative decisions, empty constraints, missing or mismatched evidence, and errors continue to apply.

**Future acceptance.** For `fixture-proposal-workflow` in `CONTRACT/RUNNING`, hold its populated `fixture-capacity-rule` and qualifying Chunk 243 commercial result fixed. Supply a positive operator decision for a different workflow and observe zero ingestion calls. Change only the decision's `workflow_id` to the target and observe permission to enter ingestion. See the [acceptance comparison](TESTING_STRATEGY.md#chunk-244-future-acceptance-for-decision-identity) and [existing ADR-231 cases](TESTING_STRATEGY.md#planned-contract-completion-acceptance-cases).

**Current implementation.** Published Chunk 243 provides the [direct-call offline commercial qualifier](DATA_CONTRACTS.md#offline-python-interface). Chunk 245 (published at `31df041ab55472eac7280a327ba1635f5c3eb708`, tag `chunk-245`) adds the [standalone decision and enforcement contracts](DATA_CONTRACTS.md#offline-contract-completion-decision). The [observed comparison](TESTING_STRATEGY.md#chunk-245-offline-contract-completion-validation) counts one delegation to an injected offline handler for the matching decision. Published Chunk 246 [exercises the same decision comparison with the existing ingestion step](TESTING_STRATEGY.md#chunk-246-offline-contract-to-ingestion-step-validation). The test-only [Chunk 247 regression](TESTING_STRATEGY.md#chunk-247-offline-ingestion-executor-failure) is published at `6e7cddb8b39f3d4bdd66a2655828433a6248a522`, tag `chunk-247`. The published graph routing and the walkthrough's explicit entry under [ADR-230](#adr-230--the-offline-walkthrough-enters-forecasting-with-the-ingestion-graph-result) remain in effect.

---

## ADR-248 — The first decision-aware offline caller delegates ingestion to the graph

**Status.** Alex approved graph delegation for the first decision-aware offline scenario. Documentation-only Chunk 248 and the Chunk 249 adapter are published.

**Authorization.** The scenario operator issues the explicit decision under [ADR-244](#adr-244--the-scenario-operator-issues-the-offline-contract-completion-decision). The existing `continue_to_ingestion` enforces [ADR-231](#adr-231--application-caller-owns-entry-into-ingestion) and ADR-244. It requires populated regulatory constraints read for the target workflow, a qualifying commercial result for that workflow, and a matching positive decision. An ordinary stop returns the original state object with zero graph invocations.

**Delegation.** Once authorized, the continuation passes its `INGESTION/RUNNING` snapshot to a graph-backed async handler. The handler awaits the bound compiled graph's `ainvoke(state)` exactly once, reconstructs `WorkflowState` from the complete returned field dictionary, and returns that snapshot to the continuation. The graph owns ingestion execution, the success transition to `FORECASTING/RUNNING`, and the existing grouped-failure handling under [ADR-072](#adr-072--langgraph-captures-phase-2-exception-groups-at-the-workflow-step-boundary-and-delegates-terminal-failure-handling). A supported group handled with `FAIL` yields `INGESTION/FAILED`. Ordinary non-group exceptions propagate. Each terminal ingestion route ends before forecasting execution.

Running `ParallelIngestionWorkflowStep.run` first and then invoking the graph on its returned `INGESTION/RUNNING` snapshot would execute ingestion twice. The public success read establishes the recorded result for the target. Equal writes retain the first object, so verify the count at the executor boundary.

**Existing callers.** Chunks 245–247 retain the direct-handler contract. A caller supplying `step.run` directly receives the `INGESTION/RUNNING` snapshot on success and the executor's exact exception on failure. [ADR-127](#adr-127--regulatory-langgraph-wiring-uses-a-terminal-contract-phase-slice) retains the terminal CONTRACT graph route. [ADR-230](#adr-230--the-offline-walkthrough-enters-forecasting-with-the-ingestion-graph-result) retains explicit fixture entry and the walkthrough's conversion of an unexpected first graph result to `InvalidRequestError` at its own boundary.

**Acceptance.** The [future acceptance cases](TESTING_STRATEGY.md#chunk-248-future-acceptance-for-decision-aware-graph-delegation) specify the success and handled-failure outcomes and the observations required at both the graph and executor boundaries.

**Implementation note.** Documentation-only Chunk 248 was published at `456691578e8965d30566a0b2ea1aa046346b2ec6` (tag `chunk-248`). Chunk 249 was published at `9ee0f9c6dbabcc1d64f155eba347da0007324bce` (tag `chunk-249`). The adapter is `async run_ingestion_graph(graph, state, /) -> WorkflowState` in `src/energy_trading/application/orchestration/graph.py`. The offline acceptance caller binds the compiled graph with `functools.partial` and supplies the bound callable to `continue_to_ingestion`. See [Chunk 249 validation](TESTING_STRATEGY.md#chunk-249-composed-offline-acceptance).

---

## ADR-250 — Opt-in operator decision for the offline walkthrough

**Status.** Alex approved the CLI mode. Chunk 250 is published at `84db71e79f3d97624dc7ae26914225a0f98baee3` (tag `chunk-250`).

**Decision.** Each invocation covers one synthetic delivery hour. `--decision-aware positive` and `--decision-aware negative` carry the scenario operator's explicit decision for the fixture workflow under [ADR-244](#adr-244--the-scenario-operator-issues-the-offline-contract-completion-decision). A bare `--decision-aware` represents an absent decision. Without the flag, both CLI outputs and the Python walkthrough entry point retain the published [ADR-230](#adr-230--the-offline-walkthrough-enters-forecasting-with-the-ingestion-graph-result) behavior.

**Execution.** The CLI holds the workflow, regulatory fixture, and timely synthetic prior confirmation at the original cutoff fixed. It uses the recorded result and the published commercial qualifier, then passes them with the separate decision to `continue_to_ingestion` and the [ADR-248](#adr-248--the-first-decision-aware-offline-caller-delegates-ingestion-to-the-graph) graph adapter. Authorized ingestion runs once. Its complete `FORECASTING/RUNNING` result starts the existing forecasting and hypothetical proposal path. `--show-coverage` retains the ordered SELL and BUY and the 88.00 AMD hypothetical full-coverage cost.

**Stops.** An ordinary negative or absent decision emits a distinct explanation and exits successfully before ingestion. Incomplete fixture evidence follows an error path, and `INGESTION/FAILED` keeps the walkthrough's existing phase/status error. Invalid decision values use the parser's usage error. This decision grants permission to enter offline ingestion only. See the [CLI and validation evidence](TESTING_STRATEGY.md#chunk-250-decision-aware-offline-walkthrough).

**Chunk 258 implementation.** The decision-aware path makes one Chief Orchestrator call. The script retains the ADR-230 entry for the default CLI, coverage-only CLI, and public Python callable. It owns evidence preparation and CLI presentation, translates handled phase failures to the established errors, and lets ordinary delegated exceptions propagate. The operator's authority and the financial and evidence rules are unchanged. See the [Chunk 258 walkthrough validation](TESTING_STRATEGY.md#chunk-258-decision-aware-chief-orchestrator-adoption).

---

## ADR-251 — Synthetic full-day forecast roster and issue time

**Status.** Alex approved these fixture conventions. Documentation-only Chunk 251 is published at `9193b59ec757a73a71236c7dcb4fb17129d73e83` (tag `chunk-251`).

**Delivery roster.** One invocation covers the synthetic delivery day `[2026-10-01 00:00, 2026-10-02 00:00)` UTC. The authoritative roster has 24 consecutive one-hour intervals in chronological order. Each timestamp labels the interval start, from 2026-10-01 00:00 UTC through 2026-10-01 23:00 UTC.

**Snapshot availability and forecast issue.**

| Series | History in the complete snapshot | Complete snapshot available to the caller |
| --- | --- | --- |
| Consumer load | One synthetic observed power reading in MW at each UTC hourly key from 2026-09-30 00:00 through 2026-09-30 23:00. | 2026-09-30 23:10 UTC |
| DAM price | One synthetic price in AMD/MWh at each UTC hourly key from 2026-09-30 00:00 through 2026-09-30 23:00. | 2026-09-30 23:20 UTC |

Both forecasts use `generated_at = 2026-09-30 23:30 UTC`. Both complete snapshots are available strictly before issue, and issue is strictly before delivery begins at 2026-10-01 00:00 UTC. Each persistence model requires exactly one record at `T - 24 hours` in its own series for each delivery target `T`, as specified by [ADR-142](#adr-142--first-consumer-load-numerical-baseline-is-exact-previous-day-persistence) and [ADR-180](#adr-180--first-dam-price-numerical-baseline-is-exact-previous-day-persistence). For the final target, 2026-10-01 23:00 UTC, the required record key in both series is 2026-09-30 23:00 UTC.

**Evidence boundary.** Snapshot availability is declared by the synthetic fixture. The existing history types and adapters support exact-lag lookup. Receipt time requires the separate fixture declaration. Actual market publication schedules, individual record arrival times, and numeric values for additional fixture records are outside this decision. See the [forecast fixture contract](DATA_CONTRACTS.md#synthetic-full-day-forecast-fixture).

**Phase 10 scope.** Full-day forecast coverage is one [walkthrough acceptance criterion](ROADMAP.md#phase-10--end-to-end-workflow). Daily proposal output, aggregation, positions, and the scope or timing of an operator decision across intervals remain open. [ADR-250](#adr-250--opt-in-operator-decision-for-the-offline-walkthrough) still governs the published one-hour CLI. Its commercial proposal cutoff is 2026-10-01 10:30 UTC under [ADR-242](#adr-242--minimum-pricing--sales-result-for-one-synthetic-sale).

**Implementation.** Published Chunk 252's [forecast-only callable](scripts/run_full_day_forecast.py) checks the two declared snapshot times before inference and returns the existing `ForecastingSuccess` from one execution of both persistence models. The [offline validation](TESTING_STRATEGY.md#chunk-252-offline-full-day-forecast-validation) covers both returned series and the independent timing and lag failures.

Published documentation-only Chunk 253 introduced the [operator command](TESTING_STRATEGY.md#chunk-253-full-day-forecast-operator-command) to display the published fixture results.

---

## ADR-254 — Display the one-hour commercial evidence after the full-day forecast

**Status.** Alex approved the display convention. Documentation-only Chunk 254 is published at `fc65f7f279c242e7d106fbd72a3c66a479206d79` (tag `chunk-254`).

**Decision.** After validating both series, the [operator command](TESTING_STRATEGY.md#chunk-253-full-day-forecast-operator-command) displays the 24 synthetic forecast pairs at their original 2026-09-30 23:30 UTC issue time. After the final row and one blank line, it prints one fixed annotation identifying the separate one-hour walkthrough fixture and its 2026-10-01 10:30 UTC commercial evidence cutoff. For 16:00–17:00 UTC, the [prior-confirmed sale qualification](scripts/run_proposal_walkthrough.py#L540) supplies 2 MWh confirmed and the [outstanding position fixture](scripts/run_proposal_walkthrough.py#L216) supplies the 2 MWh outstanding purchase requirement. The other 23 intervals have no supplied commercial positions and no proposal evaluation in these published scenarios.

**Scope.** The approval covers presentation. Commercial qualification and operator authority continue to follow the published one-hour decisions.

---

## ADR-255 — Close the fixture-driven DAM day walkthrough

**Status.** Alex approved closure of the [fixture-driven DAM day walkthrough](ROADMAP.md#phase-10--end-to-end-workflow). Alex said “да, закрываем walkthrough” (“yes, close the walkthrough”). Documentation-only Chunk 255 was published at `8f266f586b4d297903df9893d965406f977a3a72` (lightweight tag `chunk-255`).

**Accepted evidence.** [ADR-251](#adr-251--synthetic-full-day-forecast-roster-and-issue-time) defines the synthetic day. [Chunk 252 offline validation](TESTING_STRATEGY.md#chunk-252-offline-full-day-forecast-validation) covers both full-day forecast series from one invocation. The [Chunk 253–254 operator command](TESTING_STRATEGY.md#chunk-253-full-day-forecast-operator-command) prints 24 hourly forecast pairs at the original issue time and a fixed one-hour commercial note dated 2026-10-01 10:30 UTC. The separate [ADR-250 CLI](TESTING_STRATEGY.md#chunk-250-decision-aware-offline-walkthrough) evaluates the one-hour operator decision and produces hypothetical proposals on the positive path.

**Open scope.** Daily proposal output, aggregation, positions, and the scope or timing of an operator decision across intervals remain open. Phase 10 stays open with the separate five-phase Chief Orchestrator Agent wiring milestone unchecked.

---

## ADR-256 — Chief Orchestrator owns cross-phase sequencing through application-level coordination

**Status.** Alex approved this architectural decision after reviewing the five-phase orchestration inspection. Documentation-only Chunk 256 was published at `9a1944677e47693111a05908a45045f471de9212` (lightweight tag `chunk-256`). Chunk 257 was published at `e8765179b99f1520e53347314ac45fdfff8a5417` (direct lightweight tag `chunk-257`). Chunk 258 was published at `f712e96c7abbf1a2b25c933b48f48a3cd8472c25` (direct lightweight tag `chunk-258`). Chunk 259 was published at `fd1b6813e0607f4454865d699aac919916da66d6` (direct lightweight tag `chunk-259`). The Chief Orchestrator Agent wiring milestone remains open.

**Ownership and invocation.** The Chief Orchestrator Agent is the application-layer coordinator for cross-phase sequencing. It owns orchestration decisions within approved policies, workflow progression, status and diagnostic propagation, and coordination of failure handling. It delegates phase behavior to existing LangGraph executions, application continuations and phase-specific services. Successive invocations are sufficient for cross-phase orchestration. The existing terminal slices remain valid. The canonical Chief Orchestrator Agent identity and ADR-036 invocation contract remain in force. Chunk 257 implements `ChiefOrchestratorAgent` in `application/agents/chief_orchestrator.py` under the published structural contract.

**State and delegation.** Preserve the immutable `WorkflowState` of ADR-037. At each applicable boundary, forward the entire returned snapshot, including `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, phase, status and accumulated diagnostics. Keep evidence in the existing typed contexts and handoffs and read by the exact workflow ID. A workflow cannot be rebuilt from selected fields or inferred from a latest result. Each required operation runs once on the ordinary successful path. Future retries require separate approval. Invocation counts describe this path only and carry no distributed exactly-once guarantee.

| Phase boundary | Delegation and authority |
| --- | --- |
| CONTRACT to INGESTION | The Regulatory graph slice still ends at `CONTRACT/RUNNING` under ADR-127. The application continuation `continue_to_ingestion` enforces ADR-231 and ADR-244 using populated recorded regulatory constraints, qualifying commercial evidence, and the separate explicit positive decision for the same workflow. The offline scenario operator issues that decision. The coordinator delegates enforcement and cannot issue or infer approval. The decision authorizes ingestion entry only. ADR-230's explicit legacy fixture entry and ADR-250's opt-in decision-aware CLI retain their approved scope. |
| INGESTION to FORECASTING | Under ADR-248 the authorized gate delegates once to the bound `run_ingestion_graph`. The graph owns ingestion execution and applies `advance_after_parallel_ingestion`. Its complete `FORECASTING/RUNNING` result is the input to the subsequent forecasting graph invocation. Calling the ingestion step directly before invoking the ingestion graph would duplicate execution. |
| FORECASTING to RISK_AND_BID | The forecasting graph owns the invocation of the existing step and applies `advance_after_forecasting` to produce `RISK_AND_BID/RUNNING`. The coordinator delegates inference through the existing forecasting stack. |
| RISK_AND_BID proposal handoff | Use `continue_to_proposals` with its existing eligibility check and exact workflow-keyed reads under ADR-228. `RiskAndBidProposalExecutionService` owns its single forecast read and reuse of the same forecast for assessment and strategy under ADR-223. Preserve the exact immutable `RiskAndBidProposalHandoff`. A hypothetical proposal grants no approval, regulatory clearance, market eligibility, submission authority or settlement authority. It supplies no evidence of an executed trade or clearing outcome. |
| Clearing, billing and settlement | Phase 5 belongs to the intended five-phase coordination scope. Entry requires a separately approved evidence and authority contract. A bid proposal, an authorized or submitted bid, a participant-specific clearing result, metered or otherwise verified delivery evidence, and a calculated settlement result each carry distinct evidence. Proposal generation confers no authority to start market submission, clearing, billing or settlement. |

**Failure behavior.** Existing application policies, errors and diagnostic boundaries govern each delegated operation under ADR-039. Direct handlers propagate their original exceptions. The ingestion and forecasting graph nodes delegate exception groups through their existing handlers under ADR-072 and ADR-178. Ordinary exceptions propagate and unsupported outcomes fail closed under the applicable contracts. A stopped or failed phase blocks downstream work that requires its success. Retry counts, fallback, degraded execution, recovery and new lifecycle states remain outside this decision.

**Layer boundaries.** Preserve Clean Architecture, framework-neutral application contracts, dependency injection, and ADR-007 and ADR-038's LangGraph import boundary. The injected models own numerical inference. Phase-specific services own ingestion, risk assessment, financial calculation, bid construction and settlement calculation. An LLM has no authority over deterministic financial calculations or workflow authorization. Market rules, tariffs, submission mechanisms and settlement formulas remain outside this decision.

**Consequences.** The [original acceptance criteria](TESTING_STRATEGY.md#chunk-256-future-chief-orchestrator-acceptance) and [Chunk 257 evidence](TESTING_STRATEGY.md#chunk-257-chief-orchestrator-offline-validation) describe the offline behavior. This decision preserves the published phase boundaries and [ADR-255](#adr-255--close-the-fixture-driven-dam-day-walkthrough). Phase 10 stays open.

**Chunk 257 implementation.** The application agent accepts a prepared CONTRACT snapshot, qualified commercial result and operator decision, with the two evidence values optional. Its frozen result retains the exact stopped or failed snapshot or the successful snapshot and exact proposal handoff. The caller supplies the existing readers and proposal service and binds each graph adapter. The adapters share one full-payload reconstruction. The agent checks phase outcomes, workflow identity, accumulated diagnostics and handoff identity while the existing gate, graph and proposal continuation enforce their respective rules.

**Chunk 258 implementation.** The one-hour decision-aware walkthrough is the first executable offline caller. It supplies the existing readers and proposal execution service and binds both graph adapters to the same compiled graph. The agent sequences the approved boundaries from the exact prepared snapshot, qualified commercial result and independent decision. The script returns and renders the exact handoff.

**Chunk 259 implementation.** Both one-hour walkthrough entries share the published concurrent executor, the five existing Phase 2 agents, and script-local synthetic source ports. The executor and graph retain their approved concurrency, failure, and transition ownership. Source errors take the existing attribution path. Ordinary executor and step errors preserve their delegated behavior. Chunk 259 used an empty Market Monitoring result and independently prepared Consumer Load and DAM histories. The proposal continuation retained its workflow-keyed reads.

---

## ADR-257 — One-hour synthetic market snapshot availability before forecast issue

**Status.** Alex approved the one-hour fixture convention. Chunk 260 was published at `a58cb0d865497e3199bb37310ad930f27268f6d6` (direct lightweight tag `chunk-260`), tree `db30ebefc6a0ee8f302f69277041b7604faddd27`, sole parent `fd1b6813e0607f4454865d699aac919916da66d6`. Its subject is `feat: feed recorded market ingestion into offline DAM price forecasting`.

**Observation and availability.** The Market Monitoring request for `fixture-market` spans 2026-09-30 15:00 to 17:00 UTC. The synthetic source uses a start-inclusive, end-exclusive observation range. Its default exact-lag observation is 42.00 AMD/MWh at 2026-09-30 16:00 UTC. The complete snapshot is explicitly declared available at 2026-10-01 09:00 UTC. Forecast issue is 2026-10-01 10:00 UTC and the delivery target is 16:00 UTC that day. The caller requires `available_at < generated_at`. The historical timestamp selects the model’s lag. The separate 10:30 UTC commercial cutoff continues to govern commercial evidence.

**Ownership and identity.** The script owns the invocation-local declaration for the exact workflow, market request scope and canonical source tuple. After the ingestion graph returns an accepted `FORECASTING/RUNNING` result, the caller reads the aggregate once by exact workflow ID and checks its association and aware availability before constructing the immutable plan. The read must return the first aggregate accepted in this invocation, even when the records tuple is empty. The existing context interface resolves an already-prepared plan. The caller invokes the published forecasting adapter with the full graph-returned state on the same graph. Proposal continuation owns a second ingestion read for hydro and generation evidence. Risk & Bid proposal execution owns the single forecast read. Chief retains decision-aware sequencing under ADR-256. ADR-230 retains legacy fixture entry.

**Validation boundaries.** Missing, naive, unrelated, equal-time or late availability raises `InvalidRequestError` before either model executes. The DAM request still validates market and currency. An explicitly associated timely empty tuple is successful ingestion and reaches the persistence model’s exact-lag check. The model retains ownership of missing and duplicate exact lags. At Chunk 260, Consumer Load retains independent inline history.

**Scope.** The declaration describes deterministic synthetic evidence. Publication schedules, real data availability, source acquisition and Phase 5 entry remain open. The full-day conventions and accepted milestone under ADR-251 and ADR-255 retain their separate scope. See the [fixture contract](DATA_CONTRACTS.md#synthetic-one-hour-market-snapshot) and [Chunk 260 validation](TESTING_STRATEGY.md#chunk-260-offline-market-history-integration).


---

## ADR-258 — One-hour CSV-backed consumption history

**Status.** Alex approved the one-hour offline scope, synthetic availability convention and caller-owned rejection policy. Chunk 261 was published at `b132a85bf9c1362f25efb57ffdf087797fcb4934` (direct lightweight tag `chunk-261`, subject `feat: feed CSV consumption history into offline load forecasting`, tree `49848c9be8d27769651c3f26ec1b691bd1eb8ee4`, sole parent `a58cb0d865497e3199bb37310ad930f27268f6d6`).

**Acquisition and ownership.** For both ADR-230 legacy and ADR-256 decision-aware positive entry, the shared preparation callable waits for the accepted `FORECASTING/RUNNING` graph result, reads the recorded aggregate by exact workflow ID and validates the ADR-257 market snapshot. It acquires consumption once from the tracked CSV relative to the script using the existing `ConsumptionCsvAdapter` through `StructuredIngestionPort[ConsumptionRecord]`. The adapter owns reading, schema mapping, normalization and duplicate detection under ADR-014, ADR-016, ADR-019 and ADR-020. Consumption acquisition is independent of the five-agent Phase 2 aggregate. The caller supplies the exact accepted tuple to the existing load request and invokes the forecast slice on the same compiled graph with the complete returned state.

**Synthetic timing and identity.** The tracked file contains `fixture-consumer` at 2026-09-30 16:00 UTC with a value of 3.0 MW. The script independently declares the complete consumption batch available at 2026-10-01 09:00 UTC. The declaration holds the exact invocation's graph-returned workflow snapshot, intended consumer, source instance and acquired batch object, including for an empty records tuple. Availability must be aware and strictly before the 10:00 UTC forecast issue. Observations must belong to the intended consumer and be timestamped at or before declared availability. Delivery starts at 16:00 UTC and the 10:30 UTC cutoff governs commercial evidence. Availability comes from the synthetic declaration. Live availability schedules are outside its scope.

**Failure policy.** The one-hour caller accepts clean batches and batches with only warning or informational diagnostics if snapshot checks pass. It rejects the entire batch before forecasting on rejected rows, DLQ metadata or ERROR diagnostics, including errors without DLQ metadata. Invalid scope, identity or timing also fails before forecasting with sanitized `InvalidRequestError`. Unreadable files retain the adapter's `DependencyUnavailableError`. A clean empty batch or timely history without the exact lag reaches the existing persistence model and its attributed forecasting failure path. DLQ metadata remains transient.

**Scope.** The changed load evidence flows through recorded success to the assessment, strategy and proposal handoff. The fixture's commercial calculations use DAM price and commercial evidence, so load-only variation leaves margin, ordered proposals and hypothetical coverage unchanged. ADR-251 and ADR-255 govern the separate full-day fixture. Live acquisition, production persistence-to-forecast reads, load-sensitive commercial position calculations, full five-phase Chief Orchestrator wiring and Phase 5 execution remain open.

---

## ADR-259 — Synthetic consumer demand and contract reconciliation

**Status.** Alex approved this synthetic reconciliation model for the existing deterministic one-hour offline walkthrough. Published documentation-only Chunk 262 / `c9826a4350a9708ee9afca131a975c2c86a6310a` (direct lightweight tag `chunk-262`, subject `docs: define synthetic consumer demand and contract reconciliation`, tree `8a3cc473fe765986a4c6deacc794dcc45f40d886`, sole parent `b132a85bf9c1362f25efb57ffdf087797fcb4934`). Published Chunk 261 acquired the forecast history under ADR-258. Chunk 262 established the following fixture convention and deferred executable enforcement.

**Relationship.** For workflow `fixture-proposal-workflow` and market `fixture-market`, `fixture-consumer` belongs to the consumer portfolio represented by `fixture-portfolio` from 2026-10-01 16:00 UTC to 2026-10-01 17:00 UTC. `fixture-seller` is the supplier associated with that portfolio and consumer in this scenario. `fixture-sale-obligation` is the confirmed fixed-volume sale to that same consumer for those exact endpoints. The confirmed commitment is 2 MWh at 45.00 AMD/MWh. Its complete uncovered purchase requirement is the same 2 MWh exposure under [ADR-235](#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). The evidence is a synthetic fixture declaration and carries no claim of actual commercial ownership.

**Comparison scope.** The load forecast represents the consumer's total expected demand on this scope, subject to a separately approved numerical interpretation of forecast MW over the interval. Demand and the confirmed sale overlap. Their full quantities must never be added automatically as independent demand. Count the outstanding purchase requirement only as the uncovered side of the confirmed sale. It creates neither a second sale nor an additional demand obligation. The confirmed outgoing sale obliges delivery of its fixed volume. Supplier responsibility for forecast demand above that volume remains undecided.

**Comparison meaning.** The conceptual sign is expected interval demand minus committed sale energy. Positive means demand above the commitment, zero means equality, and negative means demand below it. An undetermined comparison is distinct from all three. A variance of any sign establishes no additional procurement obligation, secured energy, surplus available for sale, or net portfolio exposure. It cannot cancel or reduce the sale, change contractual revenue, or authorize a BUY, SELL, trading, execution, clearing or settlement. The confirmed outgoing sale supplies no evidence of secured incoming energy.

**Evidence owner and timing.** A future implementation requires explicit synthetic evidence supplied by the offline caller. It must associate the exact workflow, portfolio, seller, consumer, confirmed obligation reference and both UTC delivery endpoints, with an aware first availability instant. Evidence first available at or before the original 2026-10-01 10:30 UTC proposal-preparation cutoff can qualify. Evidence after the 10:00 UTC forecast issue through that cutoff may establish commercial comparison scope at proposal preparation. It was unavailable to the earlier numerical forecast. [ADR-257](#adr-257--one-hour-synthetic-market-snapshot-availability-before-forecast-issue) and [ADR-258](#adr-258--one-hour-csv-backed-consumption-history) independently govern market history and the consumption snapshot. Both retain the 09:00 UTC synthetic snapshot declarations and strict availability before 10:00 UTC issue. [ADR-232](#adr-232--pricing--sales-uses-evidence-available-before-bidding) continues to exclude same-auction clearing as prior confirmation.

**Undetermined scope.** Missing, mismatched, ambiguous, conflicting or late evidence leaves the comparison undetermined. Shared workflow identity, coincident timestamps, similar identifiers, shared graph execution, forecast presence, common currency and matching quantities cannot establish the association. Unknown commercial attribution cannot be recorded as zero variance or zero exposure.

**Numerical decisions deferred.** The existing load forecast carries a timestamped float in MW. The timestamp alone establishes neither delivery duration nor interval-average power or an energy conversion policy. Separate approval is required for treating MW as interval-average power, determining forecast-to-delivery interval applicability, converting MW to MWh and float to Decimal, choosing precision and rounding, and handling non-hourly or irregular intervals. Financial valuation of variances, secured-supply allocation, net commercial exposure, general procurement policy and treatment of forecast demand outside the contractual volume also remain open. This ADR introduces no executable formula or canonical field.

**Conditional examples.** Assume that forecast MW is average power throughout exactly one hour. Then 3 MW × 1 h is 3 MWh, giving an illustrative variance of 3 MWh − 2 MWh = +1 MWh. Likewise, 7 MW × 1 h is 7 MWh, giving an illustrative variance of 7 MWh − 2 MWh = +5 MWh. These non-executable examples establish no implemented result, purchase recommendation, approved bid size or market rule.

**Supply and authority.** Hydro observations establish no allocated supply. Generation availability establishes no secured supply. Available generation MW cannot automatically offset committed or forecast energy. The independent 5.0 MW SELL remains a synthetic proposal. The existing coverage BUY applies only to the ADR-235 sale exposure. Proposals carry no evidence of fills. A positive CONTRACT-completion decision still authorizes ingestion entry only under [ADR-244](#adr-244--the-scenario-operator-issues-the-offline-contract-completion-decision). This decision grants no approval, order, execution or settlement authority and establishes no real market participant relationship, legal requirement or balancing obligation.

**Consequences.** The decision leaves the existing position economics and proposal behavior intact. The earlier walkthrough did not reconcile demand to the sale. The separate full-day forecast remains within [ADR-251](#adr-251--synthetic-full-day-forecast-roster-and-issue-time) and [ADR-255](#adr-255--close-the-fixture-driven-dam-day-walkthrough). The [future acceptance requirements](TESTING_STRATEGY.md#chunk-262-future-one-hour-reconciliation-acceptance) define the evidence checks and comparison outcomes for later review.


---

## ADR-260 — One-hour synthetic forecast energy and signed demand reconciliation

**Status.** Alex approved the numerical and architectural rules below as a combined ADR and executable increment. Published Chunk 263 / `fd336598306df47859a026706736902f135ce862` (direct lightweight tag `chunk-263`, subject `feat: reconcile offline consumer demand with confirmed sale energy`, tree `f59bc0d8c2af359c383b07f79d340e2f8db8602d`, sole parent `c9826a4350a9708ee9afca131a975c2c86a6310a`).

**Applicability.** Preserve [ADR-259](#adr-259--synthetic-consumer-demand-and-contract-reconciliation). Only the exact synthetic 2026-10-01 16:00–17:00 UTC delivery interval in `fixture-market` qualifies. The caller supplies one unambiguous relationship declaration for the workflow, portfolio, seller, consumer, confirmed obligation and both aware delivery endpoints. The declaration explicitly treats the matched forecast as average active power over that hour. The forecast must be the unique recorded point for the associated consumer with its target at delivery start and its issue no later than the original 10:30 UTC commercial cutoff. Require aware relationship availability at or before that same cutoff, including on replay. ADR-232 still excludes same-auction clearing. ADR-257 and ADR-258 independently retain the strict pre-issue forecast-input checks. The canonical forecast keeps its timestamped MW contract.

**Calculation.** Normalize the endpoints to UTC and require exactly one elapsed hour. Use exact integer microseconds to express elapsed hours as Decimal. Multiply average power in MW by elapsed hours to obtain forecast MWh. Subtract the qualified 2 MWh commitment, checked against the fixture position, to obtain signed variance in MWh. Positive, zero and negative mean expected demand above, equal to and below the commitment. Missing, ambiguous, mismatched or late evidence and unsupported interval interpretation leave the comparison undetermined. Determined zero is a numerical result.

**Precision.** Use `Decimal(str(value_mw))` for the finite canonical forecast float and the same decimal-spelling conversion for the qualified sale quantity, whose value of 2 is exact. String conversion cannot recover source precision lost during ingestion. An isolated 350-digit Decimal context, exponent bounds from -999 to 999, explicit half-even rounding and arithmetic traps preserve the approved arithmetic against ambient context changes. Inexact arithmetic fails. Mathematical zero is returned as unsigned Decimal zero. This precision protects the calculation from rounding and says nothing about measurement accuracy. There is no business quantization, tolerance or float conversion of the result.

**Ownership.** The script evaluates an opted-in comparison after a successful handoff. The decision-aware route reuses its qualified sale and the legacy route calls the existing pure qualifier at the original cutoff. Both use the handoff's exact recorded forecast and return the original immutable handoff. An optional Python observer receives one finding or `None` for an undetermined comparison. Without an observer, or when execution stops before the handoff, the comparison is skipped. Execution and arithmetic errors propagate through their existing boundaries. CLI, graph, authority, risk and strategy behavior retain their existing scope.

**Commercial implications.** Forecast demand overlaps the sale. The outstanding 2 MWh purchase requirement remains the uncovered side of that same commitment. Variance does not alter contractual revenue, DAM-driven margin, coverage or proposals. Procurement, secured supply, saleable surplus, trading, clearing and settlement require separate authority and evidence. Financial valuation, energy measurement and settlement precision, other delivery intervals, aggregation and real market policy remain deferred. See [Chunk 263 validation](TESTING_STRATEGY.md#chunk-263-offline-demand-reconciliation).

**Chunk 264 implementation.** Published Chunk 264 / `e9944c2ae1acd8bbeb44160ab5a6a9728dafde2b` (direct lightweight tag `chunk-264`, subject `feat: display offline consumer demand reconciliation in CLI`, tree `7da548e1507a1619bfcb8670f981f547a588f637`, sole parent `fd336598306df47859a026706736902f135ce862`). The one-hour offline CLI accepts the exact, value-free `--print-reconciliation` token before or after the complete [ADR-250](#adr-250--opt-in-operator-decision-for-the-offline-walkthrough) decision expression and in either order with `--show-coverage`. Repetition is idempotent. The CLI preserves the stock grammar and error usage. The caller supplies one explicit [ADR-259](#adr-259--synthetic-consumer-demand-and-contract-reconciliation) relationship per opted-in invocation, declares interval-average active power and dates the evidence at the original inclusive 10:30 UTC commercial cutoff. On a successful handoff, exactly one callback supplies the finding or an undetermined comparison. The display uses exact Decimal text and distinguishes unsigned zero from undetermined. Both ordinary operator stops retain their existing messages. Commercial calculations, coverage, proposal eligibility and authority retain their existing scope. See [the CLI examples and validation](TESTING_STRATEGY.md#chunk-264-opt-in-demand-reconciliation-display).

---

## ADR-261 — Minimum synthetic secured supply and allocation evidence

**Status.** Alex approved the five evidence decisions for the one-hour offline scenario. Documentation-only Chunk 265 is published at `0ddef0769764fdc12cf6f0f3b1da149d990ad085` (direct lightweight tag `chunk-265`, subject `docs: define synthetic secured supply and allocation evidence`, tree `01b4097c4f7417c5bc4b8d93869e3479bc9fcbb5`, sole parent `e9944c2ae1acd8bbeb44160ab5a6a9728dafde2b`).

**Context.** [ADR-041](#adr-041--first-concrete-hydro-agent-consumes-canonical-records-through-an-application-owned-source-port) and [ADR-042](#adr-042--first-concrete-generation-availability-agent-consumes-canonical-records-through-an-application-owned-source-port) define the physical record boundaries. The fixture records 4 MW of Hydro available generation and 10 MW of Generation Availability capacity at 09:00 UTC. Their physical relationship is unresolved. Neither observation yields delivery-hour MWh, and a 14 MW aggregate has no evidentiary basis. The existing sale under [ADR-242](#adr-242--minimum-pricing--sales-result-for-one-synthetic-sale) establishes an outgoing commitment. Its independently stipulated purchase requirement and the separate demand comparison leave incoming supply unmodeled.

### 1. Secured supply

**Physical availability** is observed or declared available physical capacity or generation in MW at an identified time. **Secured supply** is an explicitly supported quantity of energy in MWh that the identified supplier is entitled to control and able to deliver over the specified interval within the declared commercial scope. **Allocated supply** is a portion of qualifying secured energy explicitly attributed to a particular outgoing obligation.

A qualifying supply assertion establishes a stable source identity, provenance or confirmation reference, supplier, portfolio association, market, explicit commercial entitlement, explicit applicability and ability to deliver for the interval, confirmed MWh, both delivery endpoints and an aware first-availability instant. The offline caller supplies explicit synthetic assertions. Physical observations alone confer no entitlement. A commercial right alone leaves delivery capability unestablished. If an assertion cites physical observations, the evidence must relate the source to the relevant asset or resource and account for unresolved overlap. A separately stipulated assertion may establish qualifying synthetic evidence without deriving a quantity from either physical record. These assertions confer no real commercial rights or physical guarantees.

### 2. Explicit allocation

A qualifying allocation establishes a stable allocation identity, a reference to the qualifying supply source and to the exact target obligation, allocated MWh, matching supplier, portfolio, market and delivery endpoints, and its own aware first-availability instant. Partial and complete quantity allocations may qualify for the full interval. An allocation attributes energy already represented by its source and contributes no separate supply quantity.

For the relevant complete set of distinct eligible claims in the declared scope and exact delivery interval, apply both conservation invariants in MWh:

- For each supply source, the sum of eligible allocations from that source must be ≤ its secured MWh.
- For each fixed outgoing obligation, the sum of eligible allocations to that obligation must be ≤ its confirmed committed MWh.

Both limits apply after the duplicate handling in decision 4. They constrain evidence and confer no authority to assign or sell energy. Allocation priorities, automatic assignment and optimization require separate decisions.

### 3. Temporal eligibility

Use workflow `fixture-proposal-workflow`, portfolio `fixture-portfolio`, supplier `fixture-seller`, consumer `fixture-consumer`, confirmed outgoing sale `fixture-sale-obligation` and market `fixture-market`. The exact delivery interval is [2026-10-01 16:00 UTC, 2026-10-01 17:00 UTC). Normalize aware timestamps to UTC and require both delivery endpoints to match exactly. Partial interval overlap, proration, multi-hour allocation and irregular intervals remain deferred.

Supply and allocation evidence each independently meet their eligibility requirements and must first be available at or before the original inclusive **2026-10-01 10:30 UTC** commercial cutoff. Exactly 10:30 UTC qualifies on timing. Missing, naive or late first availability cannot establish timely eligibility. Replay uses the original cutoff. [ADR-232](#adr-232--pricing--sales-uses-evidence-available-before-bidding) excludes same-auction clearing as prior evidence for proposals in that auction. Proposed or submitted BUYs supply no evidence of confirmed incoming purchases.

Market and consumption snapshots retain their declared availability at **2026-10-01 09:00 UTC** and the strict pre-issue check for **2026-10-01 10:00 UTC** under [ADR-257](#adr-257--one-hour-synthetic-market-snapshot-availability-before-forecast-issue) and [ADR-258](#adr-258--one-hour-csv-backed-consumption-history). Commercial evidence qualifying at proposal preparation cannot be backdated into those forecast inputs.

### 4. Double-counting prevention

Within the declared synthetic scope, count an identical repeated supply assertion with the same stable identity once. Apply the same rule independently to allocation assertions. Conflicting assertions sharing an identity disqualify the affected qualification pending resolution. Different identifiers alone establish neither physical nor commercial independence. Identity and provenance must guard against aggregating overlapping energy without support. A fresh workflow execution neither replenishes a source nor creates a new entitlement. Workflow identity alone does not establish independent commercial supply.

Reject over-allocation. Do not silently trim claims, choose winners, prioritize obligations or fabricate valid allocations. A future example can explicitly declare a complete relevant claim set for the specified source, scope and interval, including competing claims and the commitments needed to check both limits. Unknown competing claims cannot be treated as zero. A remaining allocatable quantity requires sufficient information about those claims. Stable identity, provenance and completeness are separate requirements. Invocation-local evidence gives no operational protection against concurrent reservations, other workflows, independent systems or later transactions.

[ADR-259](#adr-259--synthetic-consumer-demand-and-contract-reconciliation) and [ADR-260](#adr-260--one-hour-synthetic-forecast-energy-and-signed-demand-reconciliation) still require one unambiguous consumer–sale relationship for reconciliation. The supply and allocation duplicate rules apply only to their own assertions.

### 5. Unknown, zero and eligibility

| Supply evidence outcome | Meaning |
| --- | --- |
| Unknown supply | Evidence is insufficient to establish a secured quantity in scope. |
| Explicit scoped zero | A qualifying explicit assertion establishes zero secured MWh within a defined, adequately supported scope. |
| Ineligible evidence | Supplied evidence fails at least one applicable requirement. |
| Eligible positive supply | Qualifying evidence establishes positive secured MWh. |

Missing or invalid evidence cannot become a numerical zero. Qualify the allocation separately. Eligible positive supply alone establishes no allocation to the target obligation. Explicitly established zero allocation to one obligation says nothing about the source's secured quantity. If completeness is unknown, absence of an allocation record cannot establish zero allocated energy.

**Published baseline.** The existing sale commits 2 MWh at 45.00 AMD/MWh. Its independently stipulated `outstanding_purchase_mwh` is the fully uncovered 2 MWh requirement for that same sale. The walkthrough derives it from neither physical generation nor procurement, allocations or forecast demand. That stipulation establishes no measured portfolio-wide zero secured supply. Preserve the matching and BUY eligibility rules of [ADR-235 through ADR-241](#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). Contractual revenue is 90.00 AMD. Expected margin is +6.00 AMD at 42.00 AMD/MWh and −8.00 AMD at 49.00 AMD/MWh. The risk-score fixture is 0.4. The independent SELL is 5.0 MW at 46.00 AMD/MWh with no established supply allocation. The conditional BUY is 2.0 MW at 44.00 AMD/MWh with a hypothetical full-coverage cost of 88.00 AMD. Supply coverage describes evidence assigned to the sale. The existing CLI purchase-coverage observation describes the stipulated uncovered purchase need.

Under ADR-259 and ADR-260, the default 3 MWh forecast demand overlaps the 2 MWh sale. The +1 MWh variance creates no additional procurement obligation, and the outgoing sale establishes no incoming supply. The [ADR-250](#adr-250--opt-in-operator-decision-for-the-offline-walkthrough) CLI modes, Chunk 264 display, separate [ADR-251](#adr-251--synthetic-full-day-forecast-roster-and-issue-time) and [ADR-255](#adr-255--close-the-fixture-driven-dam-day-walkthrough) full-day scope, and [ADR-256](#adr-256--chief-orchestrator-owns-cross-phase-sequencing-through-application-level-coordination) authority boundaries are preserved.

**Ownership and consequences.** The offline caller declares synthetic evidence. Hydro Resources and Generation Availability own their existing physical observations, forecasting owns numerical inference, and Chief Orchestrator owns cross-phase sequencing. After separate approval, shared domain contracts could express intrinsic evidence semantics, application qualification could evaluate timing, identity, obligation applicability, completeness and competing claims, and external adapters could normalize authoritative records and preserve provenance. Portfolio & Risk and Trading Strategy require separate approval of applicable economic policies before consuming qualified evidence. See the [planned contract](DATA_CONTRACTS.md#planned-synthetic-secured-supply-and-allocation-evidence) and [future acceptance matrix](TESTING_STRATEGY.md#chunk-265-future-offline-secured-supply-and-allocation-acceptance).

**Non-goals.** Concrete schemas or Python representations, executable qualification or allocation, supply-source taxonomy, production entitlement verification, generation forecasts, asset crosswalks, procurement policy, allocation priorities and optimization, reservation storage and concurrency, cross-workflow enforcement, settlement precision and rounding, cost attribution, valuation, net exposure, load-sensitive margin and bidding, dispatch, market integration, regulatory compliance and operational authority remain deferred. The decision establishes no procurement residual, revised margin or revised bid sizing.

**Chunk 266 implementation.** Published Chunk 266 / `4d8dc71b20f957219c8bfdef678e346f38bcbcf9` (direct lightweight tag `chunk-266`, subject `feat: qualify synthetic secured supply evidence for one source`, tree `d0e9ca3ec13ec0f4de3e3b32eee7360c429af84d`, sole parent `0ddef0769764fdc12cf6f0f3b1da149d990ad085`). Alex approved the canonical domain assertion and standalone application qualification for one optional source. `SyntheticSecuredSupplyContext` supplies expected supplier, portfolio, market, exact UTC endpoints and the original inclusive cutoff independently. `qualify_synthetic_secured_supply` requires a stipulated synthetic confirmation with three affirmative commercial declarations and returns one of four typed outcomes. Eligible results carry the original assertion and its exact strict Decimal MWh. A scoped zero establishes zero only for that source and interval. The qualification function grants no allocation or operational authority. Collection-level duplicates and conflicts, aliases and overlap, competing claims, allocation, conservation and reservation remain deferred. See the [Python contract](DATA_CONTRACTS.md#chunk-266-standalone-synthetic-secured-supply), [Chunk 266 validation](TESTING_STRATEGY.md#chunk-266-standalone-secured-supply-qualification) and [future acceptance matrix](TESTING_STRATEGY.md#chunk-265-future-offline-secured-supply-and-allocation-acceptance).


---

## ADR-262 — Resolve assertions for one synthetic secured supply source

**Status.** Alex approved the one-source resolver and the decisions below. Chunk 267 is published at `42147ec486a1fb3ddee66ed647944ef793455f1a` under direct lightweight tag `chunk-267`. [ADR-261](#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence) continues to govern intrinsic evidence, allocation and conservation.

**Identity and validation.** The caller independently supplies the target source identity in one declared synthetic identity namespace and the expected commercial context. Validate the canonical target identity, the tuple, every evidence member and the context before commercial evaluation. Each assertion must carry that same canonical source identity, including late assertions. A different identity is an invocation error. Supplier, portfolio, market, both delivery endpoints and confirmation reference participate in equality within that identity. The contracts accept ordinarily validated canonical models.

**Visibility and replay.** An assertion is visible when its aware first availability is at or before the independently supplied original proposal cutoff. Use canonical UTC instants. An empty tuple or one with no visible assertions yields the existing unknown outcome. The direct single-source qualifier still treats an individual late assertion as ineligible. Replay at the original cutoff retains that visibility boundary. A separately supplied later cutoff can reveal a conflict that was unavailable originally. The application reads the declared availability and cutoff as supplied.

**Equality and representative.** Compare all declared canonical values, including identity, provenance, scope, quantity, kind, each declaration and first availability. Equivalent UTC offsets compare equal. Omitted and explicitly absent declarations both have the value `None`. `False` and `None` differ. Compare finite Decimal quantities numerically and preserve the existing signed-zero normalization at evidence construction. Identical visible repeats count once. Select an original visible assertion with the smallest Decimal exponent among otherwise equivalent assertions. For example, `1.5` and `1.50` select the original `1.50` assertion. Ties may retain any indistinguishable original instance. The choice preserves supplied representation and makes no measurement precision claim. Decimal operations preserve caller precision, exponent bounds, rounding, traps and flags.

**Conflict precedence.** Disagreement on any declared canonical value among visible assertions yields a frozen conflict record containing only the canonical source identity. Resolve conflicts before individual commercial eligibility. A visible contradictory assertion can therefore disqualify a source even when that assertion would fail individual eligibility. There is no ranking, correction or supersession rule. Delegate one unambiguous original visible assertion to the published qualifier. Its four results and eligible evidence payload keep their existing meanings.

**Ownership and limits.** The standalone application resolver is pure and each invocation is independent. Repeated calls confer no replenishment, reservation or entitlement. The resolution rules apply to supply assertions. Consumer–sale reconciliation still requires one unambiguous relationship under [ADR-259](#adr-259--synthetic-consumer-demand-and-contract-reconciliation) and [ADR-260](#adr-260--one-hour-synthetic-forecast-energy-and-signed-demand-reconciliation). Multi-source grouping and aggregation, alias or overlap resolution, allocation, conservation, procurement and operational authority remain deferred. See the [Python resolver contract](DATA_CONTRACTS.md#chunk-267-one-source-assertion-resolution) and [Chunk 267 validation](TESTING_STRATEGY.md#chunk-267-one-source-assertion-resolution).

---

## ADR-263 — Resolve a declared roster of synthetic secured supply sources without aggregation

**Status.** Alex approved the application contract and result integrity rules below. Chunk 273 was published in the combined batch 272–281.

**Input and rationale.** The caller supplies an ordered tuple of expected source identities in one declared synthetic namespace, a flat tuple of assertions, and one independently supplied validated context. An independent roster represents missing evidence and gives the application a membership boundary. Explicit groups would shift grouping to callers. Discovery from assertions would omit expected sources with no evidence. A partial roster is valid and describes the requested sources only.

**Validation.** Validate the shared context, tuple containers, every canonical roster identity and every assertion before resolving any source. Existing EntityId normalization strips surrounding whitespace and preserves case and internal whitespace. Wrong types raise TypeError, blank identities raise canonical ValidationError and duplicate canonical IDs raise ValueError. Evidence for undeclared IDs raises ValueError even if late or otherwise ineligible. An empty roster with empty assertions returns an empty tuple. Any assertion against an empty roster fails membership.

**Grouping and result.** Group original evidence by canonical identity in its relative input order and delegate once per declared source with the original context, including empty groups. The immutable result tuple follows roster order. Missing evidence yields an identity-tagged unknown outcome. A visible conflict remains local to its source. A directly constructed wrapper canonicalizes its identity, requires an existing result or conflict, and rejects inconsistent conflict or qualified evidence identities. It preserves the original outcome and any qualified evidence.

**Replay and limits.** ADR-262 governs the inclusive original cutoff, UTC equivalence, conflict precedence and exact Decimal representation. Reordering assertions preserves semantic outcomes and may select another indistinguishable original on an exact tie. A later cutoff can reveal a previously invisible assertion. Distinct IDs and shared provenance can produce separate source-local outcomes without establishing physical or commercial independence. Population completeness, alias and overlap resolution, quantity aggregation, allocation, conservation and economic or operational authority remain outside this operation. See the [Python contract](DATA_CONTRACTS.md#chunk-273-declared-source-roster-resolution) and [Chunk 273 validation](TESTING_STRATEGY.md#chunk-273-declared-source-roster-resolution).

---

## ADR-264 — Qualify synthetic commercial overlap and physical backing evidence for one secured supply source pair

**Status.** Alex approved the standalone synthetic pair contract and direct result integrity below. Chunk 274 was published in the combined batch 272–281.

**Evidence and scope.** The caller declares one pair in an existing synthetic identity namespace and supplies separately referenced relationship evidence. Equal or distinct source confirmation references establish neither duplicate energy nor separation. Domain evidence carries the canonical unordered pair, its own relationship reference, supplier, portfolio, market, both aware delivery endpoints and first availability. Normalize IDs before sorting the distinct pair by case-sensitive string ordering. At least one relationship axis is declared.

**Independent axes.** Commercial entitlement energy may be disjoint, coextensive, partially overlapping, overlapping with unspecified extent, or unknown. Partial overlap means a nonempty overlap between nonidentical represented energy scopes, including proper containment, and supplies no quantity or containment direction. Physical backing may involve separate resources, a shared resource, or remain unknown. Shared physical backing alone establishes no duplicate commercial entitlement. Commercial disjointness alone establishes no joint physical feasibility.

**Qualification.** Validate the pair, context, complete assertion tuple and every member before checking visibility. Reject foreign pairs even when late or out of scope. Use the independent original inclusive cutoff and exact supplier, portfolio, market and delivery endpoints. No visible assertion yields unknown. Visible evidence with no matching scope yields ineligible. Compare all declared canonical values only among visible, applicable assertions. Exact repeats collapse, including reversed pairs, equivalent UTC instants and equivalent omitted or null optional declarations. Differences in either axis, relationship reference or first availability cause conflict. Complementary partial declarations are not merged, and no ranking or supersession is inferred. This scope-first relationship rule leaves ADR-262 single-source conflict precedence in force for source assertions.

**Result and replay.** Return the canonical pair, one status and the original evidence when qualified. Direct construction enforces the supported status, evidence type and same-pair association. Qualified requires evidence, and the other statuses forbid it. Construction does not imply temporal or commercial qualification. The original cutoff governs replay. An explicitly later cutoff can expose a contradiction.

**Commercial boundary.** A qualified relationship may establish overlap and confers no permission to combine energy. Individual source eligibility, mutual relationship, population completeness, joint physical feasibility and allocation claim completeness are separate facts. Future commercial consumers must establish applicability to the exact source evidence versions they intend to use. Matching source IDs alone cannot establish applicability after an underlying entitlement changes. Version binding remains deferred. There is no group or transitive inference, alias resolution, joint capacity analysis, aggregation, allocation, conservation execution, procurement recalculation, or operational authority. See the [Python contract](DATA_CONTRACTS.md#chunk-274-one-source-pair-relationship-evidence) and [Chunk 274 validation](TESTING_STRATEGY.md#chunk-274-one-source-pair-relationship-validation).

---

## ADR-265 — Qualify one explicit synthetic supply allocation against an independently resolved source and obligation

**Status.** AramArch7 reviewed the scope and Alex approved these decisions. Chunk 275 was published in the combined batch 272–281.

**Independent evidence.** The caller supplies the original cutoff and expected commercial scope, the declared source ID and its assertions, and an outgoing obligation declaration independently of the claim. The declaration carries the original canonical sale, the portfolio, market and consumer association, its own first availability and an immutable reference to the sale confirmation revision. For this fixture the sale seller represents the supplier and the sale source reference identifies the outgoing obligation. The sale contracts carry neither the association nor the revision reference.

**Exact binding.** The allocation carries a stable ID, assertion provenance, allocated Decimal MWh, first availability, and the exact source and obligation evidence it claims to bind. Compare the original qualifying source and the independent obligation declaration on every canonical field. Equivalent UTC instants and numerically equal finite Decimals compare equal. Canonical comparison detects changes to represented sale terms. The caller changes the revision reference for changes outside the model, including price-only revisions. Incorrect reuse of that reference for unrepresented changes is undetectable here. There is no registry or supersession policy.

**Precedence.** Validate the complete invocation before returning a commercial outcome, including the membership of late source assertions. Evaluate claim visibility, then source resolution under ADR-262, then the independent obligation with the published sale qualifier and the association's first availability, then scope and exact binding. Apply both quantity bounds last. Use the fixture in ADR-261 and its original inclusive 10:30 UTC cutoff. Same-auction clearing remains ineligible. Timing and commercial qualification use supplied evidence and establish no authorization.

**Quantity.** A claim must fit both the qualified source quantity and the confirmed obligation quantity. Check equality inclusively using direct Decimal comparisons. Use exact Decimal 2 only after the qualified sale confirms the fixture commitment. A positive amount against explicit zero fails the source bound. An explicit zero can be locally admissible, and missing evidence remains unknown. Accept partial quantity for the full interval. Partial interval overlap and proration remain deferred.

**Outcome.** Return one frozen result with a status, precedence-compatible reasons in a fixed order, and the original claim only when locally admissible. A direct result constructor validates shape. Only the qualifier evaluates commercial applicability. A single bound violation disproves the claim even with unknown competing claims. Passing both bounds establishes individual admissibility. Competing claim completeness, duplicate and conflict resolution, aggregate conservation, coverage, remaining quantity, procurement and operational authority remain separate decisions.

**Architecture.** The standalone allocation application module directly reuses the source resolver and sale qualifier. Its domain module imports canonical evidence only. The historical secured-supply importer guard allows precisely the allocation domain and application import edges required by this operation, checks both new modules' inward dependencies, and guards allocation from runtime and script consumers. The existing supply and sale modules and scenario economics retain their published behavior. See the [Python contract](DATA_CONTRACTS.md#chunk-275-one-explicit-synthetic-supply-allocation-claim) and [validation](TESTING_STRATEGY.md#chunk-275-local-synthetic-supply-allocation-validation).

---

## ADR-266 — Resolve assertions for one synthetic supply allocation

**Status.** Alex approved these eight decisions after AramArch7’s review. Chunk 276 was published in the combined batch 272–281.

1. **Independent identity.** The offline caller declares one allocation ID and one proposal cutoff independently of an immutable assertion tuple. Canonical ID validation strips surrounding whitespace and preserves case and internal whitespace. Incorrect types raise `TypeError`, blank IDs raise canonical `ValidationError`, and non-aware cutoffs or foreign allocation IDs raise `ValueError`. Validate every ordinarily constructed canonical member before visibility filtering, including late members and members after an apparent conflict.
2. **Visibility and outcomes.** Normalize the cutoff to UTC and include assertions whose own first availability is at or before it. Empty and late-only tuples yield `unknown`. Visible agreement yields `resolved`, and any visible disagreement yields `conflict`. Replay with the original cutoff preserves its visibility boundary. A separately supplied later cutoff may expose a contradiction.
3. **Assertion provenance.** The canonical outer `assertion_reference` participates in equality. Different visible references conflict even when every other field agrees. Reusing a reference cannot hide a change to other fields. Provenance aliases, corrections and supersession require separate policies.
4. **First availability.** Different visible outer first-availability instants conflict. UTC-equivalent instants agree. Availability of nested source, sale and association evidence participates in equality as part of those values. Only the outer allocation assertion is filtered by time here.
5. **Canonical equality.** Compare every canonical field of the allocation, source, obligation association and sale, including the immutable sale revision reference. The two Decimal quantities compare numerically and retain their model-level zero normalization. The sale commitment retains its canonical float semantics. Comparisons preserve Decimal context, flags and traps and perform no quantity arithmetic.
6. **Precedence.** Resolve outer assertion agreement before independent source resolution, sale qualification or the single-claim scope, binding and quantity checks can affect admissibility. A visible claim may resolve while individually inadmissible. When assertions disagree about source or obligation identity, independent commercial inputs cannot choose a representative. The caller may separately pass resolved evidence to the ADR-265 qualifier with independent inputs at the original cutoff.
7. **Original representative.** Among equivalent assertions, prefer the lowest allocated MWh Decimal exponent, then the lowest source confirmed MWh Decimal exponent, then positive float zero if the nested sale commitments otherwise differ only by zero sign. A full representation tie can retain either indistinguishable original. Return an original assertion whole and preserve its canonical provenance. The representation preference asserts no measurement precision.
8. **Result integrity.** The frozen, slotted, keyword-only result carries a canonical allocation ID, one supported status and the original evidence only for `resolved`. Direct construction enforces types, status and evidence identity association. Visibility and agreement are established during resolution.

**Rationale and consequences.** [ADR-261](#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence) establishes duplicate and conflict policy for a single identity. [ADR-262](#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source) supplies the cutoff and comparison precedent for sources. [ADR-263](#adr-263--resolve-a-declared-roster-of-synthetic-secured-supply-sources-without-aggregation) supplies a separate source roster operation. [ADR-264](#adr-264--qualify-synthetic-commercial-overlap-and-physical-backing-evidence-for-one-secured-supply-source-pair) applies scope filtering to source-pair relationships. [ADR-265](#adr-265--qualify-one-explicit-synthetic-supply-allocation-against-an-independently-resolved-source-and-obligation) owns the existing contract for individual allocation admissibility. Keeping allocation resolution standalone makes contradictory bindings visible and preserves the exact source and obligation evidence required for a later qualifier call. Distinct allocation IDs remain independently evaluated even when their evidence overlaps. Resolution establishes no roster completeness, aggregate conservation, coverage, remaining supply, procurement change or operational authority. The operation stays in the existing allocation application module with no runtime or script consumers. See the [Python contract](DATA_CONTRACTS.md#chunk-276-one-allocation-assertion-resolution) and [validation](TESTING_STRATEGY.md#chunk-276-local-allocation-assertion-resolution-validation).

---

## ADR-267 — Resolve a declared roster of synthetic supply allocation IDs

**Status.** Alex approved Option A and the ten decisions below after reviewing the prospective scope. Chunk 277 was published in the combined batch 272–281.

1. **Independent ordered roster.** The offline caller supplies an ordered tuple of expected allocation IDs, a flat tuple of canonical allocation assertions and one independent aware proposal cutoff. Use existing EntityId rules. Strip surrounding whitespace and preserve case and internal whitespace. A roster independent of evidence lets the resolver represent missing assertions.
2. **Empty and partial rosters.** A roster may describe any requested subset. Return an empty tuple for two empty tuples, after validating the cutoff. Produce one outcome for every declared identity, including identities with missing or late-only evidence.
3. **Duplicate canonical identities.** Reject duplicate canonical IDs with ValueError, including IDs that match after stripping surrounding whitespace. Case-sensitive distinctions survive canonicalization.
4. **Undeclared assertions.** Reject every assertion outside the declared roster with ValueError. Apply membership to late or commercially inadmissible assertions, members after an apparent conflict and assertions supplied against an empty roster.
5. **Complete validation.** Validate the cutoff, both containers, every roster ID and the type and membership of every assertion before the first resolution call. Wrong types raise TypeError, blank IDs raise canonical ValidationError, and non-aware cutoffs, duplicates and foreign IDs raise ValueError.
6. **Exact delegation.** Group original assertion objects in their relative input order under canonical IDs. Call the ADR-266 resolver exactly once per declared ID in roster order, even for empty groups. Pass immutable groups and the original aware cutoff object. ADR-266 owns inclusive visibility, canonical equality, provenance conflict and representative selection.
7. **Ordered immutable output.** Return the delegated SyntheticSupplyAllocationResolution objects unchanged in a tuple in roster order. Each already carries its canonical identity. The tuple length equals the roster length.
8. **Local conflicts.** Resolved, unknown and conflicting identities can coexist. Different visible assertion references for the same identity conflict under ADR-266. Malformed invocations fail as a whole during validation before any group resolves.
9. **Cross-identity evidence.** Resolve distinct IDs separately even when they share provenance, source evidence or confirmation reference, obligation evidence or sale revision, quantities, delivery interval or every other represented field. Interpreting cross-identity contradictions, aliases or commercial independence requires a separate policy.
10. **Completeness and conservation.** Declared IDs describe the requested population only. Even a roster containing only resolved results can be partial or contain individually inadmissible assertions. Preserve results even if competing claims together exceed a common source or obligation. Completeness, eligibility, conservation, coverage, remaining supply, procurement and authority require their own evidence and decisions.

**Rationale and architecture.** [ADR-261](#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence) defines distinct evidence layers and the conservation limits for a complete relevant set. [ADR-262](#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source) supplies the single-source resolution precedent, and [ADR-263](#adr-263--resolve-a-declared-roster-of-synthetic-secured-supply-sources-without-aggregation) supplies the source roster pattern. Allocation results already carry an identity on every outcome. [ADR-264](#adr-264--qualify-synthetic-commercial-overlap-and-physical-backing-evidence-for-one-secured-supply-source-pair) keeps commercial overlap and physical backing separate for an explicit pair. [ADR-265](#adr-265--qualify-one-explicit-synthetic-supply-allocation-against-an-independently-resolved-source-and-obligation) owns individual commercial evaluation with independent evidence. [ADR-266](#adr-266--resolve-assertions-for-one-synthetic-supply-allocation) owns same-ID assertion agreement and replay at the original cutoff. The new operation stays in the existing allocation application module and uses the existing domain evidence and result contract. The historical architecture guards and offline commercial fixture remain in force. See the [Python contract](DATA_CONTRACTS.md#chunk-277-declared-allocation-roster-resolution) and [validation](TESTING_STRATEGY.md#chunk-277-local-allocation-roster-validation).

---

## ADR-268 — Synthetic allocation claim-set completeness and aggregate conservation evidence

**Status.** Alex approved the ten decisions below. Documentation-only Chunk 278 was published in the combined batch 272–281.

**Context.** [ADR-261](#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence) sets the two inclusive conservation limits. For each source, distinct eligible outgoing allocations may total at most its confirmed secured MWh. For each outgoing obligation, distinct eligible incoming allocations may total at most its confirmed committed MWh. [ADR-262](#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source) and [ADR-263](#adr-263--resolve-a-declared-roster-of-synthetic-secured-supply-sources-without-aggregation) resolve source assertions and declared source rosters. [ADR-264](#adr-264--qualify-synthetic-commercial-overlap-and-physical-backing-evidence-for-one-secured-supply-source-pair) qualifies two separate source-pair relationship axes. [ADR-265](#adr-265--qualify-one-explicit-synthetic-supply-allocation-against-an-independently-resolved-source-and-obligation) qualifies one claim against independent source and obligation evidence. [ADR-266](#adr-266--resolve-assertions-for-one-synthetic-supply-allocation) and [ADR-267](#adr-267--resolve-a-declared-roster-of-synthetic-supply-allocation-ids) resolve assertions for one allocation ID and then for a caller-declared roster. The following decisions set evidence prerequisites and the strongest conclusions for a later evaluation.

### 1. Initial fixture boundary

Use only the existing synthetic workflow `fixture-proposal-workflow`, supplier `fixture-seller`, portfolio `fixture-portfolio`, market `fixture-market`, consumer `fixture-consumer` and confirmed outgoing obligation `fixture-sale-obligation`. The commitment is exactly 2 MWh for [2026-10-01 16:00 UTC, 2026-10-01 17:00 UTC). The original inclusive proposal cutoff is 2026-10-01 10:30 UTC. Several claims may individually qualify against this sale under ADR-265. Qualification of additional outgoing obligations falls outside that fixture qualifier. General multi-obligation evaluation requires separately approved independent obligation evidence, identity and revision rules, qualification and an exact commitment quantity policy. The [broader historical examples](TESTING_STRATEGY.md#chunk-265-future-offline-secured-supply-and-allocation-acceptance) remain prospective.

### 2. Independent completeness declaration

Require a declaration supplied independently of the allocation assertions. It identifies its issuer, reference or revision and first availability, the stable identity namespace, supplier, portfolio and market, both exact delivery endpoints and the independent original proposal cutoff. It identifies the precise population for which completeness is asserted, the expected allocation identities, the relevant source and obligation evidence, and the treatment of relevant endpoints with zero claims. It accounts for competing uses and claims crossing the chosen boundary. A Boolean flag or a caller-supplied roster alone cannot supply this evidence. The absence of additional records and the success of individual qualification cannot establish closure. The offline application can assess consistency of a caller-stipulated synthetic population within the declared scope. Establishing independent real-world completeness requires authoritative external evidence and remains unimplemented.

### 3. Exact identity and revision binding

Bind the declaration to each relevant source identity and its canonical qualifying evidence, including its confirmation reference or applicable revision evidence. Bind each obligation identity to its exact confirmation revision and each expected allocation identity to the applicable assertion evidence. The bindings cover quantities, provenance, delivery endpoints and other represented commercial terms. The caller must supply applicable revision evidence for changes outside the canonical model, including sale terms such as price where the model omits them. Reuse of a stable ID or reference alone cannot establish continuity. A declaration for prior source confirmations, obligations or allocation evidence cannot support replay against changed evidence. This policy introduces no identity model, registry, versioning implementation or supersession mechanism.

### 4. Temporal eligibility and replay

Normalize aware timestamps to UTC and compare exact instants at the original independently supplied inclusive cutoff. A declaration first available exactly at cutoff qualifies on timing. A later declaration cannot establish completeness for that earlier evaluation. Late-only expected evidence is unavailable there. Conflicting visible declarations and stale or mismatched evidence revisions prevent the conclusions that depend on them. Replay retains the original cutoff and applicable evidence bindings. A separately supplied later evaluation may see newly available declarations, assertions or conflicts and must establish applicability again. ADR-266 retains its existing outer assertion visibility and conflict rules. ADR-267 validates the entire invocation before resolution and rejects undeclared assertions even when late. Malformed inputs remain invocation errors under the relevant contract. A well-formed evidence submission can fail to establish completeness.

### 5. Source-side completeness

A source-side pass requires sufficient evidence of all relevant eligible outgoing allocations against the exact qualified source revision, including claims to other obligations and claims crossing a narrower caller-selected boundary. In this one-sale fixture, require an applicable explicit stipulation addressing every other relevant use, including its absence where appropriate. Completeness for incoming claims to the fixture sale cannot establish source-side completeness. Unknown competing uses preclude an exact remaining-supply finding. Independent qualification of a positive source alone establishes its secured quantity within scope and leaves allocation and remaining allocatable quantity undetermined.

### 6. Obligation-side completeness

An obligation-side pass requires sufficient evidence of all relevant eligible incoming allocations against the exact confirmed obligation revision, including every relevant contributing source. Closure at one source leaves other incoming claims open. A combined finding requires closure of all source and obligation boundaries on which it depends. A common supplier, portfolio, market and delivery interval alone does not close those boundaries. Commercial overlap, physical backing and simultaneous deliverability require separate evidence. Passing per-identity bounds establishes neither joint physical feasibility nor permission to combine overlapping energy.

### 7. Explicitly complete empty populations

An applicable, demonstrably complete empty population establishes zero allocated energy within its declared scope. An absent or partial declaration, a declaration with missing expected evidence, and a populated declaration contradicted by relevant evidence all leave closure unestablished. Valid relevant claims contradict a declaration of complete emptiness. Zero allocations to one obligation establish neither zero secured supply nor absence of other obligations. An exact source residual additionally requires the applicable qualified source quantity and closure of all its relevant outgoing claims.

### 8. Violation from a settled subset

**PASS**, **VIOLATION** and **INSUFFICIENT_EVIDENCE** describe prospective policy conclusions for one applicable quantitative bound. They define no executable result contract. A pass requires adequate closure, settled membership, applicable qualification and a total at or below the exact bound, including equality. An established subset can prove a violation before closure if its members are distinct, individually eligible and bound to the same exact applicable source or obligation revision. Unresolved aliases, revisions or conflicts must be unable to change the subset’s membership or quantities or invalidate its bound. All eligible quantities are nonnegative. Additional nonnegative quantities cannot repair an established excess. The complete total and exact final excess may remain unknown. If neither a pass nor a violation is established, the conclusion is insufficient evidence.

Assume each pair below consists of distinct, individually eligible claims with settled membership and quantities against the same exact confirmed 2 MWh obligation revision. Assume any unknown claims cannot invalidate that subset or its bound.

- **Example A.** 1.3 MWh + 1.1 MWh = 2.4 MWh. The established subset violates the 2 MWh bound even if further claims remain unknown.
- **Example B.** 0.7 MWh + 0.9 MWh = 1.6 MWh. Without adequate closure, the evidence is insufficient for a pass.

### 9. Ambiguity and failure handling

Missing, stale, unresolved or contradictory evidence blocks positive findings that depend on it. This includes same-ID assertion conflicts, including conflicting endpoints, unknown sources or obligations, individually inadmissible claims, unexplained relevant assertions, missing declared assertions, ambiguous shared provenance, possible aliases or duplicate commercial claims, unresolved commercial overlap, shared physical backing where deliverability is unestablished, and conflicting completeness declarations. Preserve established individual failures separately from aggregate findings. Do not drop problematic claims from the population to obtain a pass. Unresolved claims cannot erase a violation when they cannot affect its settled subset or bound. State findings only for the boundary supported by the evidence. Trimming, prioritization, automatic correction, winner selection and implicit supersession remain excluded. Cross-identity adjudication requires a separate approved policy.

### 10. Numerical implementation boundary

The current source and allocation evidence uses strict, finite, nonnegative Decimal quantities, direct exact comparisons and unsigned zero normalization. Before executable aggregation or residuals, separately approve exact summation, subtraction and comparisons, coefficient length and exponent handling, precision and carry, input and output representability, maximum item counts and resource limits. Isolate computations from the caller’s Decimal context and preserve its precision, exponent limits, rounding mode, flags and traps. Define how inability to compute exactly within approved limits prevents a numerical conclusion. For example, `1 + 1E-10000` needs 10,001 significant decimal digits to retain both nonzero terms in a single exact decimal result. ADR-260’s fixed 350-digit context was selected for the fixture demand comparison. It cannot ensure exactness for unrestricted allocation quantities. Current sale commitment evidence uses a float. The fixture’s 2 MWh is exactly representable and ADR-265 uses exact Decimal 2 after confirming it. General commitment quantities require a separate exact representation policy. This decision approves no precision limit, rounding, quantization, truncation, tolerance, resource threshold or numerical algorithm.

**Rationale and consequences.** Assertion agreement, individual commercial admissibility, population closure, aggregate conservation, and commercial or physical feasibility each require their own evidence. Preserving those boundaries allows an established violation to stand without treating absent claims as zero or overstating a pass. The [evidence requirements](DATA_CONTRACTS.md#planned-synthetic-allocation-claim-set-completeness) and [prospective acceptance matrix](TESTING_STRATEGY.md#chunk-278-prospective-claim-set-and-conservation-acceptance) document the distinction. The confirmed 2 MWh sale and the separately stipulated 2 MWh uncovered purchase need retain their existing meanings. Baseline demand is 3 MWh with +1 MWh variance and contractual revenue of 90.00 AMD. Margins remain +6.00 and −8.00 AMD, the independent SELL remains 5.0 MW at 46.00 AMD/MWh, and the conditional BUY remains 2.0 MW at 44.00 AMD/MWh with a hypothetical full-coverage cost of 88.00 AMD.

**Non-goals.** This decision introduces no public API, executable schema or result model, completeness service, population-wide qualification, general obligation qualifier, cross-identity adjudication, aggregate conservation, coverage or residual calculation. It authorizes no procurement or pricing change, allocation assignment or optimization, reservation, revised margin or bid behavior, trade execution, settlement, real-world integration or operational authority.

---

## ADR-269 — Minimum synthetic allocation completeness declaration for one exact endpoint revision

**Status.** Alex approved these eight semantic decisions following AramArch8 review. Documentation-only Chunk 279 was published in the combined batch 272–281. Chunk 277 was the latest executable increment through Chunk 279.

**Context.** [ADR-268](#adr-268--synthetic-allocation-claim-set-completeness-and-aggregate-conservation-evidence) governs completeness and aggregate conservation evidence. This decision specifies the minimum evidence the offline caller stipulates for one endpoint within ADR-268's existing one-sale fixture and original inclusive cutoff. [ADR-265](#adr-265--qualify-one-explicit-synthetic-supply-allocation-against-an-independently-resolved-source-and-obligation) continues to govern individual commercial qualification.

### 1. One exact endpoint

A declaration concerns exactly one secured-supply source revision and all relevant outgoing allocations against that revision, or one outgoing obligation revision and all relevant incoming allocations to that revision. The direction is part of the declaration's meaning. Retain the exact endpoint binding when the expected population is explicitly empty.

### 2. Independent closure

Source-side and obligation-side completeness require independent evidence. A declaration about one endpoint cannot establish closure at the opposite endpoint. Account for relevant competing uses and claims crossing the boundary even when the caller selects a narrower commercial scope. A combined conclusion requires each independently necessary endpoint boundary to be established.

### 3. Issuance and scope

The offline caller supplies the declaration independently of the assertion population. Identify its issuer, declaration reference or revision, first availability, stable caller-declared identity namespace, workflow, supplier, portfolio, market, both exact delivery endpoints, original independent proposal cutoff, direction, and exact endpoint binding. Preserve the consumer association through the applicable obligation evidence. Issuer, namespace, and workflow remain distinct facts. The original cutoff recorded in the declaration must be checked against the independently supplied evaluation cutoff, which remains authoritative for evaluation.

### 4. Exact evidence binding

Require complete canonical snapshots with their confirmation, assertion, and revision references. Reuse the semantics of `SyntheticSecuredSupplyEvidence`, `SyntheticOutgoingObligationEvidence`, and `SyntheticSupplyAllocationEvidence` where sufficient. Bind every expected allocation identity to its applicable assertion evidence, including exact endpoint evidence. Preserve represented scope, quantities, availability, commercial declarations, and provenance under existing canonical equality. A stable ID or reference alone is insufficient. Within the existing synthetic scope, the caller must supply applicable revision evidence when relevant terms outside the canonical fields change. In particular, a price-only change is undetectable when the caller incorrectly reuses `sale_revision_reference` and the represented sale evidence is unchanged. This decision introduces no registry, digest protocol, revision generation algorithm, supersession mechanism, or external identity system.

An expected snapshot states what the issuer expects. It cannot supply the independent assertion, the independently resolved source evidence, the independent obligation evidence, or the independent evaluation context. A missing independent assertion for an expected claim prevents a completeness finding, even when the declaration contains its full expected snapshot.

### 5. Expected membership

Expected allocation IDs are unique within a declaration after canonical `EntityId` normalization. Strip surrounding whitespace and preserve case and internal whitespace. Expected population order establishes no priority, entitlement, completeness, or independence. Duplicate expected entries are malformed. Repeated original assertions for a declared ID remain subject to [ADR-266](#adr-266--resolve-assertions-for-one-synthetic-supply-allocation). Preserve the ordered roster contract in [ADR-267](#adr-267--resolve-a-declared-roster-of-synthetic-supply-allocation-ids).

### 6. Other uses and explicit emptiness

Distinguish an express absence of other relevant uses or contributions, known relevant uses or claims that cannot yet be qualified or fully represented, and remaining uncertainty about other relevant uses or contributions. Known unsupported uses can coexist with remaining uncertainty. An express absence must agree with the scope and the declared accounting. Preserve known competing claims whose obligations ADR-265 cannot qualify. Unsupported uses cannot be treated as zero.

An empty expected population alone is insufficient for closure. An affirmative stipulation of complete emptiness requires the exact endpoint and explicit accounting for all other relevant uses or contributions, including crossing claims. Under ADR-268 an applicable, demonstrably complete empty population establishes zero allocation within its declared scope only. Executable zero calculation remains deferred.

### 7. Responsibility boundaries

| Responsibility | Scope |
| --- | --- |
| Intrinsic canonical domain semantics | Require immutable evidence, canonical identities, required provenance, aware instants normalized to UTC, an ordered delivery interval, one coherent endpoint and direction, unique expected membership, internally consistent expected bindings, and coherent accounting for competing uses. |
| Invocation-level structural validation | Validate proper caller inputs. Preserve strict roster membership and whole-invocation validation before delegation under ADR-267. |
| Future application applicability and consistency | Check the independent evaluation context, independently resolved source evidence and independent obligation evidence, cutoff visibility, replay, applicable revisions, expected versus observed evidence, conflicts, missing expected evidence, unexpected relevant evidence, and endpoint closure. |
| Deferred commercial and numerical evaluation | Population-wide eligibility, cross-identity aliases, aggregate conservation, exact source-pair applicability, joint feasibility, exact arithmetic, coverage, and remaining supply require separate decisions or implementation. |

A late declaration can be structurally well formed while failing to establish original-cutoff completeness. A stale but internally coherent snapshot likewise remains well formed. Its applicability depends on comparison with independent evidence.

### 8. Conflict preservation and replay

Preserve contradictory declarations and assertions. Disagreement between visible declarations relevant to the same endpoint and evaluation leaves closure unestablished. Differences in issuer or declaration reference cannot conceal contradictory population assertions. Silent issuer ranking, newest-declaration selection, merging incompatible evidence, and automatic supersession are excluded.

Preserve ADR-266's outer assertion visibility and conflict for differing visible assertion references under the same allocation ID. Retain all received assertions relevant to consistency and resolution, including assertions that differ from the expected snapshot. Distinguish separately supplied consistency evidence from the strict ADR-267 roster input. Preserve the resolver's rejection of undeclared members, including late ones, while retaining unexpected evidence needed to assess the declaration.

Replay retains the original inclusive UTC cutoff and applicable evidence bindings. A separately supplied later evaluation must establish its own applicability within the existing limits of ADR-265. Under ADR-268, a settled subset can establish a violation before closure when distinct, individually eligible claims already exceed the exact bound at the same applicable endpoint revision. Unresolved evidence must be unable to alter that subset, its quantities, or its bound. Additional nonnegative claims cannot repair the excess. The complete total and exact excess may remain unknown.

**Consequences.** The [evidence summary](DATA_CONTRACTS.md#minimum-declaration-for-one-exact-endpoint-revision) and [prospective declaration cases](TESTING_STRATEGY.md#chunk-279-prospective-endpoint-declaration-acceptance) describe a semantic contract. Python schema, completeness evaluation, population-wide qualification, aggregation, and operational use remain deferred.

## ADR-270 — Standalone offline demonstration report

**Status.** Alex approved the presentation decisions and implementation scope following AramArch8 review. Chunk 280 was published in the combined batch 272–281.

**Context.** The operator needs a portable demonstration for prospective data and API providers before partner data is available. The existing daily forecast and decision-aware walkthrough use independent evidence and issue times. Combining their results in a document does not join their executions.

**Decision.** [The report command](scripts/run_offline_demo_report.py) requires an explicit decision-aware invocation and an unused local HTML destination outside the checkout. It calls the ADR-251 daily forecast once and validates both target rosters, issue times and AMD prices as in the original display. It presents the actual hourly series using accessible inline SVG and a complete table. Identical evidence produces the same document without a wall-clock creation timestamp.

The shared caller in [the walkthrough](scripts/run_proposal_walkthrough.py) prepares the position, optional cap and relationship and invokes the existing workflow once. The report always requests reconciliation. ADR-250 and ADR-256 retain the decision-aware Chief Orchestrator path. A positive decision authorizes offline ingestion only. Negative and missing decisions are distinct normal stops with no one-hour results. The established CLI grammar and legacy ADR-230 Python entry remain available.

The script-local frozen result retains the exact handoff and observations. The existing assessment owns expected margin, the strategy owns hypothetical bids, and the existing reconciliation owns forecast energy and variance. Both displays share the calculation of coverage at the applicable limit. The renderer formats returned values without reconstructing commercial results or parsing terminal output. The optional coverage input changes strategy evidence. Variance creates no additional procurement obligation.

**Consequences.** The report needs no server, external resources, JavaScript, new dependency or production route. It publishes the completed UTF-8 bytes via an exclusive hard link from a temporary sibling file. The output filesystem must support hard links. Existing destinations are preserved. Errors produce a nonzero exit. See the [operator commands and checks](TESTING_STRATEGY.md#chunk-280-offline-demonstration-report).

The day uses synthetic histories. The hour uses normalized fixture CSV consumption and a fixture market observation. Both run previous-day persistence. The assessment score is stipulated and omitted. Strategy and assessment remain fixture-backed. No other interval has evaluated proposals. No execution, settlement, external acquisition or partner-data performance is represented. ADR-268 and ADR-269 retain their independent prospective scope.

## ADR-271 — Operator-supplied synthetic consumption for the offline report

**Status.** Alex approved these four decisions following AramArch8 review. Chunk 281 was published in the combined batch 272–281.

1. **Authority and scope.** Extend only the [ADR-270 report](scripts/run_offline_demo_report.py) with the paired options `--synthetic-consumption-csv NAME.csv` and `--declare-consumption-available-at 2026-10-01T09:00:00Z`. Omission preserves the tracked fixture. Each option may occur once. Only successful decision-aware ingestion and market validation permit alternative file access. Refusal and missing authority retain the independent day and their ordinary stops.
2. **Availability.** The operator stipulates complete synthetic availability at that exact UTC instant, before the 10:00 issue. Bind it to the invocation's graph-returned state, consumer, source and batch. Disclose the declaration and the separate reference day without private file details. The declaration establishes no real receipt time.
3. **Evidence.** Require the [one-record contract](DATA_CONTRACTS.md#operator-declared-synthetic-consumption-snapshot) and reject the entire alternative on any warning, error or rejected row. Retain ADR-258 for default evidence. No failed alternative may trigger fallback or report publication. ADR-260 reconciliation remains independent of the fixed sale, DAM-driven margin and hypothetical bids.
4. **Local files.** Require a plain sibling CSV filename in an operator-controlled directory outside the checkout on a verified local Windows volume. Reject remote or unverified mappings, traversal, device and stream names, redirection, nonregular inputs, files over 4096 bytes and collisions. Preserve exclusive hard-link publication. The operator must keep the directory stable throughout execution. The path-based adapter cannot guarantee protection against adversarial concurrent replacement.

**Consequences.** The reference day retains ADR-251 history. One-hour demand may differ even at the same delivery target. ADR-268 and ADR-269 remain prospective. No aggregation, allocation closure, procurement, execution or settlement authority follows.

## ADR-272 — Optional synthetic reference day

Chunks 272–281 were Architect-accepted and published together in one commit `06e17d6fc637f53bac126f2322e29beb5a64e16a` with one direct lightweight tag `chunk-281`. AramArch8 accepted Chunk 282, published as `516128f9c1cf71fd37d0413263f3070c8448a5ac` with direct lightweight tag `chunk-282`, tree `43a4dde0a6ebe0ebf8787852c1cd25085f3f9cc1` and sole parent `06e17d6fc637f53bac126f2322e29beb5a64e16a`.

**Decision.** Alex approved one deterministic, report-only `--daily-profile reference` selection following AramArch8 review. Omission keeps the stock builder and historical output. Invalid and repeated selections fail before execution. The [reference builder](scripts/run_full_day_forecast.py) constructs canonical histories from two immutable sequences of [approved observations](DATA_CONTRACTS.md#synthetic-reference-day) with distinct deterministic load and price run IDs. It retains ADR-251 timing and availability checks. The existing parallel executor runs both previous-day persistence models. A failure aborts publication without fallback.

**Presentation and authority.** The [HTML report](scripts/run_offline_demo_report.py) labels the selected day and discloses the invented histories. Each chart and table cell uses returned forecast evidence. The separately issued one-hour forecast uses its own CSV and market observation. The two synthetic scenarios can differ at 16:00. Neither supersedes the other. Ordinary stops retain the independent day without commercial results. The operator CSV remains subject to ADR-271. Commercial terms, coverage, proposal identity and authority remain unchanged. No calibration, measured performance, procurement, execution or settlement follows. See the [operator commands](TESTING_STRATEGY.md#chunk-282-reference-day-validation).

## ADR-273 — Interactive Windows launcher for the standalone synthetic offline report

Chunk 283 was published as `c875c4f39e0a7e30932a292bb71590fd08f638ce` with direct lightweight tag `chunk-283`, tree `357ad358b43899e493baa53886e5196f145d02e2` and sole parent `516128f9c1cf71fd37d0413263f3070c8448a5ac`.

Alex approved a Windows presentation layer for the December partner demonstration after AramArch8 review. The [CMD wrapper](scripts/launch_offline_demo.cmd) starts the [native launcher](scripts/launch_offline_demo.py) using the locked Python 3.12 environment with Tk. Each accepted action starts the standalone report CLI once with `--daily-profile reference`. The existing workflow owns every forecast, evidence gate, assessment, hypothetical proposal, reconciliation and published HTML byte.

The operator chooses a fresh positive, negative or deliberately missing decision. An untouched decision blocks execution. Only a positive choice can add hypothetical coverage and requires separate acknowledgement of synthetic availability at `2026-10-01T09:00:00Z`. That route supplies one prepared 0, 2, 3 or 7 MW sibling CSV by name. The other two routes omit both CSV options and retain independent daily output. The launcher offers no arbitrary numerical entry, path selection or CSV generation.

Prepare `AramOfflineDemo` under the Windows user profile outside all worktrees on a local, unredirected volume supporting hard links. Keep the folder and files stable under operator control. The report acquires the CSV only after authorized ingestion and market checks. Path checks cannot prevent adversarial concurrent replacement. Reports retain exclusive publication and remain on disk. A successful exit and a fresh regular HTML file are required before Windows opening dispatch. Dispatch does not verify rendering. No production, procurement, trading or settlement authority follows.

## ADR-274 — Editorial presentation for the reference profile

Chunk 284 was published as `385d97cc9856de051b542dd7c50be8a5b0bb8888` with direct lightweight tag `chunk-284`, tree `694b03bbbfc86e2ad620e6c50b798868cc4ec669` and sole parent `c875c4f39e0a7e30932a292bb71590fd08f638ce`.

Alex approved a separate visual treatment for the optional synthetic reference day introduced by ADR-272. The seven launcher scenarios need distinguishable titles and a readable interpretation of the commercial hour. Changing all historical documents would break the established reproducibility boundary.

Select the editorial layout only with `--daily-profile reference`. Those HTML bytes may change. All eight established invocations without a profile must remain byte-identical. Keep the standalone document, restrictive content security policy, inline charts and native table disclosure. Preserve ADR-271 acquisition and ADR-273 launcher behavior.

Derive the headline from returned reconciliation and the title from the delivery date, decision and, on success, returned load and requested mode. Preserve the signed value separately. A request does not establish BUY eligibility. Stops show their exact explanation and the independent day without commercial results. Only the daily section may present daily values, including both highlighted 16:00 points. No additional workflow, financial calculation, execution authority or prediction claim follows. ADR-268 and ADR-269 remain prospective.

## Chunk 285 — Partner data intake and ML pilot preparation

Documentation-only Chunk 285 was published as `069dd0d54b3d6772eebc99ffb732273dd41ca236` with direct lightweight tag `chunk-285`, tree `6d41ee40c295b41b7390d6bc76c706330a63df2d` and sole parent `385d97cc9856de051b542dd7c50be8a5b0bb8888`.

The [partner request](PARTNER_DATA_REQUEST.md) records open questions without adopting an exchange contract or changing ADR-271 through ADR-274. ADR-268 and ADR-269 remain prospective. No new architectural decision is required.

## ADR-275 — Synthetic Consumer Load holdout qualification

Chunk 286 was published as `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` with direct lightweight tag `chunk-286`, tree `b9e627d0a7c02fe8b1d482f3cd49683ce8bbc4cb`, sole parent `069dd0d54b3d6772eebc99ffb732273dd41ca236` and subject `feat: qualify synthetic consumer load holdout evidence`.

**Scope.** Alex approved the synthetic qualification policy after AramArch8 review. A caller preparing an offline Consumer Load experiment needs to know which exact inputs and labels were usable, including targets that historical builders would omit.

**Decision.** Declare one consumer, hourly UTC instantaneous power in MW and one immutable version per timestamp. Each version becomes final at its declared availability. Derive targets from a nonempty hourly training window and the following midnight-to-midnight UTC evaluation day, independently of observations.

**Synthetic resource safeguard.** Alex and AramArch8 approved a maximum of ten calendar years of training plus the independent 24-hour evaluation day. Even an empty history produces one evidence record per hour. Validate this limit and the representability of the earliest weekly lag and exclusive evaluation end before indexing observations, enumerating targets or allocating their evidence. Use February 28 for a February 29 anniversary in a non-leap year. The limit applies exclusively to this synthetic qualification operation. Future production datasets and other ML components remain outside its scope.

Issue each day's synthetic forecast at 23:30 UTC on the preceding calendar day. An exact 24-hour or 168-hour lag must be available strictly before that issue. Training inputs and labels must also be available strictly before the explicit fit time, which precedes evaluation issue. Evaluation labels may arrive through the explicit truth cutoff, inclusive, at or after the end of the evaluation day. Historical training issues describe input availability only. They imply no historical model execution.

Preserve every target, each usable observation and its availability. Record shortages in daily, weekly, actual order as specified in the [holdout contract](DATA_CONTRACTS.md#chunk-286--synthetic-consumer-load-holdout-qualification). Missing or late evidence affects only the relevant role. Reject malformed requests, duplicate instants, contradictory timing and unrepresentable ranges with sanitized `InvalidRequestError`. Never resolve conflicting revisions by choosing a winner.

**Consequences.** Daily persistence and one-feature inputs need the daily lag. Two-feature inputs need both lags. Scoring additionally requires eligible truth. A common three-way case requires all three roles. The future experiment must preserve denominators and verify exact artifact alignment under ADR-158. ADR-159 still distinguishes signed offline predictions from nonnegative live load. The operation fits and scores nothing. Dataset identity remains caller-owned. No Armenian schedule, commercial cutoff, partner finality or production revision policy is established. ADR-268 and ADR-269 remain prospective.

## ADR-276 — Historical Consumer Load arithmetic

Chunk 287 was published as `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` with direct lightweight tag `chunk-287`, tree `898230f65fd68280f81a19033c941ae8d5ee734f`, sole parent `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` and subject `fix: reject overflow in consumer load persistence MAE and lag-24h OLS`.

**Accepted.** Alex approved this decision following AramArch9 review. It supplements ADR-144 and ADR-147 only for `evaluate_previous_day_persistence_mae` and `fit_consumer_load_lag_24h_linear_regression`.

**Evidence.** Valid historical pairs from ADR-143 and ADR-145 exposed three defects. Two absolute errors of `2.0**1023` MW produced infinite MAE. A centered feature square could raise raw `OverflowError`. Two individually finite squares could sum to infinity and produce a spurious finite fit with slope 0 and intercept 1.5 MW.

**Decision.** Reject overflow or non-finite intermediate arithmetic with a static, sanitized `InvalidRequestError`, even when exact arithmetic could recover a representable result. Return no partial result. Validate the absolute-error total before taking its mean. Check the OLS means, centered sums, slope and intercept for finiteness. Keep the zero-variance failure ahead of target arithmetic. Preserve the existing validation order for input shape, consumer and chronology.

Keep the ordinary MW mean, exact zero errors, centered OLS formulas and signed finite parameters. No input cap, rescaling, rounding, regularization, clipping or fallback is introduced. Recovery of representable results after intermediate overflow is deferred.

**Consequences.** The separate trained evaluators, two-feature fit and DAM contracts are unchanged. ADR-158 still requires exact cohort alignment and delegated scoring. ADR-159 preserves signed offline predictions and ADR-275 qualifies synthetic evidence only. No experiment, performance claim or model selection follows. ADR-268 and ADR-269 remain prospective.

## ADR-277 — Synthetic Consumer Load experiment

Chunk 288 was published as `6728b46b10fce828db407f2c51fe1b7973ca8631` with direct lightweight tag `chunk-288`, tree `67c902c28b3627f6138dc1b1941ac9a31c6185ab`, sole parent `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` and subject `feat: run reproducible synthetic consumer load holdout comparison`.

**Accepted.** Alex approved this bounded synthetic experiment following AramArch9 review of the proposed scope. ADR-143 through ADR-159, ADR-275 and ADR-276 remain in force.

**Ownership and identity.** The [standalone runner](scripts/run_synthetic_consumer_load_experiment.py) owns the immutable [v1 series](DATA_CONTRACTS.md#chunk-288--synthetic-consumer-load-experiment), its verified fingerprint and the fixed UTC schedule. The [experiment operation](src/energy_trading/ml/consumer_load/synthetic_experiment.py) owns synchronous coordination. It keeps the complete intended roster, visible availability and ordered shortages in one frozen, slotted aggregate with the existing fits and historical artifacts. No test factory, external source, provider or live adapter participates.

**Timing and cohorts.** January 1–7, 2026 provide context. Train on January 8–14 and evaluate January 15. Issue each day at 23:30 UTC on the preceding day. Lags must be available strictly before issue. Training inputs and labels must also precede fitting on January 14 at 23:20. Evaluation truth may arrive through January 16 at 00:00 inclusive. A daily row needs the exact daily lag and label. A two-feature row additionally needs the weekly lag. Each OLS fit uses all its own eligible training rows, so missing weekly evidence can change sample sizes. The comparison alone cannot isolate the effect of a feature when populations differ.

**Execution.** Declare the common evaluation hours with both lags and truth before fitting. Build only target-specific pairs and triples. Verify their cardinality, identities, labels and features and check both chronological splits. Preserve wider model coverage and report inputs separately from truth. Never invent a label. Validate every output before projecting common positions. Call the ADR-158 comparator once and retain signed finite offline predictions.

**Failure and reproduction.** Reject missing or malformed required artifacts, an empty common cohort, invalid fits, unsafe arithmetic and misalignment without partial success or fallback. Translate historical weekly-key subtraction overflow to a sanitized `InvalidRequestError`. The fixed runner verifies complete v1 coverage and emits deterministic strict JSON. A failed run exits nonzero with a sanitized diagnostic. Record verified evidence manually in the [experiment log](EXPERIMENT_LOG.md#exp-20261223-01). No ranking, acceptance threshold, production selection, market claim or change to the demonstrations follows. ADR-268 and ADR-269 remain prospective.

## ADR-278 — Independent previous-week persistence and aligned two-feature OLS evaluation on synthetic Consumer Load

Chunk 289 was published as `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` with direct lightweight tag `chunk-289`, tree `95425666c88e6e060535fb3cbc8c5ce53abf4cbf`, sole parent `6728b46b10fce828db407f2c51fe1b7973ca8631` and subject `feat: compare weekly persistence with two-feature consumer load OLS`.

**Accepted.** Alex approved this bounded offline implementation and retrospective experiment after AramArch9 reviewed the design. ADR-142 through ADR-159 and ADR-275 through ADR-277 remain in force.

**Question.** How does a direct copy of the observation exactly 168 elapsed UTC hours earlier compare with the existing lag-24h + lag-168h OLS candidate on the same synthetic hours? Weekly persistence has no learned parameters and does not require a daily observation. Neither method is tuned.

**Eligibility.** Use one ADR-275 qualification and preserve every target, available role and ordered reason. Before fitting, declare the complete weekly and two-feature populations and common positions from that evidence. Weekly inputs require the weekly lag alone. Both lags are required for OLS. A label is necessary to produce either scored artifact. A missing daily lag leaves the weekly case visible. Missing truth leaves eligible inputs visible. Reject an empty common cohort before fitting.

**Execution.** Build each case from its own qualified pair and each OLS row from its own triple. Use every qualified training triple. Check both partitions returned by the existing chronological splitter, then reuse the published fitter and signed predictor. Validate the full outputs against the declared evidence before projecting common positions. Require one consumer, equal nonempty counts, strictly increasing timestamps, exact agreement with the common roster and identical labels. No sorting or post-prediction intersection is permitted.

**Failure.** Translate date underflow at the historical feature builder into sanitized `InvalidRequestError`. Reject malformed artifacts, unsafe arithmetic and invalid scores without fallback or partial success. Delegate unweighted MW MAE once to each evaluator over the aligned cohort. Preserve zero and signed finite OLS predictions. Apply ADR-276 rejection principles without rescaling or imposing a magnitude limit.

**Boundaries.** The [weekly runner](scripts/run_synthetic_consumer_load_weekly_experiment.py) independently implements the pinned [synthetic-consumer-load-hourly v1](DATA_CONTRACTS.md#chunk-288--synthetic-consumer-load-experiment) generation and encoding rules to preserve the Chunk 288 import boundary. It emits complete deterministic JSON only after serialization succeeds. See the [weekly comparison contract](DATA_CONTRACTS.md#chunk-289--previous-week-consumer-load-comparison) and [EXP-20261223-02](EXPERIMENT_LOG.md#exp-20261223-02). This previously examined synthetic holdout supports a reproducibility check. It provides no basis for ranking, production selection or commercial conclusions.

## ADR-279 — Seven rolling origins for synthetic Consumer Load

Chunk 290 was published as `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` with direct lightweight tag `chunk-290`, tree `060a764f9010e82cb94824136bebbbaf4501d9d4`, sole parent `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` and subject `feat: evaluate synthetic consumer load over seven rolling origins`.

**Accepted.** Alex approved this bounded synthetic experiment, v2 extension and narrow architecture amendment after AramArch9 review. ADR-275 through ADR-278 remain in force. The decision fixes the evaluation method. Publication requires separate review.

**Schedule.** For seven consecutive UTC midnights `T` at 24-hour intervals, require context from `T − 336h`. Train on `[T − 168h, T)` and evaluate on `[T, T + 24h)`. Fit 40 minutes before T and issue 30 minutes before T. Truth closes inclusively at `T + 24h`. Each target uses the issue before its own UTC day. Lags must be available strictly before issue. Training lags and labels must also precede fit. A prior evaluation label can enter a later window only when eligible for that role.

**Reuse.** The [walk-forward coordinator](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) passes unchanged raw history to the published weekly experiment seven times. Requalify under ADR-275 and fit on all eligible triples each time. The sole addition to the weekly import permission is the coordinator with the [five named imports](ARCHITECTURE.md#chunk-290--seven-rolling-origins-for-synthetic-consumer-load). Preserve historical dependency and call ownership checks. The standalone [walk-forward runner](scripts/run_synthetic_consumer_load_walk_forward.py) generates and verifies v2 and its v1 prefix independently of both historical scripts.

**Scoring.** Keep weekly-only cases and both daily MAEs with their denominators. Use qualification to identify common positions before prediction. Validate the complete scheduled rosters, roles, fit parameters, weekly copies and signed OLS predictions in published binary64 operation order. Concatenate the original aligned artifacts across days in strictly increasing target order. Delegate each pooled MW MAE once over all common hours. Equal weight per hour preserves the intended denominator when daily coverage varies.

**Failure.** Allow partial coverage only when each day supplies a usable full-rank fit and a nonempty common cohort. Reject the entire comparison for a failed dependency, missing required evidence, invalid timing, misalignment, malformed scores or unsafe daily or aggregate arithmetic. Never drop a fold or substitute a score. The fixed fixture additionally rejects exclusions and incomplete coverage. See [EXP-20261223-03](EXPERIMENT_LOG.md#exp-20261223-03) for independent verification and limitations.

## ADR-280 — Paired persistent level-shift stress experiment for synthetic Consumer Load

Chunk 291 was published as `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` with direct lightweight tag `chunk-291`, tree `c6860afa543db64b287d729b00fef8168709f6af`, sole parent `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` and subject `feat: measure synthetic consumer load response to a persistent level shift`.

**Accepted.** Alex approved the design and restricted import amendment after AramArch9 review. Publication requires independent review. ADR-275 through ADR-279 continue to govern the underlying operations.

**Question.** How do the existing previous-week copy and lag-24h + lag-168h OLS forecasts initially respond to an upward change in one synthetic history? Use the published v2 control. Construct `v2-level-shift-0p5mw-20260119` from the complete immutable control with new validated observations only for the final 96 hours. Preserve the consumer, timestamps, availability, 432 earlier observations and both v1 prefixes. Check the [paired report contract](DATA_CONTRACTS.md#chunk-291--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load) before execution.

**Ownership.** Permit only the [level-shift runner](scripts/run_synthetic_consumer_load_level_shift.py) as an additional caller of `energy_trading.ml.consumer_load.synthetic_walk_forward`. Allow only absolute unaliased imports of `run_synthetic_consumer_load_walk_forward` and `SyntheticConsumerLoadWalkForwardResult`. Preserve the original runner and weekly boundaries. Make two explicit calls with separate raw histories. Reuse the seven ADR-279 schedules, fits and delegated daily and pooled hourly MAEs without sharing results or tuning.

**Timing.** January 16–18 remain identical. The January 19 forecasts were issued on January 18 at 23:30 UTC, before the increase. Their predictions and fit stay fixed while labels change. January 20 first uses shifted training labels and evaluation daily lags. January 21 first includes shifted training daily lags. Weekly inputs predate the increase throughout. January 15 remains outside scoring.

**Pairing and failure.** Require complete chronological rosters and matching schedules. Within a scenario require exact agreement on truth. Across scenarios check each role against its own source, allowing the change only at affected keys. Reject missing or inconsistent artifacts, failed execution, invalid counts, exclusions and unsafe arithmetic without partial output, repair or fallback. Retain signed finite OLS predictions. Serialize a single strict JSON document before writing. Report signed errors, absolute errors, forecast movement and stress-minus-control MAE differences. The [independent reference](tests/unit/ml/consumer_load/test_synthetic_level_shift_reference.py) owns additional phase means, signed means and maxima.

**Limits.** The overlapping windows on one deterministic series show initial response only. Both scenarios retain the January 22 generator transition. The pairing does not isolate its interaction with the shift. No shifted weekly evaluation input occurs before January 26. The study establishes no steady-state response, production selection, Armenian market validity, operational readiness or profitability.

## ADR-281 — Shifted weekly lag arrival in synthetic Consumer Load

Chunk 292 was published as `134bd53724914d9ac5aa49e809e538017676c888` with direct lightweight tag `chunk-292`, tree `cbc4e88ec9b4fba8d104f9e1fa1be0fa64257f55`, sole parent `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` and subject `feat: evaluate shifted weekly lags in synthetic consumer load forecasts`.

**Accepted scope.** Alex approved this isolated experiment and one limited path amendment following AramArch9 review. ADR-275 through ADR-280 continue to govern the existing operations. Publication requires separate acceptance.

**Question.** When does the weekly copy first respond to the persistent January 19 increase? Does OLS movement exceed that increase, and does its stress prediction exceed actual consumption? Examine both conditions hourly before weekly arrival, on January 26 and on January 27–28 as shifted weekly inputs enter training. Keep outcomes open and make no ranking or tuning decision.

**Decision.** Extend the same deterministic generator and its derived history to January 28. Verify the two v1 prefixes, both Chunk 291 prefixes and both full histories independently before invoking ML. The [weekly lag arrival runner](scripts/run_synthetic_consumer_load_weekly_lag_arrival.py) alone gains the same restricted access as the Chunk 291 runner under the [walk-forward boundary](tests/architecture/test_consumer_load_synthetic_walk_forward_boundary.py). Preserve absolute unaliased imports of only the published walk-forward operation and its result. Keep historical scripts, weekly internals, scoring and agent boundaries isolated. Call the [walk-forward coordinator](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) twice, starting January 22, and use seven fresh rolling origins per scenario under ADR-279.

**Evidence.** Preserve the complete [paired report](DATA_CONTRACTS.md#chunk-292--shifted-weekly-lag-arrival-in-synthetic-consumer-load), including each source's availability, common positions, shifted counts and delegated daily and pooled MAEs. Require the first paired fold and both observed splits to reproduce the prior final day exactly. Treat that day as a reproducibility check and count it once across experiments. Reject malformed or incomplete evidence and non-finite arithmetic without partial output. Check the paired error identity and classify movement and signed error separately before rounding. The [independent reference](tests/unit/ml/consumer_load/test_synthetic_weekly_lag_arrival_reference.py) owns additional period calculations.

**Limits.** Both scenarios share the January 22 generator transition. January 29 is the exclusive evaluation end, before the next transition can supply a target. The last training window includes only 48 of 168 shifted weekly inputs. Consecutive fits share 144 targets. Daily changes cannot establish a causal effect or steady state. No production selection, market inference or commercial authority follows.

## ADR-282 — File-driven 24-hour Consumer Load forecasting

Chunk 293 was published as `0be97b7773af062b13bb44a3b30cfacc11d054ff` with direct lightweight tag `chunk-293`, tree `2cb31e7eff7194d5bd33cd368b3444e26f9295b5`, sole parent `134bd53724914d9ac5aa49e809e538017676c888` and subject `feat: forecast a full UTC day of consumer load from a local CSV`.

**Decision.** Provide a standalone offline Windows command for a single explicitly identified consumer and one UTC day. Use the [daily contract](DATA_CONTRACTS.md#chunk-293--file-driven-24-hour-consumer-load-forecasting) for exactly one immutable instantaneous active-power reading per hourly key in finite nonnegative MW. Require explicit semantics. Exclude energy conversion, interval averages and cumulative registers.

**Reason.** A complete previous day is needed to forecast all 24 targets by persistence. The final observation cannot support an issue earlier than its availability. For midnight D construct targets D + h hours independently for h = 0 through 23. Require exactly their T−24h observations, each at or before declared availability, with `D - 1 hour <= availability < issue < D`. Normalize explicit offsets to UTC and reject unrepresentable dates. Bind the operator declaration to this acquisition, consumer and invocation. Never derive timing from file metadata, the clock or the roster.

**Ownership.** Infrastructure validates strict CSV representations in one acquisition. Application checks the whole clean batch and exact lag set, preserves the accepted tuple even if unordered, invokes the existing Consumer Load Forecast Agent once and verifies the complete ordered response. Preserve ADR-141 and ADR-142. The existing previous-day persistence model owns the calculation. The script controls local access, composition and terminal presentation. Reject any invalid input or result without repair, interpolation, substitution, clipping or fallback.

**Limits.** Offline declarations cannot prove historical receipt, revisions or market eligibility. This establishes file-driven execution only. No accuracy, production, partner-data or commercial conclusion follows. ADR-268 and ADR-269 remain prospective.

## ADR-283 — File-driven retrospective Consumer Load persistence evaluation

Chunk 294 is local, unpublished and pending AramArch10 review.

**Decision.** Measure the numerical errors of the existing previous-day persistence baseline under hypothetical observation availability and finality. Keep one consumer and one immutable version per present UTC hour. The [input contract](DATA_CONTRACTS.md#chunk-294--file-driven-retrospective-consumer-load-persistence-evaluation) permits one strict UTF-8 instantaneous MW CSV up to 131,072 bytes. Include the preceding context day and 1–31 consecutive evaluation days. Preserve all 24 intended positions per day independently of the supplied rows.

**Reason.** A calculation over surviving pairs alone would hide failures to forecast or score. For each target T, assume finalization at observation time plus the same declared 0–1,440 minute delay. Require the exact T−24h reading to be final strictly before that day's issue. Require truth to be final by the next UTC midnight, inclusive. Issue first on the preceding UTC day and then every 24 elapsed hours. No clock, file metadata or market convention supplies these assumptions.

**Gap exception.** Only the benchmark may accept an original envelope with exactly one `consumption_missing_interval_gap` error on `timestamp` per independently reconstructed internal gap range and no other diagnostics or rejected rows. Invalid, duplicate, mixed, off-grid, extra or contradictory evidence fails the entire invocation. Leading and trailing omissions come from the roster. ADR-282 remains unchanged.

**Execution.** Application qualifies the batch, submits only original eligible lag records for each nonempty ordered target subset and validates one complete Consumer Load Forecast Agent response per such day. ML preserves every position, counts all applicable reasons and scores the returned forecasts against eligible actuals. Reuse the existing MAE evaluator on daily cases and on the original pooled hourly cases. Compute equally weighted signed bias as forecast minus actual and report maximum absolute error. Divide each coverage count by the entire intended roster. Use `N/A` for empty daily metrics. Fail without numerical output on an empty pooled cohort, execution failure or unsafe arithmetic under ADR-276.

**Consequences.** A partial report can succeed despite missing observations. The operator must interpret errors alongside coverage and timing. There is no interpolation, fallback, training, model choice or historical revision reconstruction. This establishes neither operational replay nor real availability, production accuracy, market eligibility or commercial viability.
