# Architecture — AI Energy Trading Platform

This document is the architecture source of truth. Implementation chunks must not contradict it. Unverified Armenian market rules are marked as such and must not be hardcoded.

## System purpose

Support a market participant in Armenia’s electricity Day-Ahead Market (DAM) by:

- ingesting heterogeneous external data through an Anti-Corruption Layer
- applying regulatory and commercial constraints
- forecasting consumer load and DAM prices with ML
- assessing portfolio risk and forming bids
- recording clearing outcomes and settlement

The system is a decision-support and workflow platform. It is not a substitute for an official market-management system. Official DAM products, gate times, bid formats, currencies, and settlement rules remain **TBD until verified** against primary sources.

## Architectural goals

- Keep domain logic independent of vendors, frameworks, and file formats.
- Make every external schema explicit at the infrastructure boundary.
- Prefer small, reviewable chunks over premature platforms.
- Separate numerical forecasting (ML) from language reasoning (LLM).
- Remain operable on a constrained Windows 11 + WSL2 workstation.
- Fail safely: malformed external data goes to a Dead Letter Queue (DLQ), not into agents or models.

## Clean Architecture layers

| Layer | Package | Responsibility |
| --- | --- | --- |
| Domain | `src/energy_trading/domain` | Canonical models, value objects, domain services. No I/O, no frameworks. |
| Application | `src/energy_trading/application` | Use cases, agents, LangGraph orchestration, ports (interfaces). |
| ML | `src/energy_trading/ml` | Feature pipelines and forecast models. Outer implementation layer: implements application forecasting ports; uses canonical domain contracts. |
| Infrastructure | `src/energy_trading/infrastructure` | Adapters, persistence, cache, vector store, messaging, scrapers, file readers. SQLAlchemy async, psycopg 3, and Alembic are infrastructure-only. |
| API | `src/energy_trading/api` | HTTP transport and composition root. Invokes use cases; wires implementations into ports. No business logic. |
| Shared | `src/energy_trading/shared` | Configuration and observability that must not become a dumping ground for domain rules. |

Agents belong to the application layer. LangGraph orchestration belongs to the application layer. Concrete database clients, API clients, scrapers, Redis, Qdrant, filesystem readers, Excel readers, and PDF readers belong to infrastructure. SQLAlchemy, psycopg, and Alembic are infrastructure concerns and must not be imported by domain or application. Concrete ML libraries and model classes belong to `ml`, not to agents.

## Dependency rule

```text
domain
  ↑
application
  ↑
api / composition root

infrastructure ──→ application ports + domain contracts
ml             ──→ application ports + domain contracts
```

- `domain` is the innermost layer. It depends on nothing application-specific or infrastructure-specific.
- `application` depends inward on `domain` and the narrow `shared` kernel (typed settings types, logging facades) — never on infrastructure or ML implementations.
- `application` owns interfaces/ports needed by use cases and agents.
- `infrastructure` implements application ports and may use domain contracts.
- `ml` is an outer implementation layer for forecasting/model execution. It may depend on application port interfaces and canonical domain contracts. It must not depend on LLM agents or LangGraph.
- Application agents must never import XGBoost, LightGBM, Prophet, concrete model classes, or other concrete ML implementations. ML-backed agents receive forecasting services through dependency injection.
- `api` / the application composition root wires concrete infrastructure and ML implementations into application abstractions. It may invoke use cases/orchestration and must not contain business logic.
- LangGraph nodes must depend on application abstractions, not concrete infrastructure or ML packages.
- `shared` must not accumulate domain rules, adapters, or agent logic.
- No domain or application module may import a concrete infrastructure adapter or a concrete ML implementation.
- LLMs must not perform numerical forecasting that belongs to ML models.
- Consumer Load Forecast numerical inference is owned by application `ConsumerLoadForecastModelPort`. Application-owned `ConsumerLoadForecastAgent` depends on that port and contains no numerical forecasting logic. Dependency direction is:

```text
application agent
      ↓
application model port
      ↑
PreviousDayPersistenceConsumerLoadForecastModel
Lag24h168hOLSConsumerLoadForecastModel
```

The request requires caller-supplied `forecast_run_id` (`EntityId`) and `generated_at` (`UtcDateTime`) plus the target consumer with canonical `EntityId` (`consumer_id`), independently of whether historical observations are supplied, plus canonical `ConsumptionRecord` history whose quantity is load/power in **MW** (`value_mw`) and explicit UTC `target_timestamps`. Those identity fields are not generated by the request DTO, the agent, a clock, or a UUID factory, and they are not derived from `workflow_id`, target timestamps, or historical observation timestamps. When history is present, every record must belong to that same consumer; empty history remains valid; identity is never inferred from an arbitrary first observation. Output reuses existing `LoadForecastPoint` (`value_mw`). MW and MWh are not interchangeable; this port does not convert. ML-owned `PreviousDayPersistenceConsumerLoadForecastModel` structurally implements the port as a deterministic exact `T - 24h` MW persistence baseline: for each requested target `T` it copies `value_mw` from the unique history observation at exactly `T - 24 hours`, passes through caller-supplied identity, and fails closed on missing or duplicate exact lag observations. It is a benchmark/reference implementation, not a production-trained champion model, and remains unwired from agents, API composition, FastAPI, LangGraph, and `ForecastingExecutionPort`. ML-owned `Lag24h168hOLSConsumerLoadForecastModel` is an unwired two-feature OLS candidate that implements the same port from already-fitted Chunk 143 parameters and exact `T - 24h` / `T - 168h` history; negative finite live predictions fail closed because `LoadForecastPoint.value_mw` remains `NonNegativeMW`; it is not a selected production model. Vendor-specific arrays, DataFrames, ndarrays, model files, and LightGBM/XGBoost classes may exist internally in a future trained ML adapter but must not cross into application or domain contracts. There is no LangGraph wiring of this port.

DAM Price Forecast numerical inference is owned by application `DAMPriceForecastModelPort`. Application-owned `DAMPriceForecastAgent` depends on that port and contains no numerical forecasting logic. Dependency direction is:

```text
application agent
      ↓
application model port
      ↑
future outer ML adapter
```

Conceptual flow:

```text
DAMPriceForecastModelRequest
      → DAMPriceForecastAgent
      → DAMPriceForecastModelPort.forecast(...)
      → tuple[PriceForecastPoint, ...]
```

The request (six required fields since Chunk 169: `forecast_run_id`, `generated_at`, `market_id`, `currency`, `history`, `target_timestamps`) carries caller-supplied `forecast_run_id: EntityId` and `generated_at: UtcDateTime` inference identity and identifies the target market with canonical `EntityId` (`market_id`) and the target currency with canonical `CurrencyCode`, both independently of whether historical observations are supplied, plus canonical `MarketPriceRecord` history and explicit UTC `target_timestamps`. Currency is never inferred from history. When history is present, every record must belong to that same market and carry that same currency; mixed-market or mixed-currency history fails closed. Empty history remains valid. This boundary does not convert currencies. Output reuses existing `PriceForecastPoint` (`EnergyPrice`). The agent does not reconstruct points, convert currencies, or calculate prices. Vendor arrays/dataframes remain inside a future outer ML adapter. There is no production adapter or LangGraph wiring of this agent or port.

Both forecasting agents are application-owned thin delegates. Neither contains numerical ML logic. The DAM agent performs no currency conversion. Concrete ML adapters remain outer implementations:

```text
ConsumerLoadForecastAgent → ConsumerLoadForecastModelPort ← PreviousDayPersistenceConsumerLoadForecastModel / Lag24h168hOLSConsumerLoadForecastModel

DAMPriceForecastAgent → DAMPriceForecastModelPort ← PreviousDayPersistenceDAMPriceForecastModel / Lag24h168hOLSDAMPriceForecastModel
```

Those two published request DTOs can be composed, without execution, into application-owned `ForecastingPlan`. Application-owned `ForecastingWorkflowStep` composes the published context and execution ports:

```text
WorkflowState
  → ForecastingWorkflowStep
  → ForecastingWorkflowContextPort.resolve_plan
  → ForecastingPlan
  → ForecastingExecutionPort.execute
  → ForecastingSuccess
  → ForecastingWorkflowContextPort.record_success
  → unchanged WorkflowState
  → advance_after_forecasting
  → risk_and_bid / running
```

The workflow step exists as an application-only composition. It returns the original `WorkflowState` unchanged and does not mutate phase or status. LangGraph injects that already-composed step on `FORECASTING`/`RUNNING` (`workflow_entry` → `forecasting` → `forecasting_success_transition` → `END`). Application-owned `advance_after_forecasting` is the sole owner of the pure control-state transition from a valid `forecasting`/`running` snapshot to `risk_and_bid`/`running`; LangGraph node `forecasting_success_transition` delegates to it and does not reconstruct that policy. `ForecastingWorkflowContextPort` is the application-owned Protocol. It externalizes Phase-3 payload ownership: plan retrieval and success publication stay outside the seven-field `WorkflowState` snapshot. `WorkflowState` does not carry forecast requests, forecast outputs, the plan, or the success aggregate. The plan DTO does not execute either agent and does not encode concurrency. `ForecastingSuccess` reuses canonical `LoadForecastPoint` and `PriceForecastPoint` tuples and likewise does not execute agents. `ForecastingExecutionPort` is the async application seam `execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. Application-owned `ParallelForecastingExecutionService` structurally implements that port by running Consumer Load and DAM agents concurrently with `asyncio.TaskGroup`, attributing ordinary branch failures as `ForecastingAgentFailure`, and constructing `ForecastingSuccess` only after both branches succeed. Empty tuples remain valid. Ordinary branch `Exception` values are attributed as `ForecastingAgentFailure` with canonical `AgentName` before native TaskGroup aggregation; sibling cancellation is not wrapped. Native TaskGroup cancellation and exception aggregation still apply. The executor does not own context, `WorkflowState`, retry, or model selection, and remains unwired from LangGraph/`create_app()`. Infrastructure `InMemoryForecastingWorkflowContext` exists as an unwired local/dev structural implementation of the context Protocol. There is no production/durable forecasting context implementation and no Redis/PostgreSQL forecasting context. LangGraph still depends on the already-composed `ForecastingWorkflowStep`, not the concrete executor or in-memory adapter. Application-owned `fail_after_forecasting` is the separate pure terminal failure replacement from a valid `forecasting`/`running` snapshot to `forecasting`/`failed`; it preserves identity and diagnostics, does not accept exceptions, and remains unwired from LangGraph, the executor, and the workflow step. Phase 3 remains incomplete.

This rule is enforced by AST import inspection:

- `tests/architecture/test_domain_dependencies.py` — domain imports none of `api`, `application`, `infrastructure`, `ml`, `shared`, or FastAPI.
- `tests/architecture/test_application_dependencies.py` — application (including ports) imports none of `api`, `infrastructure`, `ml`, FastAPI, or Starlette.
- `tests/architecture/test_structured_ingestion_boundary.py` — structured-ingestion application ports expose no raw-source types (CSV/Excel/HTTP/HTML libraries, `DataFrame`, `bytes`, `dict`, `Mapping`, `Any`).
- `tests/architecture/test_schema_mapping_boundary.py` — the infrastructure schema-mapping package imports none of OpenAI/LangChain/LangGraph, pandas/Polars/openpyxl, FastAPI/Starlette, database clients, or application/domain contracts.
- `tests/architecture/test_csv_adapter_boundary.py` — the Consumption CSV adapter imports none of pandas/Polars/openpyxl, HTTP clients, FastAPI/Starlette, database clients, LangChain/LangGraph/OpenAI, or ML libraries. Application ingestion ports still accept no CSV/path/raw-row types.
- `tests/architecture/test_excel_adapter_boundary.py` — the Consumption Excel adapter may import openpyxl and the shared Consumption mapping helper, but none of pandas/Polars/xlrd, HTTP clients, FastAPI/Starlette, database clients, LangChain/LangGraph/OpenAI, or ML libraries. Application ingestion ports still accept no Workbook/Worksheet/Cell/path types.
- `tests/architecture/test_structured_normalization_boundary.py` — the Consumption unit/timezone normalization package imports none of application/API/ML, pandas/openpyxl, HTTP clients, databases, or LLM/graph libraries. Application ports still expose no `PowerUnit`, `ZoneInfo`, or normalization config.
- `tests/architecture/test_time_series_validation_boundary.py` — the Consumption time-series validation package imports none of application/API/ML, pandas/openpyxl, HTTP clients, databases, or LLM/graph libraries. Application ports still expose no `IntervalGrid`, duplicate policy, source-position configuration, or `ConsumptionGap`.
- `tests/architecture/test_time_series_gap_boundary.py` — gap reports stay infrastructure-local; application ports expose no gap ranges, missing-timestamp collections, or coverage windows.
- `tests/architecture/test_dlq_persistence_boundary.py` — application `DeadLetterQueuePort` stays free of filesystem/raw-payload/database types; `FilesystemDeadLetterQueue` may depend on application errors and domain contracts but not on FastAPI, pandas/openpyxl, HTTP clients, databases, brokers, LLM/graph libraries, ML libraries, or Consumption CSV/Excel adapters.
- `tests/architecture/test_document_extraction_boundary.py` — application `DocumentExtractionPort` and extraction DTOs expose no Path/bytes/URL/dict/OCR/PDF/Qdrant/LLM surface; `extract()` accepts only `self`.
- `tests/architecture/test_pdf_text_extraction_boundary.py` — infrastructure `PdfTextExtractionAdapter` may import `pypdf` plus existing extraction contracts/errors/diagnostics; it must not import FastAPI, API/composition, LangGraph, OpenAI, Qdrant, Redis, SQLAlchemy, ML, OCR libraries, embedding/index/search ports, or Regulatory agents; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_document_embedding_boundary.py` — application `DocumentEmbeddingPort` and `DocumentChunkEmbedding` expose no Path/bytes/URL/dict/Qdrant/provider/model/NumPy/search surface; `embed()` accepts only `self` and already-normalized `ExtractedDocumentChunk` values.
- `tests/architecture/test_document_query_embedding_boundary.py` — application `DocumentQueryEmbeddingPort` and `DocumentQueryEmbedding` expose no Path/bytes/URL/dict/Qdrant/provider/model/NumPy/search/query-text-result surface; `embed_query()` accepts only `self` and `query_text: str`; the port is a non-generic Protocol with no document-chunk, search, or generic `EmbeddingPort`/`LLMPort` hierarchy; `create_app()`, `graph.py`, and `RegulatoryIntelligenceAgent` remain unwired.
- `tests/architecture/test_document_vector_search_query_preparation_boundary.py` — application `DocumentVectorSearchQueryPreparationService` injects exactly `DocumentQueryEmbeddingPort`; the only public operation is keyword-only async `prepare(*, query_text: str, limit: int) -> DocumentVectorSearchQuery`; AST proves `embed_query` then existing query construction with no `.search(...)`, no vector mutation, and no `try/except` fallback; no infrastructure/API/ML/Qdrant/LLM/NumPy/`Any`/`dict`/`Mapping`/generic RAG surface; `create_app()`, `graph.py`, and `RegulatoryIntelligenceAgent` remain unwired.
- `tests/architecture/test_document_vector_index_entry_preparation_boundary.py` — application `DocumentVectorIndexEntryPreparationService` injects exactly `DocumentEmbeddingPort`; the only public operation is keyword-only async `prepare(*, chunks: tuple[ExtractedDocumentChunk, ...]) -> tuple[DocumentVectorIndexEntry, ...]`; AST proves exactly one `embed(...)` call and no `.index(...)`; no infrastructure/API/ML/Qdrant/OpenAI/LangGraph/`Any`/`dict`/`Mapping`/generic indexing/RAG surface; `create_app()`, Regulatory runtime composition, LangGraph, extraction, and Qdrant indexing remain unwired.
- `tests/architecture/test_document_vector_index_execution_boundary.py` — application `DocumentVectorIndexExecutionService` injects exactly `DocumentVectorIndexEntryPreparationService` and `DocumentVectorIndexPort`; the only public operation is keyword-only async `execute(*, chunks: tuple[ExtractedDocumentChunk, ...]) -> None`; AST proves exactly one `prepare(...)` then one `index(...)`, with no `embed(...)` and no `DocumentVectorIndexEntry` construction; no infrastructure/API/ML/Qdrant/OpenAI/LangGraph/`Any`/`dict`/`Mapping`/generic indexing/RAG surface; `create_app()`, Regulatory runtime composition, LangGraph, extraction, and Qdrant indexing remain unwired.
- `tests/architecture/test_document_extraction_index_execution_boundary.py` — application `DocumentExtractionIndexExecutionService` injects exactly `DocumentExtractionPort` and `DocumentVectorIndexExecutionService`; the only public operation is async `execute(self) -> DocumentExtractionResult`; AST proves exactly one `extract()`, conditional `execute(chunks=result.chunks)` only when chunks exist, and return of the original result; no reconstruction of chunks/results/entries, no `try/except`, no infrastructure/API/ML/FastAPI/LangGraph/OpenAI/Qdrant/pypdf/pathlib/`PdfTextExtractionAdapter` surface; `create_app()`, document-index HTTP router, Regulatory runtime, production lifespan, and LangGraph remain unwired.
- `tests/architecture/test_pdf_document_extraction_index_composition_boundary.py` — API-owned `build_pdf_document_extraction_index_execution` lives in `api/composition`; it injects local `Path`, `document_id`, `source_name`, and an already-constructed `DocumentVectorIndexExecutionService`; AST proves exactly one `PdfTextExtractionAdapter` construction and one `DocumentExtractionIndexExecutionService` construction, with the supplied index service forwarded unchanged; no `.extract()`/`.execute()`/file open/exists, settings/env, FastAPI routes/lifespan, OpenAI/Qdrant, or generic factory/registry/DI; application does not import the builder; infrastructure does not import API composition; `create_app()`, production lifespan, document-index HTTP router/runtime, Regulatory runtime, and LangGraph remain unwired.
- `tests/architecture/test_pdf_document_extraction_index_loaded_runtime_boundary.py` — API-owned `loaded_pdf_document_extraction_index_runtime` lives in `api/composition`; it is a keyword-only async context manager over local `Path`, `document_id`, `source_name`, and the existing `env_file` loader contract; AST proves exactly one `loaded_document_vector_index_runtime` entry with forwarded `env_file` and exactly one `build_pdf_document_extraction_index_execution` call with forwarded path/identities and the yielded index execution service; no `.extract()`/`.execute()`, no direct `PdfTextExtractionAdapter` construction, no settings loaders, no client factories, no provider SDKs, no FastAPI/lifespan/generic registry; application does not import the runtime; infrastructure does not import API composition; `create_app()`, production lifespan, document-index HTTP router/runtime, Regulatory runtime, and LangGraph remain unwired.
- `tests/architecture/test_pdf_document_extraction_index_execute_boundary.py` — API-owned `execute_loaded_pdf_document_extraction_index` lives in `api/composition`; it is a keyword-only async function over local `Path`, `document_id`, `source_name`, and the existing `env_file` loader contract; AST proves exactly one `loaded_pdf_document_extraction_index_runtime` entry with forwarded path/identities/`env_file` and exactly one awaited `service.execute()`; the original `DocumentExtractionResult` is returned; no `.extract()`, no nested index execution, no PDF adapter/provider/settings construction, no loop/background/scheduler, no FastAPI/lifespan/generic runner; application does not import the function; infrastructure does not import API composition; `create_app()`, production lifespan, HTTP routers, Regulatory runtime, and LangGraph remain unwired.
- `tests/architecture/test_document_vector_index_runtime_composition_boundary.py` — API-owned `build_document_vector_index_provider_runtime` lives in `api/composition`; it injects already-created `AsyncOpenAI` and `AsyncQdrantClient` plus existing `QdrantDocumentVectorConfig` and an explicit document-embedding model string; AST proves construction of `OpenAIDocumentEmbeddingAdapter` and `QdrantDocumentVectorIndex` and exactly one delegation to `build_document_vector_index_execution`; no settings/env/client factories, no `.embed`/`.index`/`.execute`, no FastAPI routes, no LangGraph; application does not import the builder; `create_app()`, Regulatory runtime, extraction, and `graph.py` remain unwired.
- `tests/architecture/test_document_vector_index_configured_runtime_composition_boundary.py` — API-owned `build_document_vector_index_configured_runtime` lives in `api/composition`; it injects already-created `AsyncOpenAI` and `AsyncQdrantClient` plus already-constructed `DocumentVectorIndexRuntimeSettings`; AST proves exactly one `QdrantDocumentVectorConfig` construction from `settings.qdrant_collection_name` / `settings.qdrant_vector_size` and exactly one delegation to `build_document_vector_index_provider_runtime` with the document-embedding model forwarded; no settings loaders, client factories, adapters, Chunk 86, FastAPI, LangGraph, or provider runtime methods; application does not import the builder; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_document_vector_index_managed_runtime_boundary.py` — API-owned `managed_document_vector_index_runtime` lives in `api/composition`; it is a keyword-only async context manager over already-loaded `OpenAISettings`, `QdrantSettings`, `DocumentVectorIndexRuntimeSettings`, and `QdrantDocumentVectorDistanceSettings`; AST proves existing factory construction, immediate async-close registration, one awaited Chunk 110 ensure on the managed Qdrant client, and exactly one Chunk 89 delegation after that ensure; no direct OpenAI/Qdrant SDK imports, settings loaders, mapper, Chunk 106/107/108, env/`.env`, FastAPI, LangGraph, adapters, Chunk 87/86, or generic lifecycle/DI abstractions; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_document_vector_index_loaded_runtime_boundary.py` — API-owned `loaded_document_vector_index_runtime` lives in `api/composition`; it is a keyword-only async context manager with the existing `env_file` loader contract; AST proves exactly one call to each of the four published settings loaders, including `load_qdrant_document_vector_distance_settings`, and exactly one delegation to `managed_document_vector_index_runtime`; no provider SDK types, client factories, collection ensure, adapters, Chunk 89/87/86, FastAPI, LangGraph, or provider runtime methods; `create_app()` and `graph.py` remain unwired; provider-SDK API-composition allowlist remains the existing document-index and Regulatory provider-composition modules.
- `tests/architecture/test_document_vector_index_runtime_collection_provisioning_boundary.py` — Chunk 111 ownership: managed runtime may import `QdrantDocumentVectorDistanceSettings` and `ensure_configured_document_vector_index_collection_ready`; it awaits that Chunk 110 function once with the locally managed Qdrant client before the configured builder; loaded runtime loads distance settings and forwards them without calling ensure; `create_app()`, production lifespan, and document-index lifespan do not own ensure.
- `tests/architecture/test_document_vector_index_lifespan_boundary.py` — API-owned `build_document_vector_index_lifespan` lives in `api/composition`; it is a synchronous keyword-only factory returning a FastAPI-compatible async lifespan callback; AST proves lazy construction, exactly one Chunk 91 entry with forwarded `env_file`, assignment of that exact service to `app.state.document_vector_index_execution_service` inside the loaded runtime, `yield` while that reference exists, and `finally` deletion before Chunk 91 exit; FastAPI is the only new framework import; no settings loaders, settings objects, provider SDKs, client factories, adapters, Chunk 90/89/87/86, LangGraph, Redis/PostgreSQL/ML, agents, routers, yielded lifespan-state dict, or generic registry/DI; HTTP routes and `create_app()` remain unwired to this child factory; `app.py` and `production_lifespan.py` do not assign or delete the service; Chunk 96 may read the published state attribute from `api/dependencies` but must not assign or delete it; `graph.py` remains unwired; provider-SDK API-composition allowlist remains the existing document-index and Regulatory provider-composition modules.
- `tests/architecture/test_document_vector_index_dependency_boundary.py` — API-owned `get_document_vector_index_execution_service` lives in `api/dependencies`; it is a synchronous one-argument reader of `request.app.state.document_vector_index_execution_service` returning exact `DocumentVectorIndexExecutionService` identity; AST proves no assignment/deletion, no `.execute`, no `Depends`, no route decorator, no HTTPException, no provider SDKs, no composition/lifecycle imports, no LangGraph, and no infrastructure; missing/wrong-type state uses existing `DependencyUnavailableError`; `create_app()`, health, and the Regulatory query router remain unwired to the accessor.
- `tests/architecture/test_document_vector_index_http_schema_boundary.py` — API-owned `DocumentVectorIndexChunkRequest` / `DocumentVectorIndexRequest` live in `api/schemas`; they are frozen Pydantic models with `extra="forbid"`; AST proves chunk fields are exactly `document_id`, `chunk_id`, `text`, `ordinal`, `page_number` and the outer request field is exactly `chunks: tuple[DocumentVectorIndexChunkRequest, ...]`; no route decorator, `APIRouter`, `Depends`, `Request`, accessor, `.execute`, provider SDKs, settings loaders, LangGraph, Path/bytes/URL/UploadFile/multipart, vector/embedding/collection fields, `Any`/`dict`/`Mapping`, or response DTO; application/domain/`create_app()`/health/Regulatory router remain unaware of the schema module; Chunk 98's dedicated indexing router uses these DTOs.
- `tests/architecture/test_document_vector_index_http_route_boundary.py` — API-owned Document Vector Index router lives in `api/routers`; it uses `APIRouter` with prefix `/document-vector-index` and POST `/index`; AST proves `Depends(get_document_vector_index_execution_service)`, explicit `ExtractedDocumentChunk` projection of the five published fields, exactly one awaited `.execute(chunks=chunks)`, HTTP 204 with no response DTO, no `app.state` access, no provider SDKs, no infrastructure, no settings loaders, no lifespan/composition builders, no LangGraph, no generic mapper, and no local `try/except`; production include of that router is proven in `test_document_vector_index_app_wiring.py`.
- `tests/architecture/test_document_vector_index_app_wiring.py` — production `create_app()` imports the published Document Vector Index router and includes it exactly once with `prefix=resolved_settings.api_prefix`; health and Regulatory router installation remain; construction does not import the schema, accessor, execution-service, settings-loader, provider-SDK, adapter, or child-lifespan modules; `create_app()` itself performs no `app.state` assignment, `.execute`, path reconstruction, or generic DI/registry.
- `tests/architecture/test_production_lifespan_composition_boundary.py` — API-owned `build_production_lifespan` lives in `api/composition`; it is a synchronous keyword-only factory returning a FastAPI-compatible async lifespan callback; AST proves lazy construction, exactly one call to each published child lifespan factory with forwarded `env_file`, Regulatory wrapping Document Vector Index, the same FastAPI `app` passed to both callbacks, one application `yield`, and no `app.state` assignment; FastAPI is the only framework import besides the two child lifespan modules; no settings loaders, settings objects, provider SDKs, client factories, adapters, generic lifespan/registry/DI abstractions, LangGraph, Redis/PostgreSQL/ML, agents, or routers; production `create_app()` imports and defaults to `build_production_lifespan()` and does not import or call the child factories; `graph.py` remains unwired; provider-SDK API-composition allowlist remains the existing document-index and Regulatory provider-composition modules.
- `tests/architecture/test_regulatory_intelligence_query_execution_boundary.py` — application `RegulatoryIntelligenceQueryExecutionService` injects exactly `DocumentVectorSearchQueryPreparationService` and `RegulatoryIntelligenceAgent`; the only public operation is keyword-only async `execute(*, query_text: str, limit: int) -> RegulatoryIntelligenceResult`; AST proves `prepare` then existing `RegulatoryIntelligenceRequest` construction then `run` with no `embed_query`, no `.search(...)`, no inference call, and no `try/except` fallback; no infrastructure/API/ML/Qdrant/LLM/NumPy/`Any`/`dict`/`Mapping`/generic RAG/executor surface; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_regulatory_intelligence_workflow_step_boundary.py` — application `RegulatoryIntelligenceWorkflowStep` lives in `application/orchestration`; it injects an already-constructed `RegulatoryIntelligenceQueryExecutionService`; public operations are `name` and async `run(request)` returning existing `RegulatoryIntelligenceResult`; AST proves exactly one awaited `execute(query_text=request.query_text, limit=request.limit)` with no `try/except`, no API/composition/infrastructure/provider/config/LangGraph imports, no new generic port, and no `WorkflowState` mutation; graph topology, production runtime, and HTTP remain unwired.
- `tests/architecture/test_regulatory_intelligence_workflow_context_boundary.py` — application `RegulatoryIntelligenceWorkflowContextPort` lives in `application/orchestration`; it is a non-generic Protocol with exactly two public async operations: keyword-only `resolve_request(*, state: WorkflowState) -> RegulatoryIntelligenceWorkflowRequest` and `record_result(*, state: WorkflowState, result: RegulatoryIntelligenceResult) -> None`; AST proves no defaults, no concrete production implementation, no `Any`/`dict`/`Mapping`/`TypedDict`/generic type parameter, no API/infrastructure/config/LangGraph/provider/DB/cache imports; `WorkflowState` remains the seven-field snapshot and does not import the port; graph topology, HTTP, and `create_app()` remain unwired.
- `tests/architecture/test_regulatory_intelligence_workflow_node_boundary.py` — application `RegulatoryIntelligenceWorkflowNodeAdapter` lives in `application/orchestration`; it injects existing `RegulatoryIntelligenceWorkflowContextPort` and `RegulatoryIntelligenceWorkflowStep`; public operation is async `run(state: WorkflowState) -> WorkflowState`; AST proves exactly one `resolve_request`, one `workflow_step.run`, and one `record_result`, with original `WorkflowState` returned unchanged and no reconstruction/`try/except`/generic payload bag; no API/infrastructure/config/LangGraph/provider/DB/cache imports; the adapter itself remains LangGraph-free; `graph.py` may import and inject the adapter but must not import the context port or workflow step; HTTP, production runtime, and `create_app()` remain unaware of the adapter.
- `tests/architecture/test_regulatory_intelligence_graph_wiring_boundary.py` — application LangGraph may import `RegulatoryIntelligenceWorkflowNodeAdapter` only among Regulatory internals; AST proves `build_workflow_graph` requires keyword-only `regulatory_intelligence_node`, `parallel_ingestion_step`, `parallel_ingestion_failure_runtime_handler`, `forecasting_step`, and `forecasting_failure_runtime_handler` with no defaults; the Regulatory node delegates exactly once to `.run(state)` with no `try/except`; entry routing recognizes contract/running, ingestion/running, and forecasting/running and otherwise fails closed; topology is 6 nodes / 4 direct edges / 3 conditional-edge registrations with `regulatory_intelligence → END` and `forecasting` then `forecasting`/`running` → `forecasting_success_transition` → `END` or `forecasting`/`failed` → `END`; no CONTRACT→INGESTION transition, no Pricing & Sales, no `WorkflowState` expansion, and no API/production graph composition.
- `tests/architecture/test_regulatory_intelligence_composition_boundary.py` — API-owned `build_regulatory_intelligence_query_execution` lives in `api/composition`; it injects exactly the three published application ports and returns `RegulatoryIntelligenceQueryExecutionService`; AST proves construction of query preparation, the agent, and query execution with no runtime method calls, no vendor SDKs, no settings/environment access, and no FastAPI routes; application does not import the builder; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_regulatory_intelligence_runtime_composition_boundary.py` — API-owned `build_regulatory_intelligence_provider_runtime` lives in `api/composition`; it injects already-created `AsyncOpenAI` and `AsyncQdrantClient` plus existing `QdrantDocumentVectorConfig` and two explicit model strings; AST proves construction of the three published concrete adapters and exactly one delegation to `build_regulatory_intelligence_query_execution`; no settings/env/client factories, no provider runtime methods, no FastAPI routes, no LangGraph; application does not import the builder; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_regulatory_intelligence_configured_runtime_composition_boundary.py` — API-owned `build_regulatory_intelligence_configured_runtime` lives in `api/composition`; it injects already-created `AsyncOpenAI` and `AsyncQdrantClient` plus already-constructed `RegulatoryIntelligenceRuntimeSettings`; AST proves exactly one `QdrantDocumentVectorConfig` construction from `settings.qdrant_collection_name` / `settings.qdrant_vector_size` and exactly one delegation to `build_regulatory_intelligence_provider_runtime` with the two model fields forwarded; no settings loaders, client factories, adapters, Chunk 67, FastAPI, LangGraph, or provider runtime methods; application does not import the builder; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_regulatory_intelligence_managed_runtime_boundary.py` — API-owned `managed_regulatory_intelligence_runtime` lives in `api/composition`; it is a keyword-only async context manager over already-loaded `OpenAISettings`, `QdrantSettings`, `RegulatoryIntelligenceRuntimeSettings`, and `QdrantDocumentVectorDistanceSettings`; AST proves existing factory construction, immediate async-close registration, one awaited Chunk 112 verify on the managed Qdrant client, and exactly one Chunk 73 delegation after that verify; no direct OpenAI/Qdrant SDK imports, settings loaders, mapper, Chunk 106/107/108, env/`.env`, FastAPI, LangGraph, adapters, Chunk 71/67, or generic lifecycle/DI abstractions; `create_app()` and `graph.py` remain unwired.
- `tests/architecture/test_regulatory_intelligence_loaded_runtime_boundary.py` — API-owned `loaded_regulatory_intelligence_runtime` lives in `api/composition`; it is a keyword-only async context manager with the existing `env_file` loader contract; AST proves exactly one call to each of the four published settings loaders, including `load_qdrant_document_vector_distance_settings`, and exactly one delegation to `managed_regulatory_intelligence_runtime`; no provider SDK types, client factories, collection verification, adapters, Chunk 73/71/67, FastAPI, LangGraph, or provider runtime methods; `create_app()` and `graph.py` remain unwired; provider-SDK API-composition allowlist remains the existing two modules.
- `tests/architecture/test_regulatory_intelligence_lifespan_boundary.py` — API-owned `build_regulatory_intelligence_lifespan` lives in `api/composition`; it is a synchronous keyword-only factory returning a FastAPI-compatible async lifespan callback; AST proves lazy construction, exactly one Chunk 75 entry with forwarded `env_file`, assignment of that exact service to `app.state.regulatory_intelligence_query_execution_service` inside the inner runtime, and `finally` deletion before Chunk 75 exit; FastAPI is the only new framework import; no settings loaders, settings objects, provider SDKs, client factories, adapters, Chunk 74/73/71/67, LangGraph, Redis/PostgreSQL/ML, agents, routers, or yielded lifespan-state dict; HTTP routes, graph, and lower Regulatory layers remain unwired to Chunk 75; provider-SDK API-composition allowlist remains the existing two modules; Chunk 79 may read the published state attribute from `api/dependencies` but must not assign or delete it.
- `tests/architecture/test_regulatory_intelligence_app_lifespan_wiring.py` — production `create_app()` imports `build_production_lifespan` and installs the returned composite lifespan into `FastAPI(..., lifespan=...)`; it also imports the published Regulatory query router and Document Vector Index indexing router and includes each exactly once with `prefix=resolved_settings.api_prefix`; construction does not call child lifespan factories, Chunk 75/74/73/71/67, settings loaders, client factories, or provider SDKs; a keyword-only optional `lifespan` seam exists for tests; `create_app()` itself performs no `app.state` service assignment, `.execute`, nested `async with` composition, path reconstruction, accessor/schema import, or generic DI/registry; lifespan-scoped Regulatory state exposure lives only in the Chunk 76/78 lifespan module; health router remains provider-unaware and does not import the Chunk 79 accessor; graph remains unwired; provider-SDK allowlist remains the existing two modules.
- `tests/architecture/test_regulatory_intelligence_dependency_boundary.py` — API-owned `get_regulatory_intelligence_query_execution_service` lives in `api/dependencies`; it is a synchronous one-argument reader of `request.app.state.regulatory_intelligence_query_execution_service` returning exact `RegulatoryIntelligenceQueryExecutionService` identity; AST proves no assignment/deletion, no `.execute`, no `Depends`, no route decorator, no HTTPException, no provider SDKs, no Chunk 74–78 composition/lifecycle imports, no LangGraph, and no infrastructure; missing/wrong-type state uses existing `DependencyUnavailableError`; `create_app()` and health remain unwired to the accessor; Chunk 81's dedicated query router uses `Depends` on that accessor.
- `tests/architecture/test_regulatory_intelligence_http_schema_boundary.py` — API-owned `RegulatoryIntelligenceQueryRequest` / `RegulatoryIntelligenceQueryResponse` live in `api/schemas`; they are frozen Pydantic models with `extra="forbid"`; AST proves no route decorator, `APIRouter`, `Depends`, `Request`, Chunk 79 accessor, Chunk 78 lifespan, `.execute`, provider SDKs, settings loaders, LangGraph, agents, or generic mapper/schema factory; application/domain/`create_app()`/health remain unaware of the schema module; Chunk 81's dedicated query router uses these DTOs.
- `tests/architecture/test_regulatory_intelligence_http_route_boundary.py` — API-owned Regulatory query router lives in `api/routers`; it uses `APIRouter` with prefix `/regulatory-intelligence` and POST `/query`; AST proves `Depends(get_regulatory_intelligence_query_execution_service)`, exactly one `.execute(...)` forwarding `request.query_text` and `request.limit`, explicit `RegulatoryConstraintResponse` projection, no provider SDKs, no infrastructure, no settings loaders/client factories, no lifespan/composition builders, no LangGraph, no generic mapper/factory/registry, and no local `try/except`; production include of that router is proven in `test_regulatory_intelligence_app_lifespan_wiring.py`.
- `tests/architecture/test_openai_query_embedding_boundary.py` — `OpenAIDocumentQueryEmbeddingAdapter` lives in `infrastructure/embeddings`; OpenAI SDK imports are confined to the four approved OpenAI infrastructure modules (`infrastructure/embeddings/openai_query_embedding.py`, `infrastructure/embeddings/openai_document_embedding.py`, `infrastructure/regulatory/openai_constraint_inference.py`, and `infrastructure/openai/client.py`) plus the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`) and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`); domain/application/ML remain OpenAI-free; HTTP routes/`create_app()` remain provider-SDK-free; the adapter structurally satisfies `DocumentQueryEmbeddingPort` without inheriting it; public result is `DocumentQueryEmbedding`; AST proves `embeddings.create` with `encoding_format="float"`, no chat/completions/responses, no client construction, no API-key/environment access, no retry loop; Chunk 67 builder and `graph.py` remain unwired.
- `tests/architecture/test_openai_document_embedding_boundary.py` — `OpenAIDocumentEmbeddingAdapter` lives in `infrastructure/embeddings`; it structurally satisfies `DocumentEmbeddingPort` without inheriting it; public result is `tuple[DocumentChunkEmbedding, ...]`; OpenAI SDK imports remain confined to those four infrastructure modules plus the two exact Regulatory API provider-composition modules and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`); domain/application/ML remain OpenAI-free; HTTP routes/`create_app()` remain provider-SDK-free; AST proves `embeddings.create` with `encoding_format="float"`, no chat/completions/responses, no client construction, no API-key/environment access, no retry loop, no generic `EmbeddingPort`/`RAGPort`; `create_app()`, Regulatory runtime composition, and `graph.py` remain unwired.
- `tests/architecture/test_openai_regulatory_constraint_inference_boundary.py` — `OpenAIRegulatoryConstraintInferenceAdapter` lives in `infrastructure/regulatory`; it structurally satisfies `RegulatoryConstraintInferencePort` without inheriting it; public result is `tuple[RegulatoryConstraint, ...]`; OpenAI SDK imports remain confined to the four approved infrastructure modules plus the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`) and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`); domain/application/ML remain OpenAI-free; HTTP routes/`create_app()` remain provider-SDK-free; AST proves `responses.parse` with a private `text_format`, no embeddings/chat/completions, no client construction, no API-key/environment access, no retry loop, no generic `LLMPort`; evidence checking is infrastructure-local; Chunk 67 builder and `graph.py` remain unwired.
- `tests/architecture/test_openai_client_boundary.py` — `OpenAISettings` lives in `shared/config` and imports no OpenAI SDK; `create_openai_client` lives in `infrastructure/openai` and may import only typed OpenAI settings plus the OpenAI SDK; SDK retries are disabled (`max_retries=0`); the factory has no environment/`.env` access, no global client, no model selection, no adapter/Qdrant/Redis/SQL/LangGraph/FastAPI/ML coupling; the provider-aware and configured builders do not call the factory; Chunk 74's managed runtime and Chunk 90's managed document-index runtime may import the factory and settings without importing the OpenAI SDK; Chunk 75's loaded runtime and Chunk 91's loaded document-index runtime may call `load_openai_settings` without importing the OpenAI SDK or the factory; `create_app()`, Chunk 67 builder, and `graph.py` remain unwired.
- `tests/architecture/test_regulatory_intelligence_runtime_settings_boundary.py` — `RegulatoryIntelligenceRuntimeSettings` lives in `shared/config`; exactly four required fields (`query_embedding_model`, `constraint_inference_model`, `qdrant_collection_name`, `qdrant_vector_size`); dedicated `ENERGY_REGULATORY_*` prefix and exact environment names; no production defaults, secrets, clients, adapters, or `QdrantDocumentVectorConfig` construction; SDK/infrastructure/application/ML/FastAPI/LangGraph-free; no generic runtime-settings hierarchy or model catalog; `create_app()`, Chunk 71 builder, and `graph.py` remain unwired; Chunk 73 and Chunk 74 consume already-constructed settings; Chunk 75 loads these settings through the published loader.
- `tests/architecture/test_document_vector_index_runtime_settings_boundary.py` — `DocumentVectorIndexRuntimeSettings` lives in `shared/config`; exactly three required fields (`document_embedding_model`, `qdrant_collection_name`, `qdrant_vector_size`); dedicated `ENERGY_DOCUMENT_INDEX_*` prefix and exact environment names; no production defaults, secrets, clients, adapters, query/inference models, or `QdrantDocumentVectorConfig` construction; SDK/infrastructure/application/ML/FastAPI/LangGraph-free; no generic runtime-settings hierarchy or model catalog; `create_app()`, Chunk 87 builder, and `graph.py` remain unwired; Chunk 89 and Chunk 90 consume already-constructed settings; Chunk 91 loads these settings through the published loader; `RegulatoryIntelligenceRuntimeSettings` remains unchanged.
- `tests/architecture/test_document_vector_index_boundary.py` — application `DocumentVectorIndexPort` and `DocumentVectorIndexEntry` expose no Path/bytes/URL/dict/Qdrant/collection/point/search/filter surface; `index()` accepts only `self` and `DocumentVectorIndexEntry` values.
- `tests/architecture/test_document_vector_search_boundary.py` — application `DocumentVectorSearchPort` and `DocumentVectorSearchQuery` expose no Path/bytes/URL/dict/Qdrant/collection/point/score/filter/offset/cursor/query-text surface; `search()` accepts only `self` and `DocumentVectorSearchQuery`; the port is a non-generic Protocol with no indexing method.
- `tests/architecture/test_postgres_persistence_boundary.py` — domain/application/API do not import SQLAlchemy, psycopg, Alembic, or the PostgreSQL factory package; `DatabaseSettings` stays free of runtime engine objects; PostgreSQL infrastructure imports none of FastAPI, agents, ML, ingestion adapters, Redis, or Qdrant.
- `tests/architecture/test_consumption_repository_boundary.py` — `ConsumptionRepositoryPort` exposes no SQLAlchemy/session/raw-source types; `PostgresConsumptionRepository` may import application errors and canonical Consumption contracts but not FastAPI, adapters, Redis, Qdrant, or agents.
- `tests/architecture/test_postgres_compose_profile.py` — `compose.yaml` pins `timescale/timescaledb:2.29.2-pg17`, gates `timescaledb` on the `postgres` profile, binds 127.0.0.1 only, uses a named volume and `pg_isready`, and defines no FastAPI/admin services. n8n is a separate independently gated Compose service.
- `tests/architecture/test_cache_boundary.py` — application `CachePort` is a generic Protocol with no Redis/client/pool/`bytes`/`dict`/`Any` surface; API/`create_app()` remains unwired.
- `tests/architecture/test_redis_cache_boundary.py` — domain/application/API/ML do not import redis-py or infrastructure cache; `RedisSettings` is runtime-free; Redis cache modules may use redis-py and application errors but not FastAPI, SQLAlchemy, Qdrant, agents, LangGraph, or ML; the codec has no pickle/marshal/shelve/Redis client types; `create_app()` still creates no Redis client.
- `tests/architecture/test_redis_compose_profile.py` — `compose.yaml` pins `redis:8.2.9-alpine`, gates `redis` on the `redis` profile, binds 127.0.0.1 only, requires interpolated `REDIS_PASSWORD`, disables persistence/volume, uses authenticated `redis-cli` health, and keeps TimescaleDB, Qdrant, and n8n independently profile-gated.
- `tests/architecture/test_qdrant_client_boundary.py` — domain/application/ML do not import `qdrant_client` or Qdrant infrastructure; HTTP routes/`create_app()` remain Qdrant-client-free; the two exact Regulatory API provider-composition modules may import `AsyncQdrantClient` and `QdrantDocumentVectorConfig`; the Chunk 71 module may also import the published search adapter; the two exact document-index provider-composition modules may import `AsyncQdrantClient` and `QdrantDocumentVectorConfig`; the Chunk 87 module may also import the published index adapter; the document-vector distance mapper may import Qdrant `Distance` and `QdrantDocumentVectorDistance` without constructing clients or calling create/verify/ensure; the configured document-index collection-ensure composition may import `AsyncQdrantClient` and `QdrantDocumentVectorConfig` and call the published mapper plus Chunk 108 ensure without constructing clients; the configured Regulatory collection-readiness composition may import `AsyncQdrantClient` and `QdrantDocumentVectorConfig` and call the published mapper plus Chunk 107 verify without constructing clients; Chunk 74's managed runtime and Chunk 90's managed document-index runtime may import `QdrantSettings` and `create_qdrant_client` without importing the Qdrant SDK; Chunk 90 may also import `QdrantDocumentVectorDistanceSettings` and await Chunk 110 ensure without importing the Qdrant SDK; Chunk 75's loaded runtime and Chunk 91's loaded document-index runtime may call `load_qdrant_settings` without importing the Qdrant SDK or the factory; Chunk 91 may also call `load_qdrant_document_vector_distance_settings`; `QdrantSettings` is runtime-client-free; `client.py` may import `qdrant_client` and `QdrantSettings` but not FastAPI, SQLAlchemy, Redis, agents, LangGraph, ML, application errors, or application document index/search/embedding contracts; `create_app()` remains unwired; Qdrant inference and local embedded mode are disabled.
- `tests/architecture/test_qdrant_document_vector_boundary.py` — concrete `QdrantDocumentVectorIndex` / `QdrantDocumentVectorSearch` may import application errors and the extraction/index/search ports plus `qdrant_client`, but not FastAPI, SQLAlchemy, Redis, agents, LangGraph, ML, NumPy, PDF/OCR, embedding-port modules, collection management, or inference APIs; `create_app()` still constructs no Qdrant client or document-vector adapter; the Chunk 71 provider-aware Regulatory composition module may construct `QdrantDocumentVectorSearch` from an injected client and existing config; the Chunk 73 configured module may construct `QdrantDocumentVectorConfig` only; the Chunk 87 provider-aware document-index composition module may construct `QdrantDocumentVectorIndex` from an injected client and existing config; the Chunk 89 configured module may construct `QdrantDocumentVectorConfig` only.
- `tests/architecture/test_qdrant_live_integration_boundary.py` — `compose.yaml` pins `qdrant/qdrant:v1.19.1`, gates `qdrant` on the `qdrant` profile, publishes loopback REST 6333 only, requires interpolated `QDRANT_API_KEY`, disables telemetry, uses named volume `qdrant-data`, and keeps TimescaleDB/Redis/n8n independently profile-gated. `collection_creation.py` may construct `VectorParams` and call `create_collection` with a caller-supplied `Distance` type; `collection_readiness.py` may inspect `VectorParams` and the `Distance` type without mutating collections; `collection_ensure.py` may import the `Distance` type and call `collection_exists` without constructing `VectorParams` or calling `create_collection` / `get_collection`. Other production Qdrant modules still must not call `create_collection`. Concrete `Distance` members remain forbidden in all production Qdrant infrastructure modules; the composition distance mapper is the only production module allowed to contain `Distance.COSINE` / `DOT` / `EUCLID` / `MANHATTAN`. Live tests own ephemeral collections. `create_app()` remains unwired.
- `tests/architecture/test_qdrant_document_collection_readiness_boundary.py` — `verify_qdrant_document_collection_ready` lives in Qdrant infrastructure as the only public production function. AST proves one `get_collection` call, `VectorParams` inspection without construction, keyword-only `client`/`config`/`distance` with no default, existing vector distance compared to caller `distance`, no hardcoded `Distance` members, no collection mutation, and no runtime/HTTP/LangGraph wiring.
- `tests/architecture/test_qdrant_document_collection_creation_boundary.py` — `create_qdrant_document_collection` lives in Qdrant infrastructure as the only public production function. AST proves one `VectorParams` construction, one `create_collection` call, no hardcoded `Distance` members, no existence lookup, no ensure/recreate/update/delete, and no runtime/HTTP/LangGraph wiring.
- `tests/architecture/test_qdrant_document_collection_ensure_boundary.py` — `ensure_qdrant_document_collection_ready` lives in Qdrant infrastructure as the only public production function. AST proves one `collection_exists` probe, one create-if-missing branch, one verify-if-present branch, exact `client`/`config`/`distance` forwarding, no `VectorParams`, no direct `create_collection`/`get_collection`, no hardcoded `Distance` members, no retry, and no runtime/HTTP/LangGraph wiring. Creation and readiness must not import ensure.
- `tests/architecture/test_qdrant_document_vector_distance_boundary.py` — provider-neutral `QdrantDocumentVectorDistanceSettings` lives in `shared/config` and imports no `qdrant_client`; API composition `map_qdrant_document_vector_distance` is the only production module allowed to contain concrete `Distance.COSINE` / `DOT` / `EUCLID` / `MANHATTAN`; the mapper is total, has no default, and does not call create/verify/ensure; Chunk 111 authorizes the loaded document-index runtime to load distance settings and the managed runtime to receive them already constructed; Chunk 112 may call the mapper from the Regulatory collection-readiness composition; Chunk 113 authorizes the loaded Regulatory runtime to load distance settings and the managed runtime to receive them already constructed; the mapper, `create_app()`, production/document-index/Regulatory lifespans, HTTP, and LangGraph remain unwired from mapping.
- `tests/architecture/test_document_vector_index_collection_ensure_composition_boundary.py` — `ensure_configured_document_vector_index_collection_ready` lives under `energy_trading.api.composition` as the only public async function. AST proves keyword-only `client` / `runtime_settings` / `distance_settings`, one `QdrantDocumentVectorConfig` from collection name and vector size, one mapper invocation, one awaited Chunk 108 ensure, injected-client forwarding, no settings loaders, no client factories, no concrete `Distance` members, no FastAPI/LangGraph/OpenAI/PDF, and no manager/registry types. Chunk 111's managed document-index runtime is the sole runtime caller; `create_app()`, production/document-index lifespans, loaded runtime, Regulatory runtime, and LangGraph do not call it directly.
- `tests/architecture/test_regulatory_intelligence_collection_readiness_composition_boundary.py` — `verify_configured_regulatory_intelligence_collection_ready` lives under `energy_trading.api.composition` as the only public async function. AST proves keyword-only `client` / `runtime_settings` / `distance_settings`, one `QdrantDocumentVectorConfig` from Regulatory collection name and vector size, one mapper invocation, one awaited Chunk 107 verify, injected-client forwarding, no settings loaders, no client factories, no create/ensure/`collection_exists`, no concrete `Distance` members, no FastAPI/LangGraph/OpenAI/PDF, and no manager/registry types. Chunk 113's managed Regulatory runtime is the sole runtime caller; `create_app()`, production/document-index/Regulatory lifespans, loaded runtime, HTTP, PDF execution, and LangGraph do not call it directly.
- `tests/architecture/test_regulatory_intelligence_runtime_collection_readiness_boundary.py` — Chunk 113 ownership: managed runtime may import `QdrantDocumentVectorDistanceSettings` and `verify_configured_regulatory_intelligence_collection_ready`; it awaits that Chunk 112 function once with the locally managed Qdrant client before the configured builder; loaded runtime loads distance settings and forwards them without calling verify; `create_app()`, production lifespan, and Regulatory lifespan do not own verify.
- `tests/architecture/test_n8n_compose_profile.py` — `compose.yaml` pins `n8nio/n8n:2.37.10`, gates `n8n` on the `n8n` profile, publishes loopback HTTP 5678 only, requires interpolated `N8N_ENCRYPTION_KEY`, disables diagnostics/version/templates/personalization, uses named volume `n8n-data`, and keeps TimescaleDB/Redis/Qdrant independently profile-gated. Production Python does not import an n8n SDK. `create_app()` remains unwired. No production workflow artifacts.
- `tests/architecture/test_agent_boundary.py` — application `AgentName` / `AgentPort[TRequest, TResult]` import none of infrastructure/ML/API/domain, FastAPI/Starlette, LangGraph/LangChain, LLM SDKs, Qdrant/Redis/SQLAlchemy, ML libraries, HTTP clients, or n8n. The port is a generic Protocol, not an ABC; public operations are only `name` and async `run(self, request)`. No `Any`/`dict`/`Mapping` payload surface and no `create_app()` wiring.
- `tests/architecture/test_orchestration_state_boundary.py` — application `WorkflowState` is a non-generic frozen snapshot importing only stdlib plus canonical `AdapterDiagnostic`. It exposes exactly `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, `phase`, `status`, and `diagnostics`. No payload/dict/`Any`/Mapping bag, no agent request/result fields, no retry/fallback/routing fields, no persistence/cache fields, no LangGraph types, no `create_app()` wiring, and no agent class in the orchestration package. The orchestration package may import LangGraph only from the graph module; `state.py` stays LangGraph-free.
- `tests/architecture/test_langgraph_boundary.py` — production `langgraph` imports are allowed only in `application/orchestration/graph.py`. `state.py`, `failure_policy.py`, `parallel_ingestion.py`, `forecasting_plan.py`, `forecasting_success.py`, `forecasting_execution.py`, `forecasting_executor.py`, `forecasting_context.py`, `forecasting_workflow.py`, `forecasting_transition.py`, `forecasting_failure_transition.py`, `forecasting_agent_failure.py`, `forecasting_exception_group.py`, `forecasting_failure_fact.py`, `forecasting_failure_classification.py`, `forecasting_failure_context.py`, `forecasting_failure_context_resolution.py`, `forecasting_failure_selection.py`, `forecasting_strict_single_failure_selector.py`, `forecasting_attempt_number.py`, `forecasting_initial_attempt_number_source.py`, `forecasting_initial_failure_policy.py`, `forecasting_failure_decision.py`, `forecasting_failure_action.py`, `forecasting_failure_handling.py`, `parallel_ingestion_context.py`, `parallel_ingestion_executor.py`, `parallel_ingestion_workflow.py`, `parallel_ingestion_failure_context.py`, `parallel_ingestion_failure_context_resolution.py`, `parallel_ingestion_failure_context_preparation.py`, `parallel_ingestion_failure_decision.py`, `parallel_ingestion_failure_transition.py`, `parallel_ingestion_failure_action.py`, `parallel_ingestion_failure_handling.py`, `parallel_ingestion_agent_failure.py`, `parallel_ingestion_exception_group.py`, `parallel_ingestion_failure_fact.py`, `parallel_ingestion_failure_classification.py`, `parallel_ingestion_failure_selection.py`, `parallel_ingestion_attempt_number.py`, `parallel_ingestion_strict_single_failure_selector.py`, `parallel_ingestion_initial_attempt_number_source.py`, `parallel_ingestion_initial_failure_policy.py`, `parallel_ingestion_failure_runtime_handling.py`, `regulatory_intelligence_context.py`, `regulatory_intelligence_workflow_step.py`, `regulatory_intelligence_workflow_node.py`, agent base, domain, infrastructure, ML, API, and unrelated application ports/use cases remain LangGraph-free. The graph module consumes `WorkflowState`, injects `RegulatoryIntelligenceWorkflowNodeAdapter`, `ParallelIngestionWorkflowStep`, `ParallelIngestionFailureRuntimeHandlingService`, `ForecastingWorkflowStep`, and `ForecastingFailureRuntimeHandlingService`, and delegates the Phase-2 success-transition node to `advance_after_parallel_ingestion` and the Phase-3 success-transition node to `advance_after_forecasting`. It imports no agents/infrastructure/ML/API/LangChain/`ParallelIngestionPlan`/`ParallelIngestionSuccess`/`ParallelIngestionExecutionPort`/`ParallelIngestionWorkflowContextPort`/`ConcurrentParallelIngestionExecutor`/`FailurePolicyPort`/`fail_parallel_ingestion`/`ParallelIngestionFailureDecisionService`/`build_parallel_ingestion_failure_policy_context`/`ParallelIngestionFailureContextResolutionService`/`ParallelIngestionFailureContextPreparationService`/`InitialParallelIngestionFailurePolicy`/`execute_parallel_ingestion_failure_action`/`ParallelIngestionFailureHandlingService`/`ParallelIngestionAgentFailure`/`extract_parallel_ingestion_agent_failures`/`classify_parallel_ingestion_agent_failure`/`classify_parallel_ingestion_agent_failures`/`ParallelIngestionFailureFact`/`ParallelIngestionFailureSelectionPort`/`ParallelIngestionAttemptNumberPort`/`StrictSingleParallelIngestionFailureSelector`/`InitialParallelIngestionAttemptNumberSource`/`RegulatoryIntelligenceWorkflowContextPort`/`RegulatoryIntelligenceWorkflowStep`/`ForecastingPlan`/`ForecastingSuccess`/`ForecastingExecutionPort`/`ForecastingWorkflowContextPort`/`ForecastingAgentFailure`/`extract_forecasting_agent_failures`/`ForecastingFailureFact`/`classify_forecasting_agent_failure`/`classify_forecasting_agent_failures`/`ForecastingFailureSelectionPort`/`StrictSingleForecastingFailureSelector`/`ForecastingAttemptNumberPort`/`InitialForecastingAttemptNumberSource`/`InitialForecastingFailurePolicy`/`ForecastingFailureDecisionService`. It may use conditional edges after `workflow_entry`, after `parallel_ingestion`, and after `forecasting` and may import `WorkflowPhase`/`WorkflowStatus`/`InvalidRequestError` for fail-closed routing. It does not use messages, reducers, checkpointers, stores, or `AgentPort`. AST proves the graph catches `BaseExceptionGroup` rather than broad `Exception`/`BaseException`. Factory `build_workflow_graph` requires keyword-only `regulatory_intelligence_node`, `parallel_ingestion_step`, `parallel_ingestion_failure_runtime_handler`, `forecasting_step`, and `forecasting_failure_runtime_handler`. Topology is `START → workflow_entry`, then contract/running → `regulatory_intelligence` → `END`, or ingestion/running → `parallel_ingestion` then `ingestion`/`running` → `parallel_ingestion_success_transition` → `END` or `ingestion`/`failed` → `END`, or forecasting/running → `forecasting` then `forecasting`/`running` → `forecasting_success_transition` → `END` or `forecasting`/`failed` → `END`. `create_app()` remains unwired.
- `tests/architecture/test_failure_policy_boundary.py` — application `FailureAction` / `FailurePolicyContext` / `FailurePolicyPort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, LLM/ML libraries, or Tenacity. Context fields are exactly `phase`, `error_code`, `attempt_number`, and optional `agent_name`. No exception objects, delay/backoff/max-attempt fields, `WorkflowState`, or callbacks. The port is a non-generic Protocol whose only public operation is async `decide`. The contract module remains implementation-free and does not inherit a concrete policy. Chunk 60's `InitialParallelIngestionFailurePolicy` lives in a separate module and does not inherit the Protocol. The skeleton graph does not inject the port. `failure_policy.py` does not import `ParallelIngestionFailureDecisionService`.
- `tests/architecture/test_weather_agent_boundary.py` — `WeatherAndRenewableForecastAgent` and `WeatherRecordSourcePort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. The source port is a non-generic Protocol whose only public operation is keyword-only async `fetch` returning `tuple[WeatherRecord, ...]`. No provider implementation, no `Any`/`dict`/`Mapping` payload, no graph or `create_app()` wiring.
- `tests/architecture/test_consumer_load_forecast_model_boundary.py` — `ConsumerLoadForecastModelPort` lives under application ports and is the only Consumer Load Forecast model Protocol. Request fields are exactly `forecast_run_id: EntityId`, `generated_at: UtcDateTime`, `consumer_id: EntityId`, canonical `history: tuple[ConsumptionRecord, ...]`, and explicit `target_timestamps: tuple[UtcDateTime, ...]`. There are no defaults, clock, UUID factory, or generic metadata/provider/version fields. `forecast` is keyword-only async and returns `tuple[LoadForecastPoint, ...]`. Quantity is MW load/power (`value_mw`), not MWh; there is no conversion. `EntityId` is reused from the existing domain value-object module; no duplicate consumer identifier type is introduced. The port imports none of `energy_trading.ml`, infrastructure, API, LangGraph/FastAPI, pandas/NumPy, sklearn/LightGBM/XGBoost, Redis/Qdrant/SQL, or LLM libraries, and has no `Any`/`dict`/`Mapping`/DataFrame/ndarray/Path payload. There is no generic `ModelPort`/`MLPort`/`ForecastModelPort`. `graph.py` and `WorkflowState` remain unaware. API/composition remains unaware. Application/API do not own a Consumer Load model adapter. Authorized ML live implementations are the previous-day persistence baseline used by the standalone offline walkthrough and the unwired two-feature OLS candidate; the port does not import either. Chunk 188 narrows only its whole-API unawareness loop to skip the exact path `api/composition/forecasting_execution.py`; HTTP transport, `create_app()`, and `energy_trading.ml` restrictions are unchanged.
- `tests/architecture/test_consumer_load_forecast_agent_boundary.py` — `ConsumerLoadForecastAgent` lives under application agents and is the only production class of that name. It injects exactly `ConsumerLoadForecastModelPort`, exposes `AgentName.CONSUMER_LOAD_FORECAST`, and structurally satisfies existing `AgentPort[ConsumerLoadForecastModelRequest, tuple[LoadForecastPoint, ...]]` without a Consumer-specific Protocol, generic forecast-agent framework, `AgentFactory`, `AgentRegistry`, or `ServiceLocator`. `run` awaits `.forecast(request=request)` exactly once and returns that tuple without if/match/loops/`try/except`, retry/fallback, or `LoadForecastPoint` construction. The module imports none of `energy_trading.ml`, infrastructure, API, LangGraph/FastAPI, pandas/NumPy, sklearn/LightGBM/XGBoost, Redis/Qdrant/SQL, or LLM libraries, and has no `Any`/`dict`/`Mapping`/DataFrame/ndarray payload. Chunk 131 request shape is five required fields including caller-supplied `forecast_run_id` and `generated_at`. `graph.py` and `WorkflowState` remain unaware. API/composition remains unaware. The agent does not import or construct the previous-day persistence baseline or the two-feature OLS candidate. Chunk 188 narrows only its whole-API unawareness loop to skip the exact path `api/composition/forecasting_execution.py`; HTTP transport, `create_app()`, and `energy_trading.ml` restrictions are unchanged.
- `tests/architecture/test_consumer_load_previous_day_persistence_boundary.py` — `PreviousDayPersistenceConsumerLoadForecastModel` lives under `energy_trading.ml.consumer_load`. It structurally implements `ConsumerLoadForecastModelPort` without inheriting a Protocol, generic `ModelPort`/`ForecastPort`, registry, factory, or service locator. Keyword-only async `forecast(*, request=...)` returns `tuple[LoadForecastPoint, ...]`. The module may depend inward on the Consumer Load request DTO, `InvalidRequestError`, and canonical domain forecast/observation contracts. It imports none of API, infrastructure, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy. It performs no clock/UUID/random identity generation. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The baseline is unwired.
- `tests/architecture/test_consumer_load_previous_day_persistence_backtest_boundary.py` — `PreviousDayPersistenceBacktestCase` and `build_previous_day_persistence_backtest_cases` live under `energy_trading.ml.consumer_load`. The case is a frozen/slots dataclass with exactly `consumer_id`, `target_timestamp`, `predicted_value_mw`, and `actual_value_mw` using canonical identity/time/MW types. The builder is keyword-only sync `history: tuple[ConsumptionRecord, ...] -> tuple[PreviousDayPersistenceBacktestCase, ...]`. The module may depend inward on `InvalidRequestError` and canonical observation/value-object contracts. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, DAM contracts, `LoadForecastPoint`, or the Chunk 132 inference adapter. There is no generic evaluator/backtester/model registry, no `ml/common` Python framework, and no metric calculation. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The builder is unwired.
- `tests/architecture/test_consumer_load_previous_day_persistence_evaluation_boundary.py` — `PreviousDayPersistenceMAEResult` and `evaluate_previous_day_persistence_mae` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `case_count` and `mae_mw`. The evaluator is keyword-only sync `cases: tuple[PreviousDayPersistenceBacktestCase, ...] -> PreviousDayPersistenceMAEResult`. The module may depend inward on `InvalidRequestError`, canonical MW types, and the Chunk 133 case type. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, DAM contracts, `LoadForecastPoint`, `ConsumptionRecord`, or the Chunk 132 inference adapter. There is no generic evaluator/metric abstraction, no `ml/common` Python framework, and no RMSE/MSE/MAPE implementation. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The evaluator is unwired.
- `tests/architecture/test_consumer_load_lag_24h_features_boundary.py` — `ConsumerLoadLag24hFeatureRow` and `build_consumer_load_lag_24h_feature_rows` live under `energy_trading.ml.consumer_load`. The row is a frozen/slots dataclass with exactly `consumer_id`, `target_timestamp`, `lag_24h_mw`, and `target_value_mw` using canonical identity/time/MW types. The builder is keyword-only sync `history: tuple[ConsumptionRecord, ...] -> tuple[ConsumerLoadLag24hFeatureRow, ...]`. The module may depend inward on `InvalidRequestError` and canonical observation/value-object contracts. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, DAM contracts, `LoadForecastPoint`, Chunk 132 inference, Chunk 133 backtest artifacts, or Chunk 134 evaluation artifacts. There is no generic `Feature`/`FeatureVector`/`FeatureSet`/`FeatureRegistry`/`FeaturePipeline`/`TrainingRow` abstraction, no `ml/common` Python framework, and no calendar/weather/rolling extra features. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The builder is unwired.
- `tests/architecture/test_consumer_load_lag_24h_168h_features_boundary.py` — `ConsumerLoadLag24h168hFeatureRow` and `build_consumer_load_lag_24h_168h_feature_rows` live under `energy_trading.ml.consumer_load`. The row is a frozen/slots dataclass with exactly `consumer_id`, `target_timestamp`, `lag_24h_mw`, `lag_168h_mw`, and `target_value_mw` using canonical identity/time/MW types. The builder is keyword-only sync `history: tuple[ConsumptionRecord, ...] -> tuple[ConsumerLoadLag24h168hFeatureRow, ...]`. Exact `timedelta(hours=24)` and `timedelta(hours=168)` arithmetic is required. The module may depend inward on `InvalidRequestError` and canonical observation/value-object contracts. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, DAM contracts, `LoadForecastPoint`, the Chunk 135 one-feature builder, Chunk 136 splitter, Chunk 137 fitter, Chunk 138 predictor, Chunk 139 evaluator, Chunk 140 comparison, or Chunk 132 live inference. There is no generic `Feature`/`Dataset`/`Trainer`/`ml/common` framework and no interpolation/nearest substitution. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 141 module/type/function. `WorkflowState` remains seven fields. The builder is unwired.
- `tests/architecture/test_consumer_load_lag_24h_168h_chronological_split_boundary.py` — `ConsumerLoadLag24h168hChronologicalFeatureSplit` and `split_consumer_load_lag_24h_168h_feature_rows_chronologically` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `training_rows` and `evaluation_rows`, both tuples of `ConsumerLoadLag24h168hFeatureRow`. The splitter is keyword-only sync `rows: tuple[ConsumerLoadLag24h168hFeatureRow, ...]`, `cutoff: UtcDateTime` → `ConsumerLoadLag24h168hChronologicalFeatureSplit`. Training is `target_timestamp < cutoff`; evaluation is `target_timestamp >= cutoff`. The module may depend inward on `InvalidRequestError`, `UtcDateTime`, and `ConsumerLoadLag24h168hFeatureRow`. It does not import `ConsumptionRecord`, call the Chunk 141 builder, or call the Chunk 136 splitter. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, DAM contracts, `LoadForecastPoint`, `train_test_split`, `TimeSeriesSplit`, random/clock/UUID, filesystem/network/database I/O, or a generic `Dataset`/`DatasetSplit`/`Splitter`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 142 module/type/function. `WorkflowState` remains seven fields. The splitter is unwired.
- `tests/architecture/test_consumer_load_lag_24h_168h_linear_regression_boundary.py` — `ConsumerLoadLag24h168hLinearRegressionFit` and `fit_consumer_load_lag_24h_168h_linear_regression` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `lag_24h_coefficient: float`, `lag_168h_coefficient: float`, and `intercept_mw: float`. The fitter is keyword-only sync `training_rows: tuple[ConsumerLoadLag24h168hFeatureRow, ...] -> ConsumerLoadLag24h168hLinearRegressionFit`. The module may depend inward on `InvalidRequestError`, `math.isfinite`, and `ConsumerLoadLag24h168hFeatureRow`. It does not import `ConsumptionRecord`, the Chunk 142 split type, or the Chunk 137 one-feature fitter. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas/scipy/statsmodels, DAM contracts, `LoadForecastPoint`, prediction APIs, metric APIs, random/clock/UUID, filesystem/network/database I/O, or a generic `Model`/`Trainer`/`Estimator`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 143 module/type/function. `WorkflowState` remains seven fields. The fitter is unwired.
- `tests/architecture/test_consumer_load_lag_24h_168h_linear_regression_prediction_boundary.py` — `ConsumerLoadLag24h168hLinearRegressionPrediction` and `predict_consumer_load_lag_24h_168h_linear_regression` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `consumer_id: EntityId`, `target_timestamp: UtcDateTime`, `predicted_value_mw: float`, and `actual_value_mw: NonNegativeMW`. The predictor is keyword-only sync `fit: ConsumerLoadLag24h168hLinearRegressionFit`, `evaluation_rows: tuple[ConsumerLoadLag24h168hFeatureRow, ...] -> tuple[ConsumerLoadLag24h168hLinearRegressionPrediction, ...]`. The module may depend inward on `InvalidRequestError`, `math.isfinite`, `EntityId`, `NonNegativeMW`, `UtcDateTime`, `ConsumerLoadLag24h168hFeatureRow`, and the Chunk 143 fit DTO. It imports the fit DTO but does not call the fitter. It does not import `ConsumptionRecord`, the Chunk 142 split type, or the Chunk 138 one-feature predictor. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas/scipy/statsmodels, DAM contracts, `LoadForecastPoint`, metric APIs, random/clock/UUID, filesystem/network/database I/O, or a generic `Predictor`/`Model`/`Trainer`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 144 module/type/function. `WorkflowState` remains seven fields. The predictor is unwired.
- `tests/architecture/test_consumer_load_lag_24h_168h_linear_regression_evaluation_boundary.py` — `ConsumerLoadLag24h168hLinearRegressionMAEResult` and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `case_count: int` and `mae_mw: float`. The evaluator is keyword-only sync `predictions: tuple[ConsumerLoadLag24h168hLinearRegressionPrediction, ...] -> ConsumerLoadLag24h168hLinearRegressionMAEResult`. The module may depend inward on `InvalidRequestError` and the Chunk 144 prediction DTO. It does not import the Chunk 139 one-feature evaluator, the Chunk 144 predictor function, the Chunk 143 fitter, the Chunk 142 splitter, or `ConsumptionRecord`. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas, DAM contracts, `LoadForecastPoint`, random/clock/UUID, filesystem/network/database I/O, or a generic `Metric`/`Evaluator`/`Dataset`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 145 module/type/function. `WorkflowState` remains seven fields. The evaluator is unwired.
- `tests/architecture/test_consumer_load_lag_24h_vs_lag_24h_168h_ols_comparison_boundary.py` — `ConsumerLoadLag24hVsLag24h168hOLSMAEComparison` and `compare_consumer_load_lag_24h_vs_lag_24h_168h_ols_mae` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `case_count: int`, `lag_24h_mae_mw: float`, and `lag_24h_168h_mae_mw: float`. The comparison is keyword-only sync over Chunk 138 and Chunk 144 prediction tuples. The module may depend inward on `InvalidRequestError`, the Chunk 138 prediction DTO, the Chunk 144 prediction DTO, the Chunk 139 evaluator, and the Chunk 145 evaluator. It does not import feature builders, splitters, fitters, prediction functions, or the Chunk 140 persistence comparison. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas, DAM contracts, `LoadForecastPoint`, random/clock/UUID, filesystem/network/database I/O, or a generic `Comparator`/`Metric`/`Evaluator`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 146 module/type/function. `WorkflowState` remains seven fields. The comparison is unwired.
- `tests/architecture/test_consumer_load_persistence_vs_lag_24h_168h_ols_comparison_boundary.py` — `ConsumerLoadPersistenceVsLag24h168hOLSMAEComparison` and `compare_consumer_load_persistence_vs_lag_24h_168h_ols_mae` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `case_count: int`, `persistence_mae_mw: float`, and `lag_24h_168h_mae_mw: float`. The comparison is keyword-only sync over Chunk 133 persistence cases and Chunk 144 two-feature prediction tuples. The module may depend inward on `InvalidRequestError`, the Chunk 133 persistence case type, the Chunk 134 persistence evaluator, the Chunk 144 prediction DTO, and the Chunk 145 evaluator. It does not import one-feature OLS prediction/evaluation, feature builders, splitters, fitters, prediction functions, the Chunk 140 persistence-versus-one-feature comparison, or the Chunk 146 one-feature-versus-two-feature comparison. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas, DAM contracts, `LoadForecastPoint`, random/clock/UUID, filesystem/network/database I/O, or a generic `Comparator`/`Metric`/`Evaluator`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 147 module/type/function. `WorkflowState` remains seven fields. The comparison is unwired.
- `tests/architecture/test_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison_boundary.py` — `ConsumerLoadPersistenceVsLag24hVsLag24h168hOLSMAEComparison` and `compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `case_count: int`, `persistence_mae_mw: float`, `lag_24h_mae_mw: float`, and `lag_24h_168h_mae_mw: float`. The comparison is keyword-only sync over Chunk 133 persistence cases, Chunk 138 one-feature prediction tuples, and Chunk 144 two-feature prediction tuples. The module may depend inward on `InvalidRequestError`, the Chunk 133 persistence case type, the Chunk 134 persistence evaluator, the Chunk 138 prediction DTO, the Chunk 139 evaluator, the Chunk 144 prediction DTO, and the Chunk 145 evaluator. It does not import feature builders, splitters, fitters, prediction functions, the Chunk 140 persistence-versus-one-feature comparison, the Chunk 146 one-feature-versus-two-feature comparison, or the Chunk 147 persistence-versus-two-feature comparison. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas, DAM contracts, `LoadForecastPoint`, random/clock/UUID, filesystem/network/database I/O, or a generic `Comparator`/`Metric`/`Evaluator`/`ml/common` framework. Application agents and orchestration/LangGraph remain unaware. API specifically does not reference the Chunk 148 module/type/function. `WorkflowState` remains seven fields. The comparison is unwired.
- `tests/architecture/test_consumer_load_lag_24h_168h_ols_forecast_boundary.py` — `Lag24h168hOLSConsumerLoadForecastModel` lives under `energy_trading.ml.consumer_load`. It structurally implements `ConsumerLoadForecastModelPort` without inheriting a Protocol, generic `ModelPort`/`ForecastPort`, registry, factory, or service locator. Keyword-only constructor injects already-fitted `ConsumerLoadLag24h168hLinearRegressionFit`. Keyword-only async `forecast(*, request=...)` returns `tuple[LoadForecastPoint, ...]`. The module may depend inward on the Consumer Load request DTO, `InvalidRequestError`, canonical domain forecast/observation contracts, and the Chunk 143 fit type. It imports none of API, infrastructure, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, feature builders, splitters, fit functions, Chunk 144 prediction DTOs, MAE evaluators, Chunk 140/146/147/148 comparisons, or the persistence live baseline. An explicit negative-admissibility branch exists before `LoadForecastPoint` construction; clamping/`abs`/`max(0)` are forbidden. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The candidate is unwired and is not a selected production model.
- `tests/architecture/test_consumer_load_chronological_feature_split_boundary.py` — `ConsumerLoadChronologicalFeatureSplit` and `split_consumer_load_feature_rows_chronologically` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `training_rows` and `evaluation_rows`. The splitter is keyword-only sync `rows: tuple[ConsumerLoadLag24hFeatureRow, ...]`, `cutoff: UtcDateTime` → `ConsumerLoadChronologicalFeatureSplit`. Training is `target_timestamp < cutoff`; evaluation is `target_timestamp >= cutoff`. The module may depend inward on `InvalidRequestError`, `UtcDateTime`, and `ConsumerLoadLag24hFeatureRow`. It does not import `ConsumptionRecord`, Chunk 132 inference, Chunk 133 backtest artifacts, or Chunk 134 evaluation artifacts. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/Prophet/pandas/Polars/NumPy, DAM contracts, `LoadForecastPoint`, `train_test_split`, `TimeSeriesSplit`, random/clock/UUID, filesystem/network/database I/O, or a generic `Dataset`/`DatasetSplit`/`Splitter`/`ml/common` framework. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The splitter is unwired.
- `tests/architecture/test_consumer_load_lag_24h_linear_regression_boundary.py` — `ConsumerLoadLag24hLinearRegressionFit` and `fit_consumer_load_lag_24h_linear_regression` live under `energy_trading.ml.consumer_load`. The result is a frozen/slots dataclass with exactly `slope: float` and `intercept_mw: float`. The fitter is keyword-only sync `training_rows: tuple[ConsumerLoadLag24hFeatureRow, ...] -> ConsumerLoadLag24hLinearRegressionFit`. The module may depend inward on `InvalidRequestError`, `math.isfinite`, and `ConsumerLoadLag24hFeatureRow`. It does not import `ConsumptionRecord`, the Chunk 136 split type, Chunk 132 inference, Chunk 133 backtest artifacts, or Chunk 134 evaluation artifacts. It imports none of API, infrastructure, application agents/orchestration/ports, LangGraph/FastAPI/Starlette, LLM/provider libraries, LightGBM/XGBoost/sklearn/NumPy/pandas/scipy/statsmodels, DAM contracts, `LoadForecastPoint`, prediction APIs, metric APIs, random/clock/UUID, filesystem/network/database I/O, or a generic `Model`/`Trainer`/`Estimator`/`ml/common` framework. Application agents, orchestration/LangGraph, and API/composition do not import or construct it. `WorkflowState` remains seven fields. The fitter is unwired.
- `tests/architecture/test_dam_price_forecast_model_boundary.py` — `DAMPriceForecastModelPort` lives under application ports. The module defines exactly `DAMPriceForecastModelRequest` and `DAMPriceForecastModelPort`. Request fields are exactly, in order, `forecast_run_id: EntityId`, `generated_at: UtcDateTime`, `market_id: EntityId`, `currency: CurrencyCode`, canonical `history: tuple[MarketPriceRecord, ...]`, and explicit `target_timestamps: tuple[UtcDateTime, ...]` (Chunk 169 six-field contract). `forecast` is keyword-only async and returns `tuple[PriceForecastPoint, ...]`. Currency is the existing `CurrencyCode` used by `EnergyPrice`; it is never inferred from history and is not converted. Historical `MarketPriceRecord` and output `PriceForecastPoint` are reused, not duplicated. Authorized application `*ModelPort` classes are exactly `ConsumerLoadForecastModelPort` and `DAMPriceForecastModelPort`; there is no generic `ModelPort`/`MLPort`/`ForecastModelPort`. The port imports none of `energy_trading.ml`, infrastructure, API, LangGraph/FastAPI, pandas/NumPy, sklearn/LightGBM/XGBoost, Redis/Qdrant/SQL, or LLM libraries, and has no `Any`/`dict`/`Mapping`/DataFrame/ndarray/Path payload. `graph.py` and `WorkflowState` remain unaware. API/composition remains unaware. The authorized concrete DAM model inventory is exactly `PreviousDayPersistenceDAMPriceForecastModel` (Chunk 170) and `Lag24h168hOLSDAMPriceForecastModel` (Chunk 187); the port module imports and constructs neither, and neither is selected or production-wired. The Consumer Load Forecast port contract remains unchanged. Chunk 188 narrows only its whole-API unawareness loop to skip the exact path `api/composition/forecasting_execution.py`; HTTP transport, `create_app()`, and `energy_trading.ml` restrictions are unchanged.
- `tests/architecture/test_dam_price_forecast_agent_boundary.py` — `DAMPriceForecastAgent` lives under application agents and is the only production class of that name. It injects exactly `DAMPriceForecastModelPort`, exposes `AgentName.DAM_PRICE_FORECAST`, and structurally satisfies existing `AgentPort[DAMPriceForecastModelRequest, tuple[PriceForecastPoint, ...]]` without a DAM-specific Protocol, generic forecast-agent framework, `AgentFactory`, `AgentRegistry`, or `ServiceLocator`. `run` awaits `.forecast(request=request)` exactly once and returns that tuple without if/match/loops/`try/except`, retry/fallback, or `PriceForecastPoint`/`EnergyPrice` construction. The module imports none of `energy_trading.ml`, infrastructure, API, LangGraph/FastAPI, pandas/NumPy, sklearn/LightGBM/XGBoost, Redis/Qdrant/SQL, or LLM libraries, and has no `Any`/`dict`/`Mapping`/DataFrame/ndarray payload. Chunk 120 request shape remains unchanged. Consumer Load Forecast agent/port remain unchanged. `graph.py` and `WorkflowState` remain unaware. API/composition remains unaware. The authorized concrete DAM model inventory is exactly `PreviousDayPersistenceDAMPriceForecastModel` and `Lag24h168hOLSDAMPriceForecastModel`; the agent imports, constructs, selects, and prefers neither, and no production-selected model adapter exists. Chunk 188 narrows only its whole-API unawareness loop to skip the exact path `api/composition/forecasting_execution.py`; HTTP transport, `create_app()`, and `energy_trading.ml` restrictions are unchanged.
- `tests/architecture/test_dam_price_lag_24h_168h_linear_regression_prediction_boundary.py` — `DAMPriceLag24h168hLinearRegressionPrediction` and `predict_dam_price_lag_24h_168h_linear_regression` live under `energy_trading.ml.dam_price` as exactly one frozen/slots five-field dataclass (`market_id: EntityId`, `currency: CurrencyCode`, `target_timestamp: UtcDateTime`, `predicted_amount_per_mwh: FiniteDecimal`, `actual_amount_per_mwh: FiniteDecimal`, no defaults) and exactly one synchronous keyword-only public function over `fit: DAMPriceLag24h168hLinearRegressionFit` and `evaluation_rows: tuple[DAMPriceLag24h168hFeatureRow, ...]` returning `tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]`. AST proves the prediction is `fit.lag_24h_coefficient * row.lag_24h_amount_per_mwh + fit.lag_168h_coefficient * row.lag_168h_amount_per_mwh + fit.intercept_amount_per_mwh` with no swapped roles, that market/currency/timestamp and `target_amount_per_mwh` are copied from the row, and that rows are iterated directly with no sort/reverse/dedup/grouping/skip. No float/round/quantize/scale/normalize/clip/clamp/floor/ceil/abs/epsilon; Decimal-native `.is_finite()` checks; exactly one `except DecimalException`; static sanitized messages; no FX. Imports are limited to `dataclasses`, `decimal`, `InvalidRequestError`, canonical quantity/time value objects, the Chunk 179 row, and the Chunk 181 fit DTO; no builder, split, fitter call, one-feature predictor, persistence, metric/comparison, `EnergyPrice`, `PriceForecastPoint`, live forecast port/request, generic model abstraction, `ml/common`, external numerical/ML library, or I/O/clock/UUID/random/environment dependency. Existing DAM ML modules, agents, orchestration/LangGraph, infrastructure, API composition, and `create_app()` remain unaware; `WorkflowState` keeps seven fields.
- `tests/architecture/test_dam_price_lag_24h_168h_linear_regression_evaluation_boundary.py` — `DAMPriceLag24h168hLinearRegressionMAEResult` and `evaluate_dam_price_lag_24h_168h_linear_regression_mae` live under `energy_trading.ml.dam_price` as exactly one frozen/slots three-field dataclass (`case_count: int`, `currency: CurrencyCode`, `mae_amount_per_mwh: FiniteDecimal`, no defaults) and exactly one synchronous keyword-only public function over `predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]`. AST proves `abs(predicted_amount_per_mwh - actual_amount_per_mwh)` accumulation divided by `len(predictions)`, cohort-derived `case_count` and currency (never in arithmetic), strict supplied-chronology validation with no sort/reverse/dedup/truncate/skip/realign, Decimal-native `.is_finite()` checks, exactly two `except DecimalException` handlers, and no float/round/quantize/scale/clamp/sqrt or other metric, comparison, winner, or FX logic. Imports are limited to `dataclasses`, `decimal`, `InvalidRequestError`, canonical `CurrencyCode`/`FiniteDecimal`, and the Chunk 182 prediction module for the DTO only; the Chunk 182 predictor function is never referenced or called, and Chunk 179–181, Chunk 177/178, persistence, Consumer Load, application ports/agents, API, infrastructure, orchestration/LangGraph, FastAPI, provider/external numerical libraries, and `ml/common` are absent. No generic metric abstraction exists. Existing DAM ML modules, agents, orchestration, infrastructure, API composition, and `create_app()` remain unaware; `WorkflowState` keeps seven fields. The Chunk 182 prediction boundary test allowlists exactly this module, the Chunk 184 comparison, and the Chunk 185 comparison as prediction-artifact consumers; this test's own awareness scan allowlists exactly the Chunk 184 and Chunk 185 comparisons as evaluator consumers, and every other DAM ML module remains unaware.
- `tests/architecture/test_dam_price_lag_24h_vs_lag_24h_168h_ols_comparison_boundary.py` — `DAMPriceLag24hVsLag24h168hOLSMAEComparison` and `compare_dam_price_lag_24h_vs_lag_24h_168h_ols_mae` live under `energy_trading.ml.dam_price` as exactly one frozen/slots four-field dataclass (`case_count: int`, `currency: CurrencyCode`, `lag_24h_mae_amount_per_mwh: FiniteDecimal`, `lag_24h_168h_mae_amount_per_mwh: FiniteDecimal`, no defaults) and exactly one synchronous keyword-only public function over `lag_24h_predictions` and `lag_24h_168h_predictions`. AST proves empty, cardinality, per-side market/currency, cross-side market/currency, per-side chronology, and pairwise timestamp/actual guards run before exactly one call to each published evaluator; predicted amounts are not compared; alignment is an explicit index loop with no zip/sort/set/intersection/realignment; no abs/accumulator/division/sqrt, no other metric, no winner/champion/ranking/threshold/relative change/min/max, no float/Decimal manipulation, no FX, and no try/except. Imports are exactly `dataclasses`, `InvalidRequestError`, canonical quantities, and the Chunk 176/182 prediction and Chunk 177/183 evaluation modules; neither predictor function, persistence, feature/split/fit modules, aggregate MAE result types, Consumer Load, application/API/infrastructure/orchestration, LangGraph/FastAPI, external ML libraries, generic comparison abstractions, or `ml/common` appear. Other DAM ML modules, agents, orchestration, infrastructure, API composition, and `create_app()` remain unaware; `WorkflowState` keeps seven fields.
- `tests/architecture/test_dam_price_persistence_vs_lag_24h_168h_ols_comparison_boundary.py` — `DAMPricePersistenceVsLag24h168hOLSMAEComparison` and `compare_dam_price_persistence_vs_lag_24h_168h_ols_mae` live under `energy_trading.ml.dam_price` as exactly one frozen/slots four-field dataclass (`case_count: int`, `currency: CurrencyCode`, `persistence_mae_amount_per_mwh: FiniteDecimal`, `lag_24h_168h_mae_amount_per_mwh: FiniteDecimal`, no defaults) and exactly one synchronous keyword-only public function over `persistence_cases: tuple[PreviousDayPersistenceBacktestCase, ...]` and `lag_24h_168h_predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]`. AST proves empty, cardinality, per-side market, cross-side market, persistence predicted/actual currency coherence, per-side currency, cross-side currency, per-side chronology, and pairwise timestamp/actual guards run before exactly one call to `evaluate_previous_day_persistence_mae` and exactly one call to `evaluate_dam_price_lag_24h_168h_linear_regression_mae`; predicted values are not compared; alignment is an explicit index loop with no zip/sort/set/intersection/realignment; no abs/accumulator/division/sqrt, no other metric, no winner/champion/ranking/threshold/relative change/min/max, no float/Decimal manipulation, no FX or `EnergyPrice` construction, and no try/except. Imports are exactly `dataclasses`, `InvalidRequestError`, canonical quantities, the Chunk 171 persistence backtest and Chunk 172 persistence evaluation modules, and the Chunk 182 prediction and Chunk 183 evaluation modules; the two-feature predictor function, the persistence builder and live model, one-feature prediction/evaluation, feature/split/fit modules, the Chunk 178 and Chunk 184 comparisons, aggregate MAE result types, Consumer Load, application/API/infrastructure/orchestration, LangGraph/FastAPI, external ML libraries, generic comparison abstractions, `ml/common`, and `TYPE_CHECKING`/`importlib`/`__import__`/`getattr(` evasion are absent. Other DAM ML modules, agents, orchestration, infrastructure, API composition, and `create_app()` remain unaware; `WorkflowState` keeps seven fields.
- `tests/architecture/test_dam_price_persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison_boundary.py` — `DAMPricePersistenceVsLag24hVsLag24h168hOLSMAEComparison` and `compare_dam_price_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae` live under `energy_trading.ml.dam_price` as exactly one frozen/slots five-field dataclass (`case_count: int`, `currency: CurrencyCode`, `persistence_mae_amount_per_mwh: FiniteDecimal`, `lag_24h_mae_amount_per_mwh: FiniteDecimal`, `lag_24h_168h_mae_amount_per_mwh: FiniteDecimal`, no defaults) and exactly one synchronous keyword-only public function over `persistence_cases: tuple[PreviousDayPersistenceBacktestCase, ...]`, `lag_24h_predictions: tuple[DAMPriceLag24hLinearRegressionPrediction, ...]`, and `lag_24h_168h_predictions: tuple[DAMPriceLag24h168hLinearRegressionPrediction, ...]`. AST proves empty, three-way cardinality, per-cohort market, shared market, persistence predicted/actual currency coherence, per-cohort currency, shared currency, independent per-cohort chronology, and positional three-way timestamp/actual guards all run before exactly one direct call each to `evaluate_previous_day_persistence_mae`, `evaluate_dam_price_lag_24h_linear_regression_mae`, and `evaluate_dam_price_lag_24h_168h_linear_regression_mae`; predicted values are not compared; alignment is an explicit index loop with no zip/sort/set/dict/intersection/realignment; no abs/accumulator/arithmetic operator/division/sqrt, no other metric, no winner/champion/ranking/selection/threshold/relative change/min/max, no float/Decimal manipulation, no FX or `EnergyPrice` construction, and no try/except. Imports are exactly `dataclasses`, `InvalidRequestError`, canonical quantities, the Chunk 171 persistence backtest and Chunk 172 persistence evaluation modules, the Chunk 176 prediction and Chunk 177 evaluation modules, and the Chunk 182 prediction and Chunk 183 evaluation modules; both predictor functions, the persistence builder and live model, feature/split/fit modules, the Chunk 178, Chunk 184, and Chunk 185 pairwise comparison functions/classes/modules, aggregate MAE result types, Consumer Load, application/API/infrastructure/orchestration, LangGraph/FastAPI, external ML libraries, generic comparison abstractions, `ml/common`, and `TYPE_CHECKING`/`importlib`/`__import__`/`getattr`/nested-import evasion are absent. Other DAM ML modules, the DAM port, agents, orchestration, infrastructure, API composition, and `create_app()` remain unaware; `WorkflowState` keeps seven fields.
- `tests/architecture/test_dam_price_lag_24h_168h_ols_forecast_boundary.py` — `Lag24h168hOLSDAMPriceForecastModel` is the only class in `energy_trading.ml.dam_price.lag_24h_168h_ols_forecast`, has no bases/Protocol inheritance or generic model abstraction, takes a keyword-only required `DAMPriceLag24h168hLinearRegressionFit`, and exposes only async keyword-only `forecast(*, request: DAMPriceForecastModelRequest) -> tuple[PriceForecastPoint, ...]`. AST assertions prove exact `timedelta(hours=24)` / `timedelta(hours=168)` lags bound to their own lookups, each coefficient multiplying its own lag price plus the intercept, a single `DecimalException` handler and an explicit non-finite check, `EnergyPrice(amount_per_mwh=raw_prediction, currency=request.currency)` and request-identity passthrough into `PriceForecastPoint`, direct `request.target_timestamps` iteration with no sort/dedup, and no clamp/`abs`/`max`/`min`/zero comparison, FX, float, rounding/quantization, volume, offline builder/split/fitter/predictor/evaluator/comparison or persistence-fallback reference, external ML library, I/O, clock, UUID, randomness, serialization, or `TYPE_CHECKING`/`importlib`/`__import__`/`getattr` hiding. Agents, orchestration/LangGraph, API/composition, and infrastructure are unaware of it and `WorkflowState` keeps seven fields.
- `tests/architecture/test_forecasting_plan_boundary.py` — `ForecastingPlan` lives under application orchestration as a frozen/slots dataclass with exactly `consumer_load_request: ConsumerLoadForecastModelRequest` and `dam_price_request: DAMPriceForecastModelRequest`. The module imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. There is no execution Protocol, success aggregate, executor, `asyncio.gather`/`TaskGroup`, agent `.run()` / `.forecast()` invocation, generic `ModelPort`/`MLPort`/`ForecastModelPort`, `Any`/`dict`/`Mapping` payload, or `WorkflowState` expansion. `graph.py`, `create_app()`, and `energy_trading.ml` remain unwired. Different request horizons remain allowed; no cross-request synchronization rule is invented.
- `tests/architecture/test_forecasting_success_boundary.py` — `ForecastingSuccess` lives under application orchestration as a frozen/slots dataclass with exactly `consumer_load_forecast: tuple[LoadForecastPoint, ...]` and `dam_price_forecast: tuple[PriceForecastPoint, ...]`. Canonical forecast points are reused; there is no duplicate load/price result DTO. The module imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, forecast agents/model ports, or ML/LLM libraries. There is no `ForecastingPlan` dependency, execution Protocol, executor, `asyncio.gather`/`TaskGroup`, agent `.run()` / `.forecast()` invocation, generic `ModelPort`/`MLPort`/`ForecastModelPort`, `Any`/`dict`/`Mapping` payload, or `WorkflowState` expansion. Deferred Phase-3 contracts are checked only on this module. `graph.py` and `create_app()` remain unwired. Empty tuples and different horizons remain allowed; no cross-result synchronization rule is invented.
- `tests/architecture/test_forecasting_execution_boundary.py` — `ForecastingExecutionPort` lives under application orchestration as a non-generic Protocol whose only public operation is keyword-only `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. The module imports `typing.Protocol`, `ForecastingPlan`, and `ForecastingSuccess` only. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, forecast agents/model ports, asyncio, or ML/LLM libraries. The port module itself has no concrete executor, `asyncio.gather`/`TaskGroup`/`create_task`, agent `.run()` / `.forecast()` invocation, generic `ExecutionPort`/`WorkflowExecutionPort`/`ForecastExecutionPort`/`ModelPort`/`MLPort`/`ForecastModelPort`, `Any`/`dict`/`Mapping` payload, or `WorkflowState` expansion. Deferred Phase-3 executor/context/step types are checked only on this module. `graph.py` and `create_app()` remain unwired. Concurrent Consumer Load and DAM execution is owned by the separate Chunk 150 executor module, not by this Protocol. Chunk 188 exempts only the exact path `api/composition/forecasting_execution.py` from the raw-text `forecasting_execution` substring check; import-level `energy_trading.application.orchestration.forecasting_execution` and `ForecastingExecutionPort` prohibitions still apply to every other API file. Chunk 189 exempts only the exact path `api/composition/forecasting_workflow.py`, which legitimately imports `ForecastingExecutionPort`, from the API import-level and whole-API unawareness checks; HTTP transport checks are unchanged.
- `tests/architecture/test_forecasting_executor_boundary.py` — `ParallelForecastingExecutionService` lives under application orchestration as the only production class of that name and structurally implements existing `ForecastingExecutionPort` without inheriting it. Constructor injects exactly `ConsumerLoadForecastAgent` and `DAMPriceForecastAgent`. Public operation is keyword-only `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. Production uses `asyncio.TaskGroup` and two `create_task` calls, not `asyncio.gather`/`wait`/`as_completed`/`to_thread`/thread pools. Ordinary branch attribution catches only `Exception` and raises `ForecastingAgentFailure` from the original exception. `execute` itself has no `try/except`. `ForecastingSuccess` is constructed only after both branches succeed. Empty tuples remain valid. Native TaskGroup cancellation and exception aggregation apply on branch failure. The module imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, forecast model ports, concrete ML adapters, `ForecastingWorkflowContextPort`, `WorkflowState`, or ML/LLM libraries. There is no context resolve/record, no model selection/fallback, no generic executor/registry/service locator, no repository/UoW, no retry, and no success/failure workflow transition. `graph.py` and `create_app()` remain unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_runtime_composition_boundary.py` — Chunk 191 `build_forecasting_failure_runtime_handler` lives in `energy_trading.api.composition.forecasting_failure_runtime` as the only production definition of that name and the only public symbol in the module. It is synchronous with exactly three required keyword-only parameters annotated `ForecastingFailureSelectionPort` (`selector`), `ForecastingAttemptNumberPort` (`attempt_number_source`), and `FailurePolicyPort` (`policy`) and returns `ForecastingFailureRuntimeHandlingService`. Imports are exactly the eight application orchestration modules defining those three ports and the five published failure services; it never imports the concrete strict selector, initial attempt source, or initial failure policy modules, the action/transition/extraction/classification modules, `state`, the graph, agents, ports, domain, ML, infrastructure, other API modules, FastAPI/Starlette, LangGraph, provider SDKs, logging, `asyncio`, or settings. The AST body is exactly four assignments then one return: `ForecastingFailureContextResolutionService(selector, attempt_number_source)`, `ForecastingFailureContextPreparationService(<resolution>)`, `ForecastingFailureDecisionService(policy)`, `ForecastingFailureHandlingService(<decision>)`, then `return ForecastingFailureRuntimeHandlingService(<preparation>, <handling>)`; no control flow, exception handling, `raise`, `await`, or async definitions, no construction of any concrete selector/attempt source/policy, and no `select`, `get_attempt_number`, `resolve`, `prepare`, `decide`, `handle`, `execute`, `FailureAction`, retry/fallback, winner/priority, registry, settings, logging, or cache identifiers. Application, ML, infrastructure, HTTP transport, every other API module, `api/composition/__init__.py`, `create_app()`, and `graph.py` do not import or invoke it; `build_workflow_graph` still requires a caller-supplied `forecasting_failure_runtime_handler: ForecastingFailureRuntimeHandlingService` with no default and constructs none of the five services. No historical architecture test required changes: all eight conditionally authorized forecasting failure boundary tests passed unchanged with the new module in place.
- `tests/architecture/test_forecasting_stack_composition_boundary.py` — Chunk 190 `build_forecasting_workflow_step_from_model_ports` lives in `energy_trading.api.composition.forecasting_stack` as the only production definition of that name and the only public symbol in the module. It is synchronous with exactly three required keyword-only parameters annotated `ConsumerLoadForecastModelPort` (`consumer_load_model`), `DAMPriceForecastModelPort` (`dam_price_model`), and `ForecastingWorkflowContextPort` (`context`) and returns `ForecastingWorkflowStep`. Imports are exactly the Chunk 188 and Chunk 189 API composition modules (for `build_parallel_forecasting_execution_service` and `build_forecasting_workflow_step`) plus the four application contract modules for the annotations; it never imports an agent module, ML, infrastructure, the concrete executor, the application execution-port module, FastAPI/Starlette, LangGraph, provider SDKs, or settings. The AST body is exactly: assign the keyword-only Chunk 188 call forwarding both model parameters, then return the keyword-only Chunk 189 call forwarding `context` and that exact assigned executor; no control flow, exception handling, `await`, direct construction of `ConsumerLoadForecastAgent`, `DAMPriceForecastAgent`, `ParallelForecastingExecutionService`, or `ForecastingWorkflowStep`, and no execution, selection, registry, settings, or cache identifiers. Application, ML, infrastructure, HTTP transport, every other API module, `api/composition/__init__.py`, `create_app()`, and `graph.py` do not import or invoke it. Eight historical boundary tests evolved by exact path only for this module (see ADR-200): the Consumer Load and DAM agent tests subtract only the model-port name; the Consumer Load and DAM model-port tests subtract only the model-port name and port module; the forecasting context-port test excludes it alongside Chunk 189; the forecasting execution-port test exempts it only from the raw `forecasting_execution` substring check; and the Chunk 188 and Chunk 189 composition tests each permit it as the only other composition consumer of their builder.
- `tests/architecture/test_forecasting_workflow_composition_boundary.py` — Chunk 189 `build_forecasting_workflow_step` lives in `energy_trading.api.composition.forecasting_workflow` as the only production definition of that name and the only public symbol in the module. It is synchronous with exactly two required keyword-only parameters annotated `ForecastingWorkflowContextPort` (`context`) and `ForecastingExecutionPort` (`executor`) and returns `ForecastingWorkflowStep`. Imports are exactly the three application orchestration modules defining those types. The body is exactly one returned `ForecastingWorkflowStep` construction forwarding `context` and `executor` directly, with no control flow, exception handling, `await`, or `resolve_plan`/`record_success`/`execute`/`run`/`forecast` identifiers, and no model-port, forecast-agent, `ParallelForecastingExecutionService`, or Chunk 188 builder reference. Only this module constructs `ForecastingWorkflowStep` inside API. Application, ML, infrastructure, HTTP transport, other composition modules, `api/composition/__init__.py`, `create_app()`, and `graph.py` do not import or invoke it; `build_workflow_graph` still takes an already-composed `ForecastingWorkflowStep` and constructs none.
- `tests/architecture/test_forecasting_execution_composition_boundary.py` — Chunk 188 `build_parallel_forecasting_execution_service` lives in `energy_trading.api.composition.forecasting_execution` as the only production definition of that name and the only public symbol in the module. It is synchronous with exactly two required keyword-only parameters annotated `ConsumerLoadForecastModelPort` and `DAMPriceForecastModelPort` and returns `ParallelForecastingExecutionService`. Imports are exactly the two model-port modules, the two agent modules, and the executor module (no aliases, no plain/nested imports, no `TYPE_CHECKING`/`importlib`). The body is exactly two agent constructions from the corresponding model parameters followed by returning one executor constructed from those two agents, with no control flow, exception handling, `await`, or `forecast`/`run`/`execute` calls, and no selection/registry/settings/env/workflow/plan/success/retry/fallback identifiers. Only this module constructs forecasting agents or the executor inside API. Application, ML, infrastructure, HTTP transport, other composition modules, `api/composition/__init__.py`, `create_app()`, and `graph.py` do not import or invoke it; `graph.py` still consumes `ForecastingWorkflowStep`. No concrete ML model is imported anywhere in API.
- `tests/architecture/test_forecasting_context_boundary.py` — `ForecastingWorkflowContextPort` lives under application orchestration as a non-generic Protocol whose only public operations are keyword-only `async resolve_plan(*, state: WorkflowState) -> ForecastingPlan` and keyword-only `async record_success(*, state: WorkflowState, success: ForecastingSuccess) -> None`. The module imports `typing.Protocol`, `WorkflowState`, `ForecastingPlan`, and `ForecastingSuccess` only. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, forecast agents/model ports, `ForecastingExecutionPort`, asyncio, or ML/LLM libraries. There is no concrete context adapter, executor, workflow step, `asyncio.gather`/`TaskGroup`/`create_task`, agent `.run()` / `.forecast()` invocation, generic `WorkflowContextPort`/`ContextPort`/`ExecutionContext`, `Any`/`dict`/`Mapping` payload, or `WorkflowState` expansion. Deferred Phase-3 adapter/step/executor types are checked only on this module. `graph.py` and `create_app()` remain unwired. Chunk 189 exempts only the exact path `api/composition/forecasting_workflow.py`, which legitimately imports `ForecastingWorkflowContextPort`, from the API import-level and whole-API unawareness checks; HTTP transport checks are unchanged.
- `tests/architecture/test_forecasting_workflow_boundary.py` — `ForecastingWorkflowStep` lives under application orchestration as a nongeneric concrete class whose constructor injects exactly `ForecastingWorkflowContextPort` and `ForecastingExecutionPort`. The only public operation is `async run(self, state: WorkflowState) -> WorkflowState`. AST proves resolve → execute → record with keyword-only port calls, no `try/except`, and return of the original `WorkflowState`. The module imports those two ports plus `WorkflowState` only. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, forecast agents/model ports, asyncio, or ML/LLM libraries. There is no concrete executor, context adapter, `asyncio.gather`/`TaskGroup`/`create_task`, agent `.run()` / `.forecast()` invocation, generic `WorkflowStep`/`AgentFactory`/`ServiceLocator`, Phase-3 transition, `Any`/`dict`/`Mapping` payload, or `WorkflowState` expansion. The step itself remains LangGraph-free. `graph.py` may import/use `ForecastingWorkflowStep` but must not import the step's context or execution ports. `create_app()` remains unwired.
- `tests/architecture/test_forecasting_transition_boundary.py` — `advance_after_forecasting(state: WorkflowState) -> WorkflowState` is the only public surface of `forecasting_transition.py`. The module may import stdlib `dataclasses.replace`, application errors, and orchestration state types. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, forecast agents/model ports, `ForecastingPlan`/`ForecastingSuccess`/`ForecastingExecutionPort`/`ForecastingWorkflowContextPort`/`ForecastingWorkflowStep`, or `FailurePolicyPort`. There is no Protocol, factory, registry, or generic state machine. Valid source is `FORECASTING`/`RUNNING`; destination is `RISK_AND_BID`/`RUNNING`. `WorkflowState` still has no transition methods. The transition module remains LangGraph-free. `graph.py` imports and calls `advance_after_forecasting` exactly once and does not reconstruct transition policy. `create_app()` remains unwired.
- `tests/architecture/test_forecasting_agent_failure_boundary.py` — `ForecastingAgentFailure` lives under application orchestration as the only production class of that name. It subclasses `Exception`, accepts only canonical `AgentName`, stores `agent_name`, and emits a sanitized message. The module imports only `energy_trading.application.agents.base`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, `WorkflowState`, failure-policy types, `fail_after_forecasting`, error codes, retry, or diagnostics. Graph, workflow step, success/failure transitions, and `create_app()` remain unwired. The forecasting executor, `extract_forecasting_agent_failures`, `classify_forecasting_agent_failure`, and `classify_forecasting_agent_failures` may import the type.
- `tests/architecture/test_forecasting_exception_group_boundary.py` — `extract_forecasting_agent_failures` is the only public production function in `forecasting_exception_group.py`. There is no public class, Protocol, ABC, registry, factory, or visitor. Input is a `BaseExceptionGroup`; return type is `tuple[ForecastingAgentFailure, ...]`. The module may import `InvalidRequestError` and `ForecastingAgentFailure`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, Phase 2 failure types, forecast agents, the executor, or `ForecastingFailureFact`. Traversal is recursive over `.exceptions` without `.split()` / `.subgroup()` / `.derive()`, without inspecting exception text or `__cause__`, and without error-code mapping. `graph.py`, the executor, the workflow step, `fail_after_forecasting`, and `create_app()` remain unwired.
- `tests/architecture/test_forecasting_failure_fact_boundary.py` — `ForecastingFailureFact` is the only production DTO class and `classify_forecasting_agent_failure` is the only public function in `forecasting_failure_fact.py`. DTO fields are exactly `agent_name` and `error_code`; the DTO is frozen. The module may import stdlib dataclass, `AgentName`, `ApplicationError`, and `ForecastingAgentFailure`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, Phase 2 failure types, forecast agents, or the executor. There is no Protocol/ABC/registry/factory, no traceback inspection, no exception-message parsing, no ExceptionGroup traversal, and no exception-class-name-derived code. `graph.py`, the extractor, the executor, the workflow step, `fail_after_forecasting`, and `create_app()` remain unwired.
- `tests/architecture/test_forecasting_failure_classification_boundary.py` — `classify_forecasting_agent_failures` is the only public production function in `forecasting_failure_classification.py`. There is no public class, Protocol, ABC, registry, or factory. Input is `tuple[ForecastingAgentFailure, ...]`; return type is `tuple[ForecastingFailureFact, ...]`. The module may import `ForecastingAgentFailure`, `ForecastingFailureFact`, and `classify_forecasting_agent_failure`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `ApplicationError`, `AgentName`, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, ExceptionGroup extractor, executor implementation, forecast agents, or Consumer/DAM enum literals. There is no ExceptionGroup traversal/rebuilding, no `__cause__` inspection, no second error-code mapping, and no sorting/deduplication/grouping/selection machinery. `graph.py`, the extractor, the executor, the workflow step, `fail_after_forecasting`, and `create_app()` remain unwired.
- `tests/architecture/test_forecasting_failure_selection_boundary.py` — `ForecastingFailureSelectionPort` is the only public production Protocol in `forecasting_failure_selection.py`. There is no public function, concrete class, enum, registry, factory, or selector implementation. The only public operation is synchronous `select(self, facts: tuple[ForecastingFailureFact, ...]) -> ForecastingFailureFact`. The module may import typing `Protocol` and `ForecastingFailureFact`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `ApplicationError`, `InvalidRequestError`, `AgentName`, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, attribution/extraction/classification, the executor implementation, forecast agents, or `StrictSingleForecastingFailureSelector`. There is no `[0]`/`[-1]` indexing, `len(facts)`, `min`/`max`/`sorted`, priority tables, or winner semantics. The port module does not import `forecasting_strict_single_failure_selector.py`. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_forecasting_attempt_number_boundary.py` — `ForecastingAttemptNumberPort` is the only public production Protocol in `forecasting_attempt_number.py`. There is no public function, concrete class, enum, registry, factory, or tracker implementation in that module. The only public operation is async `get_attempt_number(self, workflow_id: str) -> int`. The module may import typing `Protocol` only. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `ApplicationError`/`InvalidRequestError`, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, `ForecastingFailureFact`, failure selection / strict selector, attribution / extraction / classification, context builders/resolution, action executors/runtime handlers, forecast executor/workflow step, forecast agents, or storage backends. There is no increment/reset/set/record/begin/complete write API. `graph.py` and `create_app()` remain unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_initial_attempt_number_source_boundary.py` — `InitialForecastingAttemptNumberSource` is the only public production class in `forecasting_initial_attempt_number_source.py`. The only public operation is async `get_attempt_number(self, workflow_id: str) -> int`. The class does not inherit `ForecastingAttemptNumberPort`. The module has no production imports. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, failure facts, the selector, context-resolution/preparation services, `FailureAction`/`FailurePolicyContext`/`FailurePolicyPort`, forecast executor/workflow step, Phase 2 attempt types, or graph. Production code returns the literal integer `1` with no arithmetic, dictionaries, sets, counters, increment/reset/set/record methods, persistence, locks, timestamps, or randomness. The source is not a tracker. The existing resolver continues to depend on `ForecastingAttemptNumberPort`, not this concrete source. `graph.py` and `create_app()` remain unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_initial_failure_policy_boundary.py` — `InitialForecastingFailurePolicy` is the only public production class in `forecasting_initial_failure_policy.py`. The only public operation is async `decide(self, context: FailurePolicyContext) -> FailureAction`. The class does not inherit `FailurePolicyPort`. Allowed imports are `FailureAction` and `FailurePolicyContext`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, `FailurePolicyPort` inheritance, Phase 2 policy, attempt-number types, selection/strict selector, preparation/resolution services, forecast facts/attribution, executor, workflow step, `fail_after_forecasting`, or graph. Production `decide` returns exactly `FailureAction.FAIL` with no `if`/`match` branching, no dictionaries/sets, no `sorted`/`min`/`max`, and no inspection of context fields. It is not a generic policy engine. `graph.py` and `create_app()` remain unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_decision_boundary.py` — `ForecastingFailureDecisionService` is the only public production class in `forecasting_failure_decision.py`. There is no public function, Protocol, ABC, dataclass, or generic. Constructor injects exactly `FailurePolicyPort` and does not construct `InitialForecastingFailurePolicy`. The only public operation is async `decide(self, context: FailurePolicyContext) -> FailureAction`. Allowed import is `energy_trading.application.orchestration.failure_policy`. Forbidden: LangGraph/LangChain, infrastructure, API, ML, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`/`WorkflowStatus`, `InitialForecastingFailurePolicy`, Phase 2 decision/policy classes, attempt/selection/preparation/resolution services, forecast facts/attribution, executor, workflow step, and `fail_after_forecasting`. AST proves one awaited injected-policy `decide(context)` with the exact supplied context forwarded and the result returned unchanged; no `if`/`match`/loops/`try`, no action execution, no context-field inspection, and no state mutation. `graph.py`, `forecasting_workflow.py`, `forecasting_executor.py`, preparation/resolution/initial policy/attempt source, `state.py`, and `create_app()` remain unaware. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_action_boundary.py` — `execute_forecasting_failure_action` is the only public production function in `forecasting_failure_action.py`. There is no production class, Protocol, registry, handler map, or generic action executor. The function is synchronous keyword-only `state: WorkflowState`, `action: FailureAction` returning `WorkflowState`. Allowed imports are application errors, `FailureAction`, `fail_after_forecasting`, and `WorkflowState`. Forbidden: LangGraph/LangChain, infrastructure, API, ML, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `FailurePolicyPort`/`FailurePolicyContext`, `ForecastingFailureDecisionService`, `InitialForecastingFailurePolicy`, preparation/resolution/selection/attempt services, `ParallelForecastingExecutionService`, `ForecastingWorkflowStep`, `ParallelIngestionFailureDecisionService`, `execute_parallel_ingestion_failure_action`, `dataclasses.replace`, and direct state-field assignment. AST proves `FAIL` delegates once to `fail_after_forecasting(state)`; `RETRY`/`FALLBACK` raise `InvalidRequestError` with exact stable messages; all current `FailureAction` members are handled explicitly. `graph.py`, `forecasting_workflow.py`, `forecasting_executor.py`, `forecasting_failure_decision.py`, preparation/resolution, `state.py`, and `create_app()` remain unaware. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_handling_boundary.py` — `ForecastingFailureHandlingService` is the only public production class in `forecasting_failure_handling.py`. There is no public function, Protocol, ABC, dataclass, or generic. Constructor injects exactly `ForecastingFailureDecisionService`. The only public operation is keyword-only `async handle(*, state: WorkflowState, context: FailurePolicyContext) -> WorkflowState`. Allowed imports are `FailurePolicyContext`, `ForecastingFailureDecisionService`, `execute_forecasting_failure_action`, and `WorkflowState`. Forbidden: LangGraph/LangChain, infrastructure, API, ML, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `FailurePolicyPort`, `InitialForecastingFailurePolicy`, preparation/resolution/selection/attempt services, forecast facts/attribution, `ParallelForecastingExecutionService`, `ForecastingWorkflowStep`, `ParallelIngestionFailureHandlingService`, `ParallelIngestionFailureDecisionService`, `execute_parallel_ingestion_failure_action`, and `fail_after_forecasting`. AST proves one awaited `decide(context)` then one `execute_forecasting_failure_action(state=state, action=action)` with no `if`/`match`/loops/`try`, no action branching, and no context-field inspection. `graph.py`, `forecasting_workflow.py`, `forecasting_executor.py`, preparation/resolution, `state.py`, and `create_app()` remain unaware. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_runtime_handling_boundary.py` — `ForecastingFailureRuntimeHandlingService` is the only public production class in `forecasting_failure_runtime_handling.py`. There is no public function, Protocol, ABC, dataclass, or generic. Constructor injects exactly `ForecastingFailureContextPreparationService` and `ForecastingFailureHandlingService`. The only public operation is keyword-only `async handle(*, state: WorkflowState, failure_group: BaseExceptionGroup) -> WorkflowState`. Allowed imports are the preparation service, the handling service, and `WorkflowState`. Forbidden: LangGraph/LangChain, infrastructure, API, ML, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `FailureAction`/`FailurePolicyPort`, `ForecastingFailureDecisionService`, `execute_forecasting_failure_action`, `fail_after_forecasting`, resolution/selection/attempt services, forecast facts/attribution, `ParallelForecastingExecutionService`, `ForecastingWorkflowStep`, and `ParallelIngestionFailureRuntimeHandlingService`. AST proves one awaited `prepare(workflow_id=state.workflow_id, phase=state.phase, error=failure_group)` then one awaited `handle(state=state, context=context)` with no `if`/`match`/loops/`try`, no exception-group traversal, and no state construction. The runtime-handler module remains LangGraph-free. `graph.py` may import and inject only this outer service and must not import its preparation or handling internals. `forecasting_workflow.py`, `forecasting_executor.py`, `state.py`, and `create_app()` remain unaware. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_context_resolution_boundary.py` — `ForecastingFailureContextResolutionService` is the only public production class in `forecasting_failure_context_resolution.py`. There is no public function, Protocol, ABC, enum, dataclass, registry, factory, tracker, concrete policy, or attempt source. Constructor injects exactly `ForecastingFailureSelectionPort` and `ForecastingAttemptNumberPort`, not `StrictSingleForecastingFailureSelector`. Keyword-only `async resolve(*, workflow_id, phase, facts) -> FailurePolicyContext`. Allowed imports are the selection port, attempt-number port, `ForecastingFailureFact`, `build_forecasting_failure_policy_context`, `FailurePolicyContext`, and `WorkflowPhase`. Forbidden: LangGraph/LangChain, infrastructure, API, ML, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `FailureAction`/`FailurePolicyPort`, `WorkflowState`, attribution/extraction/classification, forecast executor/workflow step/agents, `fail_after_forecasting`, Phase 2 resolver/ports/facts, traceback/`Exception` parameters, `try`, branching, loops, ranking, attempt arithmetic, sleep/backoff, and graph/API wiring. AST proves one `.select(facts)`, one awaited `.get_attempt_number(workflow_id)`, and one `build_forecasting_failure_policy_context(...)` with forwarded `phase` / selected `error_code` / attempt number / selected `agent_name`. `graph.py` remains unaware. `create_app()` remains unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_context_preparation_boundary.py` — `ForecastingFailureContextPreparationService` is the only public production class in `forecasting_failure_context_preparation.py`. There is no public function, Protocol, ABC, enum, dataclass, registry, factory, tracker, selector, or classifier. Constructor injects exactly `ForecastingFailureContextResolutionService`. Keyword-only `async prepare(*, workflow_id, phase, error) -> FailurePolicyContext`. Allowed imports are `FailurePolicyContext`, `extract_forecasting_agent_failures`, `classify_forecasting_agent_failures`, `ForecastingFailureContextResolutionService`, and `WorkflowPhase`. Forbidden: LangGraph/LangChain, infrastructure, API, ML, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `FailureAction`/`FailurePolicyPort`, `WorkflowState`, selection/attempt ports, forecast executor/workflow step/agents, `fail_after_forecasting`, Phase 2 preparation/resolution/facts, traceback/`Exception` parameters, `try`, loops, ranking, attempt arithmetic, sleep/backoff, and graph/API wiring. AST proves one `extract_forecasting_agent_failures(error)`, one `classify_forecasting_agent_failures(...)`, and one awaited `.resolve(...)` with forwarded `workflow_id` / `phase` / classified facts. `graph.py` remains unaware. `create_app()` remains unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_failure_context_boundary.py` — `build_forecasting_failure_policy_context` is the only public surface of `forecasting_failure_context.py`. There is no public class, Protocol, ABC, enum, registry, factory, service, or tracker. The function is keyword-only `phase: WorkflowPhase`, `error_code: str`, `attempt_number: int`, `agent_name: AgentName | None = None` and returns existing `FailurePolicyContext`. The module may import `FailurePolicyContext`, `WorkflowPhase`, and `AgentName`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `FailureAction`/`FailurePolicyPort`, `WorkflowState`, `ForecastingFailureFact`, selection port/strict selector, `ForecastingAttemptNumberPort`, attribution/extraction/classification, forecast executor/workflow step/agents, `fail_after_forecasting`, or the Phase 2 builder. AST proves one `FailurePolicyContext(...)` construction with one-for-one field forwarding and no branching, loops, retry, attempt-number arithmetic, normalization, ranking, selector invocation, attempt lookup, policy invocation, action execution, or graph interaction. `graph.py` and `create_app()` remain unwired. `WorkflowState` remains seven fields.
- `tests/architecture/test_forecasting_strict_single_failure_selector_boundary.py` — `StrictSingleForecastingFailureSelector` is the only public production class in `forecasting_strict_single_failure_selector.py`. The only public operation is synchronous `select(self, facts: tuple[ForecastingFailureFact, ...]) -> ForecastingFailureFact`. The class does not inherit `ForecastingFailureSelectionPort`. Allowed imports are `InvalidRequestError` and `ForecastingFailureFact`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, `FailureAction`/`FailurePolicyContext`/`FailurePolicyPort`, attribution/extraction/classification, executor, workflow step, forecast agents, or graph. Production code does not use `sorted`/`min`/`max`/`.sort`, priority mappings, sets for deduplication, ranking dictionaries, or counters. Exact-one extraction is allowed only after a cardinality guard equivalent to `len(facts) == 1`. Zero and multiple facts fail closed. There is no first/last/agent/error/severity winner, no deduplication, and no aggregation. Multi-failure resolution remains unresolved. The selection port remains implementation-neutral. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_forecasting_failure_transition_boundary.py` — `fail_after_forecasting(state: WorkflowState) -> WorkflowState` is the only public surface of `forecasting_failure_transition.py`. The module may import stdlib `dataclasses.replace`, application errors, and orchestration state types. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, forecast agents/model ports, `ForecastingPlan`/`ForecastingSuccess`/`ForecastingExecutionPort`/`ForecastingWorkflowContextPort`/`ForecastingWorkflowStep`/`ParallelForecastingExecutionService`, `FailurePolicyPort`, asyncio, or exception types. There is no Protocol, factory, registry, generic state machine, exception parameter, or diagnostic construction. Valid source is `FORECASTING`/`RUNNING`; destination is `FORECASTING`/`FAILED`. `WorkflowState` still has no `fail()` / `mark_failed()` methods. The module remains LangGraph-free and separate from the success-transition module. `graph.py`, the executor, the workflow step, and `create_app()` remain unwired.
- `tests/architecture/test_hydro_agent_boundary.py` — `HydroResourcesAgent` and `HydroRecordSourcePort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. The source port is a non-generic Protocol whose only public operation is keyword-only async `fetch` returning `tuple[HydroRecord, ...]`. No provider implementation, no hydrological calculation, no Generation Availability coupling, no `Any`/`dict`/`Mapping` payload, no graph or `create_app()` wiring.
- `tests/architecture/test_generation_availability_agent_boundary.py` — `GenerationAvailabilityAgent` and `GenerationAvailabilityRecordSourcePort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. The source port is a non-generic Protocol whose only public operation is keyword-only async `fetch` returning `tuple[GenerationAvailabilityRecord, ...]`. No provider implementation, no status inference, no capacity calculation, no fleet-completeness policy, no Hydro coupling, no `Any`/`dict`/`Mapping` payload, no graph or `create_app()` wiring.
- `tests/architecture/test_news_intelligence_agent_boundary.py` — `NewsIntelligenceAgent` and `NewsEventSourcePort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, scrapers/feed parsers, or ML/LLM libraries. The source port is a non-generic Protocol whose only public operation is keyword-only async `fetch` returning `tuple[NewsEvent, ...]`. No provider implementation, no HTML/RSS/vendor payload, no summarization, no sentiment/relevance/impact inference, no embedding/Qdrant coupling, no `Any`/`dict`/`Mapping` payload, no graph or `create_app()` wiring.
- `tests/architecture/test_market_monitoring_agent_boundary.py` — `MarketMonitoringAgent` and `MarketPriceRecordSourcePort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. The source port is a non-generic Protocol whose only public operation is keyword-only async `fetch` returning `tuple[MarketPriceRecord, ...]`. No provider implementation, no currency/interval/cadence configuration, no `PriceForecastPoint` coupling, no market-status model, no `Any`/`dict`/`Mapping` payload, no graph or `create_app()` wiring.
- `tests/architecture/test_regulatory_intelligence_agent_boundary.py` — `RegulatoryIntelligenceAgent` and `RegulatoryConstraintInferencePort` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, OpenAI/Anthropic, or ML/LLM libraries. The inference port is a non-generic Protocol whose only public operation is keyword-only async `infer` returning `tuple[RegulatoryConstraint, ...]`. No generic `LLMPort`, no Qdrant client type, no `Any`/`dict`/`Mapping` payload, no hardcoded Armenian DAM-rule constants, no `RegulatoryConstraint` construction in the agent, no graph or `create_app()` wiring. The application agent remains OpenAI-free; the concrete OpenAI inference adapter lives in infrastructure. Production `langgraph` imports remain confined to the existing graph module.
- `tests/architecture/test_parallel_ingestion_plan_boundary.py` — application `ParallelIngestionPlan`, `ParallelIngestionExecutionPort`, and `ParallelIngestionSuccess` import none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. The plan DTO has exactly the five existing typed request fields and annotations. The success DTO has exactly the five existing typed result fields and annotations. The execution port is a non-generic Protocol whose only public operation is `async execute(self, plan: ParallelIngestionPlan) -> ParallelIngestionSuccess`. The contract module has no concrete executor, `asyncio.gather`/`TaskGroup`, agent `.run()` invocation, `Any`/`dict`/`Mapping` payload, callbacks, exception objects, graph/runtime types, generic outcome types, or partial/failure/degraded fields. `WorkflowState`, the skeleton graph, `FailurePolicyPort`, and `create_app()` remain unwired to the contract module.
- `tests/architecture/test_parallel_ingestion_executor_boundary.py` — `ConcurrentParallelIngestionExecutor` imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, or Tenacity. Constructor owns exactly the five existing application agents. `execute` is async and typed `ParallelIngestionPlan` → `ParallelIngestionSuccess`. Production uses `asyncio.TaskGroup` and five `create_task` calls, not `asyncio.gather`/`wait`/`as_completed`/`to_thread`/thread pools. Ordinary agent failures are wrapped as `ParallelIngestionAgentFailure` with `raise ... from`. Cancellation is not wrapped. No `FailurePolicyPort`, `WorkflowState`, `ExceptionGroup` interpretation, registry/factory, or `create_app()` wiring. Graph remains unwired.
- `tests/architecture/test_parallel_ingestion_agent_failure_boundary.py` — `ParallelIngestionAgentFailure` is the only production class in `parallel_ingestion_agent_failure.py`. Constructor accepts exactly `AgentName`. The module may import canonical `AgentName`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, decision/handling services, or traceback/payload fields. There is no generic failure hierarchy or exception DTO. `graph.py` and `create_app()` remain unwired. The executor and the ExceptionGroup extractor may import the exception.
- `tests/architecture/test_parallel_ingestion_exception_group_boundary.py` — `extract_parallel_ingestion_agent_failures` is the only public production function in `parallel_ingestion_exception_group.py`. There is no public class, Protocol, ABC, registry, factory, or visitor. Input is a `BaseExceptionGroup`; return type is `tuple[ParallelIngestionAgentFailure, ...]`. The module may import `InvalidRequestError` and `ParallelIngestionAgentFailure`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, decision/handling services, the five agents, or the executor. Traversal is recursive over `.exceptions` without `.split()` / `.subgroup()` / `.derive()`, without inspecting exception text or `__cause__`, and without error-code mapping. `graph.py`, the executor, the sanitized-fact classifier, and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_fact_boundary.py` — `ParallelIngestionFailureFact` is the only production DTO class and `classify_parallel_ingestion_agent_failure` is the only public function in `parallel_ingestion_failure_fact.py`. DTO fields are exactly `agent_name` and `error_code`; the DTO is frozen. The module may import stdlib dataclass, `AgentName`, `ApplicationError`, and `ParallelIngestionAgentFailure`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, decision/handling services, the context builder, the action executor, the executor implementation, the ExceptionGroup extractor, or the five concrete agents. There is no Protocol/ABC/registry/factory, no traceback inspection, no exception-message parsing, and no exception-class-name-derived code. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_classification_boundary.py` — `classify_parallel_ingestion_agent_failures` is the only public production function in `parallel_ingestion_failure_classification.py`. There is no public class, Protocol, ABC, registry, or factory. Input is `tuple[ParallelIngestionAgentFailure, ...]`; return type is `tuple[ParallelIngestionFailureFact, ...]`. The module may import `ParallelIngestionAgentFailure`, `ParallelIngestionFailureFact`, and `classify_parallel_ingestion_agent_failure`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `ApplicationError`, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, decision/handling services, the context builder, the action executor, the ExceptionGroup extractor, the executor implementation, or the five concrete agents. There is no ExceptionGroup traversal/rebuilding, no `__cause__` inspection, no second error-code mapping, and no sorting/deduplication/grouping/selection machinery. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_selection_boundary.py` — `ParallelIngestionFailureSelectionPort` is the only public production Protocol in `parallel_ingestion_failure_selection.py`. There is no public function, concrete class, enum, registry, factory, or selector implementation. The only public operation is synchronous `select(self, facts: tuple[ParallelIngestionFailureFact, ...]) -> ParallelIngestionFailureFact`. The module may import typing `Protocol` and `ParallelIngestionFailureFact`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `ApplicationError`, `WorkflowState`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, decision/handling services, the context builder, the action executor, attribution/extraction/classification, the executor implementation, or the five concrete agents. There is no `[0]`/`[-1]` indexing, `min`/`max`/`sorted`, priority tables, or winner semantics. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_attempt_number_boundary.py` — `ParallelIngestionAttemptNumberPort` is the only public production Protocol in `parallel_ingestion_attempt_number.py`. There is no public function, concrete class, enum, registry, factory, or tracker implementation. The only public operation is async `get_attempt_number(self, workflow_id: str) -> int`. The module may import typing `Protocol` only. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `ApplicationError`, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, `FailurePolicyContext`/`FailurePolicyPort`/`FailureAction`, decision/handling services, the context builder, the action executor, attribution/extraction/classification/selection, the executor implementation, or the five concrete agents. There is no increment/reset/set/record write API and no storage backend. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_context_resolution_boundary.py` — `ParallelIngestionFailureContextResolutionService` is the only production class in `parallel_ingestion_failure_context_resolution.py`. Constructor injects exactly `ParallelIngestionFailureSelectionPort` and `ParallelIngestionAttemptNumberPort`. Public operation is keyword-only `async resolve(*, workflow_id: str, phase: WorkflowPhase, facts: tuple[ParallelIngestionFailureFact, ...]) -> FailurePolicyContext`. The module may import `WorkflowPhase`, `FailurePolicyContext`, `ParallelIngestionFailureFact`, the two injected ports, and `build_parallel_ingestion_failure_policy_context`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`, `FailureAction`/`FailurePolicyPort`, decision/handling services, the action executor, attribution/extraction/classification, the executor implementation, workflow step, workflow context, or the five concrete agents. `resolve` selects once, awaits attempt lookup once, and delegates context construction to the published builder without indexing, sorting, try/except fallback, attempt defaulting, or direct `FailurePolicyContext(...)` construction. The service does not import or construct `StrictSingleParallelIngestionFailureSelector`. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_strict_single_failure_selector_boundary.py` — `StrictSingleParallelIngestionFailureSelector` is the only public production class in `parallel_ingestion_strict_single_failure_selector.py`. The only public operation is synchronous `select(self, facts: tuple[ParallelIngestionFailureFact, ...]) -> ParallelIngestionFailureFact`. The class does not inherit `ParallelIngestionFailureSelectionPort`. Allowed imports are `InvalidRequestError` and `ParallelIngestionFailureFact`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, `FailureAction`/`FailurePolicyContext`/`FailurePolicyPort`, decision/handling/action/builder/resolution services, attempt-number port, attribution/extraction/classification, executor, workflow step, the five agents, or graph. Production code does not use `sorted`/`min`/`max`/`.sort`, priority mappings, sets for deduplication, ranking dictionaries, or counters. Exact-one extraction is allowed only after a cardinality guard equivalent to `len(facts) == 1`. Zero and multiple facts fail closed. There is no first/last/agent/error/severity winner, no deduplication, and no aggregation. Multi-failure resolution remains unresolved. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_initial_attempt_number_source_boundary.py` — `InitialParallelIngestionAttemptNumberSource` is the only public production class in `parallel_ingestion_initial_attempt_number_source.py`. The only public operation is async `get_attempt_number(self, workflow_id: str) -> int`. The class does not inherit `ParallelIngestionAttemptNumberPort`. The module has no production imports. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`/`WorkflowPhase`/`WorkflowStatus`, failure facts, the selector, context-resolution service, `FailureAction`/`FailurePolicyContext`/`FailurePolicyPort`, decision/handling services, executor, agents, or graph. Production code returns the literal integer `1` with no arithmetic, dictionaries, sets, counters, increment/reset/set/record methods, persistence, locks, timestamps, or randomness. The source is not a tracker. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_context_preparation_boundary.py` — `ParallelIngestionFailureContextPreparationService` is the only public production class in `parallel_ingestion_failure_context_preparation.py`. Constructor injects exactly `ParallelIngestionFailureContextResolutionService`. The only public operation is keyword-only `async prepare(*, workflow_id: str, phase: WorkflowPhase, failure_group: BaseExceptionGroup) -> FailurePolicyContext`. Allowed imports are `WorkflowPhase`, `FailurePolicyContext`, `extract_parallel_ingestion_agent_failures`, `classify_parallel_ingestion_agent_failures`, and `ParallelIngestionFailureContextResolutionService`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`, `FailureAction`/`FailurePolicyPort`, decision/handling services, action executor, selector, attempt-number port, initial attempt source, executor, workflow step, five agents, or graph. `prepare` extracts once, classifies once, and awaits context resolution once without traversing `.exceptions`, inspecting `__cause__`, constructing `ParallelIngestionFailureFact` or `FailurePolicyContext` directly, selecting via indexing, or hardcoding attempt `1`. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_initial_failure_policy_boundary.py` — `InitialParallelIngestionFailurePolicy` is the only public production class in `parallel_ingestion_initial_failure_policy.py`. The only public operation is async `decide(self, context: FailurePolicyContext) -> FailureAction`. The class does not inherit `FailurePolicyPort`. Allowed imports are `FailureAction` and `FailurePolicyContext`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, `WorkflowState`, decision/handling services, action executor, selector, attempt-number port/source, preparation/resolution services, extractor, classifier, executor, workflow step, five agents, or graph. Production `decide` returns exactly `FailureAction.FAIL` with no `if`/`match` branching, no dictionaries/sets, no `sorted`/`min`/`max`, and no inspection of context fields. It is not a generic policy engine. `graph.py` and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_runtime_handling_boundary.py` — `ParallelIngestionFailureRuntimeHandlingService` is the only public production class in `parallel_ingestion_failure_runtime_handling.py`. Constructor injects exactly `ParallelIngestionFailureContextPreparationService` and `ParallelIngestionFailureHandlingService`. The only public operation is keyword-only `async handle(*, state: WorkflowState, failure_group: BaseExceptionGroup) -> WorkflowState`. Allowed imports are `WorkflowState`, the preparation service, and the handling service. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, selector, attempt-number port/source, initial failure policy, extractor, classifier, context builder, decision service, action executor, `fail_parallel_ingestion`, five agents, executor, workflow step, or graph. There is no Protocol, enum, factory, registry, generic runtime framework, or result wrapper. `handle` awaits preparation exactly once then existing handling exactly once without inspecting exception groups, classifying error codes, selecting facts, resolving attempt numbers, calling `FailurePolicyPort`, branching on `FailureAction`, or constructing a failed `WorkflowState`. It is the outer application composition for Phase 2 failure handling and does not duplicate policy or action ownership. `graph.py` may import and inject this outer service; it must not import preparation, handling, policy, or other lower-level failure internals. `create_app()` remains unwired.
- `tests/architecture/test_parallel_ingestion_context_boundary.py` — `ParallelIngestionWorkflowContextPort` is a non-generic Protocol with exactly two public async operations: `resolve_plan(self, workflow_id) -> ParallelIngestionPlan` and `record_success(self, workflow_id, success) -> None`. The `workflow_id` annotation matches published `WorkflowState.workflow_id`. The application module imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, or ML/LLM libraries. No `Any`/`dict`/`Mapping` payload, callbacks, exception objects, persistence sessions, or graph runtime types. The application module remains Protocol-only. Durable Redis/Postgres/filesystem context classes remain absent. `WorkflowState`, the graph, the executor, `FailurePolicyPort`, and `create_app()` remain unwired to the port.
- `tests/architecture/test_in_memory_parallel_ingestion_context_boundary.py` — infrastructure `InMemoryParallelIngestionWorkflowContext` structurally implements the context port without inheriting it. The module may import stdlib, application errors, and the plan/success DTOs. It imports none of LangGraph/LangChain, FastAPI/Starlette, API, ML, Redis, CachePort, SQLAlchemy/psycopg/Alembic, Qdrant, HTTP clients, n8n, filesystem persistence, ingestion adapters, the five agents, the executor, the workflow step, or `FailurePolicyPort`. Constructor copies `Mapping[str, ParallelIngestionPlan]`. Public operations are `resolve_plan`, `record_success`, and keyword-only `get_success(*, workflow_id: str) -> ParallelIngestionSuccess`. Reads and writes share the existing `asyncio.Lock` and success mapping. `create_app()` and the graph remain unwired.
- `tests/architecture/test_in_memory_forecasting_context_boundary.py` — infrastructure `InMemoryForecastingWorkflowContext` structurally implements `ForecastingWorkflowContextPort` without inheriting it. The module may import stdlib, application errors, `WorkflowState`, `ForecastingPlan`, and `ForecastingSuccess`. It imports none of LangGraph/LangChain, FastAPI/Starlette, API, ML, Redis, CachePort, SQLAlchemy/psycopg/Alembic, Qdrant, HTTP clients, n8n, forecast agents, forecast model ports, `ForecastingExecutionPort`, `forecasting_transition`, `graph.py`, or `asyncio.gather`/`TaskGroup`. Constructor copies `Mapping[str, ForecastingPlan]`. Public operations are keyword-only `resolve_plan(*, state)` and `record_success(*, state, success)`. Writes use `asyncio.Lock`. `WorkflowState` remains seven fields. `create_app()` and the graph remain unwired; the graph still depends only on already-composed `ForecastingWorkflowStep`.
- `tests/architecture/test_parallel_ingestion_workflow_boundary.py` — `ParallelIngestionWorkflowStep` is a non-generic concrete class whose only public operation is `async run(self, state: WorkflowState) -> WorkflowState`. Constructor annotations are exactly `ParallelIngestionWorkflowContextPort` and `ParallelIngestionExecutionPort`. The module imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, Tenacity, the five ingestion agents, `ConcurrentParallelIngestionExecutor`, `FailurePolicyPort`, or `ParallelIngestionFailureDecisionService`. `run` does not construct, replace, or mutate `WorkflowState`. The workflow-step module, executor, context Protocol module, `FailurePolicyPort`, and `create_app()` remain unwired to constructing the step. LangGraph may import the step class for injection only.
- `tests/architecture/test_parallel_ingestion_transition_boundary.py` — `advance_after_parallel_ingestion(state: WorkflowState) -> WorkflowState` is the only public surface of `parallel_ingestion_transition.py`. The module may import stdlib `dataclasses.replace`, application errors, and orchestration state types. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, the five ingestion agents, `ParallelIngestionPlan`/`ParallelIngestionSuccess`/`ParallelIngestionExecutionPort`/`ParallelIngestionWorkflowContextPort`/`ConcurrentParallelIngestionExecutor`/`ParallelIngestionWorkflowStep`, or `FailurePolicyPort`. There is no Protocol, factory, registry, or generic state machine. `WorkflowState` still has no transition methods. The transition module remains LangGraph-free. `graph.py` may import and call the published function from node `parallel_ingestion_success_transition` and must not reimplement phase/status assignment. `create_app()` remains unwired.
- `tests/architecture/test_parallel_ingestion_failure_transition_boundary.py` — `fail_parallel_ingestion(state: WorkflowState) -> WorkflowState` is the only public surface of `parallel_ingestion_failure_transition.py`. The module may import stdlib `dataclasses.replace`, application errors, and orchestration state types. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, the five ingestion agents, `ParallelIngestionPlan`/`ParallelIngestionSuccess`/`ParallelIngestionExecutionPort`/`ParallelIngestionWorkflowContextPort`/`ConcurrentParallelIngestionExecutor`/`ParallelIngestionWorkflowStep`, `FailurePolicyPort`, or `ParallelIngestionFailureDecisionService`. There is no Protocol, factory, registry, generic state machine, exception parameter, or diagnostic construction. `WorkflowState` still has no `fail()` / `mark_failed()` methods. The module remains LangGraph-free. `graph.py` does not import or call `fail_parallel_ingestion`. `FailurePolicyPort` remains unwired. `create_app()` remains unwired.
- `tests/architecture/test_parallel_ingestion_failure_decision_boundary.py` — `ParallelIngestionFailureDecisionService` is the only production class in `parallel_ingestion_failure_decision.py`. Constructor injects exactly `FailurePolicyPort`. Public operation is `async decide(self, context: FailurePolicyContext) -> FailureAction`. The module may import existing `FailureAction`, `FailurePolicyContext`, and `FailurePolicyPort`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, the five ingestion agents, `ParallelIngestionPlan`/`ParallelIngestionSuccess`/`ParallelIngestionExecutionPort`/`ParallelIngestionWorkflowContextPort`/`ConcurrentParallelIngestionExecutor`/`ParallelIngestionWorkflowStep`, `WorkflowState`, `fail_parallel_ingestion`, the success-transition function, or `build_parallel_ingestion_failure_policy_context`. There is no concrete policy construction, exception argument, `FailureAction` branching, retry loop, sleep/backoff, or LangGraph coupling. `graph.py`, `parallel_ingestion_workflow.py`, `fail_parallel_ingestion`, and `failure_policy.py` remain unwired to the service. `create_app()` remains unwired.
- `tests/architecture/test_parallel_ingestion_failure_context_boundary.py` — `build_parallel_ingestion_failure_policy_context` is the only public surface of `parallel_ingestion_failure_context.py`. The module may import `FailurePolicyContext`, `WorkflowPhase`, and `AgentName`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, `FailureAction`/`FailurePolicyPort`, `WorkflowState`, `fail_parallel_ingestion`, `ParallelIngestionFailureDecisionService`, the five ingestion agents, or plan/success/execution/context/executor/step types. There is no public class, no exception/`BaseException` parameter, no `try`, no policy decision, no action execution, and no graph coupling. `graph.py`, `parallel_ingestion_workflow.py`, the decision service, `fail_parallel_ingestion`, `failure_policy.py`, and `state.py` remain unwired to the builder. `create_app()` remains unwired.
- `tests/architecture/test_parallel_ingestion_failure_action_boundary.py` — `execute_parallel_ingestion_failure_action` is the only public surface of `parallel_ingestion_failure_action.py`. The module may import `FailureAction`, `WorkflowState`, `fail_parallel_ingestion`, and `InvalidRequestError`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, `FailurePolicyContext`/`FailurePolicyPort`, `ParallelIngestionFailureDecisionService`, the context builder, the success transition, the five ingestion agents, or plan/success/execution/context/executor/step types. There is no public class, Protocol, or service hierarchy. `FAIL` delegates exactly once to `fail_parallel_ingestion` without duplicating phase/status mutation. `RETRY` and `FALLBACK` reject without retry loops, sleep/backoff, or diagnostic construction. `graph.py`, the decision service, the context builder, `fail_parallel_ingestion`, `failure_policy.py`, and `create_app()` remain unwired.
- `tests/architecture/test_parallel_ingestion_failure_handling_boundary.py` — `ParallelIngestionFailureHandlingService` is the only production class in `parallel_ingestion_failure_handling.py`. Constructor injects exactly `ParallelIngestionFailureDecisionService`. Public operation is keyword-only `async handle(*, state: WorkflowState, context: FailurePolicyContext) -> WorkflowState`. The module may import `WorkflowState`, `FailurePolicyContext`, `ParallelIngestionFailureDecisionService`, and `execute_parallel_ingestion_failure_action`. It imports none of infrastructure/ML/API, LangGraph/LangChain, FastAPI/Starlette, Redis/SQLAlchemy/Qdrant, HTTP clients, n8n, ML/LLM libraries, `FailurePolicyPort`, `fail_parallel_ingestion`, or `build_parallel_ingestion_failure_policy_context`. There is no Protocol, ABC, registry, factory, or generic handler. `handle` awaits `decide(context)` exactly once and forwards the returned action without branching. `graph.py` and `create_app()` remain unwired.

Broader ML/agent import rules remain for later chunks. Chunk 118 locked the first Consumer Load Forecast application↔ML port: `application model port ← future ml adapter`. Chunk 119 added `ConsumerLoadForecastAgent` as `application agent → application model port ← future ml adapter`. The agent contains no numerical forecasting logic. Chunk 120 locked the DAM Price Forecast application↔ML port. Chunk 121 added `DAMPriceForecastAgent` as `application agent → application model port ← future ml adapter`. Chunk 122 added application-owned `ForecastingPlan` as the typed pair of those already-published request DTOs. Chunk 123 added application-owned `ForecastingSuccess` as the typed pair of existing canonical `LoadForecastPoint` and `PriceForecastPoint` tuples. Chunk 124 added application-owned `ForecastingExecutionPort` as the async seam `execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. Chunk 125 added application-owned `ForecastingWorkflowContextPort` as the typed external payload seam `resolve_plan(*, state) -> ForecastingPlan` and `record_success(*, state, success) -> None`. Chunk 126 added application-owned `ForecastingWorkflowStep` as the resolve → execute → record composition over those two ports. Chunk 127 added application-owned `advance_after_forecasting` as the separate pure success transition from `forecasting`/`running` to `risk_and_bid`/`running`. Chunk 129 wires LangGraph node `forecasting_success_transition` so a successful Phase-3 graph run applies `advance_after_forecasting` and ends at `risk_and_bid`/`running`. Both forecasting agents are thin application delegates; neither contains numerical ML logic. The DAM agent performs no currency conversion. The plan, success aggregate, execution port, context port, workflow step, and success transition do not execute either agent themselves. Chunk 150 added application-owned `ParallelForecastingExecutionService` as the first concrete `ForecastingExecutionPort` implementation: it injects the two published forecast agents and runs them concurrently with `asyncio.TaskGroup`. Chunk 152 added `ForecastingAgentFailure` attribution of ordinary branch exceptions at that executor boundary before native TaskGroup aggregation. Chunk 153 added application-owned `extract_forecasting_agent_failures` for nested ExceptionGroup attributed-leaf extraction. Chunk 154 added frozen `ForecastingFailureFact` and one-leaf `classify_forecasting_agent_failure`. Chunk 155 added `classify_forecasting_agent_failures` as tuple-level composition that delegates each already-attributed leaf independently to that one-leaf classifier. Chunk 156 added `ForecastingFailureSelectionPort` as the Phase-3-specific selection contract over already-sanitized `ForecastingFailureFact` tuples, with no winner rule. Chunk 157 added `StrictSingleForecastingFailureSelector` as the structural implementation of that contract for the unambiguous one-fact case only. Chunk 158 added `ForecastingAttemptNumberPort` as the Phase-3-specific read-only attempt-number contract over workflow identity. Chunk 162 added `InitialForecastingAttemptNumberSource` as the structural no-retry implementation that always returns `1`. Chunk 163 added `InitialForecastingFailurePolicy` as the structural no-retry implementation that always returns `FailureAction.FAIL`. Chunk 164 added `ForecastingFailureDecisionService` as the Phase-3-specific delegation of an already-prepared `FailurePolicyContext` to `FailurePolicyPort.decide`. Chunk 165 added `execute_forecasting_failure_action` as the Phase-3-specific application of an already-decided `FailureAction`: `FAIL` delegates to `fail_after_forecasting`, while `RETRY` and `FALLBACK` fail closed. Chunk 166 added `ForecastingFailureHandlingService` as the Phase-3-specific composition of an already-prepared `FailurePolicyContext` through that decision service and action executor. Chunk 159 added `build_forecasting_failure_policy_context` as the Phase-3-specific constructor of existing `FailurePolicyContext` from already-sanitized keyword-only fields, with no selection, attempt lookup, or policy decision. The workflow step exists and can be invoked by LangGraph; the concrete executor remains unwired from LangGraph/`create_app()` and does not own context. Chunk 151 added application-owned `fail_after_forecasting` as the separate pure terminal failure transition from `forecasting`/`running` to `forecasting`/`failed`. It does not accept exceptions, mutate diagnostics, or wire LangGraph. Chunk 130 adds infrastructure `InMemoryForecastingWorkflowContext` as an unwired local/dev structural implementation of `ForecastingWorkflowContextPort`. Concrete ML adapters remain outer implementations. Currency is explicit `CurrencyCode` and is not inferred from history.

## Initial folder tree

```text
.
├── .cursorrules
├── .env.example
├── .gitignore
├── .python-version
├── compose.yaml
├── alembic.ini
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
├── pyproject.toml
├── uv.lock
├── README.md
├── ARCHITECTURE.md
├── CURRENT_STATE.md
├── ROADMAP.md
├── EXPERIMENT_LOG.md
├── PRESENTATION_NOTES.md
├── DECISIONS.md
├── API_CONTRACTS.md
├── DATA_CONTRACTS.md
├── AGENTS.md
├── TESTING_STRATEGY.md
├── src/
│   └── energy_trading/
│       ├── domain/
│       │   ├── models/
│       │   ├── services/
│       │   └── value_objects/
│       ├── application/
│       │   ├── errors.py
│       │   ├── agents/
│       │   │   ├── base.py
│       │   │   ├── consumer_load_forecast.py
│       │   │   ├── dam_price_forecast.py
│       │   │   ├── generation_availability.py
│       │   │   ├── hydro_resources.py
│       │   │   ├── market_monitoring.py
│       │   │   ├── news_intelligence.py
│       │   │   ├── regulatory_intelligence.py
│       │   │   └── weather_and_renewable_forecast.py
│       │   ├── orchestration/
│       │   │   ├── document_extraction_index_execution.py
│       │   │   ├── document_vector_index_entry_preparation.py
│       │   │   ├── document_vector_index_execution.py
│       │   │   ├── document_vector_search_query_preparation.py
│       │   │   ├── failure_policy.py
│       │   │   ├── forecasting_agent_failure.py
│       │   │   ├── forecasting_attempt_number.py
│       │   │   ├── forecasting_exception_group.py
│       │   │   ├── forecasting_executor.py
│       │   │   ├── forecasting_failure_action.py
│       │   │   ├── forecasting_failure_classification.py
│       │   │   ├── forecasting_failure_context.py
│       │   │   ├── forecasting_failure_context_resolution.py
│       │   │   ├── forecasting_failure_fact.py
│       │   │   ├── forecasting_failure_handling.py
│       │   │   ├── forecasting_failure_selection.py
│       │   │   ├── forecasting_strict_single_failure_selector.py
│       │   │   ├── forecasting_failure_transition.py
│       │   │   ├── forecasting_initial_attempt_number_source.py
│       │   │   ├── forecasting_initial_failure_policy.py
│       │   │   ├── graph.py
│       │   │   ├── parallel_ingestion.py
│       │   │   ├── parallel_ingestion_agent_failure.py
│       │   │   ├── parallel_ingestion_attempt_number.py
│       │   │   ├── parallel_ingestion_context.py
│       │   │   ├── parallel_ingestion_exception_group.py
│       │   │   ├── parallel_ingestion_executor.py
│       │   │   ├── parallel_ingestion_failure_action.py
│       │   │   ├── parallel_ingestion_failure_classification.py
│       │   │   ├── parallel_ingestion_failure_context.py
│       │   │   ├── parallel_ingestion_failure_context_preparation.py
│       │   │   ├── parallel_ingestion_failure_context_resolution.py
│       │   │   ├── parallel_ingestion_failure_decision.py
│       │   │   ├── parallel_ingestion_failure_fact.py
│       │   │   ├── parallel_ingestion_failure_handling.py
│       │   │   ├── parallel_ingestion_failure_runtime_handling.py
│       │   │   ├── parallel_ingestion_failure_selection.py
│       │   │   ├── parallel_ingestion_failure_transition.py
│       │   │   ├── parallel_ingestion_initial_attempt_number_source.py
│       │   │   ├── parallel_ingestion_initial_failure_policy.py
│       │   │   ├── parallel_ingestion_strict_single_failure_selector.py
│       │   │   ├── parallel_ingestion_transition.py
│       │   │   ├── parallel_ingestion_workflow.py
│       │   │   ├── regulatory_intelligence_query_execution.py
│       │   │   └── state.py
│       │   ├── ports/
│       │   │   ├── cache.py
│       │   │   ├── consumption_repository.py
│       │   │   ├── consumer_load_forecast_model.py
│       │   │   ├── dam_price_forecast_model.py
│       │   │   ├── dlq.py
│       │   │   ├── document_embedding.py
│       │   │   ├── document_extraction.py
│       │   │   ├── document_query_embedding.py
│       │   │   ├── document_vector_index.py
│       │   │   ├── document_vector_search.py
│       │   │   ├── generation_availability_records.py
│       │   │   ├── hydro_records.py
│       │   │   ├── market_price_records.py
│       │   │   ├── news_events.py
│       │   │   ├── regulatory_constraint_inference.py
│       │   │   ├── structured_ingestion.py
│       │   │   └── weather_records.py
│       │   └── use_cases/
│       ├── ml/
│       │   └── consumer_load/
│       │       ├── previous_day_persistence.py
│       │       ├── previous_day_persistence_backtest.py
│       │       ├── previous_day_persistence_evaluation.py
│       │       └── lag_24h_168h_ols_forecast.py
│       ├── infrastructure/
│       │   ├── adapters/
│       │   │   ├── structured/
│       │   │   │   ├── csv/
│       │   │   │   ├── excel/
│       │   │   │   ├── normalization/
│       │   │   │   ├── time_series/
│       │   │   │   └── schema_mapping/
│       │   │   ├── unstructured/
│       │   │   │   └── pdf_text_extraction.py
│       │   │   └── external_services/
│       │   ├── persistence/
│       │   │   ├── dlq.py
│       │   │   └── postgres/
│       │   │       ├── engine.py
│       │   │       ├── tables.py
│       │   │       └── consumption_repository.py
│       │   ├── cache/
│       │   │   ├── codec.py
│       │   │   ├── redis_cache.py
│       │   │   └── redis_client.py
│       │   ├── orchestration/
│       │   │   ├── forecasting_context.py
│       │   │   └── parallel_ingestion_context.py
│       │   ├── embeddings/
│       │   │   ├── openai_query_embedding.py
│       │   │   └── openai_document_embedding.py
│       │   ├── openai/
│       │   │   └── client.py
│       │   ├── regulatory/
│       │   │   └── openai_constraint_inference.py
│       │   ├── vector_store/
│       │   │   └── qdrant/
│       │   │       ├── client.py
│       │   │       └── document_vector.py
│       │   └── messaging/
│       ├── api/
│       │   ├── app.py
│       │   ├── composition/
│       │   │   ├── regulatory_intelligence.py
│       │   │   └── regulatory_intelligence_runtime.py
│       │   ├── errors.py
│       │   ├── exception_handlers.py
│       │   ├── middleware.py
│       │   ├── routers/
│       │   │   └── health.py
│       │   └── dependencies/
│       └── shared/
│           ├── config/
│           │   ├── settings.py
│           │   ├── database.py
│           │   ├── redis.py
│           │   ├── qdrant.py
│           │   └── openai.py
│           └── observability/
│               ├── correlation.py
│               └── logging.py
├── tests/
│   ├── unit/
│   ├── integration/
│   │   ├── cache/
│   │   │   └── redis/
│   │   ├── infrastructure/
│   │   │   ├── orchestration/
│   │   │   │   └── n8n/
│   │   │   └── vector_store/
│   │   │       └── qdrant/
│   │   └── persistence/
│   │       └── postgres/
│   ├── architecture/
│   └── fixtures/
├── scripts/
└── docs/
```

Python packaging is in place: `pyproject.toml`, `uv.lock`, `.python-version` (CPython 3.12). Domain contracts and value objects are implemented under `src/energy_trading/domain/`. Application structured-ingestion ports are implemented. An application-owned unstructured document extraction boundary (`DocumentExtractionPort`, `DocumentExtractionResult`, `ExtractedDocumentChunk`) is implemented; infrastructure `PdfTextExtractionAdapter` structurally implements that port for local text-layer PDFs only and does not perform OCR or wire `create_app()`. An application-owned document embedding boundary (`DocumentEmbeddingPort`, `DocumentChunkEmbedding`) is implemented; infrastructure `OpenAIDocumentEmbeddingAdapter` structurally implements that port with an injected `AsyncOpenAI` client and explicit model and does not construct the client or wire `create_app()`. An application-owned document vector index-entry preparation service (`DocumentVectorIndexEntryPreparationService`) composes already-normalized chunks through that port into existing `DocumentVectorIndexEntry` values without calling `DocumentVectorIndexPort.index()`. An application-owned document vector index execution service (`DocumentVectorIndexExecutionService`) composes that preparation service with `DocumentVectorIndexPort.index` from already-normalized chunks without embedding or reconstructing entries. An application-owned document extraction-to-index execution service (`DocumentExtractionIndexExecutionService`) awaits `DocumentExtractionPort.extract()` once, awaits index execution only when extracted chunks are non-empty, and returns the original `DocumentExtractionResult` unchanged; it remains unwired from `create_app()`, LangGraph, OpenAI, and Qdrant. An API-owned composition function (`build_pdf_document_extraction_index_execution`) constructs `PdfTextExtractionAdapter` plus that service from a local `Path`, `document_id`, `source_name`, and an already-constructed `DocumentVectorIndexExecutionService` without extracting, indexing, inspecting the filesystem, or wiring `create_app()`. An API-owned settings-loaded runtime (`loaded_pdf_document_extraction_index_runtime`) enters `loaded_document_vector_index_runtime` from the existing `env_file` contract, passes the yielded index execution service plus that local path and identities to the Chunk 102 builder, and yields `DocumentExtractionIndexExecutionService` without extracting, indexing, inspecting the filesystem, constructing provider clients, or wiring `create_app()`. An API-owned one-shot execution function (`execute_loaded_pdf_document_extraction_index`) enters that loaded PDF runtime, awaits `execute()` exactly once, and returns the original `DocumentExtractionResult` without wiring `create_app()`. An application-owned document query-text embedding boundary (`DocumentQueryEmbeddingPort`, `DocumentQueryEmbedding`) is implemented; infrastructure `OpenAIDocumentQueryEmbeddingAdapter` structurally implements that port with an injected `AsyncOpenAI` client and explicit model and does not construct the client or wire `create_app()`. An application-owned document vector-search query preparation service (`DocumentVectorSearchQueryPreparationService`) composes query text plus an explicit limit through that port into existing `DocumentVectorSearchQuery`; it does not search. An application-owned Regulatory Intelligence query execution service (`RegulatoryIntelligenceQueryExecutionService`) composes that preparation with the unchanged `RegulatoryIntelligenceAgent` from query text plus an explicit limit into existing `RegulatoryIntelligenceResult`. An application-owned Regulatory Intelligence workflow step (`RegulatoryIntelligenceWorkflowStep`) structurally satisfies existing `AgentPort` over `RegulatoryIntelligenceWorkflowRequest` → existing `RegulatoryIntelligenceResult` by injecting that query-execution service; it remains unwired from LangGraph. An application-owned Regulatory Intelligence workflow-context Protocol (`RegulatoryIntelligenceWorkflowContextPort`) resolves a typed Chunk 114 request from `WorkflowState` and records the existing `RegulatoryIntelligenceResult` without embedding those values on the snapshot; there is no production context implementation. An application-owned Regulatory Intelligence workflow-node adapter (`RegulatoryIntelligenceWorkflowNodeAdapter`) coordinates that context with the Chunk 114 step as resolve → step `run` → record and returns the original `WorkflowState` unchanged; LangGraph topology does not import or invoke it. An application-owned document vector indexing boundary (`DocumentVectorIndexPort`, `DocumentVectorIndexEntry`) is implemented. An application-owned document vector retrieval boundary (`DocumentVectorSearchPort`, `DocumentVectorSearchQuery`) is implemented. There is no generic `VectorStore`. Document-chunk embedding and query-text embedding remain separate ports. An application-owned agent invocation boundary (`AgentName`, generic `AgentPort[TRequest, TResult]`) is implemented. The five Phase 2 ingestion agents (`WeatherAndRenewableForecastAgent`, `HydroResourcesAgent`, `GenerationAvailabilityAgent`, `NewsIntelligenceAgent`, `MarketMonitoringAgent`) have typed request/result DTOs and application-owned `WeatherRecordSourcePort` / `HydroRecordSourcePort` / `GenerationAvailabilityRecordSourcePort` / `NewsEventSourcePort` / `MarketPriceRecordSourcePort`; there is no weather, hydro, generation, news, or market provider, registry, or factory. A sixth concrete application agent exists (`RegulatoryIntelligenceAgent`) with typed request/result DTOs composing existing `DocumentVectorSearchPort` and application-owned `RegulatoryConstraintInferencePort`; Regulatory graph/API wiring remains absent. A seventh concrete application agent exists (`ConsumerLoadForecastAgent`) over published `ConsumerLoadForecastModelPort`; it reuses `ConsumerLoadForecastModelRequest` and returns `tuple[LoadForecastPoint, ...]` without calculating forecasts. An eighth concrete application agent exists (`DAMPriceForecastAgent`) over published `DAMPriceForecastModelPort`; it reuses `DAMPriceForecastModelRequest` and returns `tuple[PriceForecastPoint, ...]` without calculating prices or converting currencies. There is no production ML adapter and no LangGraph/API wiring of those agents. The agent still expects `DocumentVectorSearchQuery` and does not inject `DocumentQueryEmbeddingPort`. `RegulatoryIntelligenceQueryExecutionService` is the outer application composition over query preparation plus that unchanged agent. API-owned `build_regulatory_intelligence_query_execution` constructs that stack from three injected application ports. Infrastructure `OpenAIDocumentQueryEmbeddingAdapter` can satisfy the query-embedding port. Infrastructure `OpenAIRegulatoryConstraintInferenceAdapter` can satisfy the inference port. The builder does not construct `AsyncOpenAI` or either adapter. OpenAI client/API-key/model runtime composition, `create_app()` invocation, and graph wiring remain outside this chunk. An application-owned framework-neutral workflow snapshot (`WorkflowPhase`, `WorkflowStatus`, `WorkflowState`) is implemented; it remains the graph schema and is not redefined by LangGraph. A minimal LangGraph runtime (`build_workflow_graph(*, parallel_ingestion_step: ParallelIngestionWorkflowStep, parallel_ingestion_failure_runtime_handler: ParallelIngestionFailureRuntimeHandlingService)`, topology `START → workflow_entry → parallel_ingestion` then `ingestion`/`running` → `parallel_ingestion_success_transition` → `END` or `ingestion`/`failed` → `END`) is implemented; the entry node is an async no-op, `parallel_ingestion` delegates to the injected step and catches only `BaseExceptionGroup` for the injected runtime failure handler, and `parallel_ingestion_success_transition` applies `advance_after_parallel_ingestion`. An application-owned framework-neutral failure-policy decision hook (`FailureAction`, `FailurePolicyContext`, `FailurePolicyPort`) is implemented; there is no concrete policy and no retry/fallback execution. Application-owned framework-neutral parallel-ingestion contracts (`ParallelIngestionPlan` → `ParallelIngestionExecutionPort` → `ParallelIngestionSuccess`) compose the five existing typed Phase 2 request and result DTOs. Concrete `ConcurrentParallelIngestionExecutor` structurally implements that port with `asyncio.TaskGroup` and the five application agents; ordinary agent failures are attributed as `ParallelIngestionAgentFailure`; the graph does not import the executor. Application-owned `ParallelIngestionWorkflowContextPort` is the typed, storage-neutral seam for resolving a prepared plan and recording all-five-success output by `WorkflowState.workflow_id`; there is no concrete context implementation. Application-owned `ParallelIngestionWorkflowStep` composes resolve → execute → record and returns the original `WorkflowState` unchanged; LangGraph injects it into `parallel_ingestion` and does not reconstruct the sequence. Application-owned `advance_after_parallel_ingestion` is the successful Phase 2 control-state transition (`ingestion`/`running` → `forecasting`/`running`); LangGraph node `parallel_ingestion_success_transition` delegates to that function and does not reimplement it. Application-owned `fail_parallel_ingestion` is the terminal Phase 2 failure transition (`ingestion`/`running` → `ingestion`/`failed`); diagnostics remain unchanged, and LangGraph does not call it. Application-owned `ParallelIngestionFailureDecisionService` delegates an already-constructed `FailurePolicyContext` to `FailurePolicyPort.decide` exactly once and returns `FailureAction` unchanged; it does not construct context, does not execute the action, and LangGraph does not call it. Application-owned `build_parallel_ingestion_failure_policy_context` constructs that published context from already-sanitized typed facts; it does not inspect exceptions, does not invent an agent identity, and LangGraph does not call it. Application-owned `execute_parallel_ingestion_failure_action` executes an already-decided `FailureAction`: `FAIL` delegates to `fail_parallel_ingestion`, while `RETRY` and `FALLBACK` fail closed as not implemented; LangGraph does not call it. Application-owned `ParallelIngestionFailureHandlingService` composes an already-built `FailurePolicyContext` through that decision service and action executor; it remains LangGraph-free and unwired. Application-owned `extract_parallel_ingestion_agent_failures` extracts already-attributed `ParallelIngestionAgentFailure` leaves from a possibly nested exception group without classifying them; LangGraph does not call it. Application-owned `classify_parallel_ingestion_agent_failure` converts one attributed leaf into frozen `ParallelIngestionFailureFact` (`AgentName` + `error_code`); LangGraph does not call it. Application-owned `classify_parallel_ingestion_agent_failures` classifies an already-extracted attributed-failure tuple by delegating each element to that one-leaf classifier and returns `tuple[ParallelIngestionFailureFact, ...]`; it does not select among failures, and LangGraph does not call it. Application-owned `ParallelIngestionFailureSelectionPort` is the Phase-2-specific selection contract over that sanitized fact tuple; it returns one `ParallelIngestionFailureFact` without first/last/priority winner semantics, and LangGraph does not call it. Application-owned `StrictSingleParallelIngestionFailureSelector` structurally implements that contract for the unambiguous one-fact case only; zero or multiple facts fail closed, simultaneous multi-failure selection remains unresolved, and LangGraph does not call it. Application-owned `ParallelIngestionAttemptNumberPort` is the Phase-2-specific read-only attempt-number source contract over workflow identity; it returns the current 1-based attempt as `int`, has no increment/reset semantics on the port, and LangGraph does not call it. Application-owned `InitialParallelIngestionAttemptNumberSource` structurally implements that contract for the current no-retry runtime by returning exactly `1`; it is not a tracker, and LangGraph does not call it. Application-owned `ParallelIngestionFailureContextResolutionService` composes that selection port, attempt-number port, and the published context builder into one `FailurePolicyContext`; the strict selector and initial attempt source exist but are not auto-wired, the service does not decide or execute policy, and LangGraph does not call it. There is no business-phase routing, checkpointer/store, Phase 3 execution, or `create_app()` graph wiring. An infrastructure-only Qdrant HTTP client foundation (`QdrantSettings`, lazy `create_qdrant_client()` returning `AsyncQdrantClient`) is implemented. Concrete adapters `QdrantDocumentVectorIndex` and `QdrantDocumentVectorSearch` structurally implement the already-published index/search ports. Production adapters still do not create collections or select a distance metric. There is no `create_app()` Qdrant wiring. An optional Compose `qdrant` profile runs `qdrant/qdrant:v1.19.1` on 127.0.0.1 REST port 6333 only, with required API-key authentication, telemetry disabled, and named volume `qdrant-data`. An optional Compose `n8n` profile runs `n8nio/n8n:2.37.10` on 127.0.0.1 HTTP port 5678 only, with a required deployment encryption key, diagnostics/version/templates/personalization disabled, and named volume `n8n-data`. n8n is outer acquisition/scheduling infrastructure: it does not bypass the ACL, does not store platform energy data, has no workflows yet, and is not wired into `create_app()`. Deterministic schema field resolution lives under `src/energy_trading/infrastructure/adapters/structured/schema_mapping/`. Concrete structured adapters are `ConsumptionCsvAdapter` and `ConsumptionExcelAdapter`. Shared Consumption field-profile/MW-safety policy lives in `consumption_mapping.py` beside those adapters. Explicit Consumption MW/kW and IANA timezone normalization lives under `structured/normalization/`. Consumption duplicate-timestamp policy, optional interval-grid alignment, and internal compact gap reporting live under `structured/time_series/`. Interim filesystem-backed DLQ metadata persistence lives under `infrastructure/persistence/`. Async PostgreSQL/TimescaleDB engine and session factories live under `infrastructure/persistence/postgres/`. Typed `DatabaseSettings` live under `shared/config/database.py` and are loaded separately from process-health `AppSettings`. Typed `RedisSettings` live under `shared/config/redis.py` and are loaded separately from process health. Typed `QdrantSettings` live under `shared/config/qdrant.py` and are loaded separately from process health. Alembic owns a bootstrap migration plus Consumption `energy_trading.consumption_observations` (Timescale hypertable on `timestamp`). Application-owned `ConsumptionRepositoryPort` is implemented by unwired `PostgresConsumptionRepository`. An optional Compose `postgres` profile runs `timescale/timescaledb:2.29.2-pg17` on 127.0.0.1 only. Application-owned `CachePort[TValue]` is an async, generic, TTL-bound cache Protocol. Infrastructure `RedisCache[TValue]` structurally implements that port using redis-py `redis.asyncio.Redis`, an injected infrastructure-local `CacheCodec[TValue]`, and SHA-256 backend keys. Construction is lazy and unwired: no global client and no `create_app()` Redis lifecycle. An optional Compose `redis` profile runs `redis:8.2.9-alpine` on 127.0.0.1 only, with password authentication and persistence disabled. Infrastructure `create_qdrant_client()` lazily returns `qdrant_client.AsyncQdrantClient` from typed `QdrantSettings` without an eager command, collection, or `create_app()` lifecycle. No other canonical tables or repositories exist. Empty architectural directories still use `.gitkeep`.

## Anti-Corruption Layer

**Mandatory.** External data must NEVER reach internal application agents, ML models, or domain services directly.

All external inputs pass through infrastructure adapters. That includes APIs, CSV, Excel, PDFs, HTML, scraped data, renamed columns, Armenian headers, inconsistent units, and malformed timestamps.

The application-facing structured ingestion boundary is:

```text
RAW EXTERNAL WORLD
        ↓
Infrastructure structured adapter
        ↓
canonical normalization boundary
        ↓
StructuredIngestionResult[T]
        ↓
Application / agents / ML
```

Raw payloads do not cross into application. The application never receives CSV rows, Excel rows, pandas DataFrames, arbitrary dictionaries, API JSON, vendor schemas, HTML, raw bytes, or source-specific column names. It receives only canonical domain models, canonical `AdapterDiagnostic` values, and canonical `DLQRecord` metadata (`payload_reference` only).

The application owns `StructuredIngestionPort[TRecord]`. Infrastructure adapters implement that protocol structurally. Concrete implementations are Consumption CSV and Consumption Excel (`.xlsx` only). There is **no** REST adapter yet.

Implemented structured paths:

```text
CSV Consumption Source
  → ConsumptionCsvAdapter
  → DeterministicFieldResolver
  → schema safety
  → explicit unit normalization
  → explicit timezone normalization
  → ConsumptionRecord validation
  → duplicate timestamp validation
  → optional interval-grid alignment
  → internal missing-interval detection and compact gap reporting
  → StructuredIngestionResult[ConsumptionRecord]
  → application

XLSX Consumption Source
  → ConsumptionExcelAdapter
  → worksheet acquisition
  → DeterministicFieldResolver
  → schema safety
  → explicit unit normalization
  → explicit timezone normalization
  → ConsumptionRecord validation
  → duplicate timestamp validation
  → optional interval-grid alignment
  → internal missing-interval detection and compact gap reporting
  → StructuredIngestionResult[ConsumptionRecord]
  → application
```

CSV and Excel acquisition remain infrastructure-only. Paths, worksheet names, `source_power_unit`, `source_timezone`, and `interval_grid` are constructor-injected and never appear on `ingest()`. Both adapters produce `StructuredIngestionResult[ConsumptionRecord]`. Blocking filesystem and library work stays behind async `asyncio.to_thread`. Excel loading uses openpyxl in `read_only=True` and `data_only=True` mode; formulas are not calculated. Raw workbook objects, cells, headers, and filesystem paths do not cross into application. Partial success is supported. Neither adapter infers units, timezones, or interval cadence.

Consumption duplicate identity is `(consumer_id, canonical UTC timestamp)`. Every member of a duplicate group fails closed; there is no first-wins, last-wins, or aggregation policy. Interval-grid alignment and missing-interval detection run only when an explicit infrastructure `IntervalGrid` is configured (positive `timedelta` plus timezone-aware anchor, normalized to UTC internally). The default `interval_grid` is `None`: duplicates are still detected, but cadence is not checked and no gaps are inferred. Off-grid rows fail individually. Source order of surviving records is preserved; out-of-order aligned timestamps are neither sorted nor rejected.

Gap detection is per `consumer_id` and only between that consumer's earliest and latest surviving observations. A compact contiguous range (`missing_count`, first/last missing timestamp) is kept infrastructure-local; missing timestamps are not expanded one-by-one. Surviving observed records remain valid. A missing interval has no source row, so it produces a sanitized `AdapterDiagnostic` (`consumption_missing_interval_gap`) and **no** fabricated DLQ record. Leading/trailing delivery-window completeness is not inferred. No Armenian DAM interval is assumed. Duplicate and gap detection are per `ingest()` batch only. Interpolation and synthetic fill are not implemented. Adapters still do not persist DLQ metadata themselves.

Canonical Consumption output remains MW. `PowerUnit.MW` is the default source unit; `PowerUnit.KW` may convert kW→MW only when explicitly configured. `Consumption_MW` maps to canonical `value_mw` under the MW profile; `Consumption_kW` maps under the kW profile. Energy-like headers (`Consumption_MWh`, `Consumption_kWh`, `Consumption_MW_h`) fail regardless of `PowerUnit`. Header/config mismatches such as `PowerUnit.KW` with `value_mw` fail closed. No MW↔MWh conversion and no interval-length assumption.

Source timezone may be configured with an IANA name (`UTC`, `Europe/Berlin`, `Asia/Yerevan`). No timezone is inferred or defaulted (including no default `Asia/Yerevan`). Aware source timestamps retain their represented instant and are normalized to UTC. Naive timestamps require an explicit source timezone. DST-ambiguous and nonexistent local clocks fail closed. Unix epoch numbers and Excel serial dates are not timestamps.

Deterministic schema field resolution is implemented inside the infrastructure ACL (`DeterministicFieldResolver`). It interprets raw headers only. Raw external field names do not cross into application, domain, `StructuredIngestionPort`, or `DeadLetterQueuePort`. There is no application-layer schema-mapping port.

Field-resolution flow:

```text
raw header
  → Unicode normalization
  → exact aliases
  → deterministic fuzzy matching
  → confidence / ambiguity result
  → later adapter validation / normalization
```

An optional infrastructure-local semantic/LLM fallback remains deferred. No provider SDK is installed. Leading/trailing coverage-window completeness and time-series repair are not implemented.

Partial success is first-class: a batch may contain canonical records together with diagnostics and DLQ references. Complete normalization failure (empty records plus DLQ references) and a valid empty source (all collections empty) are also valid results; they must not crash the workflow by themselves.

DLQ persistence is abstracted behind application-owned `DeadLetterQueuePort`. The port still accepts one canonical `DLQRecord` per `enqueue()`; filesystem paths and raw payloads are not part of that signature. An interim local filesystem implementation (`FilesystemDeadLetterQueue`) lives in infrastructure and persists canonical `DLQRecord` metadata only. `payload_reference` is stored as an opaque string and is never dereferenced. Storage filenames are derived from a SHA-256 digest of `record_id`, not from the raw identifier. Identical retries are idempotent; the same `record_id` with different canonical metadata fails closed as `ConflictError`. The adapter is not wired into ingestion adapters, `create_app()`, or any orchestration runtime. PostgreSQL/TimescaleDB remains the planned system of record (ADR-004); Chunk 13 added engine/session factories and a schema/extension bootstrap only. This filesystem adapter does not replace that decision, and there is no PostgreSQL DLQ implementation yet. DLQ replay is not implemented.

Dependency direction:

```text
Application
  └── StructuredIngestionPort
          ↑ implemented by
Infrastructure Adapter
```

Infrastructure may import application ports. Application must not import infrastructure adapters.

## Canonical data contracts

Canonical contracts are implemented as frozen Pydantic `CanonicalModel` types in `src/energy_trading/domain`. They are the only payloads agents, ML, and use cases may exchange. See `DATA_CONTRACTS.md`.

Implemented contracts: `ConsumptionRecord`, `WeatherRecord`, `HydroRecord`, `GenerationAvailabilityRecord`, `MarketPriceRecord`, `NewsEvent`, `RegulatoryConstraint`, `LoadForecastPoint`, `PriceForecastPoint`, `RiskAssessment`, `MarketBid`, `MarketClearingResult`, `SettlementResult`, `AdapterDiagnostic`, `DLQRecord`.

Internal canonical semantics (independent of external source representation):

- **Power** is MW. **Energy** is MWh. The two are not automatically equated; DAM interval length remains unverified.
- **Timestamps** (`UtcDateTime`) must be timezone-aware on input and are normalized to **UTC**. Naive datetimes are rejected. Consumption adapters may attach an explicit IANA source timezone to naive clocks; they never infer a zone. The domain does not guess.
- **Money and energy prices** use `Decimal` (`MoneyAmount`, `EnergyPrice`) with an explicit ISO-style three-letter `CurrencyCode`. AMD is a valid code, not a hardcoded market assumption. `float` is rejected for monetary amounts.
- **DLQ:** `DLQRecord` carries `payload_reference` only. Raw external payloads must not enter the canonical envelope.

Unknown fields are forbidden. Models are immutable. `NaN` / infinities are rejected.

## Structured ingestion conceptual flow

```
External Source
  → Source Adapter
  → Schema Detection / Semantic Mapping
  → Validation
  → Unit Normalization
  → Timezone Normalization
  → Time-Series Cleaning
  → Canonical Model
  → StructuredIngestionResult[T]   (application port)
  → Application / Agent / ML layer
```

The application-facing port and immutable result envelope are implemented. Deterministic schema field resolution is implemented inside infrastructure. Concrete structured adapters are `ConsumptionCsvAdapter` (UTF-8 CSV) and `ConsumptionExcelAdapter` (modern `.xlsx` via openpyxl). Concrete unstructured text-layer extraction is `PdfTextExtractionAdapter` (local `.pdf` via `pypdf`; no OCR). Explicit Consumption MW/kW power normalization, explicit IANA source-timezone normalization, fail-closed duplicate timestamp detection, optional interval-grid alignment, and internal compact gap reporting are implemented in infrastructure. They do not construct records for other domains, infer units, timezones, or DAM intervals, calculate Excel formulas, invent leading/trailing coverage, sort output, interpolate missing slots, or persist DLQ entries. REST adapters, semantic/LLM mapping, gap repair, and adapter runtimes for other sources are **not** implemented. Failures that cannot safely be normalized are represented as `DLQRecord` metadata on the result rather than crashing the workflow. File acquisition failures are `DependencyUnavailableError`. Missing intervals have no source row and therefore do not fabricate DLQ records. Canonical DLQ metadata may later be passed to `DeadLetterQueuePort`; a filesystem metadata adapter exists but is not invoked by these source adapters.

Future n8n acquisition, when added, remains outside this application-facing path:

```
external source
  → future n8n acquisition workflow
  → infrastructure acquisition boundary
  → schema interpretation
  → validation
  → deterministic normalization
  → canonical/application DTO
  → application use case
```

n8n is an outer acquisition / scheduling mechanism. It must not write vendor/raw payloads directly into domain, application DTOs, Timescale canonical tables, or Qdrant application-facing payloads. Chunk 25 adds only the local n8n service foundation; no workflow, callback, or ACL handoff is implemented.

## Unstructured / RAG conceptual flow

```
PDF / Document
  → PdfTextExtractionAdapter (text-layer PDFs only; OCR still future)
  → DocumentExtractionPort
  → ExtractedDocumentChunk
  → DocumentEmbeddingPort
  → DocumentChunkEmbedding
  → DocumentVectorIndexEntry
  → DocumentVectorIndexPort
  → Qdrant HTTP client foundation
  → optional Compose Qdrant service (loopback REST, API key, no production collection bootstrap)
  → QdrantDocumentVectorIndex / QdrantDocumentVectorSearch
  → DocumentVectorSearchPort
  → ranked ExtractedDocumentChunk
  → future regulatory interpretation
  → RegulatoryConstraint
```

The application owns extraction, document-chunk embedding, query-text embedding, vector indexing, and vector retrieval abstractions. Concrete extraction/OCR, embedding, and vector-database implementations remain outer-layer concerns. Embedding generation is not a Qdrant responsibility. Document-chunk embedding and query-text embedding are separate application use cases; there is no generic `EmbeddingPort`. Indexing input pairs a normalized `ExtractedDocumentChunk` with its matching `DocumentChunkEmbedding`. Logical identity is `(document_id, chunk_id)`. Exact retries of the same application entry are idempotent. The same identity with different chunk or embedding content fails closed; there is no overwrite or reindex replacement yet. Indexing does not expose Qdrant collection, point, payload, or distance types.

Document-chunk embedding:

```
ExtractedDocumentChunk
  → DocumentEmbeddingPort
  → DocumentChunkEmbedding
```

Document vector index-entry preparation:

```
tuple[ExtractedDocumentChunk, ...]
  → DocumentVectorIndexEntryPreparationService
  → DocumentEmbeddingPort.embed
  → identity-safe DocumentVectorIndexEntry pairing
```

The preparation service does not call `DocumentVectorIndexPort.index()`.

Document vector index execution:

```
tuple[ExtractedDocumentChunk, ...]
  → DocumentVectorIndexExecutionService
  → DocumentVectorIndexEntryPreparationService.prepare
  → DocumentVectorIndexPort.index
```

The execution service does not embed, reconstruct entries, or call a concrete vector database.

Query-text embedding:

```
normalized query text
  → DocumentQueryEmbeddingPort
  → DocumentQueryEmbedding
  → DocumentVectorSearchQueryPreparationService
  → DocumentVectorSearchQuery
```

Infrastructure OpenAI query embedding (SDK types terminate here; application remains OpenAI-independent):

```
query text
  → OpenAI embeddings API (`AsyncOpenAI.embeddings.create`, encoding_format="float")
  → OpenAIDocumentQueryEmbeddingAdapter
  → DocumentQueryEmbedding
```

The adapter receives an already-constructed `AsyncOpenAI` client and an explicit model string. It does not load API keys, construct the client, or become the Chunk 67 composition root. Chunk 70 added the separate typed settings and lazy factory that can construct that client; neither adapter calls it.

Infrastructure OpenAI regulatory constraint inference (SDK types terminate here; application remains OpenAI-independent):

```
tuple[ExtractedDocumentChunk, ...]
  → OpenAI Responses structured output (`AsyncOpenAI.responses.parse`)
  → OpenAIRegulatoryConstraintInferenceAdapter
  → evidence-reference check against supplied chunk_id values
  → tuple[RegulatoryConstraint, ...]
```

The inference adapter receives an already-constructed `AsyncOpenAI` client and an explicit model string. It converts provider structured output inside infrastructure. Evidence references are checked locally against the supplied normalized chunks. It does not load API keys, construct the client, hardcode Armenian DAM rules, or become the Chunk 67 composition root. Empty `chunks` returns `()` without a provider call. Chunk 70 added the separate typed settings and lazy factory that can construct that client; neither adapter calls it.

Application query execution composition (provider-neutral; graph/`create_app()` still unwired):

```
query text + limit
  → DocumentVectorSearchQueryPreparationService
  → RegulatoryIntelligenceRequest
  → RegulatoryIntelligenceAgent
  → retrieval
  → inference
  → RegulatoryIntelligenceResult
```

Outer composition root (depends inward; application does not import it):

```
three application port implementations
  → build_regulatory_intelligence_query_execution
  → RegulatoryIntelligenceQueryExecutionService
```

Provider-aware outer composition (API composition only; clients already created):

```
injected OpenAI client
  → query embedding adapter

injected Qdrant client/config
  → vector search adapter

injected OpenAI client
  → regulatory inference adapter

  → existing provider-neutral Regulatory builder
  → RegulatoryIntelligenceQueryExecutionService
```

The provider-SDK exception is narrow and intentional: only the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`) and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`) may import OpenAI/Qdrant client types and the published concrete adapters. HTTP routes and `create_app()` remain provider-SDK-free. Application remains infrastructure-free.

The agent remains typed around an already-built `DocumentVectorSearchQuery`:

```
DocumentVectorSearchQuery
  → RegulatoryIntelligenceAgent
  → DocumentVectorSearchPort
```

Retrieval is application-owned. `DocumentVectorSearchPort.search()` consumes an already-embedded numeric query (`DocumentVectorSearchQuery.vector`) plus a positive result `limit`. It does not convert query text into a vector; that conversion is owned by `DocumentQueryEmbeddingPort` plus `DocumentVectorSearchQueryPreparationService`, not by search and not by `DocumentEmbeddingPort`. Returned `ExtractedDocumentChunk` values are ordered most relevant to least relevant; backend similarity/distance scores do not cross the port. Zero matches are a valid empty tuple. Logical identities are unique within one response. There is no generic `VectorStore`. Indexing and retrieval remain separate ports. `DocumentChunkEmbedding`, `DocumentQueryEmbedding`, `DocumentVectorIndexEntry`, and `DocumentVectorSearchQuery` are application orchestration DTOs: they are not domain contracts and not a `RegulatoryConstraint`.

Chunk 12 implements the application-owned extraction boundary. `DocumentExtractionPort.extract()` accepts no document bytes, path, URL, or provider payload. The application may receive immutable `ExtractedDocumentChunk` values, canonical `AdapterDiagnostic` values, and canonical `DLQRecord` metadata (`payload_reference` only). Document bytes, vendor OCR schemas, bounding boxes, parser objects, and raw chunk dictionaries stay inside infrastructure adapters. Extracted text is **not** a `RegulatoryConstraint`.

Chunk 100 adds the first concrete infrastructure implementation: `PdfTextExtractionAdapter` in `infrastructure/adapters/unstructured/pdf_text_extraction.py`. It structurally satisfies `DocumentExtractionPort` without subclassing it. Constructor injection owns the local `.pdf` `Path`, opaque `document_id`, and `source_name`. Public `extract()` offloads blocking `pypdf` work through `asyncio.to_thread`. Chunking is deterministic and page-based: one `ExtractedDocumentChunk` per non-empty normalized page; `chunk_id` is `<document_id>:page:<page_number>`; `ordinal` is zero-based among emitted chunks; `page_number` is one-based physical PDF page. Blank pages are skipped. A readable PDF with no extractable text returns empty chunks plus a sanitized `pdf_no_extractable_text` diagnostic and no DLQ. Invalid/corrupt/non-PDF bytes return empty chunks, a sanitized `pdf_invalid` diagnostic, and opaque `pdf://{source_name}/source` DLQ metadata. Missing/unreadable files raise sanitized `DependencyUnavailableError`. Page `extract_text` parser failures fail closed at document level. Paths, raw bytes, parser exceptions, and OCR never cross the application boundary. The adapter remains unwired from `create_app()`, Regulatory runtime, document-index runtime, LangGraph, OpenAI, and Qdrant.

Chunk 101 adds the application-owned extraction-to-index execution composition. `DocumentExtractionIndexExecutionService` injects exactly `DocumentExtractionPort` and `DocumentVectorIndexExecutionService`. Public `async execute()` accepts no runtime source, path, or bytes. It awaits `extract()` exactly once, then awaits `DocumentVectorIndexExecutionService.execute(chunks=result.chunks)` only when `result.chunks` is non-empty, and returns the original `DocumentExtractionResult` object unchanged. Empty extraction does not invoke indexing. Extraction and indexing exceptions propagate unchanged. The service does not reconstruct chunks, diagnostics, DLQ records, or the result envelope, and it synthesizes no diagnostics. The application service itself remains unwired from `create_app()`, FastAPI routes, production lifespan, Regulatory runtime, document-index runtime composition, LangGraph, OpenAI, and Qdrant. This is not automatic corpus ingestion.

Chunk 102 adds the API-owned PDF extraction-to-index composition root. `build_pdf_document_extraction_index_execution` is a synchronous keyword-only function in `api/composition`. It receives a local `Path`, opaque `document_id`, `source_name`, and an already-constructed `DocumentVectorIndexExecutionService`. It constructs exactly one `PdfTextExtractionAdapter` with those path/identity arguments, constructs exactly one `DocumentExtractionIndexExecutionService`, injects the new adapter plus the supplied index execution service, and returns that application service. The supplied index execution service identity is preserved. Construction does not call `.extract()` or `.execute()`, inspect file existence, open the PDF, load settings, or construct OpenAI/Qdrant clients. Construction therefore succeeds even when the supplied PDF path does not exist. Application does not import this builder. Infrastructure does not import API composition. `create_app()`, production lifespan, document-index HTTP, Regulatory runtime, document-index runtime lifecycle, and LangGraph remain unwired. OCR, URL/file-upload/directory acquisition, automatic/startup/background corpus ingestion, and Pricing & Sales remain deferred. This is not operational corpus ingestion.

Chunk 103 adds the settings-loaded PDF extraction-to-index runtime composition. `loaded_pdf_document_extraction_index_runtime` is a keyword-only async context manager in `api/composition`. It reuses the existing `env_file: str | Path | None = ".env"` contract from `loaded_document_vector_index_runtime` and also receives a local `Path`, opaque `document_id`, and `source_name`. It enters `loaded_document_vector_index_runtime(env_file=env_file)` exactly once, passes the exact yielded `DocumentVectorIndexExecutionService` plus those path/identity arguments to `build_pdf_document_extraction_index_execution` exactly once, and yields that `DocumentExtractionIndexExecutionService` unchanged. Provider-client lifetime remains owned by the existing document-index loaded/managed chain. The context manager does not call `.extract()` or `.execute()`, inspect file existence, open the PDF, construct OpenAI/Qdrant clients, load settings itself, or register cleanup. Application does not import this runtime. Infrastructure does not import API composition. `create_app()`, production lifespan, document-index HTTP, Regulatory runtime, and LangGraph remain unwired. OCR, URL/file-upload/directory acquisition, automatic/startup/background corpus ingestion, and Pricing & Sales remain deferred. This is not operational corpus ingestion.

Chunk 104 adds the explicit one-shot loaded PDF extraction-to-index execution seam. `execute_loaded_pdf_document_extraction_index` is a keyword-only async function in `api/composition`. It reuses the existing `env_file: str | Path | None = ".env"` contract from Chunk 103 and also receives a local `Path`, opaque `document_id`, and `source_name`. It enters `loaded_pdf_document_extraction_index_runtime(...)` exactly once, awaits `service.execute()` exactly once, and returns the original `DocumentExtractionResult` object unchanged. Runtime-entry failures and execution failures propagate unchanged; inner runtime teardown still occurs after a failed `execute()`. The function does not call `.extract()`, nested index execution, PDF adapters, embedding/index ports, or provider clients, and it does not reconstruct results or add diagnostics. Application does not import this function. Infrastructure does not import API composition. `create_app()`, production lifespan, HTTP routers, startup/background/scheduler, Regulatory runtime, and LangGraph remain unwired. When an explicit caller invokes it, this is a complete local text-layer PDF → extraction → embedding → vector-index execution path. It is not automatic corpus ingestion. OCR, URL/file-upload/directory acquisition, automatic/startup/background corpus ingestion, and Pricing & Sales remain deferred.

Chunk 19 implements the application-owned document-chunk embedding boundary. `DocumentEmbeddingPort.embed()` accepts only already-normalized `ExtractedDocumentChunk` values and returns `DocumentChunkEmbedding` values (opaque `document_id` / `chunk_id` plus a finite float vector).

Chunk 64 implements the application-owned query-text embedding boundary. `DocumentQueryEmbeddingPort.embed_query()` accepts only `query_text: str` and returns `DocumentQueryEmbedding` (a finite float vector). It does not search, index, know Qdrant, or wire Regulatory Intelligence. Application remains OpenAI-independent.

Chunk 68 implements the first concrete infrastructure adapter behind that port. `OpenAIDocumentQueryEmbeddingAdapter` injects `AsyncOpenAI` and an explicit model, calls `embeddings.create(..., encoding_format="float")` exactly once for a valid query, and converts the provider vector into `DocumentQueryEmbedding`. OpenAI SDK types and exceptions terminate in infrastructure as sanitized `InvalidRequestError` / `DependencyUnavailableError`. It does not construct the client, load `OPENAI_API_KEY`, select a default model, or wire `create_app()` / LangGraph / the Chunk 67 builder.

Chunk 83 implements the first concrete infrastructure adapter behind `DocumentEmbeddingPort`. `OpenAIDocumentEmbeddingAdapter` injects `AsyncOpenAI` and an explicit model, calls `embeddings.create(..., encoding_format="float")` for a non-empty tuple of already-normalized `ExtractedDocumentChunk` values, preserves input order and canonical `document_id` / `chunk_id` identity, and converts provider vectors into `DocumentChunkEmbedding`. Empty input returns `()` without a provider call. Cardinality mismatches, invalid vectors, and inconsistent dimensions fail closed as sanitized `DependencyUnavailableError`. It does not construct the client, load settings, parse documents, or wire `create_app()` / Regulatory runtime composition / LangGraph / extraction / Qdrant indexing.

Chunk 84 implements the application-owned document vector index-entry preparation composition. `DocumentVectorIndexEntryPreparationService.prepare(*, chunks)` awaits `DocumentEmbeddingPort.embed` exactly once, preserves input order and canonical `(document_id, chunk_id)` identity, and returns existing `DocumentVectorIndexEntry` values. Empty input returns `()`. Count or identity mismatch fails closed as sanitized `DependencyUnavailableError`. It does not call `DocumentVectorIndexPort.index()`, import OpenAI or Qdrant, or wire `create_app()` / Regulatory runtime / LangGraph / extraction.

Chunk 85 implements the application-owned document vector index execution composition. `DocumentVectorIndexExecutionService.execute(*, chunks)` awaits `DocumentVectorIndexEntryPreparationService.prepare` exactly once, then awaits `DocumentVectorIndexPort.index` exactly once with the exact prepared entries, and returns `None`. Empty input prepares then indexes `()`. It does not call `embed(...)`, construct `DocumentVectorIndexEntry`, import OpenAI or Qdrant, or wire `create_app()` / Regulatory runtime / LangGraph / extraction.

Chunk 86 implements the API-owned provider-neutral document vector index composition root. `build_document_vector_index_execution` is a synchronous keyword-only function that accepts already-constructed `DocumentEmbeddingPort` and `DocumentVectorIndexPort` implementations and returns `DocumentVectorIndexExecutionService`. It constructs `DocumentVectorIndexEntryPreparationService` and `DocumentVectorIndexExecutionService` without calling `.prepare`, `.execute`, `.embed`, or `.index`. Application does not import this builder. `create_app()` does not invoke it. It does not import OpenAI, Qdrant, settings, or client factories.

Chunk 87 implements the provider-aware document vector index object-composition seam. `build_document_vector_index_provider_runtime` is a synchronous keyword-only function in `api/composition`. It receives already-created `AsyncOpenAI` and `AsyncQdrantClient` instances, existing `QdrantDocumentVectorConfig`, and an explicit `document_embedding_model` string. It constructs `OpenAIDocumentEmbeddingAdapter` and `QdrantDocumentVectorIndex`, then calls `build_document_vector_index_execution` exactly once and returns that `DocumentVectorIndexExecutionService`. Construction performs no provider I/O, settings/env loading, client-factory calls, collection creation, embedding, indexing, or client close. Application does not import this builder. It remains offline, synchronous, and inert, and unwired from `create_app()`, Regulatory runtime lifecycle, LangGraph, and document extraction. Chunk 89 added configured settings mapping above this builder. Chunk 90 owns client lifetime above Chunk 89. Document acquisition, PDF/OCR, and actual corpus indexing remain deferred.

Chunk 88 implements typed document vector index runtime settings. `DocumentVectorIndexRuntimeSettings` lives in `shared/config` with exactly three required fields: `document_embedding_model`, `qdrant_collection_name`, and strictly positive `qdrant_vector_size`. The environment prefix is `ENERGY_DOCUMENT_INDEX_*`, separate from `ENERGY_OPENAI_*`, generic `QDRANT_*` connection settings, and `ENERGY_REGULATORY_*`. The module is SDK-free and constructs no clients, adapters, or `QdrantDocumentVectorConfig`. `load_document_vector_index_runtime_settings(*, env_file=...)` is uncached and isolated from `AppSettings`. `create_app()` and the Chunk 87 builder do not load these settings. Chunk 89 and Chunk 90 receive an already-constructed instance and do not call this loader. Chunk 91 loads it through the published loader. Query-embedding and constraint-inference fields are not part of this object. `RegulatoryIntelligenceRuntimeSettings` remains unchanged.

Chunk 89 implements the configured document vector index object-composition seam. `build_document_vector_index_configured_runtime` is a synchronous keyword-only function in `api/composition`. It receives already-created `AsyncOpenAI` and `AsyncQdrantClient` instances plus already-constructed `DocumentVectorIndexRuntimeSettings`. It constructs exactly one `QdrantDocumentVectorConfig(collection_name=settings.qdrant_collection_name, vector_size=settings.qdrant_vector_size)`, then calls `build_document_vector_index_provider_runtime` exactly once with those clients, that config, and `settings.document_embedding_model`, and returns that `DocumentVectorIndexExecutionService`. It does not load environment values, construct clients, construct provider adapters, or call Chunk 86 directly. It remains offline, synchronous, and inert, and unwired from `create_app()`, FastAPI lifespan, LangGraph, and document extraction. It does not execute indexing, own clients, or load settings. Chunk 90 owns client lifetime separately from this adaptation seam. Chunk 91 loads settings above Chunk 90. Document acquisition, PDF/OCR, actual corpus indexing, collection-management strategy, and Regulatory contract-phase integration remain deferred.

Chunk 90 implements the managed document vector index resource-lifetime seam. `managed_document_vector_index_runtime` is a keyword-only async context manager in `api/composition`. It receives already-loaded `OpenAISettings`, `QdrantSettings`, `DocumentVectorIndexRuntimeSettings`, and `QdrantDocumentVectorDistanceSettings`. It constructs clients through existing `create_openai_client` / `create_qdrant_client`, registers each client's async `close()` on `AsyncExitStack` immediately after creation, awaits Chunk 110 `ensure_configured_document_vector_index_collection_ready` once with that same managed Qdrant client plus the injected runtime and distance settings, then delegates once to `build_document_vector_index_configured_runtime`, yields that `DocumentVectorIndexExecutionService` unchanged, and tears clients down in LIFO order (Qdrant, then OpenAI). Collection-ensure failure propagates unchanged, yields no service, skips the configured builder, and still closes both already-created clients. Partial construction and consumer exceptions still close already-created clients. Cleanup exceptions are not suppressed. The manager does not load environment values, import OpenAI/Qdrant SDK types, construct adapters, duplicate create/verify/mapping, or construct a second Qdrant client. Chunk 91 loads settings above this seam.

```text
already-loaded typed settings
        ↓
managed document vector index runtime
        ↓
OpenAI/Qdrant client factories
        ↓
Chunk 110 configured collection ensure (same Qdrant client)
        ↓
Chunk 89 configured runtime
        ↓
Chunk 87
        ↓
Chunk 86
        ↓
DocumentVectorIndexExecutionService
```

Chunk 91 implements the settings-loaded document vector index composition seam. `loaded_document_vector_index_runtime` is a keyword-only async context manager in `api/composition`. It exposes one `env_file: str | Path | None = ".env"` argument matching the four existing loader contracts and forwards that exact value to `load_openai_settings`, `load_qdrant_settings`, `load_document_vector_index_runtime_settings`, and `load_qdrant_document_vector_distance_settings`. It then delegates resource ownership, collection ensure, and service construction to `managed_document_vector_index_runtime` and yields that `DocumentVectorIndexExecutionService` unchanged. It does not construct clients, import OpenAI/Qdrant SDK types, call client factories, own cleanup, call Chunk 110 ensure, call Chunks 89/87/86, execute indexing, or wire FastAPI/`create_app()` / LangGraph. Loader failures short-circuit later loaders and do not enter the managed runtime. Managed-runtime entry failures and consumer exceptions propagate through ordinary context-manager semantics so Chunk 90 still owns client cleanup.

```text
env_file
        ↓
OpenAI / Qdrant / document-index / distance settings loaders
        ↓
Chunk 90 managed runtime
        ↓
DocumentVectorIndexExecutionService
```

The runtime-side document-index composition chain is now:

```text
provider-neutral
→ provider-aware
→ typed settings
→ configured runtime
→ managed runtime
→ settings-loaded runtime
→ lifespan boundary
```

Chunk 92 implements the FastAPI-specific document vector index lifespan seam. `build_document_vector_index_lifespan` is a synchronous keyword-only factory in `api/composition`. It accepts the existing common `env_file: str | Path | None = ".env"` argument and returns a FastAPI-compatible async lifespan callback. Constructing the callback is lazy. Entering the returned lifespan enters Chunk 91; exiting it tears Chunk 91 down. The module imports FastAPI for the application type only and does not import provider SDKs, settings loaders, settings objects, or lower document-index runtime layers.

```text
FastAPI-compatible lifespan
        ↓
Chunk 91 loaded runtime
        ↓
Chunk 90 lifecycle
```

Chunk 95 exposes the exact yielded `DocumentVectorIndexExecutionService` on `app.state.document_vector_index_execution_service` only while that document-index lifespan is active, then removes the state reference before Chunk 91 teardown. Ownership is exclusively `document_vector_index_lifespan.py`. `app.py` does not assign or delete the service. `production_lifespan.py` does not assign or delete it.

Chunk 96 adds a read-only API accessor over that published state attribute. `get_document_vector_index_execution_service(request)` lives in `api/dependencies`. It reads `request.app.state.document_vector_index_execution_service` and returns that exact `DocumentVectorIndexExecutionService` identity. It does not own lifecycle, assign or delete application state, wrap the service, or invoke `.execute(...)`. Missing or wrong-type state fails closed as existing transport-neutral `DependencyUnavailableError`. HTTP status translation remains in the API error-mapping layer. Production `create_app()` does not wrap this accessor in `Depends(...)`. Automatic indexing remains absent. Chunk 98 later added the HTTP indexing route; Chunk 99 later installed it in `create_app()`. The accessor imports FastAPI `Request` and the application service type; it does not import provider SDKs or document-index composition/lifecycle modules.

```text
Request
        ↓
API Document Vector Index service accessor
        ↓
lifespan-scoped app.state service
```

Chunk 97 adds API-owned HTTP request transport DTOs. `DocumentVectorIndexChunkRequest` and `DocumentVectorIndexRequest` live in `api/schemas`. The nested chunk model carries already-normalized extracted-chunk fields only (`document_id`, `chunk_id`, `text`, `ordinal`, `page_number`). The outer request carries `chunks: tuple[DocumentVectorIndexChunkRequest, ...]`. The schemas are frozen Pydantic models with unknown fields forbidden. They do not import FastAPI, the Chunk 96 accessor, or provider SDKs. There is no mapping helper, route, service invocation, raw document upload/acquisition surface, or response DTO.

```text
HTTP request DTO
→ already-normalized chunk fields only
→ future explicit projection
→ ExtractedDocumentChunk
```

Application and domain do not depend on these schemas. Chunk 98 adds a dedicated HTTP indexing router that uses them. Chunk 99 later installs that router in production `create_app()`.

Chunk 98 adds the first thin Document Vector Index HTTP indexing route. `index_document_vectors` lives in `api/routers/document_vector_index.py`. It accepts `DocumentVectorIndexRequest`, resolves `DocumentVectorIndexExecutionService` through `Depends(get_document_vector_index_execution_service)`, explicitly projects each transport chunk into `ExtractedDocumentChunk`, awaits `execute(chunks=chunks)` exactly once, and returns HTTP 204 with no body. There is no handler-local exception translation, provider logic, generic mapper, raw document upload/acquisition surface, or response DTO. At the Chunk 98 checkpoint, production `create_app()` did not install this router.

```text
DocumentVectorIndexRequest
→ route-owned explicit projection
→ normalized application chunks
→ DocumentVectorIndexExecutionService.execute(...)
→ 204 No Content
```

Chunk 99 installs that already-published router in production `create_app()`. The factory imports `router as document_vector_index_router` and includes it once with `prefix=resolved_settings.api_prefix`, the same prefix used by health and Regulatory Intelligence. It does not reconstruct `/document-vector-index/index`, import the accessor or HTTP schemas, assign `app.state`, invoke `.execute`, load document-index/OpenAI/Qdrant settings, or construct provider clients. Construction remains lazy. The existing keyword-only `lifespan` seam remains. Execution still depends on the lifespan-scoped service. With the default API prefix, the production path is `POST /api/v1/document-vector-index/index`. Offline/test lifespans can still avoid provider credentials; missing service state maps to the published 503. The request body remains already-normalized chunks only. There is no raw document/file acquisition surface, PDF/OCR, automatic/background/startup indexing, reindex/replace/delete, or Qdrant collection management.

Chunk 92 originally left the yielded service intentionally unused. That unused-service / no-`app.state` rule is superseded by Chunk 95. HTTP routes, provider calls, and LangGraph remain unwired from this child factory. Application does not import this builder.

Chunk 93 implements the production-specific FastAPI lifespan composition seam. `build_production_lifespan` is a synchronous keyword-only factory in `api/composition`. It forwards the existing common `env_file: str | Path | None = ".env"` argument unchanged to `build_regulatory_intelligence_lifespan` and `build_document_vector_index_lifespan`, then nests those returned callbacks so Regulatory is the outer lifespan and Document Vector Index is the inner lifespan. Constructing the factory is lazy: it does not load settings, enter either runtime, create provider clients, or invoke indexing. The composite callback forwards the exact same FastAPI `app` to both children and yields `None`. This module does not write `app.state`, share OpenAI/Qdrant clients, or invent a generic lifespan/registry/DI framework. Child lifespan modules retain their own runtime ownership.

```text
Regulatory outer lifespan
→ Document Vector Index inner lifespan
→ application yield
```

After Chunk 93, `create_app()` still installed `build_regulatory_intelligence_lifespan` directly. HTTP routes, document-index `app.state` exposure, provider calls, and LangGraph remained unwired from this builder. Application did not import this builder. Chunk 94 later installed the composite as the production default (see below).

Chunk 94 installs that already-published composite as the production `create_app()` default lifespan. `create_app()` calls `build_production_lifespan()` when no override is supplied and passes the returned callback to `FastAPI(..., lifespan=...)`. It does not import or nest the child factories; Chunk 93 owns Regulatory + Document Index nesting. A supplied test lifespan still replaces the production default exactly, and `build_production_lifespan()` is not called in that case. Construction remains lazy: the factory may construct the composite callback, but it does not load Regulatory or document-index settings, create OpenAI/Qdrant clients, or execute indexing. Regulatory query-service exposure remains available because the composite wraps the existing Regulatory lifespan unchanged. After Chunk 95, the Document Vector Index child also exposes its exact execution service on document-index-owned `app.state` while that inner lifespan is active; the composite and `create_app()` still do not assign or delete either state attribute, and indexing is not executed automatically.

```text
api/app.py
    ↓
build_production_lifespan
    ↓
Regulatory lifespan
    ↓
Document Vector Index lifespan
```

Remaining indexing gaps: OCR fallback; URL/HTTP document acquisition; production/API/LangGraph wiring of `DocumentExtractionIndexExecutionService`, `build_pdf_document_extraction_index_execution`, `loaded_pdf_document_extraction_index_runtime`, and `execute_loaded_pdf_document_extraction_index`; automatic/background/startup corpus indexing; reindex/replacement strategy; collection-management strategy; Regulatory contract-phase integration.

Chunk 65 implements the application-owned query-preparation composition. `DocumentVectorSearchQueryPreparationService.prepare(*, query_text, limit)` awaits `DocumentQueryEmbeddingPort.embed_query` exactly once and returns existing `DocumentVectorSearchQuery(vector=embedding.vector, limit=limit)`. It does not search, rewrite query text, default or clamp the limit, or inject into Regulatory Intelligence. Chunk 68 added an infrastructure OpenAI adapter behind the embedding port; OpenAI adapter injection, model runtime selection, and actual regulatory RAG remain deferred.

Chunk 66 implements the application-owned query execution composition. `RegulatoryIntelligenceQueryExecutionService.execute(*, query_text, limit)` awaits `DocumentVectorSearchQueryPreparationService.prepare` exactly once, constructs existing `RegulatoryIntelligenceRequest(search_query=prepared_query)`, awaits `RegulatoryIntelligenceAgent.run` exactly once, and returns that `RegulatoryIntelligenceResult` unchanged. It does not call `embed_query`, `.search(...)`, or inference. Provider implementations, Qdrant/API provider composition, and Phase 1 graph wiring remain outside this chunk.

Chunk 114 adds the application-owned Regulatory workflow-step seam. `RegulatoryIntelligenceWorkflowRequest` is a frozen `query_text` + `limit` DTO with no defaults and no provider/config fields. `RegulatoryIntelligenceWorkflowStep` injects an already-constructed `RegulatoryIntelligenceQueryExecutionService`, structurally satisfies existing `AgentPort[RegulatoryIntelligenceWorkflowRequest, RegulatoryIntelligenceResult]` (`name` + async `run`), awaits `execute` exactly once, and returns that existing result unchanged. Exceptions propagate by identity. The step does not import API composition, infrastructure, settings, or provider SDKs. `WorkflowState` has no typed agent-output slot, so result placement into workflow state is deferred rather than adding an untyped artifact bag. LangGraph topology is unchanged and does not import or instantiate the step. Pricing & Sales remains absent.

Chunk 115 adds the application-owned Regulatory workflow-context Protocol. `RegulatoryIntelligenceWorkflowContextPort` is a non-generic `typing.Protocol` with exactly two public async operations: keyword-only `resolve_request(*, state: WorkflowState) -> RegulatoryIntelligenceWorkflowRequest` and `record_result(*, state: WorkflowState, result: RegulatoryIntelligenceResult) -> None`. It reuses the published snapshot, Chunk 114 request, and existing Regulatory result. Phase-specific Regulatory input/output stay outside `WorkflowState`; no generic artifact/context dictionary is introduced. There is no production implementation, no Redis/PostgreSQL adapter, and no generic `WorkflowContextPort`. The future graph node will coordinate this port and the Chunk 114 step; Chunk 115 does not couple them. LangGraph topology remains unchanged.

Chunk 116 adds the application-owned Regulatory workflow-node adapter. `RegulatoryIntelligenceWorkflowNodeAdapter` injects the published context port and Chunk 114 workflow step. `async run(self, state: WorkflowState) -> WorkflowState` awaits `resolve_request(state=state)` once, awaits `workflow_step.run(request)` once with that exact request, awaits `record_result(state=state, result=result)` once with that exact result, and returns the original `WorkflowState` object unchanged. Exceptions propagate by identity with no retry, wrap, or local `try/except`. The adapter does not import LangGraph, does not add request/result slots to `WorkflowState`, and does not choose storage. `graph.py` remains Regulatory-unwired: no new node, edge, route, or factory dependency. Pricing & Sales remains absent.

Chunk 67 implements the API-owned Regulatory runtime composition root. `build_regulatory_intelligence_query_execution` is a synchronous keyword-only function that accepts already-constructed `DocumentQueryEmbeddingPort`, `DocumentVectorSearchPort`, and `RegulatoryConstraintInferencePort` implementations and returns `RegulatoryIntelligenceQueryExecutionService`. It constructs `DocumentVectorSearchQueryPreparationService`, `RegulatoryIntelligenceAgent`, and `RegulatoryIntelligenceQueryExecutionService` without calling `.prepare`, `.run`, `.execute`, `.search`, `.infer`, or `.embed_query`. Application does not import this builder. `create_app()` does not invoke it. Chunk 71 constructs the published OpenAI and Qdrant adapters and then delegates to this builder; this builder still does not import OpenAI, Qdrant, settings, or client factories. There is still no production RAG runtime.

Chunk 69 implements the first concrete infrastructure adapter behind `RegulatoryConstraintInferencePort`. `OpenAIRegulatoryConstraintInferenceAdapter` injects `AsyncOpenAI` and an explicit model, calls `responses.parse(..., text_format=...)` exactly once for non-empty chunks, checks evidence chunk IDs against the supplied normalized input, and converts private provider candidates into canonical `RegulatoryConstraint` values. OpenAI SDK types and exceptions terminate in infrastructure as sanitized `DependencyUnavailableError`. It does not construct the client, load `OPENAI_API_KEY`, select a default model, invent Armenian DAM rules, or wire `create_app()` / LangGraph / the Chunk 67 builder. OpenAI SDK imports remain confined to the approved infrastructure modules plus the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`) and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`).

Chunk 70 implements the missing OpenAI client-construction foundation. Typed `OpenAISettings` lives in `shared/config` with a required `api_key: SecretStr` (`ENERGY_OPENAI_API_KEY`) and no model fields; it is loaded separately from `AppSettings` and is not required for process health or `create_app()`. The settings module does not import the OpenAI SDK. Infrastructure `create_openai_client(settings)` synchronously constructs `AsyncOpenAI` from `settings.api_key.get_secret_value()` with `max_retries=0`, performs no network request, creates no global client, and owns no adapter lifecycle. Production OpenAI SDK imports are the four infrastructure modules plus the two exact Regulatory API provider-composition modules (`api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`) and the two exact document-index provider-composition modules (`api/composition/document_vector_index_runtime.py` and `api/composition/document_vector_index_configured_runtime.py`). Neither adapter, the Chunk 67 builder, the Chunk 71 provider builder, the Chunk 73 configured builder, `create_app()`, nor LangGraph calls this factory. Chunk 74's managed runtime and Chunk 90's managed document-index runtime may call it from already-loaded `OpenAISettings`.

Chunk 71 implements the provider-aware Regulatory object-composition seam. `build_regulatory_intelligence_provider_runtime` is a synchronous keyword-only function in `api/composition`. It receives already-created `AsyncOpenAI` and `AsyncQdrantClient` instances, existing `QdrantDocumentVectorConfig`, and two explicit model strings (`query_embedding_model`, `constraint_inference_model`). It constructs `OpenAIDocumentQueryEmbeddingAdapter`, `QdrantDocumentVectorSearch`, and `OpenAIRegulatoryConstraintInferenceAdapter`, then calls `build_regulatory_intelligence_query_execution` exactly once and returns that service. Construction performs no provider I/O, settings/env loading, client-factory calls, collection creation, or client close. Application does not import this builder. `create_app()` and LangGraph remain unwired.

Chunk 72 implements typed Regulatory Intelligence runtime settings. `RegulatoryIntelligenceRuntimeSettings` lives in `shared/config` with exactly four required fields: `query_embedding_model`, `constraint_inference_model`, `qdrant_collection_name`, and strictly positive `qdrant_vector_size`. The environment prefix is `ENERGY_REGULATORY_*`, separate from `ENERGY_OPENAI_*` and generic `QDRANT_*` connection settings. The module is SDK-free and constructs no clients, adapters, or `QdrantDocumentVectorConfig`. `load_regulatory_intelligence_runtime_settings(*, env_file=...)` is uncached and isolated from `AppSettings`. `create_app()` and the Chunk 71 builder do not load these settings. Chunk 73 and Chunk 74 receive an already-constructed instance and do not call this loader. Chunk 75's `loaded_regulatory_intelligence_runtime` calls this loader and the OpenAI/Qdrant loaders, then delegates to Chunk 74.

Chunk 73 implements the configured Regulatory object-composition seam. `build_regulatory_intelligence_configured_runtime` is a synchronous keyword-only function in `api/composition`. It receives already-created `AsyncOpenAI` and `AsyncQdrantClient` instances plus already-constructed `RegulatoryIntelligenceRuntimeSettings`. It constructs exactly one `QdrantDocumentVectorConfig(collection_name=settings.qdrant_collection_name, vector_size=settings.qdrant_vector_size)`, then calls `build_regulatory_intelligence_provider_runtime` exactly once with those clients, that config, and the two settings model fields, and returns that service. It does not load environment values, construct clients, construct provider adapters, or call Chunk 67 directly.

```text
RegulatoryIntelligenceRuntimeSettings
        +
injected provider clients
        ↓
configured runtime builder
        ↓
QdrantDocumentVectorConfig
        ↓
Chunk 71 provider-runtime builder
        ↓
Chunk 67 provider-neutral builder
        ↓
RegulatoryIntelligenceQueryExecutionService
```

The API provider-composition exception is limited to exactly two Regulatory modules: `api/composition/regulatory_intelligence_runtime.py` and `api/composition/regulatory_intelligence_configured_runtime.py`, plus the exact document-index module `api/composition/document_vector_index_runtime.py`. HTTP routes and `create_app()` remain provider-SDK-free. Application does not import this builder. `create_app()` and LangGraph remain unwired.

Chunk 74 implements the managed Regulatory resource-lifetime seam. `managed_regulatory_intelligence_runtime` is a keyword-only async context manager in `api/composition`. It receives already-loaded `OpenAISettings`, `QdrantSettings`, `RegulatoryIntelligenceRuntimeSettings`, and `QdrantDocumentVectorDistanceSettings`. It constructs clients through existing `create_openai_client` / `create_qdrant_client`, registers each client's async `close()` on `AsyncExitStack` immediately after creation, awaits Chunk 112 `verify_configured_regulatory_intelligence_collection_ready` once on that same managed Qdrant client, then delegates once to `build_regulatory_intelligence_configured_runtime`, yields that `RegulatoryIntelligenceQueryExecutionService` unchanged, and tears clients down in LIFO order (Qdrant, then OpenAI). Partial construction, verification failure, and consumer exceptions still close already-created clients. Cleanup exceptions are not suppressed. The manager does not load environment values, import OpenAI/Qdrant SDK types, construct adapters, create collections, or wire FastAPI/`create_app()` / LangGraph.

```text
already-loaded typed settings
        ↓
managed Regulatory runtime
        ↓
OpenAI/Qdrant client factories
        ↓
Chunk 73 configured runtime
        ↓
Chunk 71
        ↓
Chunk 67
        ↓
query-execution service
        ↓
LIFO client cleanup
```

Settings loading remains separate from resource lifetime. Direct provider SDK imports remain limited to the existing two approved API composition modules; Chunk 74 uses factories instead. Application does not import this manager. `create_app()` and LangGraph remain unwired.

Chunk 75 implements the settings-loaded Regulatory composition seam. `loaded_regulatory_intelligence_runtime` is a keyword-only async context manager in `api/composition`. It accepts the existing common `env_file: str | Path | None = ".env"` argument, calls `load_openai_settings`, `load_qdrant_settings`, `load_regulatory_intelligence_runtime_settings`, and `load_qdrant_document_vector_distance_settings` exactly once each with that value, then delegates to `managed_regulatory_intelligence_runtime`. It yields the exact `RegulatoryIntelligenceQueryExecutionService` produced by Chunk 74. The module imports no OpenAI/Qdrant SDK types, does not construct clients or adapters, and does not call Chunk 112 verification or Chunks 73/71/67. Entering the context performs no provider I/O and does not execute a Regulatory query.

```text
optional env_file
        ↓
existing typed settings loaders
        ↓
loaded Regulatory runtime
        ↓
Chunk 74 managed runtime
        ↓
client factories + Chunk 73/71/67
        ↓
query-execution service
```

FastAPI lifespan, `create_app()`, HTTP routes, and LangGraph remain unwired from Chunk 75 itself. Application does not import this loader composition.

Chunk 76 implements the FastAPI-specific Regulatory lifespan seam. `build_regulatory_intelligence_lifespan` is a synchronous keyword-only factory in `api/composition`. It accepts the existing common `env_file: str | Path | None = ".env"` argument and returns a FastAPI-compatible async lifespan callback. Constructing the callback is lazy. Entering the returned lifespan enters Chunk 75; exiting it tears Chunk 75 down. Chunk 78 later stores the yielded service on lifespan-scoped `app.state`; this module still does not yield a lifespan-state dict and does not invoke the service. The module imports FastAPI for the application type only and does not import provider SDKs, settings loaders, settings objects, or lower Regulatory runtime layers.

```text
FastAPI-compatible lifespan
        ↓
Chunk 75 loaded runtime
        ↓
Chunk 74 lifecycle
```

`create_app()` does not install this lifespan. HTTP routes, request-state exposure, provider calls, and LangGraph remain unwired. Application does not import this builder.

Chunk 77 installs that FastAPI-compatible lifespan into the production application factory. `create_app()` calls `build_regulatory_intelligence_lifespan()` when no override is supplied and passes the returned callback to `FastAPI(..., lifespan=...)`. Construction remains lazy: the Chunk 76 builder does not load settings or create clients. A keyword-only optional `lifespan` argument lets transport tests inject a no-op callback without provider credentials. The factory does not write the Regulatory service to `app.state`, does not yield lifespan state, and does not execute a query. Health remains process health. Lifespan-scoped `app.state` exposure is added by Chunk 78 inside the lifespan callback, not inside `create_app()`.

```text
create_app
        ↓
Chunk 76 FastAPI lifespan
        ↓
Chunk 75 settings-loaded runtime
        ↓
Chunk 74 managed lifecycle
```

HTTP Regulatory routes, request-state exposure, provider calls, and LangGraph remain unwired.

Chunk 78 exposes the exact Chunk 75 `RegulatoryIntelligenceQueryExecutionService` on FastAPI application state while the installed lifespan is active. The stable attribute is `app.state.regulatory_intelligence_query_execution_service`. Identity is preserved: the stored object is the same instance yielded by `loaded_regulatory_intelligence_runtime`. The attribute does not exist before lifespan startup. A `try`/`finally` deletes it before the inner Chunk 75 context exits, so shutdown cannot retain a closed service. The lifespan still yields no Starlette lifespan-state dict and does not invoke `.execute(...)`. There is no FastAPI `Depends` wiring, request-state key, HTTP route, service registry, or global singleton. `create_app()` remains the already-published Chunk 77 installer and does not write `app.state` itself.

```text
create_app
        ↓
FastAPI Regulatory lifespan
        ↓
Chunk 75 service
        ↓
lifespan-scoped app.state exposure
```

Chunk 79 adds a read-only API accessor over that published state attribute. Chunk 79 itself does not add `Depends`, a Regulatory route, or HTTP query execution.

Chunk 79 introduces the request-time Regulatory service accessor. `get_regulatory_intelligence_query_execution_service(request)` lives in `api/dependencies`. It reads `request.app.state.regulatory_intelligence_query_execution_service` and returns that exact `RegulatoryIntelligenceQueryExecutionService` identity. It does not own lifecycle, assign or delete application state, wrap the service, or invoke `.execute(...)`. Missing or wrong-type state fails closed as existing transport-neutral `DependencyUnavailableError`. HTTP status translation remains in the API error-mapping layer. Production `create_app()` does not wrap this accessor in `Depends(...)`. The accessor imports FastAPI `Request` and the application service type; it does not import provider SDKs or Chunk 74–78 composition modules.

```text
Request
        ↓
API Regulatory service accessor
        ↓
lifespan-scoped app.state service
```

Chunk 80 adds API-owned HTTP transport DTOs. `RegulatoryIntelligenceQueryRequest` and `RegulatoryIntelligenceQueryResponse` live in `api/schemas`. The request mirrors `RegulatoryIntelligenceQueryExecutionService.execute(*, query_text: str, limit: int)`. The response mirrors `RegulatoryIntelligenceResult.constraints` through nested `RegulatoryConstraintResponse` fields already present on canonical `RegulatoryConstraint`. The schemas are frozen Pydantic models with unknown fields forbidden. They do not import FastAPI, the Chunk 79 accessor, or provider SDKs. There is no mapping helper, route, or `.execute`.

```text
HTTP JSON
        ↓
Regulatory API request DTO

Regulatory application result
        ↓
Regulatory API response DTO
        ↓
HTTP JSON
```

Application and domain do not depend on these schemas. Chunk 81 adds a dedicated HTTP query router that uses them.

Chunk 81 adds the first thin Regulatory Intelligence HTTP query router. `query_regulatory_intelligence` lives in `api/routers/regulatory_intelligence.py`. It accepts `RegulatoryIntelligenceQueryRequest`, resolves `RegulatoryIntelligenceQueryExecutionService` through `Depends(get_regulatory_intelligence_query_execution_service)`, awaits `execute(query_text=request.query_text, limit=request.limit)` exactly once, and returns `RegulatoryIntelligenceQueryResponse` after an explicit field-by-field projection of canonical `RegulatoryConstraint` values. Query text is not stripped. There is no handler-local exception translation, provider logic, or generic mapper. Chunk 81 itself did not install this router in production `create_app()`.

```text
RegulatoryIntelligenceQueryRequest
        ↓
Depends(get_regulatory_intelligence_query_execution_service)
        ↓
RegulatoryIntelligenceQueryExecutionService.execute(...)
        ↓
explicit HTTP response projection
        ↓
RegulatoryIntelligenceQueryResponse
```

Chunk 82 installs that published router in production `create_app()`. The factory imports `router as regulatory_intelligence_router` and includes it once with `prefix=resolved_settings.api_prefix`, the same prefix used by health. It does not reconstruct `/regulatory-intelligence/query`, import the accessor or HTTP schemas, assign `app.state`, invoke `.execute`, load Regulatory/OpenAI/Qdrant settings, or construct provider clients. Construction remains lazy. The existing keyword-only `lifespan` seam remains. Execution still depends on the lifespan-scoped service. With the default API prefix, the production path is `POST /api/v1/regulatory-intelligence/query`. Offline/test lifespans can still avoid provider credentials; missing service state maps to the published 503.

```text
create_app()
        ↓
Regulatory lifespan
        ↓
lifespan-scoped app.state service
        ↓
Regulatory router
        ↓
Depends(existing accessor)
        ↓
existing query handler
        ↓
existing query-execution service
```

LangGraph remains unwired. PDF/OCR, document indexing runtime, verified Armenian DAM rule extraction, and Pricing & Sales remain deferred.

Chunk 20 implements the application-owned write/indexing boundary. `DocumentVectorIndexPort.index()` accepts only `DocumentVectorIndexEntry` values.

Chunk 21 implements the application-owned retrieval/search boundary. `DocumentVectorSearchPort.search()` accepts only `DocumentVectorSearchQuery` and returns ranked `ExtractedDocumentChunk` values.

Chunk 22 implements the infrastructure-only Qdrant HTTP client foundation. `qdrant-client` is an infrastructure dependency. `create_qdrant_client()` lazily returns `AsyncQdrantClient` over REST (`prefer_grpc=False`) with cloud/local inference disabled. No module-global client and no `create_app()` wiring exist. Qdrant local embedded mode is not the production architecture.

Chunk 23 implements concrete adapters `QdrantDocumentVectorIndex` and `QdrantDocumentVectorSearch` behind the existing application ports. They share injected `AsyncQdrantClient` plus infrastructure-local `QdrantDocumentVectorConfig` (`collection_name`, `vector_size`). They do not own client lifecycle. Qdrant point IDs are deterministic UUID5 values derived from `(document_id, chunk_id)` and never become application DTO fields. Stored payload is closed to `document_id`, `chunk_id`, `ordinal`, `text`, `page_number`, and `content_sha256`. `content_sha256` is a SHA-256 fingerprint of the exact application index entry, including each vector member via `float.hex()`, so exact retries can be detected without reading Qdrant's stored vector representation. Writes use `UpdateMode.INSERT_ONLY` with `wait=True`, plus pre-read and post-write payload verification: exact retries are idempotent; same-identity different content is `ConflictError`; malformed stored payload is `DependencyUnavailableError`. Search calls `query_points` with already-produced numeric query vectors, reconstructs `ExtractedDocumentChunk`, and discards Qdrant scores. Production adapters still do not create collections or select a distance metric.

Chunk 24 adds the optional Compose `qdrant` profile pinning `qdrant/qdrant:v1.19.1`. REST is published only on loopback port 6333. Local API-key authentication is required. Telemetry is disabled. Storage uses named volume `qdrant-data`. Process health and `create_app()` remain independent of Qdrant. Default pytest does not require a running Qdrant process. Opt-in live tests (`qdrant_integration`, `ENERGY_RUN_QDRANT_INTEGRATION=1`) create and delete unique ephemeral collections using test-only vector size `3` and `Distance.DOT`; that fixture metric is not the platform embedding-distance selection. Production collection provisioning, production distance choice, embedding models, RAG, and the Regulatory Intelligence Agent remain unimplemented.

Chunk 105 adds infrastructure-only `verify_qdrant_document_collection_ready` beside the existing Qdrant document-vector adapters. It is a keyword-only async function over an injected `AsyncQdrantClient` and existing `QdrantDocumentVectorConfig`. It performs one `get_collection` metadata lookup and originally required unnamed SDK `VectorParams` whose size equals `config.vector_size`. Named-vector mappings, sparse-only or missing dense configuration, malformed metadata, and provider failures fail closed as sanitized `DependencyUnavailableError`. The verifier does not construct `VectorParams`, does not create/update/delete collections, does not own client lifetime, and is not an application port. Index/search adapters do not call it. `create_app()`, production/document-index/Regulatory runtimes and lifespans, Chunk 104 execution, HTTP routers, and LangGraph remain unwired. Production collection provisioning and production distance selection remain deferred.

Chunk 106 adds infrastructure-only `create_qdrant_document_collection` beside that verifier. It is a keyword-only async function over an injected `AsyncQdrantClient`, existing `QdrantDocumentVectorConfig`, and an explicit caller-supplied Qdrant `Distance`. It constructs one unnamed dense `VectorParams` (`size=config.vector_size`, `distance=distance`) and calls `create_collection` once with `collection_name=config.collection_name` and that `vectors_config`. It returns `None`. It does not probe existence, recreate/update/delete, default a metric, own client lifetime, or become an application port. An already-existing collection is a sanitized provider failure. Index/search adapters and the Chunk 105 verifier do not call it. `create_app()`, production/document-index/Regulatory runtimes and lifespans, Chunk 104 execution, HTTP routers, and LangGraph remain unwired. Automatic collection provisioning and production distance policy remain deferred.

Chunk 107 evolves that same readiness verifier so compatibility is unnamed dense `VectorParams` whose size equals `config.vector_size` and whose distance equals an explicit keyword-only caller-supplied expected `Distance`. Matching size and distance returns `None`. Distance mismatch uses the same sanitized `DependencyUnavailableError` as size mismatch, named vectors, sparse-only configuration, malformed metadata, and provider lookup failure. The verifier still performs one `get_collection` lookup, still does not construct `VectorParams`, still does not hardcode `Distance` members, still does not default a metric, and still does not call `create_qdrant_document_collection`. No settings, env, runtime, API, or LangGraph wiring is added. Production distance policy remains deferred.

Chunk 108 adds infrastructure-only `ensure_qdrant_document_collection_ready` beside those primitives. It is a keyword-only async function over an injected `AsyncQdrantClient`, existing `QdrantDocumentVectorConfig`, and an explicit caller-supplied Qdrant `Distance`. It probes `collection_exists(collection_name=config.collection_name)` once: `False` delegates to `create_qdrant_document_collection`; `True` delegates to `verify_qdrant_document_collection_ready`. The same `client`, `config`, and `distance` values are forwarded unchanged. The ensure module does not construct `VectorParams`, does not call `create_collection` or `get_collection`, does not default a metric, and does not retry, recreate, update, or delete. Existence-probe provider failures become sanitized `DependencyUnavailableError("Document vector collection availability could not be determined.")`. Delegate failures propagate unchanged. Incompatible existing collections fail closed through Chunk 107. Race conditions are not reconciled. Index/search adapters and Chunks 106/107 do not call ensure. `create_app()`, production/document-index/Regulatory runtimes and lifespans, Chunk 104 execution, HTTP routers, and LangGraph remain unwired. Automatic production provisioning and production distance policy remain deferred. Roles remain: Chunk 106 = create-only; Chunk 107 = verify-only; Chunk 108 = create-if-missing / verify-if-present orchestration.

Chunk 109 adds explicit document-vector distance configuration without selecting a production metric. Shared `QdrantDocumentVectorDistance` / `QdrantDocumentVectorDistanceSettings` accept exactly `cosine`, `dot`, `euclid`, and `manhattan` under `QDRANT_DOCUMENT_VECTOR_DISTANCE`, with no default and no `qdrant_client` dependency. This contract is separate from connection `QdrantSettings` so unrelated Qdrant HTTP consumers are not forced to supply a metric. API composition `map_qdrant_document_vector_distance(*, distance) -> Distance` is a total deterministic table from that validated enum onto Qdrant `COSINE` / `DOT` / `EUCLID` / `MANHATTAN`; unknown values fail closed rather than guessing. The mapper does not load settings, construct clients, or call create/verify/ensure. Roles remain: Chunk 106 = create mechanism; Chunk 107 = verify mechanism; Chunk 108 = ensure orchestration; Chunk 109 = explicit distance configuration + provider mapping.

Chunk 110 adds API composition `ensure_configured_document_vector_index_collection_ready(*, client, runtime_settings, distance_settings) -> None`. It accepts an already-created `AsyncQdrantClient`, already-constructed `DocumentVectorIndexRuntimeSettings`, and already-constructed `QdrantDocumentVectorDistanceSettings`. It constructs one `QdrantDocumentVectorConfig` from `qdrant_collection_name` and `qdrant_vector_size`, maps `document_vector_distance` through Chunk 109, awaits Chunk 108 `ensure_qdrant_document_collection_ready` once with the injected client, that config, and the mapped `Distance`, and returns `None`. It does not load settings, construct or close clients, default a metric, or call create/verify/`collection_exists` directly. Document-embedding model values do not participate. Deployment still supplies the metric.

Chunk 111 extends the existing document-index runtime rather than adding a second lifecycle. `loaded_document_vector_index_runtime` now also loads `QdrantDocumentVectorDistanceSettings` through the published loader using the same `env_file`. `managed_document_vector_index_runtime` receives those already-constructed settings, uses its existing managed Qdrant client, awaits Chunk 110 ensure before constructing/yielding `DocumentVectorIndexExecutionService`, and still closes both clients on failure. There is no second provisioning client. Production application lifespan therefore performs Document Vector Index collection provisioning indirectly through production lifespan → document-index lifespan → loaded runtime → managed runtime. `create_app()`, `production_lifespan.py`, and `document_vector_index_lifespan.py` were not given a second ensure call. Regulatory collection automatic provisioning, shared Regulatory/index collection identity, collection migration, recreate/update/delete, race retry/locking, aliases, payload indexes, schema versioning, OCR, automatic corpus scanning/indexing, Pricing & Sales, and Regulatory LangGraph wiring remain absent. Not all Qdrant collections are automatically provisioned.

Chunk 112 adds API composition `verify_configured_regulatory_intelligence_collection_ready(*, client, runtime_settings, distance_settings) -> None`. It accepts an already-created `AsyncQdrantClient`, already-constructed `RegulatoryIntelligenceRuntimeSettings`, and already-constructed `QdrantDocumentVectorDistanceSettings`. It constructs one `QdrantDocumentVectorConfig` from `qdrant_collection_name` and `qdrant_vector_size`, maps `document_vector_distance` through Chunk 109, awaits Chunk 107 `verify_qdrant_document_collection_ready` once with the injected client, that config, and the mapped `Distance`, and returns `None`. Query-embedding and constraint-inference model values do not participate. It does not load settings, construct or close clients, default a metric, or call create/ensure/`collection_exists`/`create_collection`. A missing or incompatible Regulatory collection fails closed through existing Chunk 107 `DependencyUnavailableError` behavior rather than being created empty.

Chunk 113 extends the existing Regulatory runtime rather than adding a second lifecycle. `loaded_regulatory_intelligence_runtime` now also loads `QdrantDocumentVectorDistanceSettings` through the published loader using the same `env_file`. `managed_regulatory_intelligence_runtime` receives those already-constructed settings, uses its existing managed Qdrant client, awaits Chunk 112 verification before constructing/yielding `RegulatoryIntelligenceQueryExecutionService`, and still closes both clients on failure. There is no second Qdrant client and no collection creation. Production application lifespan therefore performs Regulatory collection readiness verification indirectly through production lifespan → Regulatory lifespan → loaded runtime → managed runtime. `create_app()`, `production_lifespan.py`, and `regulatory_intelligence_lifespan.py` were not given a second verify call. Document Index writers continue to use ensure/create-if-missing; Regulatory query readers use verify-existing/fail-closed. Shared Regulatory/index collection identity, collection migration, recreate/update/delete, race retry/locking, aliases, payload indexes, schema versioning, OCR, automatic corpus scanning/indexing, Pricing & Sales, and Regulatory LangGraph wiring remain absent. Not all Qdrant collections are automatically provisioned.

Chunk 25 adds the optional Compose `n8n` profile pinning `n8nio/n8n:2.37.10`. HTTP is published only on loopback port 5678. Host publication uses overridable `N8N_HOST_PORT` (default 5678); the container always listens on 5678. A deployment `N8N_ENCRYPTION_KEY` is required. Diagnostics, version notifications, templates, and personalization are disabled. Storage uses named volume `n8n-data` at `/home/node/.n8n`. n8n may keep its own local SQLite/metadata inside that volume; that store is n8n internal orchestration metadata only and is not the platform energy-data system of record. n8n remains outer infrastructure for future acquisition/scheduling and must not bypass the ACL. No workflows, credentials, application/API callbacks, or LangGraph/agent integration exist. Process health and `create_app()` remain independent of n8n. Default pytest does not require a running n8n process. Opt-in live tests (`n8n_integration`, `ENERGY_RUN_N8N_INTEGRATION=1`) prove `/healthz` and `/healthz/readiness` only.

### Bounded OpenAI Regulatory inference verification

Published Chunk 268 places the bounded verification harness outside the API, application and infrastructure runtimes. It passes one fictional chunk to the existing OpenAI Regulatory inference adapter and observes structured output inside a test-local wrapper before canonical conversion. The exact live node and marker plus the opt-in flag gate credential loading. Alex's one separately authorized invocation returned a completed, parseable response with exact fixture evidence, then failed a semantic check before canonical conversion.

Published Chunk 269 (`25a4fac325e03a627e46355069bf5f8ce2b1404d`, `chunk-269`) reports ordered field mismatches and sanitized usage after client cleanup under the existing fixture acceptance rules. Alex's second reported run passed the completion and exact evidence gates and reported only `rule_identity_mismatch`. [Chunk 269 diagnostics](TESTING_STRATEGY.md#chunk-269-field-level-openai-verification-diagnostics).

Published Chunk 270 (`11833d131ca252cc50a2cc0570181fe018fe1f0d`, `chunk-270`) adds a source-derived identifier instruction in the test-local wrapper for the fictional fixture. Alex reported that the third separately authorized live request completed through canonical conversion using Chunk 270's additional test-local instruction to use the source rule identifier. Generic production identity determinism, semantic extraction completeness, correctness of real Armenian electricity-market rules, complete production RAG operation, live validation of Chunk 271, and trading or execution readiness remain unverified. [Chunk 270 fixture verification](TESTING_STRATEGY.md#chunk-270-source-derived-fixture-identifier).

Published Chunk 271 (`dd495a17b850518c304bc8052bc976fbe415bfe6`, tag `chunk-271`, subject `fix: reject incomplete OpenAI regulatory inference responses`) requires an explicitly completed response and explicitly completed output messages before accepting parsed output. It preserves refusal rejection and translates a Pydantic `ValidationError` from `responses.parse` to the existing sanitized `DependencyUnavailableError`. A valid completed empty envelope remains a successful empty tuple. The provider-neutral port, canonical result and HTTP 503 mapping retain their existing contracts. The Architect-approved harness classifier recognizes a directly chained Pydantic validation error and preserves the existing `invalid_structured_output` fixture diagnostic after the adapter started translating SDK parse failures. [Chunk 271 checkpoint and offline verification](TESTING_STRATEGY.md#chunk-271-regulatory-inference-completion-and-error-translation).

Chunk 272 was published in the combined batch 272–281. Every cited bare chunk ID must exist in the retrieved chunks. An explicit source requires at least one matching retrieved document/chunk pair among that candidate’s citations. An absent or null source stays `None`. Cross-document and repeated citations remain permitted. Collisions between bare chunk IDs remain unresolved. Evidence stays in the private provider candidate. The canonical result retains its existing optional source field. Provider completion and evidence identity do not establish semantic correctness, extraction completeness, or regulatory clearance. No additional live OpenAI request occurred. [ADR-079](DECISIONS.md#adr-079--openai-regulatory-constraint-inference-is-an-infrastructure-adapter-behind-the-agent-specific-application-port)

## DLQ conceptual behavior

- A record that fails validation, unit conversion, timezone normalization, or time-series cleaning after adapter retries is represented as a `DLQRecord`.
- The workflow continues for remaining records (partial success).
- DLQ records retain source identity, adapter name, diagnostics, correlation ID, and a **payload reference** — not the raw vendor payload.
- Reprocessing is an explicit later operation. Silent drops are forbidden.

Ownership:

| Layer | Owns |
| --- | --- |
| Infrastructure adapter | Reading the external payload, schema interpretation, normalization attempts, `AdapterDiagnostic`, storing/referencing failed raw data, constructing `DLQRecord` metadata |
| Application / orchestration | Receiving `StructuredIngestionResult` and later passing `dlq_records` to `DeadLetterQueuePort` |
| DLQ infrastructure | Persisting canonical DLQ metadata. Current implementation: `FilesystemDeadLetterQueue` writes one canonical JSON file per `record_id`. Not yet invoked by ingestion adapters or API composition. |

Transport for the DLQ is an infrastructure decision; application code depends only on `DeadLetterQueuePort`. The domain `DLQRecord` contract and the application sink port exist. The current sink implementation stores canonical metadata on the local filesystem (`payload_reference` remains an opaque string and is never dereferenced). PostgreSQL/TimescaleDB remains the planned system of record (ADR-004, ADR-023). A persistence foundation exists (async engine factories and a TimescaleDB/schema bootstrap migration), but there is no DLQ table and no PostgreSQL DLQ adapter. Replay, listing, and deletion are not implemented.

## ML / LLM separation

| Concern | Owner |
| --- | --- |
| Load forecast numbers | `ml/consumer_load` behind application ports. Current implementations: `PreviousDayPersistenceConsumerLoadForecastModel` (exact `T - 24h` persistence baseline used by the standalone offline walkthrough) and `Lag24h168hOLSConsumerLoadForecastModel` (two-feature OLS candidate live adapter, not a selected/best/champion model; negative finite live predictions fail closed because `LoadForecastPoint.value_mw` remains `NonNegativeMW`; Chunk 144 offline signed predictions are unchanged). Offline evaluation cases: `build_previous_day_persistence_backtest_cases` consumes canonical `ConsumptionRecord` history and returns ML `PreviousDayPersistenceBacktestCase` values. Offline MAE: `evaluate_previous_day_persistence_mae` consumes those already-built cases and returns `PreviousDayPersistenceMAEResult`; it is not application orchestration and not runtime inference. Offline supervised feature rows: `build_consumer_load_lag_24h_feature_rows` consumes canonical `ConsumptionRecord` history and returns ML `ConsumerLoadLag24hFeatureRow` values (`lag_24h_mw` feature, `target_value_mw` label) without routing through backtest or MAE artifacts. Offline chronological split: `split_consumer_load_feature_rows_chronologically` partitions those already-built rows at an explicit UTC cutoff into `training_rows` (`target_timestamp < cutoff`) and `evaluation_rows` (`target_timestamp >= cutoff`) without training a model. Offline OLS fit: `fit_consumer_load_lag_24h_linear_regression` consumes already-built training rows and returns `slope` plus signed `intercept_mw` without predicting or scoring. Offline OLS evaluation prediction: `predict_consumer_load_lag_24h_linear_regression` applies those already-fitted parameters to already-built evaluation rows and returns `ConsumerLoadLag24hLinearRegressionPrediction` values without calculating metrics. Offline trained OLS MAE: `evaluate_consumer_load_lag_24h_linear_regression_mae` consumes those already-produced prediction artifacts and returns `ConsumerLoadLag24hLinearRegressionMAEResult` (`case_count`, `mae_mw`) without fitting, repredicting, or comparing against persistence. Offline aligned comparison: `compare_consumer_load_persistence_vs_trained_ols_mae` aligns already-produced persistence cases with already-produced trained OLS predictions on the same consumer, timestamps, and actual MW labels, then delegates to the published MAE evaluators and returns `ConsumerLoadPersistenceVsTrainedOLSMAEComparison` without choosing a production model. Offline richer supervised feature rows: `build_consumer_load_lag_24h_168h_feature_rows` consumes canonical `ConsumptionRecord` history and returns ML `ConsumerLoadLag24h168hFeatureRow` values (`lag_24h_mw` and `lag_168h_mw` features, `target_value_mw` label) only when both exact lags exist, without routing through the published one-feature builder, split, training, or scoring. Offline richer chronological split: `split_consumer_load_lag_24h_168h_feature_rows_chronologically` partitions those already-built two-lag rows at an explicit UTC cutoff into `training_rows` (`target_timestamp < cutoff`) and `evaluation_rows` (`target_timestamp >= cutoff`) without rebuilding features or training a model. Offline richer OLS fit: `fit_consumer_load_lag_24h_168h_linear_regression` consumes already-built two-lag training rows and returns signed `lag_24h_coefficient`, `lag_168h_coefficient`, and `intercept_mw` without predicting or scoring. Offline richer OLS evaluation prediction: `predict_consumer_load_lag_24h_168h_linear_regression` applies those already-fitted parameters to already-built evaluation rows and returns `ConsumerLoadLag24h168hLinearRegressionPrediction` values without calculating metrics. Offline richer trained OLS MAE: `evaluate_consumer_load_lag_24h_168h_linear_regression_mae` consumes those already-produced prediction artifacts and returns `ConsumerLoadLag24h168hLinearRegressionMAEResult` (`case_count`, `mae_mw`) without fitting, repredicting, comparing against persistence or one-feature OLS, or selecting a production model. Offline aligned one-feature-versus-two-feature comparison: `compare_consumer_load_lag_24h_vs_lag_24h_168h_ols_mae` aligns already-produced one-feature predictions with already-produced two-feature predictions on the same consumer, timestamps, and actual MW labels, then delegates to the published MAE evaluators and returns `ConsumerLoadLag24hVsLag24h168hOLSMAEComparison` without choosing a production model. Offline aligned persistence-versus-two-feature comparison: `compare_consumer_load_persistence_vs_lag_24h_168h_ols_mae` aligns already-produced persistence cases with already-produced two-feature OLS predictions on the same consumer, timestamps, and actual MW labels, then delegates to the published persistence and two-feature MAE evaluators and returns `ConsumerLoadPersistenceVsLag24h168hOLSMAEComparison` without choosing a production model. Offline aligned three-way comparison: `compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae` aligns already-produced persistence cases with already-produced one-feature and two-feature OLS predictions on the same consumer, timestamps, and actual MW labels, then delegates to the published persistence, one-feature, and two-feature MAE evaluators and returns `ConsumerLoadPersistenceVsLag24hVsLag24h168hOLSMAEComparison` without choosing a production model and without calling pairwise comparison functions. Candidate live adapter: `Lag24h168hOLSConsumerLoadForecastModel` applies already-fitted two-feature OLS parameters to exact `T - 24h` and `T - 168h` request history and returns canonical `LoadForecastPoint` values; negative finite raw predictions fail closed before DTO construction; it is not a selected production model. Invoked by Consumer Load Forecast Agent only after future wiring. |
| DAM price forecast numbers | `ml/price_forecast` behind application ports, invoked by DAM Price Forecast Agent. Current unwired `ml/dam_price` artifacts: `PreviousDayPersistenceDAMPriceForecastModel` (exact `T - 24h` persistence baseline) and `Lag24h168hOLSDAMPriceForecastModel` (Chunk 187 exact `T - 24h` / `T - 168h` Decimal OLS live candidate), plus offline evaluation slices — exact 24-hour lag feature rows, explicit-cutoff chronological split, one-feature Decimal OLS fit, and offline Decimal OLS evaluation prediction (`DAMPriceLag24hLinearRegressionPrediction`). None of them is a selected champion, a LightGBM/XGBoost adapter, or wired to the DAM Price Forecast Agent. |
| Regulatory interpretation, news sense-making | LLM-backed application agents |
| Bid quantities and prices | Deterministic application/domain services using ML outputs and constraints |
| Graph routing, retries, fallback | Chief Orchestrator Agent / LangGraph |

An LLM may summarize why a forecast looks unusual. It may not generate the forecast.

## LangGraph orchestration boundary

A LangGraph runtime now exists in the application orchestration layer. Application-owned `WorkflowState` from Chunk 27 remains the authoritative graph schema. Factory `build_workflow_graph(*, regulatory_intelligence_node: RegulatoryIntelligenceWorkflowNodeAdapter, parallel_ingestion_step: ParallelIngestionWorkflowStep, parallel_ingestion_failure_runtime_handler: ParallelIngestionFailureRuntimeHandlingService, forecasting_step: ForecastingWorkflowStep, forecasting_failure_runtime_handler: ForecastingFailureRuntimeHandlingService)` constructs and compiles a fresh graph on every call. The Regulatory node adapter, Phase 2 workflow step, outer Phase 2 runtime failure handler, Phase 3 forecasting step, and outer Phase 3 runtime failure handler are required through keyword-only dependency injection. Current topology is:

```text
                         ┌→ regulatory_intelligence → END
START → workflow_entry ──┼→ parallel_ingestion
                         │       │
                         │       ├→ ingestion/running
                         │       │      ↓
                         │       │  parallel_ingestion_success_transition
                         │       │      ↓
                         │       │     END
                         │       │
                         │       └→ ingestion/failed → END
                         │
                         └→ forecasting
                                │
                                ├→ forecasting/running
                                │      ↓
                                │  forecasting_success_transition
                                │      ↓
                                │     END
                                │
                                └→ forecasting/failed → END
```

Entry routing is fail-closed: `CONTRACT` / `RUNNING` goes to Regulatory; `INGESTION` / `RUNNING` goes to Parallel Ingestion; `FORECASTING` / `RUNNING` goes to Forecasting; every other phase/status combination raises `InvalidRequestError`. `workflow_entry` is an internal async no-op: it does not call an agent, change phase or status, append diagnostics, perform I/O, persist state, or consult `FailurePolicyPort`. `regulatory_intelligence` is a thin async node whose only application behavior is `await regulatory_intelligence_node.run(state)`. That already-composed Chunk 116 adapter remains framework-neutral; LangGraph imports stay isolated to `graph.py`. Regulatory execution returns the original `CONTRACT` / `RUNNING` `WorkflowState` and the graph then ends. There is no Pricing & Sales node and no CONTRACT→INGESTION transition. `parallel_ingestion` is a thin async node whose application behavior is `await parallel_ingestion_step.run(state)` and, on `BaseExceptionGroup` only, `await parallel_ingestion_failure_runtime_handler.handle(state=state, failure_group=failure_group)`. `parallel_ingestion_success_transition` is a thin async node whose only application behavior is to apply `advance_after_parallel_ingestion(state)` and return that `WorkflowState`. `forecasting` is a thin async node whose application behavior is `await forecasting_step.run(state)` and, on `BaseExceptionGroup` only, `await forecasting_failure_runtime_handler.handle(state=state, failure_group=failure_group)`. `forecasting_success_transition` is a thin async node whose only application behavior is to apply `advance_after_forecasting(state)` and return that `WorkflowState`. The graph does not construct plans, record success, call agents, inspect exception-group leaves, or reimplement phase/status assignment. A successful Phase-3 graph run therefore ends at `RISK_AND_BID` / `RUNNING`. A one-attributed Phase-3 failure group terminates at `forecasting`/`failed`. A one-attributed Phase-2 failure group terminates at `ingestion`/`failed`. Direct non-group exceptions still propagate. Compilation is plain (no checkpointer, store, cache, or interrupt). There is no API composition wiring. Direct project dependency is `langgraph>=1.2.11,<1.3`. Direct `langchain` and LLM-provider packages are not project dependencies. Project source must not import `langchain` or `langchain_core`.

Graph nodes must remain thin: they load canonical snapshots, call an agent or use case through application abstractions, write canonical snapshots, and record diagnostics. Nodes depend on application abstractions, not on concrete infrastructure or ML packages. The current Regulatory node depends only on `RegulatoryIntelligenceWorkflowNodeAdapter`. The current Phase 2 node depends only on `ParallelIngestionWorkflowStep` and `ParallelIngestionFailureRuntimeHandlingService`. The Phase-2 success-transition node depends only on `advance_after_parallel_ingestion`. The current Phase 3 node depends only on `ForecastingWorkflowStep` and `ForecastingFailureRuntimeHandlingService`. The Phase-3 success-transition node depends only on `advance_after_forecasting`. The graph itself still does not know the executor, context implementation, five agents, forecast agents, model ports, infrastructure, storage, `fail_after_forecasting`, or lower-level failure internals. Conditional routing exists after `workflow_entry`, after Phase 2, and after Phase 3. The graph captures, delegates, and routes; it does not extract, classify, select, look up attempts, invoke policy, or execute `fail_after_forecasting`.

The current Phase 3/4 orchestration foundation is twenty-four application-owned seams:

1. Agent execution contract (`AgentName`, `AgentPort`)
2. Immutable framework-neutral `WorkflowState`
3. LangGraph runtime (`START → workflow_entry`, then contract/running → Regulatory → `END`, ingestion/running → parallel ingestion then success or terminal-failure routing, or forecasting/running → `forecasting` then success or terminal-failure routing)
4. Framework-neutral failure-policy decision hook (`FailureAction`, `FailurePolicyContext`, `FailurePolicyPort`)
5. Framework-neutral parallel-ingestion contracts (`ParallelIngestionPlan` → `ParallelIngestionExecutionPort` → `ParallelIngestionSuccess`)
6. Concrete LangGraph-free concurrent executor (`ConcurrentParallelIngestionExecutor`)
7. Framework-neutral parallel-ingestion workflow-context boundary (`ParallelIngestionWorkflowContextPort`)
8. Framework-neutral Phase 2 workflow step (`ParallelIngestionWorkflowStep`)
9. Framework-neutral successful Phase 2 control-state transition (`advance_after_parallel_ingestion`)
10. Framework-neutral terminal Phase 2 failure transition (`fail_parallel_ingestion`)
11. Phase-2-specific failure-policy decision boundary (`ParallelIngestionFailureDecisionService`)
12. Phase-2-specific failure-policy context construction (`build_parallel_ingestion_failure_policy_context`)
13. Phase-2-specific terminal `FAIL` action execution (`execute_parallel_ingestion_failure_action`)
14. Phase-2-specific prepared failure-handling composition (`ParallelIngestionFailureHandlingService`)
15. Phase-2-specific agent-failure attribution (`ParallelIngestionAgentFailure`)
16. Phase-2-specific ExceptionGroup attributed-leaf extraction (`extract_parallel_ingestion_agent_failures`)
17. Phase-2-specific sanitized one-leaf failure classification (`classify_parallel_ingestion_agent_failure` / `ParallelIngestionFailureFact`)
18. Phase-2-specific tuple-level failure-fact classification (`classify_parallel_ingestion_agent_failures`)
19. Phase-2-specific failure-fact selection contract (`ParallelIngestionFailureSelectionPort`)
20. Phase-2-specific attempt-number source contract (`ParallelIngestionAttemptNumberPort`)
21. Phase-2-specific failure-policy context resolution service (`ParallelIngestionFailureContextResolutionService`)
22. Phase-2-specific failure-context preparation service (`ParallelIngestionFailureContextPreparationService`)
23. Phase-2-specific initial terminal-fail failure policy (`InitialParallelIngestionFailurePolicy`)
24. Phase-2-specific runtime failure-handling composition (`ParallelIngestionFailureRuntimeHandlingService`)

No current node calls the failure policy. No current node calls `fail_parallel_ingestion`. No current node calls `ParallelIngestionFailureDecisionService`. No current node calls `build_parallel_ingestion_failure_policy_context`. No current node calls `ParallelIngestionFailureContextResolutionService`. No current node calls `ParallelIngestionFailureContextPreparationService`. No current node calls `InitialParallelIngestionFailurePolicy`. No current node calls `execute_parallel_ingestion_failure_action`. No current node calls `ParallelIngestionFailureHandlingService`. No current node interprets `ParallelIngestionAgentFailure`. No current node calls `extract_parallel_ingestion_agent_failures`. No current node calls `extract_forecasting_agent_failures`. No current node calls `classify_forecasting_agent_failure`. No current node calls `classify_forecasting_agent_failures`. No current node calls `ForecastingFailureSelectionPort`. No current node calls `StrictSingleForecastingFailureSelector`. No current node calls `ForecastingAttemptNumberPort`. No current node calls `build_forecasting_failure_policy_context`. No current node calls `ForecastingFailureContextResolutionService`. No current node calls `ForecastingFailureContextPreparationService`. No current node calls `InitialForecastingAttemptNumberSource`. No current node calls `InitialForecastingFailurePolicy`. No current node calls `ForecastingFailureDecisionService`. No current node calls `execute_forecasting_failure_action`. No current node calls `ForecastingFailureHandlingService`. The forecasting node injects `ForecastingFailureRuntimeHandlingService` and does not reconstruct its internals. No current node calls `classify_parallel_ingestion_agent_failure`. No current node calls `classify_parallel_ingestion_agent_failures`. No current node calls `ParallelIngestionFailureSelectionPort`. No current node calls `StrictSingleParallelIngestionFailureSelector`. No current node calls `ParallelIngestionAttemptNumberPort`. No current node calls `InitialParallelIngestionAttemptNumberSource`. No retries or fallbacks execute. The graph injects `ParallelIngestionWorkflowStep`, `ParallelIngestionFailureRuntimeHandlingService`, `ForecastingWorkflowStep`, and `ForecastingFailureRuntimeHandlingService`. It catches only `BaseExceptionGroup` at the Phase 2 and Phase 3 step boundaries and delegates that group plus the original `WorkflowState` to the corresponding runtime handler. It does not import the plan, execution port, success aggregate, executor, context port, `FailurePolicyPort`, `fail_parallel_ingestion`, `ParallelIngestionFailureDecisionService`, `build_parallel_ingestion_failure_policy_context`, `ParallelIngestionFailureContextResolutionService`, `ParallelIngestionFailureContextPreparationService`, `InitialParallelIngestionFailurePolicy`, `execute_parallel_ingestion_failure_action`, `ParallelIngestionFailureHandlingService`, `ParallelIngestionAgentFailure`, `extract_parallel_ingestion_agent_failures`, `classify_parallel_ingestion_agent_failure`, `classify_parallel_ingestion_agent_failures`, `ParallelIngestionFailureSelectionPort`, `StrictSingleParallelIngestionFailureSelector`, `ParallelIngestionAttemptNumberPort`, or `InitialParallelIngestionAttemptNumberSource`. The executor remains an application-layer coordinator. When a Phase 2 agent raises, `ConcurrentParallelIngestionExecutor` attributes that leaf as `ParallelIngestionAgentFailure` and native TaskGroup aggregation still propagates. Application-owned `extract_parallel_ingestion_agent_failures` can extract those attributed leaves from the aggregated group; the graph does not call it. Application-owned `classify_parallel_ingestion_agent_failure` can turn one extracted leaf into a sanitized `ParallelIngestionFailureFact`; the graph does not call it. Application-owned `classify_parallel_ingestion_agent_failures` can classify an already-extracted attributed-failure tuple by delegating to that one-leaf classifier; the graph does not call it. Application-owned `ParallelIngestionFailureSelectionPort` is the typed seam that can resolve that sanitized fact tuple to one fact; Chunk 57 implements the unambiguous one-fact case with `StrictSingleParallelIngestionFailureSelector`, simultaneous multi-failure selection remains unresolved, and the graph does not call either. Application-owned `ParallelIngestionAttemptNumberPort` is the typed seam that can return the current 1-based attempt for a workflow identity; Chunk 58 implements the no-retry case with `InitialParallelIngestionAttemptNumberSource` that always returns `1`, retry-capable tracking remains unresolved, and the graph does not call either. Application-owned `ParallelIngestionFailureContextResolutionService` can compose a sanitized fact tuple, that selection port, that attempt-number port, and the published context builder into one `FailurePolicyContext`; the strict selector and initial attempt source exist but are not auto-wired, and the graph does not call it. Application-owned `ParallelIngestionFailureContextPreparationService` can compose a `BaseExceptionGroup` through extraction, tuple classification, and that resolution service into one `FailurePolicyContext`; it does not invoke policy or execute an action, and the graph does not call it. Application-owned `InitialParallelIngestionFailurePolicy` can decide `FailureAction.FAIL` for every valid context without inspecting fields or executing the action; the graph does not call it. Application-owned `ParallelIngestionFailureRuntimeHandlingService` composes a `WorkflowState` plus `BaseExceptionGroup` through preparation then existing handling into a terminal `ingestion`/`failed` snapshot on the supported single-failure path; the graph injects this outer service and does not reconstruct its internals. The context port remains Protocol-only in application. Infrastructure provides a process-local `InMemoryParallelIngestionWorkflowContext` that is not wired into the graph or `create_app()`. A successful Phase 2 graph path ends at `forecasting`/`running` without entering the forecasting node. A successful Phase 3 graph path starting from `forecasting`/`running` invokes `ForecastingWorkflowStep` and then `forecasting_success_transition`, so it ends at `risk_and_bid`/`running`. A one-attributed Phase-3 failure group terminates at `forecasting`/`failed` through the injected runtime handler. Direct non-group exceptions still propagate. The remaining runtime gap is retry-capable tracking, multi-failure policy, retry/fallback execution, diagnostics mapping, durable orchestration state, concrete forecasting execution, and production/durable forecasting context.

Current Phase 2 application composition (delegated by the graph node):

```text
WorkflowState.workflow_id
  → ParallelIngestionWorkflowContextPort.resolve_plan(...)
  → ParallelIngestionExecutionPort.execute(...)
  → ParallelIngestionWorkflowContextPort.record_success(...)
  → same WorkflowState
```

`ParallelIngestionWorkflowStep` coordinates that sequence. It depends only on the two application ports. It returns the original `WorkflowState` object unchanged and performs no phase/status transition. Failures propagate naturally. There is no retry, fallback, or degraded policy. Infrastructure `InMemoryParallelIngestionWorkflowContext` exists as an unwired local/dev adapter. There is no API/composition wiring.

Chunk 44 adds that first concrete context adapter in infrastructure. Application still owns `ParallelIngestionWorkflowContextPort`. `InMemoryParallelIngestionWorkflowContext` structurally implements it without inheriting the Protocol:

```text
Mapping[str, ParallelIngestionPlan]
  → InMemoryParallelIngestionWorkflowContext
  → resolve_plan / record_success
```

The constructor makes a shallow copy of the caller mapping and keeps the supplied plan objects by identity. Unknown workflow IDs fail closed as `ResourceNotFoundError`. First success write stores the exact object. Equal retries are idempotent no-ops and keep the originally stored object. Differing content for the same workflow ID is `ConflictError` and does not last-write-win. `asyncio.Lock` serializes check-and-write inside one process only. There is no durability, no cross-process guarantee, and no Redis/PostgreSQL decision. The adapter is not imported by `graph.py` or `create_app()`.

Chunk 42 adds the Phase-2-specific success transition outside both `WorkflowState` and LangGraph:

```text
ingestion / running
  → advance_after_parallel_ingestion(state)
  → forecasting / running
```

The function requires `WorkflowPhase.INGESTION` and `WorkflowStatus.RUNNING`. It returns a new frozen snapshot via `dataclasses.replace`, preserving `workflow_id`, `portfolio_id`, `delivery_date`, `correlation_id`, and `diagnostics`. Any other phase or status fails closed as `InvalidRequestError`. LangGraph node `parallel_ingestion_success_transition` applies this function after a successful workflow step. The successful Phase 2 graph path ends at `forecasting`/`running` and does not continue into the Chunk 128 `forecasting` node.

Chunk 45 adds the matching Phase-2-specific terminal failure transition outside both `WorkflowState` and LangGraph:

```text
ingestion / running
  → fail_parallel_ingestion(state)
  → ingestion / failed
```

The function requires the same `INGESTION` / `RUNNING` precondition. It returns a new frozen snapshot via `dataclasses.replace` with `phase` still `INGESTION` and `status` `FAILED`. Identity, delivery date, correlation ID, and diagnostics are preserved exactly; diagnostics are neither appended nor cleared. The function does not accept an exception argument, does not consult `FailurePolicyPort`, and does not imply retry, fallback, degraded continuation, or Phase 3. Any other phase or status fails closed as `InvalidRequestError`. LangGraph does not call this function. If the workflow step raises today, the exception still propagates.

Chunk 46 adds the Phase-2-specific failure-policy decision boundary. It owns only policy decision, not context construction and not action execution.

Chunk 47 adds the matching Phase-2-specific context constructor. It owns only published-context construction from already-sanitized typed facts:

```text
1. runtime failure occurs
2. caller obtains sanitized typed failure facts
3. build_parallel_ingestion_failure_policy_context(...)
     → published FailurePolicyContext
4. ParallelIngestionFailureDecisionService.decide(context)
     → FailurePolicyPort.decide(context)
5. published FailureAction is returned unchanged
6. execute_parallel_ingestion_failure_action(...)
     → for FAIL, fail_parallel_ingestion(state)
```

Steps 1→2 remain unimplemented as orchestration behavior. Chunk 48 implements step 6 only for `FAIL`. `RETRY` and `FALLBACK` fail closed as not implemented. Chunk 49 composes steps 4→6 when a caller already holds a sanitized `FailurePolicyContext` and a `WorkflowState`. Application-owned `build_parallel_ingestion_failure_policy_context(*, phase, error_code, attempt_number, agent_name=None) -> FailurePolicyContext` calls the published constructor once. It does not accept `Exception` / `BaseException` / traceback, does not inspect exception class or message, does not invent an `AgentName`, does not extract fields from `WorkflowState`, and does not call the decision service or `fail_parallel_ingestion`. `agent_name` keeps the published optional default of `None`. LangGraph does not import or call this function.

Application-owned `ParallelIngestionFailureDecisionService` injects exactly `FailurePolicyPort`. `async decide(context: FailurePolicyContext) -> FailureAction` awaits the published port operation once and returns that action unchanged. The service does not construct `FailurePolicyContext`. There is no concrete policy class. LangGraph does not import or call this service. If the injected policy raises an existing application exception, that exception propagates unchanged; there is no default action.

Chunk 26 introduced the framework-neutral agent invocation seam that future graph nodes must use:

```text
Application orchestration
        ↓
AgentPort[TRequest, TResult]
        ↓
Concrete application agent
        ↓
narrow application ports
        ↓
infrastructure / ML implementations
```

`AgentName` is the closed set of 13 canonical identities from `AGENTS.md`. `AgentPort` is a generic `typing.Protocol`. The only shared operations are identity (`name`) and `async run(request)`. There is no retry, fallback, registry, or base class. Concrete agents satisfy the protocol structurally. Infrastructure, ML, FastAPI, n8n, and vendor SDK types must not cross this interface.

LangGraph ≠ agent interface. The skeleton does not invoke agents. At the skeleton checkpoint, application agents remained outside API composition. The five Phase 2 agents remain unwired from direct LangGraph calls. Regulatory Intelligence is also unwired from the graph. Consumer Load Forecast and DAM Price Forecast remain unwired from the graph. When later chunks add agent nodes, LangGraph must call them through `AgentPort`; it does not define agent contracts.

Chunk 27 introduced the framework-neutral application workflow snapshot. LangGraph consumes that contract as `state_schema`; it does not define a second state object. `WorkflowState` still has no transition methods and no persistence. Phase-specific canonical output slices remain deferred. Chunk 41 adds a thin Phase 2 node that delegates to `ParallelIngestionWorkflowStep`; the graph still does not call `AgentPort` directly. Chunk 42 adds `advance_after_parallel_ingestion` outside the snapshot type. Chunk 43 wires that function into node `parallel_ingestion_success_transition`.

```text
WorkflowState
  workflow_id / portfolio_id / delivery_date / correlation_id
  phase: WorkflowPhase
  status: WorkflowStatus
  diagnostics: tuple[AdapterDiagnostic, ...]
```

`WorkflowPhase` is exactly the five documented business phases (`contract`, `ingestion`, `forecasting`, `risk_and_bid`, `settlement`). `WorkflowStatus` is coarse lifecycle vocabulary (`pending`, `running`, `succeeded`, `failed`). The graph runtime consumes this contract rather than redefining it. The snapshot has construction-time validation only: no reducers, no `advance()` helpers, and no Redis/PostgreSQL checkpointing.

Chunk 29 introduced the framework-neutral failure-policy decision hook. It answers whether a sanitized application failure should be retried, diverted to a separately defined fallback path, or failed. It does not execute those actions. `FailurePolicyContext` carries only `phase`, sanitized `error_code`, 1-based `attempt_number`, and optional `AgentName`. Raw exceptions do not cross this contract. LangGraph does not own it. Chunk 47 constructs that published context from caller-supplied typed facts. Chunk 46 composes the hook for Phase 2: `ParallelIngestionFailureDecisionService` accepts an already-constructed context and delegates to `FailurePolicyPort.decide`. Chunk 48 executes terminal `FAIL` by delegating to `fail_parallel_ingestion`. Chunk 49 composes decision then action execution for an already-built context. Exception capture and retry/fallback execution remain deferred. The runtime gap still begins before sanitized failure facts exist.

Future execution interaction (not implemented):

```text
future failed operation
  → future sanitized typed failure facts
  → build_parallel_ingestion_failure_policy_context(...)
  → FailurePolicyContext
  → ParallelIngestionFailureDecisionService.decide(...)
  → FailurePolicyPort.decide(...)
  → RETRY | FALLBACK | FAIL
  → execute_parallel_ingestion_failure_action(...)
  → FAIL delegates to fail_parallel_ingestion
```

Prepared composition (LangGraph-free, unwired; does not close the runtime gap):

```text
WorkflowState + already-built FailurePolicyContext
  → ParallelIngestionFailureHandlingService.handle
  → ParallelIngestionFailureDecisionService.decide
  → execute_parallel_ingestion_failure_action
```

Conceptual future graph (not implemented):

```
Contract phase
  → parallel ingestion phase
  → ML forecasting phase
  → portfolio / risk
  → trading strategy
  → market-clearing input / result
  → settlement
```

Chunk 257 implements the **Chief Orchestrator Agent** for offline application coordination from prepared CONTRACT evidence through hypothetical proposal production. It delegates to the existing terminal graph slices and application continuations. The application gate owns entry into ingestion. Production composition and complete five-phase coordination remain pending. Retries, fallback, and Phase 5 entry are outside the implemented scope. Phase 5 entry requires a separately approved evidence and authority boundary. It does not embed market formulas or ML training. Current graph topology is `START → workflow_entry`, then contract/running → `regulatory_intelligence` → `END`, or ingestion/running → `parallel_ingestion` then `ingestion`/`running` → `parallel_ingestion_success_transition` → `END` or `ingestion`/`failed` → `END`, or forecasting/running → `forecasting` then `forecasting`/`running` → `forecasting_success_transition` → `END` or `forecasting`/`failed` → `END`. The following implementation notes describe earlier checkpoints. The Chunk 29 policy hook is not wired into that graph. Chunk 46 decision service is not wired into that graph. Chunk 47 context builder is not wired into that graph. Chunk 48 action executor is not wired into that graph. Chunk 49 prepared failure-handling composition is not wired into that graph. Chunk 50 agent-failure attribution exists only at the concurrent executor boundary and is not graph-caught. Chunk 51 attributed-leaf extraction exists as a LangGraph-free helper and is not graph-caught. Chunk 52 sanitized one-leaf classification exists as a LangGraph-free helper and is not graph-caught. Chunk 53 tuple-level classification composition exists as a LangGraph-free helper and is not graph-caught. Chunk 54 failure-fact selection contract exists as a LangGraph-free Protocol and is not graph-caught. Chunk 57 adds a LangGraph-free `StrictSingleParallelIngestionFailureSelector` that implements that contract only for the unambiguous one-fact case; zero or multiple facts fail closed, and the graph does not import or call it. There is no first/last/agent/error/severity winner, no deduplication, and no aggregation. Simultaneous multi-failure resolution remains unresolved. Chunk 55 attempt-number source contract exists as a LangGraph-free Protocol and is not graph-caught. Chunk 58 adds a LangGraph-free `InitialParallelIngestionAttemptNumberSource` that implements that contract by returning exactly `1`; it is not a tracker, has no increment/reset/persistence, and the graph does not import or call it. Retry-capable attempt tracking remains unresolved. Chunk 56 failure-policy context resolution service exists as a LangGraph-free composition and is not graph-caught; it is not auto-wired to the strict selector or to the initial attempt source. Chunk 59 adds a LangGraph-free `ParallelIngestionFailureContextPreparationService` that composes extraction → tuple classification → context resolution from a `BaseExceptionGroup` into `FailurePolicyContext`; it does not invoke policy or execute an action, and the graph does not import or call it. Chunk 60 adds a LangGraph-free `InitialParallelIngestionFailurePolicy` that structurally satisfies `FailurePolicyPort` and returns exactly `FailureAction.FAIL` for every valid context without inspecting fields or executing the action; the graph does not import or call it. Chunk 61 adds a LangGraph-free `ParallelIngestionFailureRuntimeHandlingService` that composes failure-context preparation with existing failure handling from `WorkflowState` plus `BaseExceptionGroup`; it does not duplicate exception interpretation, policy, or action ownership. Chunk 62 injects that outer service into LangGraph, catches only `BaseExceptionGroup` at the Phase 2 step boundary, and routes `ingestion`/`failed` to `END`. Successful Phase 2 control-state transition is applied; the terminal Phase 2 failure transition exists and is applied through the runtime handler on the supported single-failure path, but the graph does not call `fail_parallel_ingestion` or lower-level failure internals directly. Chunk 128 injects `ForecastingWorkflowStep` on `forecasting`/`running`. Chunk 129 applies `advance_after_forecasting` in node `forecasting_success_transition`. Direct non-group exceptions still propagate. Gaps recorded at those checkpoints included retry-capable tracking, multi-failure policy, retry/fallback execution, diagnostics mapping, durable orchestration state, concrete forecasting execution, LangGraph wiring of `StrictSingleForecastingFailureSelector`, LangGraph wiring of `ForecastingAttemptNumberPort`, and remaining forecasting failure handling. The Chunk 257 offline tests supply process-local contexts through the graph slices, readers, and proposal stack.

Chunk 30 introduced the first concrete application agent. Current path:

```text
WeatherAndRenewableForecastRequest
  → WeatherAndRenewableForecastAgent
  → WeatherRecordSourcePort
  → tuple[WeatherRecord, ...]
  → WeatherAndRenewableForecastResult
```

Future provider acquisition must remain:

```text
external weather source
  → infrastructure ACL adapter
  → canonical WeatherRecord
  → WeatherRecordSourcePort
  → Weather agent
```

After Chunk 30, one concrete Weather agent existed and remained unwired. No weather provider exists. No weather persistence exists. No retry/fallback execution exists.

Chunk 31 introduced the second concrete application agent. Current path:

```text
HydroResourcesRequest
  → HydroResourcesAgent
  → HydroRecordSourcePort
  → tuple[HydroRecord, ...]
  → HydroResourcesResult
```

Future provider acquisition must remain:

```text
external hydro source
  → infrastructure acquisition / ACL
  → canonical HydroRecord
  → HydroRecordSourcePort
  → HydroResourcesAgent
```

The Hydro application layer does not parse telemetry or files. It performs no hydrological computation. Existing optional `available_generation_mw` is consumed only if already present on a canonical `HydroRecord`. Generation Availability Agent is not called. The graph does not import this agent. No hydro provider exists. No hydro persistence exists.

Chunk 32 introduced the third concrete application agent. Current path:

```text
GenerationAvailabilityRequest
  → GenerationAvailabilityAgent
  → GenerationAvailabilityRecordSourcePort
  → tuple[GenerationAvailabilityRecord, ...]
  → GenerationAvailabilityResult
```

Future provider acquisition must remain:

```text
external generation / outage source
  → infrastructure acquisition / ACL
  → canonical GenerationAvailabilityRecord
  → GenerationAvailabilityRecordSourcePort
  → GenerationAvailabilityAgent
```

The Generation application layer does not parse vendor outage or plant-availability sources. It performs no capacity calculation and no status inference. It does not assume a missing plant/unit is available, unavailable, or irrelevant. It does not implement fleet-completeness policy. It does not derive `GenerationAvailabilityRecord` from `HydroRecord`. The graph does not import this agent. No generation provider exists. No generation persistence exists.

Chunk 33 introduced the fourth concrete application agent. Current path:

```text
NewsIntelligenceRequest
  → NewsIntelligenceAgent
  → NewsEventSourcePort
  → tuple[NewsEvent, ...]
  → NewsIntelligenceResult
```

Future provider acquisition must remain:

```text
external news/feed source
  → infrastructure acquisition / ACL
  → canonical NewsEvent
  → NewsEventSourcePort
  → NewsIntelligenceAgent
```

The News application layer does not parse HTML, RSS, or vendor payloads. No raw article/feed object enters application. The agent does not call an LLM or ML model. It does not summarize, classify, translate, or infer sentiment, relevance, or market impact. Canonical `headline`, `summary`, optional `category`, and optional `severity` pass through unchanged if already present on a valid `NewsEvent`. There is no News persistence and no News vector indexing. The graph does not import this agent. No news provider exists.

Chunk 34 introduced the fifth concrete application agent. Current path:

```text
MarketMonitoringRequest
  → MarketMonitoringAgent
  → MarketPriceRecordSourcePort
  → tuple[MarketPriceRecord, ...]
  → MarketMonitoringResult
```

Future provider acquisition must remain:

```text
external official/operator market source
  → infrastructure acquisition / ACL
  → canonical MarketPriceRecord
  → MarketPriceRecordSourcePort
  → MarketMonitoringAgent
```

The Market application layer does not parse operator reports, CSV, Excel, HTML, or vendor payloads. No raw market object enters application. Currency remains explicit on canonical `EnergyPrice`; there is no AMD default and no FX or price conversion. Interval duration and cadence are not assumed. Missing prices are not fabricated. Optional `volume_mwh` passes through unchanged. The agent does not forecast prices, does not construct `PriceForecastPoint`, and does not clear the market. Chunk 34 does not introduce a market-status model. There is no Market persistence. The graph does not import this agent. No market provider exists.

Chunk 63 introduced the sixth concrete application agent. Current path:

```text
RegulatoryIntelligenceRequest
  → RegulatoryIntelligenceAgent
  → DocumentVectorSearchPort.search(query)
  → tuple[ExtractedDocumentChunk, ...]
  → empty → RegulatoryIntelligenceResult(constraints=())
  → otherwise RegulatoryConstraintInferencePort.infer(chunks=...)
  → tuple[RegulatoryConstraint, ...]
  → RegulatoryIntelligenceResult
```

Future provider composition must remain:

```text
PDF/document acquisition
  → infrastructure extraction / ACL
  → ExtractedDocumentChunk
  → embedding / indexing (existing ports)
  → DocumentVectorSearchPort
  → RegulatoryIntelligenceAgent
  → RegulatoryConstraintInferencePort
  → canonical RegulatoryConstraint
```

The Regulatory application layer does not parse PDFs, call an LLM SDK, embed query text, or import Qdrant types. No prompt, provider, model, collection, score, or raw document crosses the agent boundary. Empty retrieval is fail-safe: no evidence yields no constraints, and inference is not invoked. The agent does not construct `RegulatoryConstraint` values and does not hardcode Armenian DAM rules. Application still has no OpenAI import. Chunk 64 added `DocumentQueryEmbeddingPort` as a separate application seam. Chunk 65 added `DocumentVectorSearchQueryPreparationService` as a separate composition of query text → query embedding → `DocumentVectorSearchQuery`. Chunk 66 added `RegulatoryIntelligenceQueryExecutionService` as the outer application composition of query text + limit → that preparation service → `RegulatoryIntelligenceRequest` → the unchanged agent → `RegulatoryIntelligenceResult`. Chunk 67 added API-owned `build_regulatory_intelligence_query_execution` as the object-construction root over the three published application ports. Chunk 68 added infrastructure `OpenAIDocumentQueryEmbeddingAdapter` behind `DocumentQueryEmbeddingPort`; application and the outer builder remain OpenAI-free. Chunk 69 added infrastructure `OpenAIRegulatoryConstraintInferenceAdapter` behind `RegulatoryConstraintInferencePort`; it converts structured OpenAI output into canonical `RegulatoryConstraint` after an infrastructure-local evidence-reference check. Application still depends only on the published inference port. Regulatory Intelligence still receives `DocumentVectorSearchQuery` and does not inject the embedding port or query-preparation service. Application does not import the outer builder. The graph and `create_app()` do not invoke this agent, the query-execution service, the Chunk 114 workflow step, the builder, or either OpenAI adapter. OpenAI client **construction capability** exists as typed settings plus a lazy factory; production client lifecycle, adapter injection, and model runtime selection remain absent. Actual regulatory RAG is not operational.

Chunk 119 introduced the seventh concrete application agent. Current path:

```text
ConsumerLoadForecastModelRequest
  → ConsumerLoadForecastAgent
  → ConsumerLoadForecastModelPort.forecast(...)
  → tuple[LoadForecastPoint, ...]
```

Current outer ML composition is:

```text
application agent
      ↓
application model port
      ↑
PreviousDayPersistenceConsumerLoadForecastModel
Lag24h168hOLSConsumerLoadForecastModel
```

The agent contains no numerical forecasting logic. It does not reconstruct `LoadForecastPoint` values, convert MW, fill missing points, retry, or call an LLM. Exact model-port exceptions propagate unchanged. `PreviousDayPersistenceConsumerLoadForecastModel` is the standalone offline walkthrough's deterministic exact `T - 24h` MW persistence baseline. `Lag24h168hOLSConsumerLoadForecastModel` is an unwired two-feature OLS candidate live adapter: it consumes already-fitted `ConsumerLoadLag24h168hLinearRegressionFit` and exact `T - 24h` / `T - 168h` history, does not fit during inference, fails closed on missing/duplicate lags and on non-finite or negative finite live predictions, admits exact `0.0`, does not clamp, and is not a selected/best/champion model. `build_previous_day_persistence_backtest_cases` is an unwired ML-owned offline evaluation transformation: it consumes canonical `ConsumptionRecord` history and returns chronological `PreviousDayPersistenceBacktestCase` values, not workflow state and not `LoadForecastPoint`. Missing exact historical pairs are skipped; mixed-consumer or duplicate-timestamp history fails closed. `evaluate_previous_day_persistence_mae` is an unwired ML-owned offline MAE evaluator: `PreviousDayPersistenceBacktestCase` → MAE evaluator → `PreviousDayPersistenceMAEResult`. Empty case tuples fail closed. MAE remains MW. RMSE/MSE/MAPE are not calculated. `build_consumer_load_lag_24h_feature_rows` is an unwired ML-owned offline supervised feature transformation:

```text
ConsumptionRecord history → ConsumerLoadLag24hFeatureRow
ConsumerLoadLag24hFeatureRow → explicit UTC cutoff → training_rows + evaluation_rows
training ConsumerLoadLag24hFeatureRow → OLS fit → slope + intercept_mw
fitted slope + intercept_mw + evaluation ConsumerLoadLag24hFeatureRow → OLS prediction
OLS prediction artifacts → MAE evaluation → case_count + mae_mw
aligned persistence cases + trained OLS predictions → MAE comparison → case_count + persistence_mae_mw + trained_ols_mae_mw
ConsumptionRecord history → ConsumerLoadLag24h168hFeatureRow
ConsumerLoadLag24h168hFeatureRow → explicit UTC cutoff → training_rows + evaluation_rows
training ConsumerLoadLag24h168hFeatureRow → two-feature OLS fit → lag_24h_coefficient + lag_168h_coefficient + intercept_mw
fitted two-feature parameters + evaluation ConsumerLoadLag24h168hFeatureRow → two-feature OLS prediction
two-feature OLS prediction artifacts → MAE evaluation → case_count + mae_mw
aligned one-feature OLS predictions + two-feature OLS predictions → MAE comparison → case_count + lag_24h_mae_mw + lag_24h_168h_mae_mw
aligned persistence cases + two-feature OLS predictions → MAE comparison → case_count + persistence_mae_mw + lag_24h_168h_mae_mw
aligned persistence cases + one-feature OLS predictions + two-feature OLS predictions → MAE comparison → case_count + persistence_mae_mw + lag_24h_mae_mw + lag_24h_168h_mae_mw
```

A row exists only for an exact pair: `lag_24h_mw` from `T - 24 hours` and `target_value_mw` from `T`. Missing exact historical pairs are skipped; mixed-consumer or duplicate-timestamp history fails closed. The feature builder consumes canonical `ConsumptionRecord` history directly and does not import backtest cases, MAE evaluation, or the Chunk 132 inference adapter. The chronological splitter consumes already-built `ConsumerLoadLag24hFeatureRow` values only: training is `target_timestamp < cutoff`; evaluation is `target_timestamp >= cutoff`; both partitions must be non-empty; malformed chronology and mixed consumers fail closed. It does not rebuild history, sort, shuffle, or split by ratio. The OLS fitter consumes already-built training `ConsumerLoadLag24hFeatureRow` values only: `lag_24h_mw` is the single feature, `target_value_mw` is the target, and the result is `slope` plus signed `intercept_mw`. Fewer than two rows and zero feature variance fail closed. A negative intercept is mathematically valid and is not clamped. The fitter does not import the split type, does not predict, and does not calculate metrics. The OLS predictor consumes already-fitted parameters plus already-built evaluation `ConsumerLoadLag24hFeatureRow` values only: `predicted_value_mw = slope * lag_24h_mw + intercept_mw`, evaluation identity and actual target are preserved, negative finite predictions are valid and are not clamped, and empty/mixed/malformed/non-finite inputs fail closed. The predictor does not rebuild history, fit, split, or calculate metrics. The OLS MAE evaluator consumes already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values only: MAE is the arithmetic mean of `|predicted_value_mw - actual_value_mw|`, `case_count` is the prediction tuple length, negative finite predictions are scored with ordinary absolute error, and empty/mixed/malformed/non-finite inputs fail closed. The evaluator does not fit, predict, rebuild features, split, inspect `ConsumptionRecord`, or compare against persistence. It does not reuse Chunk 134 persistence MAE types and does not introduce a generic metrics framework. The persistence-versus-trained OLS comparison consumes already-produced `PreviousDayPersistenceBacktestCase` values and already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values: fair comparison requires the same consumer, the same target timestamps, the same actual MW labels, and equal cohort size; after alignment it delegates to `evaluate_previous_day_persistence_mae` and `evaluate_consumer_load_lag_24h_linear_regression_mae` and returns `case_count`, `persistence_mae_mw`, and `trained_ols_mae_mw`. It does not fit, predict, rebuild features, split, reimplement MAE, or choose a production model. The 24h+168h feature builder consumes canonical `ConsumptionRecord` history directly into `ConsumerLoadLag24h168hFeatureRow`: a row exists only when exact observations exist at `T`, `T - 24 hours`, and `T - 168 hours`; missing either lag omits that target; mixed-consumer or duplicate-timestamp history fails closed; canonical MW is copied unchanged. It does not call the published Chunk 135 one-feature builder, does not impute missing lags, and does not split, train, predict, score, or compare. The 24h+168h chronological splitter consumes already-built `ConsumerLoadLag24h168hFeatureRow` values only: training is `target_timestamp < cutoff`; evaluation is `target_timestamp >= cutoff`; both partitions must be non-empty; malformed chronology and mixed consumers fail closed. It does not rebuild features, inspect raw history, sort, shuffle, split by ratio, or modify the published Chunk 136 one-feature splitter. The 24h+168h OLS fitter consumes already-built training `ConsumerLoadLag24h168hFeatureRow` values only: `lag_24h_mw` and `lag_168h_mw` are the two features, `target_value_mw` is the target, and the result is signed `lag_24h_coefficient`, `lag_168h_coefficient`, and `intercept_mw`. Fewer than three rows and a non-positive centered two-feature determinant fail closed. Negative coefficients and a negative intercept are mathematically valid and are preserved. The fitter does not import the Chunk 142 split type, does not call the Chunk 137 one-feature fitter, does not predict, and does not calculate metrics. The 24h+168h OLS predictor consumes already-fitted two-feature parameters plus already-built evaluation `ConsumerLoadLag24h168hFeatureRow` values only: `predicted_value_mw = intercept_mw + lag_24h_coefficient * lag_24h_mw + lag_168h_coefficient * lag_168h_mw`, evaluation identity and actual target are preserved, negative finite predictions are valid and are not clamped, and empty/mixed/malformed/non-finite inputs fail closed. The predictor does not rebuild history, fit, split, calculate metrics, or call the published Chunk 138 one-feature predictor. The 24h+168h OLS MAE evaluator consumes already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values only: MAE is the arithmetic mean of `|predicted_value_mw - actual_value_mw|`, `case_count` is the prediction tuple length, negative finite predictions are scored with ordinary absolute error, and empty/mixed/malformed/non-finite inputs fail closed. The evaluator does not fit, predict, rebuild features, split, inspect `ConsumptionRecord`, compare against persistence or one-feature OLS, or reuse Chunk 139 one-feature MAE types. It does not introduce a generic metrics framework. The one-feature-versus-two-feature OLS comparison consumes already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values and already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values: fair comparison requires the same consumer, the same target timestamps, the same actual MW labels, and equal cohort size; after alignment it delegates to `evaluate_consumer_load_lag_24h_linear_regression_mae` and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae` and returns `case_count`, `lag_24h_mae_mw`, and `lag_24h_168h_mae_mw`. It does not fit, predict, rebuild features, split, reimplement MAE, or choose a production model. The persistence-versus-two-feature OLS comparison consumes already-produced `PreviousDayPersistenceBacktestCase` values and already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values: fair comparison requires the same consumer, the same target timestamps, the same actual MW labels, and equal cohort size; after alignment it delegates to `evaluate_previous_day_persistence_mae` and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae` and returns `case_count`, `persistence_mae_mw`, and `lag_24h_168h_mae_mw`. It does not fit, predict, rebuild features, split, reimplement MAE, participate in one-feature OLS, form a three-way comparison, or choose a production model. The three-way persistence-versus-one-feature-versus-two-feature OLS comparison consumes already-produced `PreviousDayPersistenceBacktestCase` values, already-produced `ConsumerLoadLag24hLinearRegressionPrediction` values, and already-produced `ConsumerLoadLag24h168hLinearRegressionPrediction` values: fair comparison requires the same consumer, the same target timestamps, the same actual MW labels, and equal cohort size across all three cohorts; after alignment it delegates to `evaluate_previous_day_persistence_mae`, `evaluate_consumer_load_lag_24h_linear_regression_mae`, and `evaluate_consumer_load_lag_24h_168h_linear_regression_mae` and returns `case_count`, `persistence_mae_mw`, `lag_24h_mae_mw`, and `lag_24h_168h_mae_mw`. It does not fit, predict, rebuild features, split, reimplement MAE, call pairwise comparison functions, or choose a production model. There is no production LightGBM/XGBoost/sklearn adapter and no wider feature pipeline. The baseline, the backtest builder, the persistence MAE evaluator, the 24h feature-row builder, the chronological splitter, the OLS fitter, the OLS predictor, the trained OLS MAE evaluator, the aligned persistence-versus-trained comparison, the 24h+168h feature-row builder, the 24h+168h chronological splitter, the 24h+168h OLS fitter, the 24h+168h OLS predictor, the 24h+168h OLS MAE evaluator, the aligned one-feature-versus-two-feature comparison, the aligned persistence-versus-two-feature comparison, the aligned three-way persistence-versus-one-feature-versus-two-feature comparison, and the two-feature OLS candidate live adapter are not wired into the agent, API composition, FastAPI, LangGraph, or `ForecastingExecutionPort`. Infrastructure `InMemoryForecastingWorkflowContext` exists as an unwired local/dev structural implementation of `ForecastingWorkflowContextPort`. LangGraph injects already-composed `ForecastingWorkflowStep` on `FORECASTING`/`RUNNING` and then applies `advance_after_forecasting`.

Chunk 121 introduced the eighth concrete application agent. Current path:

```text
DAMPriceForecastModelRequest
  → DAMPriceForecastAgent
  → DAMPriceForecastModelPort.forecast(...)
  → tuple[PriceForecastPoint, ...]
```

The DAM agent contains no numerical forecasting logic. It does not reconstruct `PriceForecastPoint` or `EnergyPrice` values, convert currencies, fill missing timestamps, retry, or call an LLM. Exact model-port exceptions propagate unchanged. There is no production LightGBM/XGBoost/sklearn adapter and no feature pipeline. Infrastructure `InMemoryForecastingWorkflowContext` exists as an unwired local/dev structural implementation of `ForecastingWorkflowContextPort`. LangGraph injects already-composed `ForecastingWorkflowStep` on `FORECASTING`/`RUNNING` and then applies `advance_after_forecasting`.

Chunk 169 extended the application-owned `DAMPriceForecastModelRequest` so a future DAM Price ML adapter can construct complete canonical `PriceForecastPoint` values without inventing metadata. Canonical `PriceForecastPoint` requires `forecast_run_id`, `market_id`, `generated_at`, `target_timestamp`, and `price`, but the previously published DAM request carried only `market_id`, `currency`, `history`, and `target_timestamps`. The accepted ADR-141 Consumer Load precedent resolved the identical mismatch by extending the request DTO rather than generating identity inside ML, and Chunk 169 applies that same resolution to DAM Price. The request now has exactly six required fields in this order: `forecast_run_id: EntityId`, `generated_at: UtcDateTime`, `market_id: EntityId`, `currency: CurrencyCode`, `history: tuple[MarketPriceRecord, ...]`, and `target_timestamps: tuple[UtcDateTime, ...]`. Both identity values are caller-supplied: there are no defaults, no clock, no UUID generation, no random or secrets usage, no provider or model-version metadata, and no generic forecast-run context object. `forecast_run_id` is validated as a non-empty string; `generated_at` requires a timezone-aware `datetime` normalized through canonical `to_utc`, so naive values are rejected. Neither value is derived from `workflow_id`, `market_id`, currency, history, or target timestamps. Consumer Load and DAM Price are not declared to share a forecast-run identity, and `ForecastingPlan` gains no cross-request synchronization. `DAMPriceForecastModelPort.forecast(*, request) -> tuple[PriceForecastPoint, ...]`, `PriceForecastPoint`, `WorkflowState`, `ForecastingPlan`, and `DAMPriceForecastAgent` production semantics are all unchanged. Chunk 170 adds the first DAM numerical implementation: ML-owned, completely unwired `PreviousDayPersistenceDAMPriceForecastModel` in `energy_trading.ml.dam_price.previous_day_persistence`. It structurally implements `DAMPriceForecastModelPort` without inheriting it, exposes only async keyword-only `forecast(*, request) -> tuple[PriceForecastPoint, ...]`, and requires no constructor dependency. For every requested target `T` it computes the exact elapsed lag `T - timedelta(hours=24)`, requires exactly one `MarketPriceRecord` at that instant, and emits one `PriceForecastPoint` copying `price` unchanged from that record while passing `forecast_run_id`, `generated_at`, and `market_id` through from the request. Output order follows `target_timestamps` exactly and duplicate targets are not deduplicated. Missing or ambiguous exact lag fails closed with `InvalidRequestError`; there is no nearest-timestamp, previous-available, interpolation, resampling, weekly-lag, same-weekday, market-session, or partial-result path. Canonical negative prices are preserved, no currency conversion occurs, and no clock, UUID, or random source is used. It is a benchmark/reference baseline, not an Armenia-specific market claim, not a production-selected champion, and it remains unwired from the DAM agent, `ForecastingWorkflowStep`, `ParallelForecastingExecutionService`, LangGraph, API composition, and every lifespan. Chunk 171 adds ML-owned, unwired `PreviousDayPersistenceBacktestCase` and synchronous keyword-only `build_previous_day_persistence_backtest_cases(*, history) -> tuple[PreviousDayPersistenceBacktestCase, ...]` in `energy_trading.ml.dam_price.previous_day_persistence_backtest`. It derives historical evaluation cases directly from canonical `MarketPriceRecord` history instead of calling live inference, so no `forecast_run_id` or `generated_at` is fabricated. A case has exactly `market_id`, `target_timestamp`, `predicted_price`, and `actual_price`, and exists only for an exact `T` / `T - 24h` historical pair; near timestamps, interpolation, resampling, weekly lag, and session inference are not used. Candidates lacking an exact lag are skipped rather than raising, which intentionally differs from live requested-target inference, which fails closed. Output is sorted chronologically by target timestamp regardless of input order. Duplicate timestamps, mixed market identity, and mixed currency fail closed with sanitized `InvalidRequestError`. Canonical `EnergyPrice` values are copied unchanged, so negative prices on both sides survive and no FX, rounding, clamping, or volume weighting occurs. It calculates no residual or metric, introduces no generic backtest/metric framework, and remains unwired from agents, orchestration, LangGraph, API composition, and every lifespan; historical backtest cases are evaluation artifacts, not production forecasts. Chunk 172 adds ML-owned, unwired `PreviousDayPersistenceMAEResult` and synchronous keyword-only `evaluate_previous_day_persistence_mae(*, cases)`. It scores already-built `PreviousDayPersistenceBacktestCase` values only: it does not consume raw price history, rebuild pairs, or call live inference. The metric is exactly mean absolute error over canonical `EnergyPrice.amount_per_mwh`, kept in canonical `Decimal` with no float conversion, rounding, quantizing, clamping, or weighting; `abs` applies only to the error difference and never mutates a price input, so negative canonical prices on either side are scored normally. The result has exactly `case_count`, `currency`, and `mae_amount_per_mwh`. The cohort must belong to exactly one market and use exactly one currency, with predicted and actual currency agreeing inside every case; mixed markets and mixed currency fail closed with sanitized messages and no FX conversion. Target timestamps must be strictly increasing and unique in supplied order — the evaluator never sorts, deduplicates, or repairs malformed cohorts. No other metric is calculated, no generic metrics framework exists, and the evaluator remains unwired from agents, orchestration, LangGraph, API composition, and every lifespan. This MAE is evaluation machinery, not production forecasting and not a champion-selection decision. Chunk 173 begins a separate trained-model experiment path with ML-owned, unwired `DAMPriceLag24hFeatureRow` and synchronous keyword-only `build_dam_price_lag_24h_feature_rows(*, history)`. It consumes canonical `MarketPriceRecord` history directly and deliberately does not depend on the Chunk 170 live persistence adapter, the Chunk 171 backtest cases, or the Chunk 172 evaluator, so a future model family is not coupled to the persistence baseline. A row has exactly `market_id`, `currency`, `target_timestamp`, `lag_24h_amount_per_mwh`, and `target_amount_per_mwh`; the only numerical feature is the canonical `EnergyPrice.amount_per_mwh` observed at exactly `T - timedelta(hours=24)`, and the supervised label is the canonical amount at `T`. A target whose exact lag is absent is omitted rather than raising, which is offline feature-construction semantics rather than live inference semantics. Rows are sorted chronologically by target timestamp regardless of input order. Duplicate timestamps, mixed market identity, and mixed currency fail closed with sanitized `InvalidRequestError`, and the single shared currency is copied into every row. Canonical `FiniteDecimal` amounts are copied unchanged, so negative prices remain valid, and `volume_mwh` is ignored entirely. No calendar, weather, weekly, rolling, volatility, spread, or volume feature is constructed, no generic feature framework is introduced, and no split, fit, prediction, or metric exists. The builder remains unwired from agents, orchestration, LangGraph, API composition, and every lifespan; feature rows are offline training artifacts and not forecasts. Chunk 174 adds ML-owned, unwired `DAMPriceChronologicalFeatureSplit` and synchronous keyword-only `split_dam_price_feature_rows_chronologically(*, rows, cutoff)`. It partitions already-built Chunk 173 rows only: it does not consume `MarketPriceRecord`, does not call the feature builder, and does not alter any feature value. The cutoff is an explicit caller-supplied canonical `UtcDateTime` that is never derived from a ratio, statistic, clock, or seed. Training is exactly `target_timestamp < cutoff` and evaluation is exactly `target_timestamp >= cutoff`, with cutoff equality belonging to evaluation. Supplied rows must already be strictly chronological; duplicate and decreasing timestamps fail closed, and the splitter never sorts, reverses, deduplicates, or repairs input. Original row order is preserved inside both partitions and the existing row objects are reused unchanged. Empty input, an empty training partition, an empty evaluation partition, mixed markets, and mixed currencies all fail closed with sanitized messages. Feature and target amounts are opaque to the splitter, so negative prices require no special handling. No ratio-based, shuffled, randomized, seeded, or sklearn split tooling is used, no generic dataset framework is introduced, no model is fit or scored, and the splitter remains unwired from agents, orchestration, LangGraph, API composition, and every lifespan. A feature split is preparation, not model training. Chunk 175 adds the first learned DAM numerical artifact: ML-owned, unwired `DAMPriceLag24hLinearRegressionFit` and synchronous keyword-only `fit_dam_price_lag_24h_linear_regression(*, training_rows)`. It consumes already-built Chunk 173 feature rows directly, not the Chunk 174 split object, so split policy and estimation policy stay independently reviewable. The estimator is one-feature ordinary least squares with `x = lag_24h_amount_per_mwh` and `y = target_amount_per_mwh`: slope is the summed cross-deviation over the summed squared x-deviation around the means, and the intercept is `y_mean - slope * x_mean`. All arithmetic stays in canonical Decimal with no float conversion, rounding, quantization, scaling, standardization, normalization, or regularization. The result has exactly `slope` and `intercept_amount_per_mwh`, both finite Decimal; signed and zero values are valid and never clamped, and the intercept is an ML parameter rather than an `EnergyPrice` observation. At least two rows are required, a zero-variance feature cohort fails closed rather than returning a zero slope, one shared market and one shared currency are required, strict target chronology is required, and non-finite inputs or computed parameters fail closed. Decimal arithmetic signals are translated into the sanitized application error family rather than leaking a raw `DecimalException`. The fitter never sorts or repairs input and uses only the lag feature and target, so there is no volume, calendar, weather, weekly, or rolling feature. The fitter itself performs no prediction, metric, persistence comparison, or model selection, and it remains unwired from agents, orchestration, LangGraph, API composition, and every lifespan. Fitted parameters are not live inference. Chunk 176 adds the first offline DAM trained-model prediction: ML-owned, completely unwired `DAMPriceLag24hLinearRegressionPrediction` and synchronous keyword-only `predict_dam_price_lag_24h_linear_regression(*, fit, evaluation_rows)`. It applies already-fitted Chunk 175 Decimal OLS parameters to already-built Chunk 173 evaluation rows and does not consume the Chunk 174 split object, refit, rebuild history, call the feature builder, or score a metric. The prediction is exactly `fit.slope * row.lag_24h_amount_per_mwh + fit.intercept_amount_per_mwh`, kept in canonical Decimal with no float conversion, rounding, quantization, clamping, scaling, standardization, or currency conversion. The artifact has exactly `market_id`, `currency`, `target_timestamp`, `predicted_amount_per_mwh`, and `actual_amount_per_mwh`, all required and none defaulted; market identity, currency, target timestamp, and the actual target amount are copied unchanged, and supplied evaluation-row order is preserved exactly. Currency is carried as identity and semantic context only: no FX or exchange-rate conversion and no unit conversion occur, and the arithmetic never inspects currency. Negative finite predictions, negative lag values, negative actual prices, negative slopes, and negative intercepts all remain valid and are never clamped, and zero predictions are valid. The prediction is an offline evaluation value on a currency-qualified price scale, so it is neither `EnergyPrice` nor `PriceForecastPoint` and carries no `forecast_run_id` or `generated_at`. Empty evaluation rows, mixed markets, mixed currencies, duplicate target timestamps, decreasing target timestamps, non-finite fitted parameters, non-finite row values, and non-finite computed predictions all fail closed with sanitized `InvalidRequestError` messages that name no market, currency, timestamp, or raw price; only `DecimalException` is translated, never a broad exception. No MAE, RMSE, MAPE, residual, persistence comparison, champion, or model selection is implemented, and the predictor remains unwired from agents, orchestration, LangGraph, API composition, and every lifespan. Prediction artifacts are offline evaluation values, not live forecasts.

The offline DAM experiment now has two distinct supervised branches that share canonical history but not each other's contracts:

```text
one-feature branch (Chunks 173-178):
MarketPriceRecord history → DAMPriceLag24hFeatureRow
DAMPriceLag24hFeatureRow → explicit UTC cutoff → training_rows + evaluation_rows
training DAMPriceLag24hFeatureRow → Decimal OLS fit → slope + intercept_amount_per_mwh
fit + evaluation DAMPriceLag24hFeatureRow → offline Decimal prediction → predicted_amount_per_mwh + actual_amount_per_mwh
offline prediction cohort → currency-preserving Decimal MAE → case_count + currency + mae_amount_per_mwh

MarketPriceRecord history → persistence backtest cases → persistence MAE
    ↘
      aligned persistence-versus-trained OLS MAE comparison
    ↗
trained OLS MAE + trained OLS predictions

two-lag feature branch (Chunk 179 feature construction, Chunk 180 split, Chunk 181 fit, Chunk 182 offline prediction, Chunk 183 MAE evaluation, Chunk 184 and Chunk 185 aligned comparisons, Chunk 186 three-way aligned comparison):
MarketPriceRecord history → DAMPriceLag24h168hFeatureRow
DAMPriceLag24h168hFeatureRow + explicit UTC cutoff → DAMPriceLag24h168hChronologicalFeatureSplit
supplied DAMPriceLag24h168hFeatureRow training rows → DAMPriceLag24h168hLinearRegressionFit
fit + supplied DAMPriceLag24h168hFeatureRow evaluation rows → offline Decimal prediction → DAMPriceLag24h168hLinearRegressionPrediction
already-produced DAMPriceLag24h168hLinearRegressionPrediction cohort → currency-preserving Decimal MAE → DAMPriceLag24h168hLinearRegressionMAEResult

one-feature vs two-feature comparison (Chunk 184):
DAMPriceLag24hLinearRegressionPrediction cohort    → Chunk 177 one-feature MAE evaluator ↘
                                                     aligned side-by-side comparison → DAMPriceLag24hVsLag24h168hOLSMAEComparison   [no winner]
DAMPriceLag24h168hLinearRegressionPrediction cohort → Chunk 183 two-feature MAE evaluator ↗

persistence vs two-feature comparison (Chunk 185):
PreviousDayPersistenceBacktestCase cohort           → Chunk 172 persistence MAE evaluator ↘
                                                     aligned side-by-side comparison → DAMPricePersistenceVsLag24h168hOLSMAEComparison   [no winner]
DAMPriceLag24h168hLinearRegressionPrediction cohort → Chunk 183 two-feature MAE evaluator ↗

three-way persistence vs one-feature vs two-feature comparison (Chunk 186; calls the three evaluators directly, never the pairwise comparisons):
PreviousDayPersistenceBacktestCase cohort           → Chunk 172 persistence MAE evaluator  ↘
DAMPriceLag24hLinearRegressionPrediction cohort     → Chunk 177 one-feature MAE evaluator  → three aligned cohorts → DAMPricePersistenceVsLag24hVsLag24h168hOLSMAEComparison   [no winner, no selected model]
DAMPriceLag24h168hLinearRegressionPrediction cohort → Chunk 183 two-feature MAE evaluator  ↗
```

Chunk 177 completes that offline progression with ML-owned, completely unwired `DAMPriceLag24hLinearRegressionMAEResult` and `evaluate_dam_price_lag_24h_linear_regression_mae` in `energy_trading.ml.dam_price.lag_24h_linear_regression_evaluation`. The evaluator scores already-produced Chunk 176 `DAMPriceLag24hLinearRegressionPrediction` artifacts only: it does not import or call `predict_dam_price_lag_24h_linear_regression`, does not accept the Chunk 175 fit, Chunk 173 feature rows, a Chunk 174 split, or raw `MarketPriceRecord` history, and does not reconstruct predictions. The metric is exactly `abs(predicted_amount_per_mwh - actual_amount_per_mwh)` summed and divided by `case_count`, with `case_count` equal to the supplied cohort cardinality and every prediction participating in the denominator. Arithmetic stays in canonical `Decimal`, the cohort's existing `CurrencyCode` is returned unchanged as `result.currency`, and negative DAM prices are scored normally rather than clamped; there is no FX conversion, no base-currency normalization, and no unit conversion. An empty cohort, mixed markets, mixed currencies, duplicate or out-of-order target timestamps, forged non-finite predicted or actual amounts, and a computed non-finite MAE all fail closed as sanitized `InvalidRequestError`, and only `DecimalException` is translated rather than a broad exception. The evaluator never sorts, deduplicates, groups, truncates, or otherwise repairs the supplied cohort. It calculates no other metric, performs no persistence-versus-trained comparison, and selects no model.

Chunk 178 closes the offline comparison seam with ML-owned, completely unwired `DAMPricePersistenceVsTrainedOLSMAEComparison` and `compare_dam_price_persistence_vs_trained_ols_mae` in `energy_trading.ml.dam_price.persistence_vs_trained_ols_comparison`. The comparison aligns the underlying artifacts rather than the aggregate scores: it consumes already-produced Chunk 171 `PreviousDayPersistenceBacktestCase` values and already-produced Chunk 176 `DAMPriceLag24hLinearRegressionPrediction` values, requires both cohorts to be non-empty and equal-length, requires exactly one shared `market_id` and exactly one shared `CurrencyCode`, requires each side to be independently strictly chronological, and requires pairwise positional identity of both `target_timestamp` and the canonical actual amount. There is no aggregate shortcut: neither `PreviousDayPersistenceMAEResult` nor `DAMPriceLag24hLinearRegressionMAEResult` is accepted as input, because aggregate equality would not prove that the two scores came from the same market, currency, timestamps, actual observations, or case count. Alignment uses an equal-length check plus an explicit positional index loop rather than `zip`, so there is no shortest-cohort truncation semantic; the comparison never sorts, truncates, realigns, intersects timestamp sets, applies tolerances, or drops unmatched rows. Predicted values are intentionally allowed to differ, since permitting different predictions while holding the actual observations constant is the entire point of the comparison. Only after alignment succeeds does scoring delegate to the published `evaluate_previous_day_persistence_mae` and `evaluate_dam_price_lag_24h_linear_regression_mae`; Chunk 178 does not reimplement MAE arithmetic. The result has exactly four fields — `case_count`, `currency`, `persistence_mae_amount_per_mwh`, and `trained_ols_mae_amount_per_mwh` — with no FX conversion, no winner, no champion, no ranking, no acceptance threshold, and no percentage improvement. Failure families raise the existing sanitized `InvalidRequestError`, and published evaluator exceptions propagate unchanged.

Chunk 179 opens a second, independent supervised branch with ML-owned, completely unwired `DAMPriceLag24h168hFeatureRow` and `build_dam_price_lag_24h_168h_feature_rows` in `energy_trading.ml.dam_price.lag_24h_168h_features`. The builder consumes canonical `MarketPriceRecord` history directly and emits a row only when canonical observations exist at all three exact instants `T`, `T - timedelta(hours=24)`, and `T - timedelta(hours=168)`. The 168-hour lag is exactly 168 elapsed hours: it is not the same weekday, not a calendar week, not the previous trading week, and not a market-session predecessor, and near timestamps, tolerances, interpolation, resampling, forward/backward fill, and 167-hour or 169-hour substitution are not used. A target missing either exact lag is omitted, so no partial row exists. Duplicate timestamps, mixed markets, and mixed currencies fail closed, output is deterministically chronological, and caller history is never mutated. The three amounts are copied unchanged as canonical `FiniteDecimal`, so negative and zero prices remain valid, and `volume_mwh` is ignored. The richer branch is deliberately isolated: it does not import or call the Chunk 173 row or builder, the Chunk 174 splitter, the Chunk 175 fitter, the Chunk 176 predictor, the Chunk 177 evaluator, the Chunk 178 comparison, or any Chunk 170-172 persistence artifact, and it performs no split, fit, prediction, metric, or comparison. Splitting the richer rows, two-feature estimation, two-feature scoring, and any two-feature comparison are not implemented; a richer representation existing does not imply that it is better than the one-feature model.

Chunk 180 extends only that richer branch with ML-owned, completely unwired `DAMPriceLag24h168hChronologicalFeatureSplit` and `split_dam_price_lag_24h_168h_feature_rows_chronologically` in `energy_trading.ml.dam_price.lag_24h_168h_chronological_feature_split`. The splitter consumes already-built Chunk 179 `DAMPriceLag24h168hFeatureRow` values plus an explicit caller-supplied canonical `UtcDateTime` cutoff: `training_rows` are exactly `target_timestamp < cutoff` and `evaluation_rows` are exactly `target_timestamp >= cutoff`, so a row equal to the cutoff is evaluation. The cutoff is never derived from a ratio, row count, timestamp statistics, a clock, a delivery or market date, or a seed. Unlike Chunk 179, which owns one deterministic sort from raw history, the splitter requires its input to be already strictly chronological and never sorts, reverses, deduplicates, or repairs rows; duplicate or out-of-order timestamps, empty input, an empty partition, mixed markets, and mixed currencies fail closed with sanitized messages. Existing row objects flow into the two result tuples by identity and in input order; only `target_timestamp`, `market_id`, and `currency` are inspected and the three amounts stay opaque. It is a separate contract from the published Chunk 174 one-feature split (whose result type is not reused or widened), does not call the Chunk 179 builder or consume `MarketPriceRecord`, introduces no generic dataset abstraction, and performs no fit, prediction, evaluation, comparison, model selection, or live inference.

Chunk 181 extends only that richer branch with ML-owned, completely unwired `DAMPriceLag24h168hLinearRegressionFit` and `fit_dam_price_lag_24h_168h_linear_regression` in `energy_trading.ml.dam_price.lag_24h_168h_linear_regression`. The fitter consumes supplied already-built Chunk 179 training rows only; it does not consume the Chunk 180 split object, does not call the Chunk 180 splitter or the Chunk 179 builder, and does not widen, import, or fall back to the published Chunk 175 one-feature fit. It computes centered two-feature ordinary least squares with intercept in canonical `Decimal` (`s11`, `s22`, `s12`, `t1`, `t2`, `determinant = s11 * s22 - s12 * s12`, both coefficient numerators over that determinant, and `intercept_amount_per_mwh = y_mean - lag_24h_coefficient * x1_mean - lag_168h_coefficient * x2_mean`) and returns exactly three signed `FiniteDecimal` parameters. At least three rows and a strictly positive determinant are required; singular designs fail closed with no pseudo-inverse, ridge, epsilon, or feature dropping. Rows must share one market and one currency and be already strictly chronological; non-finite inputs, Decimal arithmetic signals, and non-finite parameters fail closed. The fit itself performs no prediction, metric, comparison, selection, or live wiring.

Chunk 182 extends only that richer branch with ML-owned, completely unwired `DAMPriceLag24h168hLinearRegressionPrediction` and `predict_dam_price_lag_24h_168h_linear_regression` in `energy_trading.ml.dam_price.lag_24h_168h_linear_regression_prediction`. The predictor consumes a supplied already-created Chunk 181 `DAMPriceLag24h168hLinearRegressionFit` plus supplied already-built Chunk 179 two-lag evaluation rows; it imports the fit DTO but performs no training (it never calls the Chunk 181 fitter), does not consume the Chunk 180 split object, does not call the Chunk 179 builder or read raw `MarketPriceRecord` history, and does not reuse or widen the published Chunk 176 one-feature predictor. For each row it computes exactly `lag_24h_coefficient * lag_24h_amount_per_mwh + lag_168h_coefficient * lag_168h_amount_per_mwh + intercept_amount_per_mwh` in canonical `Decimal` and copies `market_id`, `currency`, `target_timestamp`, and the target amount (as `actual_amount_per_mwh`) unchanged, preserving supplied order. The signed scalar is an offline amount-per-MWh artifact with currency carried separately, so it is neither `EnergyPrice` nor a live `PriceForecastPoint`; negative and zero predictions are not clamped and no FX occurs. Empty input, mixed markets or currencies, malformed supplied chronology, non-finite parameters, features, or targets, Decimal arithmetic signals (only `DecimalException`), and non-finite computed predictions fail closed with static sanitized messages and no partial result. It performs no metric or comparison and remains unwired; the DAM application agent continues to depend only on `DAMPriceForecastModelPort`.

Chunk 183 extends only that richer branch with ML-owned, completely unwired, offline `DAMPriceLag24h168hLinearRegressionMAEResult` and `evaluate_dam_price_lag_24h_168h_linear_regression_mae` in `energy_trading.ml.dam_price.lag_24h_168h_linear_regression_evaluation`, layered after Chunk 182 prediction. The dependency direction is Chunk 182 prediction DTO → Chunk 183 MAE evaluator: the evaluator imports the `DAMPriceLag24h168hLinearRegressionPrediction` artifact type only and never imports or invokes `predict_dam_price_lag_24h_168h_linear_regression`. It scores exactly the supplied artifacts with `mean(|predicted_amount_per_mwh - actual_amount_per_mwh|)` in canonical `Decimal`, returning exactly `case_count`, the cohort's unchanged `currency`, and `mae_amount_per_mwh`. Currency is cohort identity only and never enters arithmetic; signed prices are scored without clamping, rounding, quantization, float conversion, or FX. Empty, mixed-market, mixed-currency, duplicate or out-of-order (never sorted or repaired), non-finite input, Decimal-signal, and non-finite total/MAE cohorts fail closed with sanitized `InvalidRequestError` (only `DecimalException` is translated). It does not predict, train, build features, split, compare models, select a champion, produce `PriceForecastPoint`, or alter application inference contracts, and it is independent of the Chunk 177 one-feature evaluator; no generic metric abstraction or `ml/common` usage is introduced. The published Chunk 182 architecture test now names this exact module as the sole permitted downstream consumer of the Chunk 182 prediction type/module, never of the predictor function.

Chunk 184 adds a separate offline ML artifact after the two evaluator branches: ML-owned, completely unwired `DAMPriceLag24hVsLag24h168hOLSMAEComparison` and `compare_dam_price_lag_24h_vs_lag_24h_168h_ols_mae` in `energy_trading.ml.dam_price.lag_24h_vs_lag_24h_168h_ols_comparison`. It consumes already-produced Chunk 176 one-feature and Chunk 182 two-feature prediction cohorts and validates that they describe the same observations before any scoring: non-empty equal-size cohorts, one shared market and currency, independently strict chronology on each side, and exact positional pairwise target-timestamp and canonical Decimal actual-amount equality (predicted amounts may differ). Alignment is an explicit index loop with no sorting, truncation, intersection, or realignment. The evaluator functions own the metrics: the comparison calls `evaluate_dam_price_lag_24h_linear_regression_mae` and `evaluate_dam_price_lag_24h_168h_linear_regression_mae` exactly once each and reports `case_count`, `currency`, `lag_24h_mae_amount_per_mwh`, and `lag_24h_168h_mae_amount_per_mwh` side by side. It does not calculate MAE itself, performs no FX, invokes neither predictor function, and selects no winner or champion. Dependency rule: offline evaluation/comparison modules may consume published upstream artifact DTOs, and this comparison may call the two published MAE evaluators, while predictor functions stay separate and are never invoked by the comparison. No application contract changes, and the comparison is not wired into agents, orchestration, LangGraph, API composition, infrastructure, or `create_app()`.

Chunk 185 adds a second offline aligned comparison after the persistence and two-feature evaluator branches: ML-owned, completely unwired `DAMPricePersistenceVsLag24h168hOLSMAEComparison` and `compare_dam_price_persistence_vs_lag_24h_168h_ols_mae` in `energy_trading.ml.dam_price.persistence_vs_lag_24h_168h_ols_comparison`. It consumes already-produced Chunk 171 `PreviousDayPersistenceBacktestCase` values and already-produced Chunk 182 `DAMPriceLag24h168hLinearRegressionPrediction` values and validates that they describe the same observations before any scoring: non-empty equal-size cohorts, one shared market, matching predicted and actual currency inside every persistence case, one shared currency, independently strict chronology on each side, and exact positional pairwise target-timestamp and canonical Decimal actual-amount equality (persistence `actual_price.amount_per_mwh` versus two-feature `actual_amount_per_mwh`); predicted values may differ. Alignment is an explicit index loop with no sorting, truncation, intersection, or realignment. Metric ownership stays in the evaluators: the comparison calls `evaluate_previous_day_persistence_mae` and `evaluate_dam_price_lag_24h_168h_linear_regression_mae` exactly once each and reports `case_count`, `currency`, `persistence_mae_amount_per_mwh`, and `lag_24h_168h_mae_amount_per_mwh` side by side. It does not calculate MAE itself, performs no FX, constructs no `EnergyPrice`, rebuilds no persistence cases, invokes neither the two-feature predictor nor the persistence live model, and selects no winner or champion; there is no runtime selection. The published Chunk 182 prediction boundary test now allowlists exactly the Chunk 183 evaluator and the Chunk 184 and Chunk 185 comparisons as prediction-artifact consumers, and the published Chunk 183 evaluator boundary test allowlists exactly the Chunk 184 and Chunk 185 comparisons as evaluator consumers; this is test-boundary maintenance, not runtime behavior. No application contract changes, and the comparison is not wired into agents, orchestration, LangGraph, API composition, infrastructure, or `create_app()`. The three-way persistence-versus-one-feature-versus-two-feature comparison was added later by Chunk 186.

Chunk 186 adds the offline three-way evidence branch: ML-owned, completely unwired `DAMPricePersistenceVsLag24hVsLag24h168hOLSMAEComparison` and `compare_dam_price_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae` in `energy_trading.ml.dam_price.persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison`. It consumes already-produced Chunk 171 persistence cases, Chunk 176 one-feature prediction artifacts, and Chunk 182 two-feature prediction artifacts and validates that all three describe one observation cohort before any scoring: non-empty equal-size cohorts (no truncation), one market per cohort and one shared market, matching predicted and actual currency inside every persistence case, one currency per cohort and one shared `CurrencyCode` (no FX), independently strict chronology in every cohort, and exact positional three-way target-timestamp and canonical Decimal actual-amount equality; predicted amounts may differ across all three models. Alignment is an explicit index loop with no zip, sorting, truncation, intersection, mapping, or realignment. Metric ownership stays in the evaluators: the comparison calls `evaluate_previous_day_persistence_mae`, `evaluate_dam_price_lag_24h_linear_regression_mae`, and `evaluate_dam_price_lag_24h_168h_linear_regression_mae` directly, exactly once each, and reports `case_count`, `currency`, `persistence_mae_amount_per_mwh`, `lag_24h_mae_amount_per_mwh`, and `lag_24h_168h_mae_amount_per_mwh` side by side. It does not call or compose the Chunk 178, Chunk 184, or Chunk 185 pairwise comparison objects, does not calculate MAE itself, invokes neither predictor, rebuilds no persistence cases, and selects no winner, champion, or model; there is no runtime selection. The published Chunk 182 prediction boundary test now allowlists exactly the Chunk 183 evaluator and the Chunk 184, Chunk 185, and Chunk 186 comparisons as prediction-artifact consumers, and the published Chunk 183 evaluator boundary test allowlists exactly the Chunk 184, Chunk 185, and Chunk 186 comparisons as evaluator consumers; this is test-boundary maintenance, not runtime behavior. No application contract changes, and the comparison is not wired into agents, orchestration, LangGraph, API composition, infrastructure, or `create_app()`.

Chunk 187 adds a second structural live DAM candidate: ML-owned, completely unwired `Lag24h168hOLSDAMPriceForecastModel` in `energy_trading.ml.dam_price.lag_24h_168h_ols_forecast`. It is constructed from an already-fitted Chunk 181 `DAMPriceLag24h168hLinearRegressionFit` (finite parameters required) and structurally implements `DAMPriceForecastModelPort`. No offline evaluation artifact is invoked: it does not call the Chunk 179 builder, Chunk 180 split, Chunk 181 fitter, Chunk 182 predictor, Chunk 183 evaluator, or Chunk 184–186 comparisons, and it never falls back to persistence. Live flow:

```text
DAMPriceForecastModelRequest
  → exact T - 24h / T - 168h history lookup (unique, exact elapsed UTC instants)
  → already-fitted Decimal OLS parameters (lag_24h_coefficient * lag_24h_price + lag_168h_coefficient * lag_168h_price + intercept_amount_per_mwh)
  → canonical EnergyPrice(amount_per_mwh, request.currency)
  → canonical PriceForecastPoint(request identity, requested target)
```

Signed negative and zero predictions are valid and not clamped. Missing or ambiguous exact lags, Decimal arithmetic signals, and non-finite results fail closed with sanitized `InvalidRequestError` and no partial tuple. Both concrete DAM adapters remain unwired; the agent is wired to neither, and no model is selected.

The application/live-inference separation stays explicit: application owns live inference through `DAMPriceForecastModelPort` and `DAMPriceForecastAgent`, while the feature-row builders, offline predictors (including the Chunk 182 two-feature predictor), evaluators (including the Chunk 183 two-feature MAE evaluator), the Chunk 178, Chunk 184, and Chunk 185 pairwise comparisons, and the Chunk 186 three-way comparison are offline ML evaluation machinery only; no model is selected. There is no DAM feature pipeline, LightGBM/XGBoost adapter, champion selection, production model selection, model registry, serialization, or production runtime wiring; DAM Price production forecasting remains incomplete.

Chunk 197 (published at `58b61091dbf18948c0e746f4d3181b9ddfb21640`, tag `chunk-197`) adds the first framework-neutral application boundary for a future Portfolio & Risk assessment: application-owned, unwired `PortfolioRiskAssessmentRequest` and `PortfolioRiskAssessmentPort` in `energy_trading.application.ports.portfolio_risk_assessment`. The request is a frozen, slotted, keyword-only dataclass with exactly seven required fields — `workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `forecasting_success: ForecastingSuccess`, `generation_availability: tuple[GenerationAvailabilityRecord, ...]`, `hydro_resources: tuple[HydroRecord, ...]`, and `regulatory_constraints: tuple[RegulatoryConstraint, ...]` — and no defaults. The Protocol is non-generic; its sole operation is `async assess(self, *, request: PortfolioRiskAssessmentRequest) -> RiskAssessment`, and implementations satisfy it structurally. The port returns the existing canonical `RiskAssessment`; it does not construct one.

```text
Future Risk & Bid caller / use case (not yet implemented)
  ├─ ForecastingSuccessReadPort.get_success(workflow_id=...) → ForecastingSuccess   (existing, Chunk 193)
  ├─ canonical GenerationAvailabilityRecord / HydroRecord / RegulatoryConstraint tuples (existing domain)
  └─ assembles PortfolioRiskAssessmentRequest (Chunk 197)
        → PortfolioRiskAssessmentPort.assess(request=...)   ← implemented now (Protocol only)
        → future quantitative implementation (not yet implemented)
        → canonical RiskAssessment (existing domain)
```

Dependency direction: the module lives in `application/ports` and imports only `dataclasses`, `datetime.date`, `typing.Protocol`, the application-owned `ForecastingSuccess`, and canonical domain contracts (`GenerationAvailabilityRecord`, `HydroRecord`, `RegulatoryConstraint`, `RiskAssessment`, `EntityId`). It imports no infrastructure, API, ML, LangGraph, FastAPI, storage, or provider module. Forecast retrieval stays a separate boundary: the request accepts an already-obtained `ForecastingSuccess`, and the port neither calls `ForecastingSuccessReadPort` nor depends on `WorkflowState` or a forecasting workflow context, so the assessment interface is not coupled to forecasting storage or orchestration internals. A future caller or use case — not introduced here — obtains the forecast aggregate and assembles the remaining inputs.

Available versus unmodeled inputs: the request carries only canonical inputs that already exist — Phase 3 forecasts, generation availability, hydro records, and regulatory constraints — plus explicit workflow, portfolio, and delivery-date identity. Portfolio positions, commercial (Pricing & Sales) constraints, risk limits, scenario assumptions, and risk policy are not modeled and are not implied. No matching-horizon, cross-forecast currency, or Armenian DAM interval assumption is imposed. Supplied objects and tuples are preserved by identity; empty tuples are representable and are not a statement that risk is zero, complete, or acceptable. Construction only fails closed on wrong types and blank identifiers; nothing is stripped, sorted, normalized, or reconstructed.

No concrete implementation, risk formula, VaR or exposure calculation, MW/MWh or currency conversion, or bid construction exists. The port is not exported from `application/ports/__init__.py`, and `create_app()`, API modules, `graph.py`, `WorkflowState`, and the read port do not import it. No Trading Strategy Agent or Risk & Bid LangGraph node exists.

Chunk 198 (published at `9df9913d2b4ec4e3eeaaf70dc9dc4561d9c12e11`, tag `chunk-198`) adds the first consumer of that port: application-owned, unwired `PortfolioRiskAgent` in `energy_trading.application.agents.portfolio_risk`.

```text
PortfolioRiskAssessmentRequest (Chunk 197, caller-assembled)
  → PortfolioRiskAgent.run(request)            ← implemented now (thin delegate)
  → PortfolioRiskAssessmentPort.assess(request=request)   (Chunk 197 Protocol, keyword-only injected)
  → future quantitative implementation (not yet implemented)
  → canonical RiskAssessment, returned unchanged
```

Dependency direction: the agent lives in `application/agents` and imports only `AgentName` from `agents.base`, the Chunk 197 port module, and canonical `RiskAssessment` from `domain.models.trading`. It structurally satisfies `AgentPort[PortfolioRiskAssessmentRequest, RiskAssessment]` without inheriting it and returns the existing `AgentName.PORTFOLIO_AND_RISK`. The constructor takes one keyword-only `assessment_port: PortfolioRiskAssessmentPort` stored by identity. `run` awaits `assess(request=request)` exactly once and returns that exact object: no reconstruction, copy, unit or currency change, risk-status defaulting, completeness inference, retry, fallback, exception translation, or logging; errors propagate unchanged. The agent does not call `ForecastingSuccessReadPort`, inspect `WorkflowState`, or import orchestration, infrastructure, API, ML, or the in-memory forecasting reader/read-after-write wrapper.

The actual assessment implementation is still absent: no numerical policy, methodology, threshold, or completeness rule is selected. The agent is not exported from `application/agents/__init__.py`, and `graph.py`, `create_app()`, and API modules do not import it; no Risk & Bid node, graph wiring, or infrastructure is introduced.

Chunk 199 (published at `8fb8bf163f8789b7268e1aa00ddff0fb9089aa28`, tag `chunk-199`) adds the first callable Phase 3-to-Phase 4 forecasting-result consumer: application-owned, unwired `PortfolioRiskExecutionService` in `energy_trading.application.orchestration.portfolio_risk_execution`.

```text
caller-supplied workflow_id, portfolio_id, delivery_date, generation/hydro/regulatory tuples
  → PortfolioRiskExecutionService.execute(...)          ← implemented now (application use case)
  → ForecastingSuccessReadPort.get_success(workflow_id=workflow_id)   (Chunk 193 Protocol, exactly once)
  → PortfolioRiskAssessmentRequest(...)                 (Chunk 197 DTO, exact ForecastingSuccess + exact tuples)
  → AgentPort[PortfolioRiskAssessmentRequest, RiskAssessment].run(request)   (Chunk 198 PortfolioRiskAgent structurally, exactly once)
  → PortfolioRiskAssessmentPort.assess(request=request) (owned by the agent; quantitative implementation absent)
  → canonical RiskAssessment, returned unchanged
```

Dependency direction: the service lives in `application/orchestration` and imports only `datetime.date`, the generic `AgentPort` from `agents.base`, `ForecastingSuccessReadPort`, `PortfolioRiskAssessmentRequest` (not the assessment Protocol), and canonical domain contracts (`GenerationAvailabilityRecord`, `HydroRecord`, `RegulatoryConstraint`, `RiskAssessment`, `EntityId`). It does not import the concrete `PortfolioRiskAgent`, infrastructure, API, ML, FastAPI, LangGraph, storage, or provider modules; the real agent and the in-memory read-after-write wrapper are accepted structurally. The caller supplies every non-forecast input; the service reads the forecast by the exact supplied workflow identity with no near-miss, most-recent, or default fallback, and never copies, sorts, filters, aligns, or recalculates forecasts or source records. Failure semantics fail closed: a missing or unavailable forecast propagates before any request is constructed or the agent is called; request validation errors propagate before the agent is called; agent errors propagate unchanged with no retry. No false acceptable assessment is ever generated. `WorkflowState` is not an input and is unchanged.

The service is framework-neutral and production-unwired: it is not exported from `application/orchestration/__init__.py`, and `graph.py`, `create_app()`, and API modules do not import it. The real quantitative assessment, a durable forecasting-success reader, production composition, Trading Strategy, and Risk & Bid graph routing remain absent.

Chunk 200 (published at `25efd7688e25ee8690a9e734f504be7d0af332fb`, tag `chunk-200`) adds offline integration verification only — no production code, builder, abstraction, storage decision, graph topology, or wiring changed. `tests/unit/api/test_forecasting_to_portfolio_risk_vertical_slice.py` exercises this vertical slice:

```text
ForecastingPlan (prepared in wrapped InMemoryForecastingWorkflowContext)
  → compiled build_workflow_graph (ainvoke, forecasting/running → risk_and_bid/running)
  → ForecastingWorkflowStep → ParallelForecastingExecutionService (test-only model ports)
  → InMemoryForecastingReadAfterWriteContext.record_success (graph ends at END)
  ── explicit caller step, outside the graph ──
  → PortfolioRiskExecutionService.execute (same wrapper instance as ForecastingSuccessReadPort)
  → PortfolioRiskAgent.run (real agent, via AgentPort)
  → PortfolioRiskAssessmentPort.assess (deterministic test-only fake)
  → canonical RiskAssessment, returned unchanged
```

The final assessment is supplied by a test-only port implementation; it is not the result of any risk engine. The compiled graph still visits only `workflow_entry`, `forecasting`, and `forecasting_success_transition` on this path and has no Portfolio & Risk node; Phase 4 is not wired into the production graph. A Consumer Load or DAM branch failure ends the graph at `forecasting`/`failed` under the test-selected terminal policy and publishes no success, so the risk handoff fails closed with the existing sanitized `ResourceNotFoundError` and never reaches the assessment port. Conversely, a downstream assessment failure (`DependencyUnavailableError`) propagates unchanged through the agent and service without retry or fallback and does not invalidate the already published `ForecastingSuccess` or the completed graph state. Workflow identity remains an exact key with no near-miss or latest-result fallback.

Chunk 201 (published at `33a143c54265d7b4535ea1f948d8bb05fd33be51`, tag `chunk-201`) adds one API-owned, unwired, construction-only composition builder, `build_portfolio_risk_execution_service` in `energy_trading.api.composition.portfolio_risk_stack`:

```text
caller-supplied ForecastingSuccessReadPort + PortfolioRiskAssessmentPort
  → build_portfolio_risk_execution_service(*, forecast_reader, assessment_port)   ← API composition (sync)
  → PortfolioRiskAgent(assessment_port=assessment_port)                          (application, exactly once)
  → PortfolioRiskExecutionService(forecast_reader=forecast_reader, risk_agent=agent)  (application, exactly once)
  → returned unchanged; nothing is executed at build time
```

The API composition layer owns only this builder. The application layer continues to own `PortfolioRiskAgent`, `PortfolioRiskExecutionService`, `ForecastingSuccessReadPort`, and `PortfolioRiskAssessmentPort`; dependency direction is unchanged (API composition → application). The builder imports exactly those four published types and nothing from domain, infrastructure, ML, LangGraph, FastAPI, configuration, or providers. It imports the `ForecastingSuccessReadPort` interface from `forecasting_success_read`, which is distinct from importing the `ForecastingSuccess` aggregate that interface returns: the builder does not import the `forecasting_success` module or the `ForecastingSuccess` class, never constructs or reads a forecast, and is therefore not a production forecast consumer. It does not own numerical risk methodology, choose a concrete reader or assessment engine, or select runtime providers; callers supply already-constructed ports and keep their lifetime. It is not exported from `api/composition/__init__.py` and is not invoked by `create_app()`, HTTP routes, lifespans, or the production LangGraph, so composition-time construction capability does not imply runtime wiring. A quantitative assessment implementation, a durable reader, and Risk & Bid routing remain absent.

Chunk 206 (published at `d6b98148f51322f43cfaf655d0598ee00950afd5`, tag `chunk-206`) adds one API-owned, unwired, construction-only composition builder, `build_trading_strategy_execution_service` in `energy_trading.api.composition.trading_strategy_stack`:

```text
Caller-supplied TradingStrategyBidPort
  → build_trading_strategy_execution_service(*, bid_port)        ← API composition (sync)
  → TradingStrategyAgent(bid_port=bid_port)                      (application, exactly once)
  → TradingStrategyExecutionService(bid_agent=agent)             (application, exactly once)
  → returned unchanged; nothing is executed at build time
```

The builder performs construction, not execution: it does not call `propose_bids`, `run`, or `execute`, and it does not construct a `TradingStrategyBidRequest`, which remains an execution-time value assembled by `TradingStrategyExecutionService.execute`. The API composition layer owns only this builder; the application layer continues to own `TradingStrategyAgent`, `TradingStrategyExecutionService`, and `TradingStrategyBidPort`, and dependency direction is unchanged (API composition → application). The builder imports exactly those three published application types and nothing from domain, infrastructure, ML, LangGraph, FastAPI, configuration, or any other composition module. No concrete bid algorithm, bid MW or price calculation, eligibility or commercial-limit rule, market policy, market gateway, persistence, retry, fallback, cache, registry, or singleton is selected or introduced; the caller owns the bid port's lifetime. The builder is not exported from `api/composition/__init__.py` and is not invoked by `create_app()`, any HTTP route, or LangGraph; `WorkflowState`, `AgentName`, `AgentPort`, and graph topology are unchanged.

This builder is distinct from the Chunk 201 Portfolio & Risk builder. Chunk 201 takes two caller-supplied ports (a forecasting-success reader and an assessment port) because `PortfolioRiskExecutionService` itself reads forecasts by workflow identity. `TradingStrategyExecutionService` reads nothing: its caller supplies the already-obtained `RiskAssessment` and forecasting result at `execute` time, so the Trading Strategy builder needs exactly one dependency, the bid port. The two builders do not import or call each other, and no Risk & Bid coordinator composes them; forecast → risk → bid sequencing remains caller-owned (in tests only). Three historical Trading Strategy architecture tests (bid, agent, execution boundaries) now exempt exactly `api/composition/trading_strategy_stack.py` from their API-wide and production-wide no-consumer scans, each with a positive test for the builder's single permitted import; every other API module remains forbidden to import or construct these types.

Chunk 209 (published at `926c0dd2d2632433cc94b4db8076a8d5ca04cda3`, tag `chunk-209`) adds one API-owned, unwired, construction-only builder, `build_trading_strategy_proposal_handoff_service` in `energy_trading.api.composition.trading_strategy_proposal_handoff_stack`:

```text
Caller-supplied TradingStrategyBidPort → Chunk 209 builder → Chunk 206 builder → TradingStrategyExecutionService + TradingStrategyAgent → TradingStrategyProposalHandoffService
```

The builder is synchronous and takes exactly one required keyword-only `bid_port: TradingStrategyBidPort`. It calls the published Chunk 206 `build_trading_strategy_execution_service(bid_port=bid_port)` exactly once, forwarding the caller's port by identity, passes the exact returned `TradingStrategyExecutionService` into exactly one `TradingStrategyProposalHandoffService(trading_strategy_service=...)`, and returns that service unchanged. It reuses the Chunk 206 builder instead of reconstructing `TradingStrategyAgent` and `TradingStrategyExecutionService`, so agent and execution-service assembly keeps one owner. It imports exactly three published symbols (`TradingStrategyBidPort`, `TradingStrategyProposalHandoffService`, and the Chunk 206 builder) and nothing from domain, infrastructure, ML, LangGraph, FastAPI, configuration, or the underlying execution-service module; dependency direction is unchanged (API composition → API composition and application).

Construction time and execution time are separate. At construction time the builder only assembles objects: it does not call `propose_bids`, `run`, or `execute`, constructs no `TradingStrategyBidRequest`, `MarketBid`, `RiskAssessment`, `ForecastingSuccess`, or `RiskAndBidProposalHandoff`, and selects no bid engine, market policy, eligibility rule, retry, fallback, cache, registry, or singleton; the caller owns the bid port's lifetime. A `RiskAndBidProposalHandoff` is produced only at execution time, when a separate caller awaits the returned service's `execute` with already-obtained forecasting and risk results. The builder is not exported from `api/composition/__init__.py` and is not invoked by `create_app()`, any HTTP route, or LangGraph; `WorkflowState`, `AgentName`, `AgentPort`, graph topology, and the concrete-agent count (10) are unchanged. Four historical architecture tests (Trading Strategy bid, proposal handoff, Chunk 206 stack, and execution boundaries) now exempt exactly `api/composition/trading_strategy_proposal_handoff_stack.py`, each with a positive test; the execution boundary's raw-text scan disregards only the two AST-verified uses of the Chunk 206 builder identifier, so direct import or naming of the execution service remains forbidden for this and every other API module.

Chunk 210 (published at `befb3d02f86f895e492761a9b65dbc52b41ff297`, tag `chunk-210`) adds offline integration verification only — no production code, builder, coordinator, abstraction, port, package export, graph node or topology, FastAPI route, or wiring changed. `tests/unit/api/test_forecasting_to_risk_and_bid_proposal_handoff_vertical_slice.py` exercises the explicitly sequenced path from successful Phase 3 forecasting to the published Risk & Bid proposal handoff:

```text
ForecastingPlan (prepared in wrapped InMemoryForecastingWorkflowContext)
  → compiled build_workflow_graph (forecasting/running → risk_and_bid/running, ends at END)
  → ForecastingWorkflowStep → ParallelForecastingExecutionService (test-only model ports)
  → InMemoryForecastingReadAfterWriteContext.record_success          (one wrapper instance W)
  ── explicit test-level sequencing, outside the graph ──
  → build_portfolio_risk_execution_service(forecast_reader=<recording forwarder over W>, assessment_port=<fake>)
  → PortfolioRiskExecutionService.execute → W.get_success (read 1, owned by the risk service)
  → PortfolioRiskAgent.run → PortfolioRiskAssessmentPort.assess (fake) → RiskAssessment
  → test calls W.get_success (read 2, owned by the caller) → ForecastingSuccess snapshot
  → build_trading_strategy_proposal_handoff_service(bid_port=<fake>)
  → TradingStrategyProposalHandoffService.execute(risk_assessment, forecasting_success=snapshot, ...)
  → TradingStrategyExecutionService.execute → TradingStrategyAgent.run
  → TradingStrategyBidPort.propose_bids (fake) → tuple[MarketBid, ...]
  → RiskAndBidProposalHandoff (published Chunk 207 contract validation applies)
```

Identity-preservation boundaries verified: the `ForecastingSuccess` in the assessment request, the caller's snapshot, the bid request, and the handoff is one object, and its Consumer Load and DAM tuples are the exact executor outputs; the `RiskAssessment` returned by the assessment fake is the one in the bid request and the handoff; the proposal tuple and each `MarketBid` are carried by identity and order. Only the model ports, `PortfolioRiskAssessmentPort`, and `TradingStrategyBidPort` (plus inert Regulatory and Phase 2 graph collaborators and recording forwarders over the published initial attempt source and terminal-fail policy) are test doubles; the graph, wrapper, builders, execution services, agents, and handoff contract are real. Failure isolation: a Consumer Load or DAM terminal failure publishes nothing, so the risk read fails closed with `ResourceNotFoundError` and no assessment, bid, or handoff occurs; an assessment `DependencyUnavailableError` propagates as the same instance and blocks bid proposal; a bid-port `DependencyUnavailableError` propagates as the same instance after exactly one call with no retry or partial handoff; nonconforming bid-port output (a list, or a tuple with a non-`MarketBid`) is rejected by the unchanged handoff contract.

Local snapshot guarantee versus production consistency: `PortfolioRiskExecutionService` performs its own forecast read, while `TradingStrategyProposalHandoffService` receives an already-obtained `ForecastingSuccess`, so this path involves two independent reads of the same workflow. They return the same object here only because the in-memory wrapper keeps the first published success by identity and nothing replaces it. That is a property of this local/dev adapter, not a guarantee of atomic, versioned, or consistent reads from a future mutable durable store. Before any automatic Risk & Bid coordination, the architecture must separately establish how risk assessment and bid proposal are bound to the same immutable forecast snapshot without relying on accidental identity across two reads; Chunk 210 deliberately adds no cache, snapshot registry, version token, new port, changed execution-service signature, transaction manager, lock, or coordinator. No Phase 4 graph node or coordinator exists: the graph still visits only `workflow_entry`, `forecasting`, and `forecasting_success_transition` on this path, and the test, not production, owns the forecast → risk → bid order. The fixture assessment and bids are not risk approval, eligibility, or authorization to submit.

Chunk 211 (published at `8915d88f24dc9d8a5412135081742ac715ffff32`, tag `chunk-211`) adds one explicit-forecast entry point, `execute_with_forecast`, to the existing application-owned, unwired `PortfolioRiskExecutionService`; there is still one Portfolio Risk execution service, and its constructor, injected dependencies, and public `execute` signature are unchanged:

```text
Legacy:   caller → PortfolioRiskExecutionService.execute() → await get_success() once → await execute_with_forecast() with the returned forecast → await agent.run(request) via AgentPort
Explicit: caller-supplied ForecastingSuccess → PortfolioRiskExecutionService.execute_with_forecast → PortfolioRiskAgent.run (via AgentPort)
```

`execute_with_forecast` takes exactly seven required keyword-only canonical inputs (`workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `forecasting_success: ForecastingSuccess`, and the generation, hydro, and regulatory tuples), constructs exactly one published `PortfolioRiskAssessmentRequest` from those exact values, awaits the injected generic risk agent's `run(request)` exactly once, and returns the exact `RiskAssessment`. It never calls `ForecastingSuccessReadPort` and never creates, copies, reconstructs, or caches the forecast. `execute` awaits `get_success(workflow_id=workflow_id)` exactly once and forwards that exact object, with every caller input, to `execute_with_forecast` exactly once, so request assembly has one authoritative owner instead of two duplicated assemblers. Read errors propagate before the explicit path is entered; request-validation errors propagate before agent invocation; agent errors propagate as the same instance; there is no retry, fallback, synthetic assessment, logging, or exception translation. The service stores nothing per execution, so concurrent executions with different forecast objects stay independent. The module's only new import is the canonical application `ForecastingSuccess`; dependency direction is unchanged, and no API, infrastructure, ML, FastAPI, LangGraph, or storage dependency is introduced.

Snapshot reuse versus durable consistency: with this entry point a future Risk & Bid coordinator can perform one forecast read and pass that exact `ForecastingSuccess` to both `PortfolioRiskExecutionService.execute_with_forecast` and `TradingStrategyProposalHandoffService.execute`, removing the second independent read that Chunk 210 observed. Chunk 211 exposes the entry point for this pattern: no coordinator, Phase 4 graph node, `WorkflowState` field, port, DTO, cache, snapshot registry, version token, generated forecast identifier, persistence, or transaction support is added, and no forecast-to-workflow identity check is invented from `forecast_run_id` or timestamps — the caller is responsible for obtaining the intended forecast for the workflow. Whether a durable forecasting store returns a consistent snapshot for that single read still requires separately designed guarantees. `PortfolioRiskAgent`, `PortfolioRiskAssessmentRequest`, `ForecastingSuccessReadPort`, the Chunk 201 builder, the Trading Strategy services, and the concrete-agent count (10) are unchanged. The historical `tests/architecture/test_portfolio_risk_execution_boundary.py` was narrowly amended to recognize the new method and the legacy delegation while keeping every import prohibition and production-wiring restriction.

Chunk 212 (published at `cae3db005c3288956dacb6ff1eec6f757df0a134`, tag `chunk-212`) verifies offline that the test caller reads one published `ForecastingSuccess` through the shared recording reader and passes that exact object to `execute_with_forecast` and the proposal handoff service. The test asserts read → assessment → bid order and identity of the forecast and returned `RiskAssessment` in the handoff. Production orchestration and durable-store snapshot consistency remain open.

In Chunk 213 (published at `a5b0effaf29f116076dbc2b32c6fce976a66e438`, tag `chunk-213`), the application-owned `RiskAndBidProposalExecutionService` owns one workflow-keyed forecast read, then explicit Portfolio Risk execution, then Trading Strategy proposal handoff execution. It passes the same forecast to both services, passes the returned assessment into the proposal call, and returns the exact handoff. Hydro resources go only to risk. Each failure propagates unchanged and stops the sequence. The reader owns workflow-key lookup, and the downstream services own request assembly and validation. The service is unwired. The handoff carries proposals only and confers no risk approval, bid eligibility, or authorization to submit to the market. The four historical import scans allow this exact application module for the typed dependencies and the handoff return annotation. The exact orchestration inventory includes the new service. The existing rules for reader implementations, builder ownership, and handoff construction still apply.

Chunk 214 (published at `d9a41edf1e2ee776a63f5896c44d89feb33ec704`, tag `chunk-214`) exercises the coordinator offline with both real downstream services from the published builders. The coordinator and risk service share one recording forecast reader over the graph's in-memory publication context. Deterministic assessment and bid ports capture the requests and return fixtures. The test checks one workflow-keyed read, ordered calls, and identity through the returned handoff.

Chunk 215 (published at `e999d6c9c6852c064b90d73323399b6514c39708`, tag `chunk-215`) adds the application-owned `ParallelIngestionSuccessReadPort` in `application/orchestration/parallel_ingestion_success_read.py`. Its sole operation, `async get_success(*, workflow_id: str) -> ParallelIngestionSuccess`, defines lookup of the recorded all-five-success aggregate by workflow ID. Missing success must surface as `ResourceNotFoundError`. The write context still resolves plans and records results separately, and `WorkflowState` carries control metadata. The future application-level workflow continuation after forecasting owns the Risk & Bid call and receives its proposal handoff. This chunk supplies its ingestion read contract. Chunk 215 exercises the contract with a test-only fake.

Chunk 216 (published at `71e19846a81ff6c6f894bf18da7ef44fba4213fc`, tag `chunk-216`) adds `get_success` to the existing `InMemoryParallelIngestionWorkflowContext`. The concrete adapter structurally serves both application ports. Its read uses the exact workflow ID, the same success mapping as `record_success`, and the same lock. The offline read-after-write guarantee is same-instance and in-process. A prepared plan alone leaves the success missing. An equivalent retry and a rejected conflict both leave the first accepted object readable by identity.

Chunk 217 (published at `52719f5266d0874eca1191f3b812bd9e0d3c31e4`, tag `chunk-217`) defines `RegulatoryIntelligenceResultReadPort` in `application/orchestration/regulatory_intelligence_result_read.py`. Its sole operation, `async get_result(*, workflow_id: str) -> RegulatoryIntelligenceResult`, retrieves the authoritative result by exact workflow ID in the context shared by the regulatory writer and the future Risk & Bid continuation. A recorded empty tuple is valid. An absent record raises `ResourceNotFoundError`. The real `RegulatoryIntelligenceWorkflowNodeAdapter` and `RegulatoryIntelligenceWorkflowStep` exercise the round trip with a test-only context that records by `state.workflow_id` and implements the reader. Chunk 218 defines local adapter lifetime and duplicate-write behavior. Production retrieval and runtime wiring remain open.

Chunk 218 (published at `ee877367f6320b2acc9a9e7d7298a9855947beb4`, tag `chunk-218`) adds the infrastructure adapter in `infrastructure/orchestration/regulatory_intelligence_context.py`. The offline caller supplies prepared requests with explicit query text and limits, keyed by exact workflow ID. `InMemoryRegulatoryIntelligenceWorkflowContext` copies the request mapping and serves reads and writes on the same process-local instance. It retains the first result object, accepts value-equal repeats, and rejects differing repeats with `ConflictError`. A recorded empty result conveys no regulatory clearance. One locked result mapping serves both recording and retrieval. Missing requests and missing results independently raise `ResourceNotFoundError`.

Chunk 219 (published at `b97baf742258792ca4f319fc4ecaf2b472f76848`, tag `chunk-219`) adds offline verification in `tests/unit/api/test_recorded_inputs_to_risk_and_bid_proposal_handoff.py`. The test caller receives the real post-forecasting `WorkflowState` at `risk_and_bid` / `running`. It reads the exact workflow key through both public read ports on the same respective in-memory instances used by the real ingestion step and regulatory node. After both reads succeed it forwards the state's workflow ID, portfolio ID, and delivery date and the canonical record tuples to `RiskAndBidProposalExecutionService.execute`. The coordinator owns the single forecast read and returns the exact proposal handoff. Missing records raise before the coordinator is called. A successfully recorded empty constraint tuple is passed through to both requests and conveys no regulatory clearance. The caller and deterministic executor, query, model, assessment, and bid doubles are confined to the offline tests.

Chunk 220 (published at `b933bf621d22296e4336c751cef3983ff6018ee3`, tag `chunk-220`) adds the unwired application entry point `continue_to_proposals` in `application/orchestration/risk_and_bid_proposal_continuation.py`. The function owns the `risk_and_bid` / `running` precondition and raises `InvalidRequestError` before invoking any dependency for an ineligible state. It reads recorded ingestion success and the regulatory result through caller-supplied ports using the exact workflow ID. Both reads must succeed, in either order, before the supplied `RiskAndBidProposalExecutionService` receives the state's identity and the original canonical tuples. Missing-record errors propagate. A recorded empty constraints tuple passes through and conveys no regulatory clearance. The coordinator still owns the forecast read, and the function returns its exact handoff. The forecasting graph still ends after the success transition. The handoff conveys no approval or market execution authority.

Chunk 221 (published at `34283211f0522139937ee1d173a6cd47bf8eea66`, tag `chunk-221`) adds the standalone `scripts/run_proposal_walkthrough.py` caller. Each invocation retains one ingestion context and one regulatory context for the real writers and the continuation's reads. The graph-facing forecasting step and the coordinator share the same outer `InMemoryForecastingReadAfterWriteContext`. The caller reuses the published downstream builders and coordinator constructor, runs the real upstream steps and forecasting graph with deterministic fixture ports, then calls `continue_to_proposals` once with the returned state and returns the exact handoff. The application and graph have no dependency on the script.

Chunk 222 (published at `2e1759e37d10023e66fef4c778cb4827c170c69e`, tag `chunk-222`) changes the standalone caller's sequencing. After the direct regulatory node call, the caller invokes the same assembled graph at `ingestion/running` and reconstructs its result as `WorkflowState`. The existing ingestion success transition returns `forecasting/running` at `END`. The caller checks both values and gives the full returned state to a second invocation. It raises `InvalidRequestError` with the expected and actual phase/status if the first returned state is ineligible. Exceptions raised by either graph invocation propagate unchanged. The second result goes to `continue_to_proposals`, which owns the `risk_and_bid/running` check.

Published Chunk 223 records the accepted design in [ADR-231](DECISIONS.md#adr-231--application-caller-owns-entry-into-ingestion). The application caller owns the business transition into ingestion. It requires a recorded regulatory result with populated constraints, a typed Pricing & Sales result, and an explicit positive completion decision for the same `workflow_id`. ADR-127’s CONTRACT graph route still ends at `CONTRACT/RUNNING`. The published walkthrough still enters ingestion explicitly for its prepared fixture under ADR-230.

Published Chunk 224 records the pre-bid evidence requirement in [ADR-232](DECISIONS.md#adr-232--pricing--sales-uses-evidence-available-before-bidding). The future Pricing & Sales boundary uses evidence available when preparing a proposal. ADR-231 gives the application caller ownership of enforcing the separate CONTRACT-completion requirement.

Documentation-only Chunk 242 (published at `bf1addfbf6e91c68dda6451d6790246fc064e179`, tag `chunk-242`) records [ADR-242](DECISIONS.md#adr-242--minimum-pricing--sales-result-for-one-synthetic-sale) for the [minimum result](DATA_CONTRACTS.md#minimum-result-for-one-synthetic-sale) and its two acceptance cases.

Chunk 243 (published at `a08afd43caaf5351c8e1deb45e76d11e453c233a`, tag `chunk-243`) implements the offline producer as the synchronous [direct application function](DATA_CONTRACTS.md#offline-python-interface). It consumes one canonical synthetic evidence record and the separately supplied original cutoff. The caller establishes provenance and the function checks the declared kind and availability. The walkthrough retains its explicit graph entry sequence and its private `_SyntheticPosition` for assessment and strategy. ADR-231 assigns enforcement to the application caller.

Documentation-only Chunk 244 (published at `60fafddf6c339635acb5cb83cf8d3d52a2c0f654`, tag `chunk-244`) records [ADR-244](DECISIONS.md#adr-244--the-scenario-operator-issues-the-offline-contract-completion-decision). The scenario operator issues the decision for the first offline workflow, and the application caller enforces the three requirements before permitting ingestion entry.

Chunk 245 (published at `31df041ab55472eac7280a327ba1635f5c3eb708`, tag `chunk-245`) implements the [offline decision contract](DATA_CONTRACTS.md#offline-contract-completion-decision) as a frozen `ContractCompletionDecision` and one standalone `continue_to_ingestion` function in `application/orchestration/contract_completion.py`. The function uses the existing exact-key read port and hands a qualifying snapshot to the injected async handler. Its acceptance test observes one delegation to the offline handler. The ADR-230 walkthrough and the terminal CONTRACT graph route keep their published sequencing. The architecture checks admit only the new record and this module's typed, state-keyed reader call. See the [checkpoint evidence](TESTING_STRATEGY.md#chunk-245-offline-contract-completion-validation).

Published Chunk 246 [tests direct delegation](TESTING_STRATEGY.md#chunk-246-offline-contract-to-ingestion-step-validation) to the existing application step and in-memory context. The direct path returns `INGESTION/RUNNING` on success. The graph owns success routing to `FORECASTING/RUNNING`. The test-only [Chunk 247 regression](TESTING_STRATEGY.md#chunk-247-offline-ingestion-executor-failure) is published at `6e7cddb8b39f3d4bdd66a2655828433a6248a522`, tag `chunk-247`.

Published documentation-only Chunk 248 records [ADR-248](DECISIONS.md#adr-248--the-first-decision-aware-offline-caller-delegates-ingestion-to-the-graph). Published Chunk 249 (`9ee0f9c6dbabcc1d64f155eba347da0007324bce`, tag `chunk-249`) adds `run_ingestion_graph` in `application/orchestration/graph.py`. The composed tests bind the compiled graph and pass the bound callable to `continue_to_ingestion`. The continuation supplies the authorized `INGESTION/RUNNING` snapshot. The handler awaits the graph once and reconstructs the complete returned `WorkflowState`. The graph owns ingestion execution and the success or handled-failure route. See [Chunk 249 validation](TESTING_STRATEGY.md#chunk-249-composed-offline-acceptance).

Published Chunk 250 uses that composition in the one-hour offline CLI under [ADR-250](DECISIONS.md#adr-250--opt-in-operator-decision-for-the-offline-walkthrough). The walkthrough records fixture regulatory evidence, qualifies a timely prior confirmation, and calls the application gate in decision-aware mode. The shared forecasting and proposal path consumes the full returned `FORECASTING/RUNNING` snapshot. The CLI explains ordinary operator stops before graph execution. ADR-230 governs the CLI without the decision flag and the existing Python entry point.

Published Chunk 225 selects the existing ML-owned `PreviousDayPersistenceConsumerLoadForecastModel` in the standalone script under [ADR-233](DECISIONS.md#adr-233--the-offline-walkthrough-selects-previous-day-load-persistence). The script injects it through the model port. The recorded forecast and returned handoff carry the MW from the fixture observation exactly 24 hours before delivery.

Published Chunk 226 selects the existing ML-owned `PreviousDayPersistenceDAMPriceForecastModel` at the same standalone composition boundary under [ADR-234](DECISIONS.md#adr-234--the-offline-walkthrough-selects-previous-day-dam-price-persistence). The DAM forecast in the returned handoff carries the price from the synthetic observation exactly 24 hours before delivery. Ingestion, regulatory provider outputs, risk assessment, and bid proposals remain deterministic fixtures. Production model selection and wiring are outside this decision.

Published documentation-only Chunk 251 specifies the roster and issue instant in [ADR-251](DECISIONS.md#adr-251--synthetic-full-day-forecast-roster-and-issue-time). Published Chunk 252's [offline caller](scripts/run_full_day_forecast.py) checks each fixture-declared complete history against its request's issue time, builds the existing executor with the two persistence adapters, and returns `ForecastingSuccess` directly. The adapters use record timestamps for exact-lag lookup and copy each request's issue time. The forecast-only path ends at the executor, before workflow recording and proposal continuation.

Published documentation-only Chunk 253 introduced the [operator command](TESTING_STRATEGY.md#chunk-253-full-day-forecast-operator-command) to format the forecast-only result. Published documentation-only Chunk 254 adds the fixed, separately dated one-hour commercial note after the validated forecasts under [ADR-254](DECISIONS.md#adr-254--display-the-one-hour-commercial-evidence-after-the-full-day-forecast). The [ADR-250 CLI](TESTING_STRATEGY.md#chunk-250-decision-aware-offline-walkthrough) separately evaluates the one-hour decision and produces hypothetical proposals when authorized.

Documentation-only Chunk 255 was published at `8f266f586b4d297903df9893d965406f977a3a72` (lightweight tag `chunk-255`). Alex accepted the fixture-driven walkthrough under [ADR-255](DECISIONS.md#adr-255--close-the-fixture-driven-dam-day-walkthrough). The five-phase Chief Orchestrator Agent wiring remains open. Documentation-only Chunk 256 was published at `9a1944677e47693111a05908a45045f471de9212` (lightweight tag `chunk-256`). Chunk 257 was published at `e8765179b99f1520e53347314ac45fdfff8a5417` (direct lightweight tag `chunk-257`). Chunk 258 was published at `f712e96c7abbf1a2b25c933b48f48a3cd8472c25` (direct lightweight tag `chunk-258`). Chunk 259 was published at `fd1b6813e0607f4454865d699aac919916da66d6` (direct lightweight tag `chunk-259`). Chunk 260 was published at `a58cb0d865497e3199bb37310ad930f27268f6d6` (direct lightweight tag `chunk-260`). See the [Chunk 258 walkthrough validation](TESTING_STRATEGY.md#chunk-258-decision-aware-chief-orchestrator-adoption).

Published Chunk 227 documents a caller-supplied [synthetic position](DATA_CONTRACTS.md#synthetic-pre-bid-position) for one delivery interval under [ADR-235](DECISIONS.md#adr-235--synthetic-pre-bid-position-for-one-delivery-interval). Published Chunk 228 supplies the position and a separate 10:30 UTC proposal cutoff to the standalone assessment fixture. The fixture checks workflow and seller association against the real request, checks evidence timing, and requires exactly one DAM point matching market, currency, and interval start. The exact assessment reaches the bid request and handoff with a signed Decimal margin or `None`. The normal proposal path completes in either case. Published Chunk 229 renders the exact returned handoff at the existing standalone CLI entry point after one invocation. It displays the optional signed Decimal margin and the bid fields in tuple order, with delivery expressed in UTC. Published Chunk 230 defines the caller-owned evidence prerequisite in [ADR-236](DECISIONS.md#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage). Published Chunk 231 injects optional strategy evidence and the cutoff into a dedicated bid fixture. During the real proposal call, the fixture matches that evidence against the bid request and reports a purchase need or `None` through the walkthrough callback. The existing handoff carries the assessment and independent SELL proposal. Published documentation-only Chunk 232 records [ADR-237](DECISIONS.md#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval) for the matching finding. It specifies 2 MW of constant full coverage for the fixture's explicit one-hour UTC interval. Published Chunk 233 consumes the callback once in the standalone `--show-coverage` CLI path. It displays the obligation, energy, UTC interval, and average power using Decimal elapsed hours and division. An observed absent finding displays coverage as unavailable. The default CLI displays the three handoff lines. Production commercial inputs and risk methodology remain open.

Documentation-only Chunk 234 (published at `863a4b29246e5c81375df1d85a9092b685c0b010`, tag `chunk-234`) records Alex's approval of the caller-supplied [synthetic purchase price ceiling](DATA_CONTRACTS.md#synthetic-purchase-price-ceiling) of 44.00 AMD/MWh under [ADR-238](DECISIONS.md#adr-238--caller-supplies-the-synthetic-purchase-ceiling). The obligation, interval, currency, and pre-bid availability govern applicability.

Chunk 235 (published at `8c19a46064c19209d4f527869cbb343469fdc997`, tag `chunk-235`) implements this check inside the standalone walkthrough. The Python caller passes separate frozen cap evidence with an existing `EnergyPrice` into the fixture bid port. During the normal strategy call, the port first qualifies the position using the existing DAM point check, then matches cap obligation ID, both UTC endpoints, position sale-price currency, and first availability by the inclusive cutoff. The coverage callback carries the exact applicable price or an undetermined ceiling on a present finding. An absent or nonqualifying position yields an absent finding. The immutable handoff carries the assessment and independent SELL proposal. At that checkpoint, the default CLI displayed the three handoff lines, and `--show-coverage` appended the sizing line.

Chunk 236 (published at `defea3ceb7e11a3ad04305adf93525da3840e070`, tag `chunk-236`) supplies explicit ADR-238 cap evidence from the standalone CLI caller when `--show-coverage` is set. The same strategy call evaluates the evidence, and the renderer appends the observed `EnergyPrice` or `undetermined` to the sizing line for a present finding. Absent findings display coverage as unavailable. The default CLI displays the three handoff lines, including the independent SELL proposal. BUY-limit selection was open at the Chunk 236 checkpoint.

Documentation-only Chunk 237 (published at `fc0c12f5d6ef1c77652bae9bf28a8ee49aa427de`, tag `chunk-237`) records [ADR-239](DECISIONS.md#adr-239--use-the-applicable-purchase-ceiling-as-the-synthetic-buy-limit). For the qualifying fixture, the hypothetical BUY limit takes the amount and currency of the applicable cap. At that checkpoint the callback and CLI reported the ceiling.

Chunk 238 (published at `c05f9df9f6bc4ce7203f936c76b241f4bbf84c07`, tag `chunk-238`) uses the observed ceiling in the existing standalone `--show-coverage` renderer to display the hypothetical full-coverage cost. The renderer multiplies the finding's outstanding MWh by the ceiling's amount per MWh and uses the ceiling currency. The callback and proposal handoff retain their existing contracts. Both forecast cases still return only the independent SELL.

Chunk 239 (documentation-only, published at `fae39d410f833692b86d41c83e1a7aaa127b80c8`, tag `chunk-239`) records Alex's [ADR-240](DECISIONS.md#adr-240--append-the-offline-coverage-buy-in-both-approved-forecast-cases) for the two offline examples.

Chunk 240 (published at `fd092be29307e5e2321e5a2898a0b6f7dda4400b`, tag `chunk-240`) implements the decision in the standalone fixture bid port. It qualifies the position and cap for coverage as before, then appends a BUY after the independent SELL for the exact documented position, 44.00 AMD/MWh cap, and either approved DAM forecast. The strategy uses the applicable price and sizes the BUY from outstanding energy and elapsed interval hours. Other inputs retain the single SELL. The optional coverage callback reports one observation when registered, and the existing handoff and CLI carry the strategy's proposal order.

Documentation-only Chunk 241 (published at `234e15776b71e4111b700283651f179020dfc20a`, tag `chunk-241`) records Alex's approval in [ADR-241](DECISIONS.md#adr-241--omit-the-offline-coverage-buy-without-an-applicable-purchase-ceiling). A qualifying position without an applicable ceiling yields the independent SELL only and one present finding with `purchase_ceiling=None` for a registered observer. The exact proposal tuple flows through the existing immutable handoff. The [Python walkthrough](scripts/run_proposal_walkthrough.py#L463) can supply the matching position and omit cap evidence, then render the handoff and the captured finding through the [existing renderers](scripts/run_proposal_walkthrough.py#L548). The stock `--show-coverage` CLI supplies the applicable 44.00 AMD/MWh cap.

Chunk 208 (published at `8c71a22f0e1513c8981583170c2ce9026cbeecd8`, tag `chunk-208`) adds one application-owned, unwired service, `TradingStrategyProposalHandoffService` in `energy_trading.application.orchestration.trading_strategy_proposal_handoff`:

```text
Caller-supplied RiskAssessment + ForecastingSuccess → TradingStrategyProposalHandoffService → TradingStrategyExecutionService → RiskAndBidProposalHandoff
```

The constructor takes exactly one required keyword-only `trading_strategy_service: TradingStrategyExecutionService`, stored by identity. The async `execute` takes exactly seven required keyword-only canonical inputs (`workflow_id`, `portfolio_id`, `delivery_date`, `risk_assessment`, `forecasting_success`, `generation_availability`, `regulatory_constraints`), awaits the injected service exactly once with every input unchanged, then constructs exactly one `RiskAndBidProposalHandoff` from the original identity, delivery date, `ForecastingSuccess`, `RiskAssessment`, and the exact returned `tuple[MarketBid, ...]`, and returns it unchanged. The execution service keeps sole ownership of `TradingStrategyBidRequest` assembly, and the handoff contract keeps sole ownership of structural validation, so a nonconforming proposal result fails with the handoff's own `TypeError`. Request-validation and bid-port failures propagate unchanged before any handoff exists; there is no retry, fallback, default proposal, or partial handoff.

The service does not calculate risk, retrieve forecasts, call `PortfolioRiskExecutionService`, or coordinate Phase 4: the forecasting result and risk assessment arrive already obtained from the caller, so forecast → risk → bid sequencing remains caller-owned and no Risk & Bid coordinator exists. The returned handoff does not represent approval: it carries the same proposal data the execution service returned, with no approval, authorization, eligibility, submission, exchange-acceptance, or settlement field, and the service adds none, because no verified risk-acceptance or eligibility rule exists to justify such a state. The module imports only `datetime`, `forecasting_success`, `risk_and_bid_proposal_handoff`, `trading_strategy_execution`, and canonical domain types (dependency direction application → domain is unchanged); it is not exported, not referenced by `WorkflowState`, the graph, any API module, or `create_app()`, and is not an agent (the concrete-agent count remains 10). Historical architecture tests now exempt exactly this module from the Trading Strategy execution and Risk & Bid handoff no-consumer scans, each with a positive test, and the orchestration-class inventory lists it.

Chunk 207 (published at `d04fdf4dbc14ad5b9072100dd2837bc46a1eda13`, tag `chunk-207`) adds one application-owned, unwired, immutable output record, `RiskAndBidProposalHandoff` in `energy_trading.application.orchestration.risk_and_bid_proposal_handoff`:

```text
ForecastingSuccess + RiskAssessment + tuple[MarketBid, ...] → RiskAndBidProposalHandoff
```

The record is a frozen, slotted, keyword-only dataclass with exactly six required fields and no defaults: `workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `forecasting_success: ForecastingSuccess`, `risk_assessment: RiskAssessment`, and `bid_proposals: tuple[MarketBid, ...]`. `__post_init__` follows the published Chunk 197 and Chunk 202 request conventions: nonblank string identifiers (never stripped), an exact `date` (a `datetime` is rejected), `isinstance` checks for the canonical forecasting aggregate and risk assessment, and an actual tuple whose elements are all `MarketBid`; an empty proposal tuple is structurally valid. Every supplied object, the proposal tuple, and each bid are preserved by identity and order; nothing is copied, reconstructed, sorted, filtered, deduplicated, or aggregated, and no cross-object currency, horizon, delivery, or identity-matching rule is imposed because none is verified.

The record captures output data for a future Risk & Bid proposal coordinator. It does not represent trading authorization, risk approval, bid eligibility, regulatory clearance, submission, exchange acceptance, settlement, or successful market execution, and it carries no approval, authorization, readiness, eligibility, status, submission, exchange-acceptance, or settlement field: a present `RiskAssessment` is not approval, a present `MarketBid` is not submission eligibility, and an empty tuple is not risk acceptance or trading success. The module imports only `dataclasses`, `datetime`, `forecasting_success`, `domain.models.trading`, and `domain.value_objects.quantities` (dependency direction application → domain is unchanged); it invokes no agent, execution service, forecasting reader, assessment port, or bid port, constructs no canonical domain object, and performs no I/O. It is not exported from `application/orchestration/__init__.py` and is not referenced by `WorkflowState`, the graph, any agent or port, any API module, or `create_app()`. No production coordinator, Phase 4 graph node, or wiring exists yet; Chunk 208's `TradingStrategyProposalHandoffService` is its only constructor. The historical exhaustive orchestration-class inventory in `tests/architecture/test_orchestration_state_boundary.py` now lists `RiskAndBidProposalHandoff`; its equality assertion remains exact, and the concrete-agent inventory (10 agents) is unchanged.

Chunk 205 (published at `0941bec11e01259bcd828775631e22a4b758ed05`, tag `chunk-205`) adds offline integration verification only — no production code, builder, coordinator, abstraction, package export, graph node or topology, FastAPI route, or wiring changed. `tests/unit/api/test_forecasting_to_trading_strategy_vertical_slice.py` exercises the complete explicitly sequenced vertical slice:

```text
Real forecasting graph → shared ForecastingSuccess context → real Portfolio Risk execution
  → canonical RiskAssessment → real Trading Strategy execution → test-provided canonical bid proposals

ForecastingPlan (prepared in wrapped InMemoryForecastingWorkflowContext)
  → compiled build_workflow_graph (ainvoke, forecasting/running → risk_and_bid/running)
  → ForecastingWorkflowStep → ParallelForecastingExecutionService (test-only model ports)
  → InMemoryForecastingReadAfterWriteContext.record_success (graph ends at END)
  ── explicit test-level sequencing, outside the graph ──
  → build_portfolio_risk_execution_service(forecast_reader=<same wrapper>, assessment_port=<fake>)
  → PortfolioRiskExecutionService.execute → PortfolioRiskAgent.run
  → PortfolioRiskAssessmentPort.assess (deterministic test-only fake) → RiskAssessment
  → test reads ForecastingSuccess back through the same wrapper (external caller)
  → TradingStrategyExecutionService.execute(risk_assessment, forecasting_success, ...)
  → TradingStrategyAgent.run (real agent, via AgentPort)
  → TradingStrategyBidPort.propose_bids (deterministic test-only fake)
  → tuple[MarketBid, ...], returned unchanged
```

Test-level sequencing is distinct from production graph wiring. The test, not a production coordinator, owns the order forecast → risk → bid; the compiled graph still visits only `workflow_entry`, `forecasting`, and `forecasting_success_transition` on this path, stops at `risk_and_bid`/`running`, and has no Portfolio & Risk, Trading Strategy, market-gateway, billing, or settlement node. The graph-facing forecasting context and the Portfolio Risk read port are the exact same read-after-write wrapper instance; no second forecast store exists. `PortfolioRiskExecutionService` owns its existing forecast read; `TradingStrategyExecutionService` performs no forecast retrieval or risk execution and receives both objects from the test. Deterministic fakes are used only at the external/model and numerical-decision seams: the Consumer Load and DAM model ports, `PortfolioRiskAssessmentPort`, and `TradingStrategyBidPort` (plus inert Regulatory and Phase 2 graph collaborators and recording forwarders over the published initial attempt source and terminal-fail policy). The compiled graph, the read-after-write wrapper, both execution services, and both agents are real. Failure isolation: a Consumer Load or DAM terminal failure publishes no success, so the risk stage fails closed with `ResourceNotFoundError` and Trading Strategy is never reached; an assessment `DependencyUnavailableError` propagates unchanged and blocks Trading Strategy; a bid-port `DependencyUnavailableError` propagates unchanged after exactly one call with no retry or default proposal, leaving the published forecast and the produced assessment untouched. The fixture assessment and bids are not risk approval, trading eligibility, or authorization to submit, and Phase 4 remains unwired from the production graph, `create_app()`, and API routes.

Chunk 204 (published at `4d9a2540d728d45057adbd26b364aa151d1ed8bf`, tag `chunk-204`) adds application-owned, unwired `TradingStrategyExecutionService` in `energy_trading.application.orchestration.trading_strategy_execution`, a request-assembly and delegation use case over explicit caller-supplied canonical inputs:

```text
caller-supplied canonical inputs
  (workflow_id, portfolio_id, delivery_date, RiskAssessment, ForecastingSuccess,
   tuple[GenerationAvailabilityRecord, ...], tuple[RegulatoryConstraint, ...])
  → TradingStrategyExecutionService.execute(*, ...)                 ← application use case, assembly + delegation only
  → TradingStrategyBidRequest(...)                                  (exactly once; published Chunk 202 validation applies)
  → AgentPort[TradingStrategyBidRequest, tuple[MarketBid, ...]].run(request)
                                                                    ← injected; TradingStrategyAgent satisfies it structurally
  → TradingStrategyBidPort.propose_bids(*, request)                ← owned by the agent; no implementation exists
  → tuple[MarketBid, ...]                                           (returned by identity, unchanged)
```

The constructor takes exactly one required keyword-only `bid_agent: AgentPort[TradingStrategyBidRequest, tuple[MarketBid, ...]]` and preserves it by identity; it constructs no concrete agent and selects no bid-port implementation. `execute` has exactly seven required keyword-only parameters — `workflow_id: str`, `portfolio_id: EntityId`, `delivery_date: date`, `risk_assessment: RiskAssessment`, `forecasting_success: ForecastingSuccess`, `generation_availability: tuple[GenerationAvailabilityRecord, ...]`, and `regulatory_constraints: tuple[RegulatoryConstraint, ...]` — and returns `tuple[MarketBid, ...]`. It constructs exactly one `TradingStrategyBidRequest` with every supplied object and tuple forwarded by identity (nothing is sorted, filtered, deduplicated, aligned, normalized, aggregated, or recalculated), awaits `bid_agent.run(request)` exactly once, and returns the agent's tuple unchanged. Request-construction errors from the published request validation propagate before the agent is called; agent errors propagate unchanged with no `try`/`except`, retry, fallback, translation, or logging. An empty proposal tuple is returned unchanged; the service does not own its meaning.

Risk assessment and forecast retrieval deliberately remain outside this service. Unlike `PortfolioRiskExecutionService`, which reads one `ForecastingSuccess` by workflow identity, this service injects neither `ForecastingSuccessReadPort` nor `PortfolioRiskExecutionService`: the caller supplies an already-obtained `RiskAssessment` and `ForecastingSuccess`. Chaining forecast retrieval, risk assessment, and bid proposal into one use case would encode Risk & Bid sequencing, a cross-step error policy, and an implicit "assessment exists, therefore trading may proceed" rule before any risk policy or bid-eligibility contract exists, and the canonical `RiskAssessment` carries no verified approval or eligibility field. Keeping those inputs explicit keeps each Phase 4 step independently testable and leaves sequencing to future orchestration. The service does not approve, price, submit, or persist bids: it never calls `TradingStrategyBidPort.propose_bids` directly, calculates no bid MW/price or exposure, selects no side/product/interval, converts no units or currency, and infers no risk approval or eligibility. Dependency direction is unchanged (application orchestration → application agent contract, application port request type, application forecasting aggregate, and canonical domain); the service imports nothing from infrastructure, API, ML, LangGraph, FastAPI, persistence, or providers. It is not exported from `application/orchestration/__init__.py`, and no production graph, `create_app()`, or API wiring was added; `AgentName`, `AgentPort`, `WorkflowState`, the Trading Strategy Agent, and the bid port are unchanged. Two historical architecture tests were narrowly amended: the bid-boundary test permits exactly this module to import only `TradingStrategyBidRequest`, and the orchestration-state inventory gains `TradingStrategyExecutionService`.

Chunk 203 (published at `ff23382d95193f9cabc8f92649b3bef07f46d5cb`, tag `chunk-203`) adds the tenth concrete application agent, application-owned, unwired `TradingStrategyAgent` in `energy_trading.application.agents.trading_strategy`:

```text
caller-assembled TradingStrategyBidRequest
  → TradingStrategyAgent.run(request)                   ← application agent, delegation only
  → TradingStrategyBidPort.propose_bids(*, request)     ← injected; no implementation exists
  → tuple[MarketBid, ...]                               (returned by identity, unchanged)
```

The constructor takes exactly one required keyword-only `bid_port: TradingStrategyBidPort` and preserves it by identity; it constructs nothing and selects no concrete port implementation. `name` returns the existing `AgentName.TRADING_STRATEGY`. `run` awaits `propose_bids(request=request)` exactly once and returns the exact tuple, so the agent structurally satisfies `AgentPort[TradingStrategyBidRequest, tuple[MarketBid, ...]]` without inheriting the Protocol. Errors propagate unchanged with no retry, fallback, translation, or logging. An empty tuple is returned unchanged and does not imply risk approval, regulatory approval, or trade authorization; the agent does not own the interpretation of why a proposal collection is empty. Proposal algorithms, bid MW/price calculation, side/product/interval selection, eligibility and risk-acceptance rules, and verified market-specific rules remain external to the agent and belong to a future concrete `TradingStrategyBidPort` implementation. The agent imports only `AgentName`, the published bid port and request, and canonical `MarketBid`; it does not read forecasts, run a risk assessment, inspect `WorkflowState`, submit, or persist. It is not exported from `application/agents/__init__.py`, and no production graph, `create_app()`, or API wiring was added; `AgentName`, `AgentPort`, and `WorkflowState` are unchanged.

Chunk 202 (published at `7ca2c3688b39ae3a245740b3231eafef58c35a3e`, tag `chunk-202`) adds one application-owned, unwired Trading Strategy bid proposal boundary, `TradingStrategyBidRequest` and `TradingStrategyBidPort` in `energy_trading.application.ports.trading_strategy_bid`:

```text
caller-obtained RiskAssessment + ForecastingSuccess + generation/regulatory tuples
  → TradingStrategyBidRequest(*, workflow_id, portfolio_id, delivery_date, risk_assessment,
                              forecasting_success, generation_availability, regulatory_constraints)
  → TradingStrategyBidPort.propose_bids(*, request)   ← application Protocol, no implementation
  → tuple[MarketBid, ...]                             (canonical proposals; not authorized, submitted, cleared, or settled)
```

The request is a frozen, slotted, keyword-only dataclass whose seven required fields reuse the published canonical contracts (`RiskAssessment`, `ForecastingSuccess`, `GenerationAvailabilityRecord`, `RegulatoryConstraint`, `EntityId`) unchanged. It contains an already-obtained assessment and already-obtained forecasts; it does not retrieve forecasts through `ForecastingSuccessReadPort`, run `PortfolioRiskAssessmentPort`, or depend on `WorkflowState`. It fails closed on wrong types, blank identifiers, `datetime` in place of `date`, mutable lists, and foreign tuple elements, and preserves every supplied object by identity without normalization or cross-object validation. The port is a non-generic `typing.Protocol` with exactly one keyword-only asynchronous operation returning `tuple[MarketBid, ...]`, because Trading Strategy may propose a set of bids; tuple order carries no contract meaning. Dependency direction is application → domain (plus the application `ForecastingSuccess` aggregate); the module imports no infrastructure, ML, API, LangGraph, FastAPI, or provider code and is not exported from `application/ports/__init__.py`.

Bid proposal generation is distinct from bid authorization, submission, clearing, and settlement. The port does not decide whether bids may be submitted, accepted, or settled, and no market gateway exists. A representable empty proposal tuple, or empty generation/regulatory input tuples, is not evidence of input sufficiency, risk completeness, regulatory approval, or an approved trading decision, and a supplied `RiskAssessment` does not assert that risk is approved. Commercial constraints, portfolio positions, bid side/product/interval rules, bid eligibility, and full portfolio/risk acceptance rules remain unmodeled or unverified and belong to a future, separately authorized implementation. No Trading Strategy Agent, bid algorithm, or production wiring exists: `WorkflowState`, the compiled graph, `create_app()`, API modules, and the Portfolio & Risk agent and execution service are unchanged and do not import the module.

Chunk 196 (published at `d891942885a088adb1c7e4e885bd174697a2d500`, tag `chunk-196`) adds offline integration verification only — no production code, builder, abstraction, storage, or wiring changed. `tests/unit/api/test_forecasting_phase3_graph_read_after_write.py` composes the real Chunk 190 `build_forecasting_workflow_step_from_model_ports` and Chunk 191 `build_forecasting_failure_runtime_handler` with one real `InMemoryForecastingReadAfterWriteContext` (wrapping a real `InMemoryForecastingWorkflowContext`) injected as the forecasting workflow-context port, and reads through that same instance typed as `ForecastingSuccessReadPort`:

```text
ForecastingPlan (prepared in wrapped context)
  → compiled build_workflow_graph (ainvoke, forecasting/running)
  → ForecastingWorkflowStep: resolve_plan → ParallelForecastingExecutionService → record_success
  → InMemoryForecastingReadAfterWriteContext (delegate record, then publish first accepted success)
  → forecasting_success_transition → risk_and_bid/running (seven-field WorkflowState, no payload)
same wrapper instance as ForecastingSuccessReadPort → get_success(workflow_id=...) → exact ForecastingSuccess
```

Visibility boundaries proven offline: before invocation, and after a Consumer Load or DAM branch failure (real executor attribution → real failure runtime handling → `forecasting`/`failed`), a missing plan, or an invalid entry, `get_success` fails closed with the sanitized `ResourceNotFoundError`; reads are keyed by exact workflow identity with no near-miss match; an equal re-invocation keeps the first published object by identity; a conflicting re-invocation propagates `ConflictError` from the wrapped context through the step and graph and leaves the original success readable. Model ports, failure selector/attempt source/policy, and the Regulatory/Phase 2 collaborators are test-selected doubles, not production defaults. No production runtime, storage choice, or Risk & Bid consumer exists.

Chunk 195 (published at `a73de30`, tag `chunk-195`) adds a separate, explicitly opt-in local/dev adapter that joins the existing forecasting write context with the read boundary: infrastructure-owned, unwired `InMemoryForecastingReadAfterWriteContext` in `energy_trading.infrastructure.orchestration.forecasting_read_after_write_context`. It structurally satisfies both `ForecastingWorkflowContextPort` and `ForecastingSuccessReadPort` without inheriting either, and it wraps an explicitly supplied existing `InMemoryForecastingWorkflowContext` instead of reimplementing it:

```text
ForecastingWorkflowStep
          |
          v
InMemoryForecastingReadAfterWriteContext
          |
          +-- resolve_plan --> existing InMemoryForecastingWorkflowContext
          |
          +-- record_success --> existing InMemoryForecastingWorkflowContext
          |                         |
          |                  accepted / rejected
          |                         |
          +<--- publish only after accepted
          |
          +-- get_success --> existing accepted-result view
                                  |
                                  v
                           ForecastingSuccess
```

Ownership and ordering: the constructor takes required keyword-only `context: InMemoryForecastingWorkflowContext` and stores it by identity; it creates one instance-owned empty success mapping and one instance-owned `asyncio.Lock`, with no module- or class-level storage. `resolve_plan` delegates once and returns the wrapped context's plan unchanged. `record_success` holds the wrapper lock, awaits the wrapped context's `record_success`, and only after it returns publishes the success under `state.workflow_id` when nothing is yet visible for that key. The wrapped context stays the sole authority for recording validity, equality-based idempotency, and `ConflictError`: an equal retry leaves the first published object in place by identity, while a conflict or any other delegate failure propagates unchanged and publishes nothing. `get_success` takes the same lock, so a read cannot observe a success whose delegated record is still in progress, and it performs an exact-key lookup that fails closed with the existing `ResourceNotFoundError` and a fixed sanitized message.

Visibility boundary: read-after-write is guaranteed only within one wrapper instance and only for writes made through it. Writes made directly on the wrapped context are not hydrated into the wrapper's view, the wrapper never reads the context's private attributes, and two wrapper instances do not share records. This is a process-local, non-durable view — not a database, event store, generic repository, or distributed-consistency claim. It is distinct from the Chunk 194 snapshot reader below, which serves caller-supplied snapshots and remains independent: the wrapper does not import or instantiate it, and wrapper writes are not visible through it. The wrapper is not exported from the infrastructure orchestration package and is not imported by `create_app()`, API modules, application modules, or `graph.py`; no Risk & Bid consumer exists and no production storage is selected.

Chunk 194 (published at `85074f7`, tag `chunk-194`) adds the first concrete implementation of that read boundary: infrastructure-owned, unwired `InMemoryForecastingSuccessReader` in `energy_trading.infrastructure.orchestration.forecasting_success_reader`. It is a process-local local/dev adapter for caller-supplied, already-completed snapshots — not a database and not a production storage decision. What exists now is:

```text
Caller-supplied completed ForecastingSuccess snapshots
                       |
                       v
           InMemoryForecastingSuccessReader
                       |
                 get_success
                       |
                       v
              ForecastingSuccess
                       |
                       v
           Future Risk & Bid consumer
                    (not wired)
```

The constructor takes required keyword-only `successes: Mapping[str, ForecastingSuccess]` and copies the mapping once; the canonical `ForecastingSuccess` objects are kept and returned by identity. Async `get_success(*, workflow_id: str)` is an exact-key lookup that raises the existing `ResourceNotFoundError` with a fixed sanitized message when absent; it never fabricates a result or falls back to another workflow. The reader structurally satisfies `ForecastingSuccessReadPort` without inheriting it and has no write method.

This reader is **not** a shared backing store for `InMemoryForecastingWorkflowContext`. The context still owns plan resolution and success recording with its own private storage; the reader does not import the context, touch its private attributes, or share storage with it, so a success recorded through the context is not readable through the reader. A future production read/write integration needs an explicitly designed backing-store ownership and consistency contract. The reader is not exported from the infrastructure orchestration package and is not imported by `create_app()`, API modules, application modules, or `graph.py`; no Risk & Bid consumer exists.

Chunk 193 adds one application-owned, unwired read boundary: `ForecastingSuccessReadPort` in `energy_trading.application.orchestration.forecasting_success_read`, a non-generic `Protocol` with exactly one operation, `async get_success(self, *, workflow_id: str) -> ForecastingSuccess`. The intended future flow is:

```text
Phase 3 forecasting (ForecastingWorkflowStep → ParallelForecastingExecutionService)
      |
      v
ForecastingSuccess publication (existing ForecastingWorkflowContextPort.record_success)
      |
      v
External context/storage owner (future concrete adapter — not yet implemented)
      |
      v
ForecastingSuccessReadPort.get_success(workflow_id=...)   ← implemented now (Protocol only)
      |
      v
Future Risk & Bid application consumer (Portfolio & Risk / Trading Strategy — not yet implemented)
```

Only the Protocol box is implemented. There is no concrete reader, no storage technology selected, and no consumer; the current `InMemoryForecastingWorkflowContext` does **not** implement this port and is unchanged. Nothing in `create_app()`, the API layer, `graph.py`, or `WorkflowState` imports it.

The read port is deliberately separate from `ForecastingWorkflowContextPort`. That context port serves the forecasting phase itself — resolving the plan for a `WorkflowState` and recording the success — and keeps exactly its published two methods. Downstream consumers need only a read of an already-published result keyed by explicit workflow identity; they must not be able to resolve plans or record results, and they should not depend on a whole `WorkflowState` snapshot. The port returns the existing canonical `ForecastingSuccess` unchanged, adds no DTO or `WorkflowState` field, and does not manufacture a result when none exists: a future implementation must fail closed using established application errors. The exact ordered orchestration class inventory in `tests/architecture/test_orchestration_state_boundary.py` now explicitly recognizes `ForecastingSuccessReadPort` (between `ForecastingSuccess` and `ForecastingWorkflowStep`); that inventory still rejects any other new orchestration class.

Chunk 192 adds offline integration verification only — no new production layer, builder, service, or wiring. The tested, caller-composed dependency path is:

```text
test-fake ConsumerLoadForecastModelPort ─┐
test-fake DAMPriceForecastModelPort ─────┼→ Chunk 190 build_forecasting_workflow_step_from_model_ports
InMemoryForecastingWorkflowContext ──────┘                 │
                                                           v
                                              ForecastingWorkflowStep ──────────┐
                                                                                v
                                         existing build_workflow_graph → compiled graph (ainvoke)
                                                                                ^
test-selected selector + attempt source + policy                                │
        → Chunk 191 build_forecasting_failure_runtime_handler                   │
        → ForecastingFailureRuntimeHandlingService ─────────────────────────────┘
```

The distinction is explicit: (1) the production graph and the Chunk 188–191 builders already existed and are unchanged; (2) `tests/unit/api/test_forecasting_phase3_vertical_slice.py` now proves offline that they interoperate — forecasting/running reaches `risk_and_bid`/`running` with one recorded `ForecastingSuccess`, a single attributed Consumer Load or DAM Price failure reaches `forecasting`/`failed` through the real TaskGroup `BaseExceptionGroup` and failure chain, a missing plan propagates `ResourceNotFoundError`, and invalid entry fails closed; (3) production runtime composition, a selected model, a selected failure policy, durable context, and `create_app()` wiring remain absent. Regulatory and Phase 2 collaborators are test doubles in these tests, and the selector, attempt source, and policy chosen in fixtures are not production defaults.

Chunk 191 adds API-owned, unwired forecasting failure-runtime composition: `build_forecasting_failure_runtime_handler` in `energy_trading.api.composition.forecasting_failure_runtime`.

```text
caller-supplied ForecastingFailureSelectionPort
                                 → ForecastingFailureContextResolutionService
                /                    |
caller-supplied ForecastingAttemptNumberPort
                                     v
                 ForecastingFailureContextPreparationService
                                     |
caller-supplied FailurePolicyPort    |
              |                      |
              v                      |
ForecastingFailureDecisionService    |
              |                      |
              v                      |
 ForecastingFailureHandlingService   |
              |                      |
              +----------+-----------+
                         |
                         v
         ForecastingFailureRuntimeHandlingService (returned unchanged)
```

Construction sequence: resolution service from the exact selector and attempt-number source → preparation service from that exact resolution service → decision service from the exact policy → handling service from that exact decision service → runtime handler from the exact preparation and handling services; each of the five published application classes is constructed exactly once per call, positionally, matching their existing constructors, and no method on any of them runs inside the builder. The separation is explicit: Chunks 188–190 construct the successful forecasting path (`ForecastingWorkflowStep`), and Chunk 191 constructs the complementary failure-handling dependency graph (`ForecastingFailureRuntimeHandlingService`). LangGraph continues to receive both as already-composed dependencies through `build_workflow_graph`. All three policy ports remain caller-supplied and forwarded by identity; the builder does not choose `StrictSingleForecastingFailureSelector`, `InitialForecastingAttemptNumberSource`, or `InitialForecastingFailurePolicy` (their existence does not make them production defaults), adds no new business rule, winner rule, attempt tracking, retry, or fallback, and leaves failure semantics with the existing application services. It imports no ML or infrastructure; `create_app()`, lifespans, HTTP routes, and LangGraph remain unaware of it; Phase 3 production runtime remains incomplete.

Chunk 190 adds API-owned, unwired forecasting stack composition: `build_forecasting_workflow_step_from_model_ports` in `energy_trading.api.composition.forecasting_stack`.

```text
caller-supplied ConsumerLoadForecastModelPort
                         \
                          → Chunk 188 build_parallel_forecasting_execution_service
                         /         |
caller-supplied DAMPriceForecastModelPort
                                   |
                                   v
                      ForecastingExecutionPort (exact executor)
                                   |
caller-supplied ForecastingWorkflowContextPort
                         \         |
                          → Chunk 189 build_forecasting_workflow_step
                                   |
                                   v
                         ForecastingWorkflowStep (returned unchanged)
```

Delegation chain: `build_forecasting_workflow_step_from_model_ports` → `build_parallel_forecasting_execution_service(consumer_load_model=..., dam_price_model=...)` exactly once → `build_forecasting_workflow_step(context=..., executor=<that exact executor>)` exactly once → return that exact step. Ownership stays split: Chunk 188 owns model-port → agent → executor construction; Chunk 189 owns context/execution-port → workflow-step construction; Chunk 190 only delegates to both and owns no independent construction policy (it constructs no agent, executor, or step itself and never imports an agent module). All three ports are caller-supplied and forwarded by identity; the builder is synchronous and construction-only, selects no concrete model or context implementation, and imports no ML or infrastructure. This is an opt-in construction path only: `create_app()`, lifespans, HTTP routes, and LangGraph remain unaware of it, `build_workflow_graph` still accepts an already-composed `ForecastingWorkflowStep`, and Phase 3 production runtime remains incomplete.

Chunk 189 adds API-owned, unwired forecasting workflow-step composition: `build_forecasting_workflow_step` in `energy_trading.api.composition.forecasting_workflow`.

```text
caller-supplied ForecastingWorkflowContextPort implementation
          \
           → ForecastingWorkflowStep
          /
caller-supplied ForecastingExecutionPort implementation
```

Composition ownership is API/composition. Both ports remain explicit caller inputs forwarded by identity, and the caller owns their implementations and lifetime; the builder is synchronous and construction-only (no `resolve_plan`, `record_success`, `execute`, `run`, or `forecast`). It imports only the three application modules defining `ForecastingWorkflowContextPort`, `ForecastingExecutionPort`, and `ForecastingWorkflowStep`; it imports no ML or infrastructure, accepts no model ports, and constructs no agents or `ParallelForecastingExecutionService`. Chunk 188 remains separately responsible only for model-port → agent → executor construction; Chunk 189 itself does not chain the two builders; Chunk 190 later adds the separately authorized outer composition that chains them. `create_app()` and LangGraph remain unaware of this builder; `build_workflow_graph` continues to accept an already-composed `ForecastingWorkflowStep`.

Chunk 188 adds API-owned, unwired forecasting execution composition: `build_parallel_forecasting_execution_service` in `energy_trading.api.composition.forecasting_execution`.

```text
caller-supplied ConsumerLoadForecastModelPort implementation
    → ConsumerLoadForecastAgent
        → ParallelForecastingExecutionService
        ← DAMPriceForecastAgent
    ← caller-supplied DAMPriceForecastModelPort implementation
```

Composition ownership is API/composition. Both models remain explicit caller inputs forwarded by identity; the builder is synchronous and construction-only (no `forecast`, `run`, or `execute`). Concrete ML stays outside application and outside this builder (no `energy_trading.ml` import), application agents still contain no ML logic, and the executor still owns only concurrent execution. There is no production model selection, no settings/env access, no `create_app()` wiring, and no LangGraph wiring; LangGraph still injects the already-composed `ForecastingWorkflowStep`. Phase 3 runtime execution remains incomplete.

Chunk 122 added the Phase-3 application plan contract only. Chunk 123 added the Phase-3 application success aggregate. Chunk 124 added the Phase-3 application execution port. Chunk 125 added the Phase-3 application workflow-context port. Chunk 126 added the Phase-3 application workflow step. Chunk 127 added the Phase-3 application success transition. Conceptual flow:

```text
WorkflowState
    ↓
ForecastingWorkflowStep
    ↓
ForecastingWorkflowContextPort.resolve_plan
    ↓
ForecastingPlan
    ↓
ForecastingExecutionPort.execute
    ↓
ForecastingSuccess
    ↓
ForecastingWorkflowContextPort.record_success
    ↓
unchanged WorkflowState
    ↓
advance_after_forecasting
    ↓
risk_and_bid / running
```

The workflow step now exists as `async run(self, state: WorkflowState) -> WorkflowState`. It injects the published context and execution ports, preserves typed object identity, and returns the original snapshot unchanged. It does not mutate phase or status. LangGraph injects that already-composed step on `FORECASTING`/`RUNNING` (`workflow_entry` → `forecasting`, then `forecasting`/`running` → `forecasting_success_transition` → `END` or `forecasting`/`failed` → `END`) and does not own concurrency. `advance_after_forecasting(state: WorkflowState) -> WorkflowState` is a separate pure function. Valid source is `FORECASTING`/`RUNNING`. Destination is `RISK_AND_BID`/`RUNNING`. It returns a new immutable snapshot and does not embed forecast payloads. LangGraph node `forecasting_success_transition` applies it after the forecasting step. The context port now exists as keyword-only `async resolve_plan(*, state: WorkflowState) -> ForecastingPlan` and keyword-only `async record_success(*, state: WorkflowState, success: ForecastingSuccess) -> None`. It externalizes Phase-3 payload ownership. Infrastructure `InMemoryForecastingWorkflowContext` is an unwired local/dev structural implementation and is not production persistence. The execution port now exists as keyword-only `async execute(*, plan: ForecastingPlan) -> ForecastingSuccess`. Application-owned `ParallelForecastingExecutionService` structurally implements that port by running Consumer Load and DAM agents concurrently with `asyncio.TaskGroup`. Ordinary branch failures become `ForecastingAgentFailure` leaves with canonical `AgentName` and chained causes; native TaskGroup exception/cancellation semantics still apply. Sibling cancellation is not attributed as forecast-agent failure. Application-owned `extract_forecasting_agent_failures` can extract those attributed leaves from a possibly nested exception group; the graph does not call it. Application-owned `classify_forecasting_agent_failure` can turn one attributed leaf into a sanitized `ForecastingFailureFact`; the graph does not call it. Application-owned `classify_forecasting_agent_failures` can classify an already-attributed failure tuple by delegating each element to that one-leaf classifier; the graph does not call it. Application-owned `ForecastingFailureSelectionPort` can resolve a sanitized fact tuple to one fact; the graph does not call it. Application-owned `StrictSingleForecastingFailureSelector` implements that contract for the unambiguous one-fact case only; zero or multiple facts fail closed, simultaneous multi-failure selection remains unresolved, and the graph does not call it. Application-owned `ForecastingAttemptNumberPort` can return the current 1-based forecasting attempt for a workflow identity; there is no concrete source, no increment/reset semantics on the port, and the graph does not call it. Application-owned `build_forecasting_failure_policy_context` can construct existing `FailurePolicyContext` from already-sanitized keyword-only fields; it does not select failures, look up attempts, invoke policy, or execute an action, and the graph does not call it. Graph wiring of that executor does not. `ForecastingSuccess` fields are exactly `consumer_load_forecast: tuple[LoadForecastPoint, ...]` and `dam_price_forecast: tuple[PriceForecastPoint, ...]`. Canonical forecast points are reused; empty tuples remain valid successful outputs. There is no duplicate result schema, no cross-result timestamp/horizon invariant, and no Consumer → DAM domain dependency. Everything after these seams remains absent: no production/LangGraph wiring of the executor, no production/durable context adapter, no LangGraph wiring of `fail_after_forecasting`, no LangGraph wiring of `StrictSingleForecastingFailureSelector`, no forecasting attempt tracking/policy/runtime handling, no selected ML adapter, no feature pipeline, and no runtime/API composition. Both aggregates retain supplied objects unchanged. `WorkflowState` remains the seven-field snapshot and does not carry the forecast payload. Phase 3 is not generally complete: the graph can invoke the abstract workflow step and apply the success transition, and local/dev can use the in-memory context adapter, but the concurrent executor remains unwired from LangGraph/`create_app()` and there is still no production context implementation.

Chunk 157 adds a LangGraph-free Phase-3-specific strict single-failure selector after the published selection contract. Application owns concrete `StrictSingleForecastingFailureSelector` that structurally satisfies `ForecastingFailureSelectionPort` without inheriting it:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
   exactly one fact → same fact instance
   zero or multiple facts → fail closed
→ attempt tracking still missing
→ FailurePolicyContext still missing
→ policy/action still missing
→ LangGraph routing still missing
```

Exactly one sanitized fact is returned unchanged. Zero facts and two-or-more facts raise the same sanitized `InvalidRequestError`. There is no first/last winner, no AgentName/error-code priority, no ranking, no sorting, no deduplication, and no aggregation. Duplicate identities remain multiple facts. Simultaneous multi-failure resolution remains deliberately unresolved. The selector is not wired into LangGraph. Attempt tracking, policy context, policy/action execution, `fail_after_forecasting` invocation, and retry/fallback remain absent.

Chunk 158 adds a LangGraph-free Phase-3-specific attempt-number source contract after the strict single-failure selector. Application owns non-generic `ForecastingAttemptNumberPort` with a single async operation `get_attempt_number(workflow_id: str) -> int`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ concrete attempt tracking/source implementation still missing
→ exception-to-context preparation still missing
→ policy/action still missing
→ LangGraph routing still missing
```

The Protocol accepts only workflow identity and returns the current 1-based Phase 3 forecasting attempt. There is no concrete implementation, no increment/reset/set/record/begin/complete write API, no persistence, no retry ownership, and no empty or invalid-number production default. Attempt-number reading remains separate from classification, selection, context construction, failure policy, action execution, and LangGraph. The graph does not import or call this port. `WorkflowState` remains the seven-field snapshot.

Chunk 159 adds a LangGraph-free Phase-3-specific failure-policy context constructor after the attempt-number source contract. Application owns synchronous `build_forecasting_failure_policy_context(*, phase, error_code, attempt_number, agent_name=None) -> FailurePolicyContext`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ concrete attempt tracking/source implementation still missing
→ exception-to-context preparation still missing
→ policy/action still missing
→ LangGraph routing still missing
```

Explicit keyword-only inputs map one-for-one onto existing `FailurePolicyContext`. The caller supplies the sanitized error code, the attempt number, and the optional canonical agent identity. The builder forwards those values unchanged, relies on existing `FailurePolicyContext` validation, and does not inspect exceptions, `WorkflowState`, or failure facts. It does not select among failures, look up attempts, invoke policy, execute an action, or wire LangGraph. The graph does not import or call this function. `WorkflowState` remains the seven-field snapshot.

Chunk 160 adds a LangGraph-free Phase-3-specific failure-policy context resolution service after that constructor. Application owns concrete `ForecastingFailureContextResolutionService`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ concrete attempt tracking/source implementation still missing
→ exception-to-context preparation still missing
→ policy/action still missing
→ LangGraph routing still missing
```

Constructor injects exactly `ForecastingFailureSelectionPort` and `ForecastingAttemptNumberPort`. Keyword-only `async resolve(*, workflow_id, phase, facts) -> FailurePolicyContext` selects once with the incoming facts tuple, awaits attempt lookup once with the incoming workflow identity, then delegates construction to existing `build_forecasting_failure_policy_context`. Incoming `phase`, selected `error_code`, returned attempt number, and selected `agent_name` are forwarded unchanged. The service does not implement a selector, does not track attempts, does not duplicate published validation, does not inspect exceptions, does not invoke policy, does not execute an action, and does not wire LangGraph. The Phase 2 resolver remains separate. Exception-to-context preparation is owned by `ForecastingFailureContextPreparationService`. The graph does not import or call this service. `WorkflowState` remains the seven-field snapshot.

Chunk 161 adds a LangGraph-free Phase-3-specific failure-policy context preparation service after that resolver. Application owns concrete `ForecastingFailureContextPreparationService`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ concrete attempt tracking/source implementation still missing
→ policy/action still missing
→ LangGraph routing still missing
```

Constructor injects exactly `ForecastingFailureContextResolutionService`. Keyword-only `async prepare(*, workflow_id, phase, error) -> FailurePolicyContext` extracts attributed leaves once, classifies that tuple once, then awaits the injected resolver once. Incoming `error`, extraction result, classified facts, `workflow_id`, and `phase` are forwarded unchanged. The service does not duplicate published extraction, classification, selection, or attempt behavior. It does not inspect exceptions, invoke policy, execute an action, mutate state, or wire LangGraph. The Phase 2 preparation service remains separate. Runtime integration remains later work. The graph does not import or call this service. `WorkflowState` remains the seven-field snapshot.

Chunk 162 adds a LangGraph-free Phase-3-specific initial attempt-number source after the published attempt-number contract. Application owns concrete `InitialForecastingAttemptNumberSource` that structurally satisfies `ForecastingAttemptNumberPort` without inheriting it:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ retry-capable attempt tracking still missing
→ policy/action still missing
→ LangGraph routing still missing
```

The source is async and stateless. It returns the literal integer `1` for every workflow identity because the published runtime has no retry execution. The workflow ID remains opaque. There is no increment, reset, persistence, per-workflow map, or graph wiring. It is not a tracker and is not suitable as a future retry tracker. The Phase 2 source remains separate. The existing resolver continues to depend on `ForecastingAttemptNumberPort`, not this concrete class. Future retry support requires separately reviewed tracking semantics.

Chunk 163 adds a LangGraph-free Phase-3-specific initial failure policy after the published failure-policy contract. Application owns concrete `InitialForecastingFailurePolicy` that structurally satisfies `FailurePolicyPort` without inheriting it:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ initial failure policy (`FAIL`)
→ retry-capable attempt tracking still missing
→ RETRY / FALLBACK execution still missing
→ prepared failure-handling composition still missing
→ runtime failure handling still missing
→ LangGraph routing still missing
```

The policy is async and stateless. It returns exactly `FailureAction.FAIL` for every valid context because the published runtime has no retry or fallback execution. It does not inspect phase, error code, attempt number, or agent. It does not execute the action, mutate state, or wire LangGraph. The Phase 2 policy remains separate. Future RETRY/FALLBACK behavior requires separately reviewed runtime mechanics.

Chunk 164 adds a LangGraph-free Phase-3-specific failure-policy decision service after the published failure-policy contract and the initial policy. Application owns concrete `ForecastingFailureDecisionService` that injects exactly `FailurePolicyPort` and does not construct `InitialForecastingFailurePolicy`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ initial failure policy (`FAIL`)
→ failure-policy decision service
→ retry-capable attempt tracking still missing
→ action execution still missing
→ prepared failure-handling composition still missing
→ runtime failure handling still missing
→ LangGraph routing still missing
```

The service is async. `decide(context)` forwards the exact supplied context to the injected port, awaits that decision exactly once, and returns the exact `FailureAction` unchanged. It does not inspect context fields, branch on the action, execute FAIL/RETRY/FALLBACK, mutate `WorkflowState`, instantiate a concrete policy, or wrap policy exceptions. The Phase 2 decision service remains separate.

Chunk 165 adds LangGraph-free Phase-3-specific terminal FAIL action execution after the published failure-policy decision. Application owns `execute_forecasting_failure_action(*, state, action)`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ initial failure policy (`FAIL`)
→ failure-policy decision service
→ terminal FAIL action execution (`fail_after_forecasting`)
→ retry-capable attempt tracking still missing
→ RETRY / FALLBACK execution still missing
→ prepared failure-handling composition still missing
→ runtime failure handling still missing
→ LangGraph routing still missing
```

The function is synchronous. It receives an already-decided `FailureAction`. `FAIL` returns `fail_after_forecasting(state)` unchanged. `RETRY` and `FALLBACK` fail closed as `InvalidRequestError` with stable sanitized messages. The function does not consult policy, construct context, inspect exceptions, mutate diagnostics, or couple to LangGraph. The Phase 2 action executor remains separate. Terminal transition semantics remain owned by `fail_after_forecasting`.

Chunk 166 adds LangGraph-free Phase-3-specific prepared failure-handling composition after the published decision service and action executor. Application owns concrete `ForecastingFailureHandlingService` that injects exactly `ForecastingFailureDecisionService`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ initial failure policy (`FAIL`)
→ failure-policy decision service
→ terminal FAIL action execution (`fail_after_forecasting`)
→ prepared failure-handling composition (`handle`)
→ retry-capable attempt tracking still missing
→ RETRY / FALLBACK execution still missing
→ outer runtime failure handling still missing
→ LangGraph routing still missing
```

The service is async. `handle(*, state, context)` awaits the injected decision service exactly once with the supplied context, forwards the returned `FailureAction` and supplied `WorkflowState` to `execute_forecasting_failure_action`, and returns that executor result unchanged. It does not construct context, inspect exceptions or context fields, branch on the action, call `fail_after_forecasting` directly, instantiate a concrete policy, or mutate diagnostics. Decision-service and action-executor exceptions propagate unchanged. The Phase 2 handling service remains separate.

Chunk 167 adds LangGraph-free Phase-3-specific runtime failure-handling composition after the published preparation and prepared-handling seams. Application owns concrete `ForecastingFailureRuntimeHandlingService` that injects exactly `ForecastingFailureContextPreparationService` and `ForecastingFailureHandlingService`:

```text
forecast-agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ FailurePolicyContext construction
→ selection + attempt-number context resolution
→ exception-to-context preparation
→ initial failure policy (`FAIL`)
→ failure-policy decision service
→ terminal FAIL action execution (`fail_after_forecasting`)
→ prepared failure-handling composition (`handle`)
→ outer runtime failure handling (`WorkflowState` + `BaseExceptionGroup`)
→ retry-capable attempt tracking still missing
→ RETRY / FALLBACK execution still missing
```

The service is async. `handle(*, state, failure_group)` awaits preparation exactly once with `state.workflow_id`, `state.phase`, and the supplied group as `error`, forwards the original state plus that context to existing handling, and returns that handling result unchanged. It does not extract, classify, select, resolve attempts, construct context, invoke policy, execute actions, branch on `FailureAction`, mutate diagnostics, or catch/wrap exceptions. The currently supported single-attributed-failure terminal path is executable entirely inside application code. The Phase 2 runtime handler remains separate. LangGraph injects this outer service at the forecasting step boundary and does not reconstruct its internals.

Eleven concrete application agents exist. LangGraph delegates phase work through injected workflow steps. It injects `ParallelIngestionWorkflowStep` into node `parallel_ingestion` and awaits `run(state)`. That step can invoke the five Phase 2 agents only when a caller has composed `ParallelIngestionExecutionPort` (typically `ConcurrentParallelIngestionExecutor`) and a context port behind it. Application-owned `ParallelIngestionPlan` can hold the five existing typed Phase 2 requests together. Application-owned `ConcurrentParallelIngestionExecutor` structurally implements `ParallelIngestionExecutionPort`: it injects those five application agents, runs `agent.run(...)` concurrently with `asyncio.TaskGroup`, and returns `ParallelIngestionSuccess` only when all five succeed. Ordinary agent failures become `ParallelIngestionAgentFailure` leaves with canonical `AgentName` and chained causes; native TaskGroup exception/cancellation semantics still apply. Sibling cancellation is not attributed as agent failure. Application-owned `ParallelIngestionWorkflowContextPort` can resolve a prepared plan and record all-five-success output by workflow identity without expanding `WorkflowState`. Application-owned `ParallelIngestionWorkflowStep` composes that resolve → execute → record sequence and returns the original `WorkflowState` unchanged. Application-owned `advance_after_parallel_ingestion` can replace a valid `ingestion`/`running` snapshot with `forecasting`/`running`. LangGraph node `parallel_ingestion_success_transition` applies that function after a successful workflow step. Application-owned `fail_parallel_ingestion` can replace a valid `ingestion`/`running` snapshot with `ingestion`/`failed` without mutating diagnostics; the graph does not call it. Application-owned `ParallelIngestionFailureDecisionService` can decide a `FailureAction` from an already-constructed `FailurePolicyContext` without executing it; the graph does not call it. Application-owned `build_parallel_ingestion_failure_policy_context` can construct that published context from already-sanitized typed facts; the graph does not call it. Application-owned `execute_parallel_ingestion_failure_action` can apply terminal `FailureAction.FAIL` by delegating to `fail_parallel_ingestion` and rejects `RETRY` / `FALLBACK` as not implemented; the graph does not call it. Application-owned `ParallelIngestionFailureHandlingService` can compose an already-built `FailurePolicyContext` through the published decision service and action executor; the graph does not call it. Application-owned `extract_parallel_ingestion_agent_failures` can extract already-attributed `ParallelIngestionAgentFailure` leaves from a possibly nested exception group; the graph does not call it. Application-owned `classify_parallel_ingestion_agent_failure` can convert one attributed leaf into sanitized `ParallelIngestionFailureFact`; the graph does not call it. Application-owned `classify_parallel_ingestion_agent_failures` can classify an already-extracted attributed-failure tuple by delegating each element to that one-leaf classifier; it preserves order, cardinality, and duplicate agent identities, does not select a primary failure, and the graph does not call it. Application-owned `ParallelIngestionFailureSelectionPort` is the Phase-2-specific selection contract over that sanitized fact tuple; it has no first/last/priority winner semantics, and the graph does not call it. Application-owned `StrictSingleParallelIngestionFailureSelector` implements that contract for the unambiguous one-fact case only; zero or multiple facts fail closed, simultaneous multi-failure selection remains unresolved, and the graph does not call it. Application-owned `ParallelIngestionAttemptNumberPort` is the Phase-2-specific read-only attempt-number source contract over workflow identity; it has no increment/reset semantics on the port, and the graph does not call it. Application-owned `InitialParallelIngestionAttemptNumberSource` implements that contract for the current no-retry runtime by returning exactly `1`; it is not a tracker, and the graph does not call it. Application-owned `ParallelIngestionFailureContextResolutionService` composes that selection port, attempt-number port, and the published context builder into one `FailurePolicyContext`; it implements no selection algorithm, no attempt tracking, no policy decision, and no action execution, the strict selector and initial attempt source exist but are not auto-wired, and the graph does not call it. Application-owned `ParallelIngestionFailureContextPreparationService` composes a `BaseExceptionGroup` through extraction, tuple classification, and that resolution service into one `FailurePolicyContext`; it does not duplicate exception interpretation, does not invoke policy, does not execute an action, and the graph does not call it. Phase 3 is not generally complete: LangGraph can invoke `ForecastingWorkflowStep` and apply `advance_after_forecasting`, and application-owned `ParallelForecastingExecutionService` can concurrently execute both forecast agents and attribute ordinary branch failures as `ForecastingAgentFailure`, and application-owned `extract_forecasting_agent_failures` can extract those attributed leaves from a nested exception group, and application-owned `classify_forecasting_agent_failure` can classify one attributed leaf into `ForecastingFailureFact`, and application-owned `classify_forecasting_agent_failures` can classify an attributed-failure tuple by delegating independently to that one-leaf classifier, and application-owned `ForecastingFailureSelectionPort` can resolve a sanitized fact tuple to one fact, and application-owned `StrictSingleForecastingFailureSelector` implements that contract for the unambiguous one-fact case only, and application-owned `ForecastingAttemptNumberPort` can return the current 1-based forecasting attempt for a workflow identity, and application-owned `build_forecasting_failure_policy_context` can construct existing `FailurePolicyContext` from already-sanitized keyword-only fields, and application-owned `ForecastingFailureContextResolutionService` can compose selection, attempt lookup, and that builder into one `FailurePolicyContext`, and application-owned `ForecastingFailureContextPreparationService` can compose extraction, tuple classification, and that resolution service into one `FailurePolicyContext`, but that executor, extractor, classifiers, selection port, selector, attempt-number port, context builder, resolution service, preparation service, initial policy, decision service, action executor, prepared handling service remain unwired from LangGraph/`create_app()`, there is still no production/durable context implementation, no retry-capable forecasting attempt tracking, and Phase 3 still has no RETRY/FALLBACK execution even though `InitialForecastingFailurePolicy` exists as an unwired always-`FAIL` policy, `ForecastingFailureDecisionService` can obtain a policy decision from a prepared context, `execute_forecasting_failure_action` can apply terminal `FAIL` in application code, `ForecastingFailureHandlingService` can compose an already-prepared context through decision and terminal action execution, and `ForecastingFailureRuntimeHandlingService` is injected into LangGraph at the forecasting step boundary while remaining LangGraph-free itself. Partial/failure/degraded fan-in semantics are not defined. Infrastructure `InMemoryParallelIngestionWorkflowContext` exists as unwired local/dev reference storage. Infrastructure `InMemoryForecastingWorkflowContext` exists as unwired local/dev reference storage for Phase 3 plan/success payloads. Production/durable workflow-context implementation does not exist. No weather, hydro, generation, news, or market provider exists. No weather, hydro, generation, news, or market persistence exists. No retry/fallback execution exists. LangGraph Phase 2 join (failure/degraded/runtime composition) remains future work.

## 13-agent workflow

See `AGENTS.md` for full specifications. Names below are canonical and must not be aliased.

1. Regulatory Intelligence Agent
2. Pricing & Sales Agent
3. Weather & Renewable Forecast Agent
4. Hydro Resources Agent
5. Generation Availability Agent
6. News Intelligence Agent
7. Market Monitoring Agent
8. Consumer Load Forecast Agent
9. DAM Price Forecast Agent
10. Portfolio & Risk Agent
11. Trading Strategy Agent
12. Billing & Settlement Agent
13. Chief Orchestrator Agent

## Five business phases

These are business phases, not giant implementation units. Each will be split into reviewable engineering chunks (`ROADMAP.md`).

| Phase | Business intent | Primary agents |
| --- | --- | --- |
| 1. Contract & regulatory alignment | Eligible products, constraints, commercial terms | Regulatory Intelligence Agent, Pricing & Sales Agent |
| 2. Parallel market-intelligence ingestion | Situational picture for the delivery day | Weather & Renewable Forecast Agent, Hydro Resources Agent, Generation Availability Agent, News Intelligence Agent, Market Monitoring Agent (plus historical consumption via adapters) |
| 3. Forecasting | Consumer load and DAM price | Consumer Load Forecast Agent, DAM Price Forecast Agent |
| 4. Portfolio, risk & strategy | Limits, scenarios, bid construction | Portfolio & Risk Agent, Trading Strategy Agent |
| 5. Clearing, billing & settlement | Official results and financial outcome | Billing & Settlement Agent |

The Chief Orchestrator Agent owns application-layer cross-phase sequencing. Published Chunk 257 implements the offline path from prepared CONTRACT evidence through hypothetical proposals. Chunk 258 makes `scripts/run_proposal_walkthrough.py` its first executable offline caller through `--decision-aware`. The script compiles one graph, prepares and records the Regulatory evidence, and qualifies the sale at the original cutoff. It binds both published adapters to that graph and passes the exact prepared snapshot, qualified sale, and separate operator decision to the agent. It returns the exact handoff and translates stops and handled failures for the CLI. The legacy fixture CLI and Python entry retain ADR-230. [ADR-256](DECISIONS.md#adr-256--chief-orchestrator-owns-cross-phase-sequencing-through-application-level-coordination) approves successive invocations of the existing terminal LangGraph slices and application continuations. The application gate retains CONTRACT completion enforcement and the scenario operator retains decision issuance. The graph retains the ingestion and forecasting transitions. The coordinator carries forward complete immutable workflow snapshots and preserves the exact proposal handoff. Phase 5 entry requires a separately approved evidence and authority contract. See the [Chunk 257 offline validation](TESTING_STRATEGY.md#chunk-257-chief-orchestrator-offline-validation).

`ChiefOrchestratorAgent` structurally implements `AgentPort[ChiefOrchestratorRequest, ChiefOrchestratorResult]`. The composition caller injects keyword-only `regulatory_reader: RegulatoryIntelligenceResultReadPort`, `ingestion_reader: ParallelIngestionSuccessReadPort`, `run_ingestion: Callable[[WorkflowState], Awaitable[WorkflowState]]`, `run_forecasting: Callable[[WorkflowState], Awaitable[WorkflowState]]`, and `proposal_execution: RiskAndBidProposalExecutionService`. The request supplies the complete state, optional qualified sale and independent optional operator decision. The result pairs the exact stopped or failed snapshot with an absent handoff, or pairs the complete `RISK_AND_BID/RUNNING` snapshot with the exact hypothetical handoff. Exceptions retain their delegated semantics.

The agent validates the ingestion outcome inside the authorized gate callback, so the gate's original-object stop remains distinguishable. It validates phase and status, the four workflow identity fields, and retention of existing diagnostic entries before forwarding graph results. The proposal continuation retains its eligibility and exact-key reads, and its service owns the forecast read. The agent verifies the handoff's workflow, portfolio and date against the successful snapshot. Both public graph adapters delegate to one full-payload reconstruction. The forecasting adapter requires `FORECASTING/RUNNING` before graph invocation.

Published Chunk 259 used one script-owned ingestion composition for both one-hour walkthrough entries. The existing step receives `ConcurrentParallelIngestionExecutor` with the five real agents and synthetic source ports. The executor owns structured concurrency, branch attribution, and all-success aggregation. The step resolves and records by workflow identity, and the graph owns transitions and delegates supported grouped failure handling. At that checkpoint, the aggregate contained populated hydro and generation availability results and empty weather, news, and market results. Hydro reaches the Portfolio & Risk request. Generation availability reaches both Portfolio & Risk and Trading Strategy. At that checkpoint, Consumer Load and DAM forecasts each had separately prepared history. Production provider acquisition and complete five-phase coordination remain open. See the [Chunk 259 ingestion validation](TESTING_STRATEGY.md#chunk-259-offline-five-agent-ingestion).

Published Chunk 260 keeps one compiled graph. After the graph returns the accepted `FORECASTING/RUNNING` state, the script reads the exact workflow’s ingestion aggregate, validates the declared availability of its market snapshot and prepares a new immutable plan. Its private forecasting context retrieves that plan and delegates recording and readback to the existing in-memory contexts. The decision-aware caller supplies the preparation and forecasting callable to the Chief Orchestrator Agent. The legacy route shares it after its phase and status guard. Proposal continuation independently reads the same aggregate for hydro and generation evidence, and the proposal coordinator reads the forecast once. See [ADR-257](DECISIONS.md#adr-257--one-hour-synthetic-market-snapshot-availability-before-forecast-issue).

Published Chunk 261 extends the shared one-hour preparation callable. After the ADR-257 market checks it acquires one batch with `ConsumptionCsvAdapter` through `StructuredIngestionPort[ConsumptionRecord]`. The ACL owns file reading and normalization. The script binds the synthetic availability declaration to the graph-returned workflow snapshot, intended consumer, source instance and exact acquired batch. It rejects failed normalization or mismatched evidence and passes the accepted canonical tuple directly to the existing model request. The compiled graph and five-agent aggregate retain their existing roles. See [ADR-258](DECISIONS.md#adr-258--one-hour-csv-backed-consumption-history).

Published documentation-only Chunk 262 (`c9826a4350a9708ee9afca131a975c2c86a6310a` (direct lightweight tag `chunk-262`)) records the synthetic association under [ADR-259](DECISIONS.md#adr-259--synthetic-consumer-demand-and-contract-reconciliation). Under [ADR-260](DECISIONS.md#adr-260--one-hour-synthetic-forecast-energy-and-signed-demand-reconciliation), the offline caller can supply explicit timely evidence and declare interval-average power for the exact 16:00–17:00 UTC fixture hour. The script calculates Decimal forecast energy and signed variance after the legacy or decision-aware positive route succeeds. It reuses the exact recorded forecast from the original handoff and the existing sale qualification. An optional Python observer receives the determined finding or `None`. The graph, agents, handoff, commercial calculations and CLI retain their existing responsibilities. Published Chunk 263 implements this comparison.

Chunk 264 is published at `e9944c2ae1acd8bbeb44160ab5a6a9728dafde2b` (direct lightweight tag `chunk-264`). The standalone CLI owns the exact `--print-reconciliation` token, invocation-local relationship evidence, callback count and display. The CLI renders the observed finding after the existing output. The execution service retains the single forecast read, and the renderer uses the exact recorded finding without new calculations or qualification. The coverage switch retains separate inputs and output. See [Chunk 264 validation](TESTING_STRATEGY.md#chunk-264-opt-in-demand-reconciliation-display).

### Synthetic secured supply and allocation evidence

Published Chunk 265 records [ADR-261](DECISIONS.md#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence). The offline caller provides a synthetic assertion with stable source identity, provenance and exact interval scope. Physical observations remain within the existing Hydro Resources and Generation Availability canonical boundaries. A separate allocation would link qualified supply to an outgoing obligation and require timely evidence and a complete relevant claim set.

Published Chunk 266 validates intrinsic source facts and strict Decimal MWh in the frozen domain model. Its synchronous application qualifier checks evidence kind, scope, exact endpoints, affirmative declarations and timing against independently provided context. Eligible results retain the original immutable source evidence. See the [Python contract](DATA_CONTRACTS.md#chunk-266-standalone-synthetic-secured-supply).

Chunk 267 is published at `42147ec486a1fb3ddee66ed647944ef793455f1a` under direct lightweight tag `chunk-267`. Under [ADR-262](DECISIONS.md#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source), the same application module validates the caller's target identity and tuple, limits commercial resolution to assertions visible at the original cutoff, returns a typed conflict for disagreements and delegates an unambiguous original assertion to the qualifier. The resolver is a direct Python capability with caller-owned synthetic evidence. Alias and overlap resolution, allocation and competing claims remain deferred. Economic use by Portfolio & Risk and Trading Strategy requires separate approval. See the [Python resolver contract](DATA_CONTRACTS.md#chunk-267-one-source-assertion-resolution).

Chunk 273 was published in the combined batch 272–281. [ADR-263](DECISIONS.md#adr-263--resolve-a-declared-roster-of-synthetic-secured-supply-sources-without-aggregation) adds a pure application operation in the same module. It validates the declared roster and flat evidence tuple, then delegates each source with the original shared context to the single-source resolver. Identity-tagged results carry no population completeness, independence or aggregation guarantee.

Chunk 274 was published in the combined batch 272–281. [ADR-264](DECISIONS.md#adr-264--qualify-synthetic-commercial-overlap-and-physical-backing-evidence-for-one-secured-supply-source-pair) qualifies explicit synthetic relationship evidence for one unordered source pair. Commercial overlap and physical backing remain independent. The standalone operation confers no permission to combine energy. See the [Python contract](DATA_CONTRACTS.md#chunk-274-one-source-pair-relationship-evidence).

Chunk 275 was published in the combined batch 272–281. ADR-265 defines two standalone domain evidence models and a pure application qualifier for one explicit allocation claim. The caller supplies the exact outgoing obligation association independently of the claim. The qualifier reuses source resolution and sale qualification at the original cutoff, verifies both bindings, and checks the two individual quantity limits. The secured-supply importer guard permits the exact allocation dependency edges and guards the new capability from runtime and script use. Claim-set completeness and conservation are later prerequisites for coverage and remaining supply. The walkthrough and commercial proposal path retain their existing scope.

Chunk 276 was published in the combined batch 272–281. The existing allocation application module also resolves visible assertions for one declared allocation ID. The resolver uses canonical allocation evidence and an independent cutoff. The existing importer and inward dependency guards cover this operation. Individual admissibility remains with the separate Chunk 275 qualifier. Chunk 277 builds on this resolver for allocation rosters. Economic processing remains deferred.

Chunk 277 was published in the combined batch 272–281. ADR-267 adds a synchronous roster operation in the same allocation application module. It validates the complete caller-declared roster, assertion tuple and aware cutoff, groups original assertions by canonical allocation ID, then delegates once per ID to the Chunk 276 resolver. The operation returns existing identity-bearing results directly and admits partial rosters. The existing dependency, no-I/O and runtime-consumer guards apply. Claim-set completeness, commercial admissibility, cross-identity independence, aggregate conservation, remaining supply and coverage are separate capabilities.

Documentation-only Chunk 278 was published in the combined batch 272–281. [ADR-268](DECISIONS.md#adr-268--synthetic-allocation-claim-set-completeness-and-aggregate-conservation-evidence) defines future evidence policy within the one-sale synthetic fixture. The offline caller supplies the independent population declaration, provenance, exact evidence bindings and original cutoff. The domain continues to own intrinsic canonical evidence semantics. A future application evaluator would assess consistency, applicability and endpoint closure across supplied records and use the existing individual qualification boundaries. Authoritative external population evidence would require separately approved adapters and provenance from their sources. The existing dependency directions, standalone importer and no-I/O assertions remain in effect. No component, runtime edge, port or production consumer is added. Commercial overlap, simultaneous delivery, aggregate arithmetic and operational authority remain separate from declaration consistency.

Documentation-only Chunk 279 was published in the combined batch 272–281. Chunk 277 was the latest executable increment through Chunk 279. [ADR-269](DECISIONS.md#adr-269--minimum-synthetic-allocation-completeness-declaration-for-one-exact-endpoint-revision) places intrinsic declaration semantics in the domain and reserves comparison with independent evaluation context and commercial evidence for a future application evaluator. Expected snapshots express the issuer's expectations. Application assessment must retain contradictory and unexpected evidence while preserving the existing roster invocation rules.

Chunk 280 was published in the combined batch 272–281. [ADR-270](DECISIONS.md#adr-270--standalone-offline-demonstration-report) keeps presentation in the standalone scripts. The report invokes the existing full-day callable once and the shared walkthrough caller once. The frozen script-local result preserves the exact proposal handoff and observations. Rendering uses these objects directly, with no graph access, second read, provider client or production API wiring. A complete UTF-8 document is published outside the checkout by exclusive link creation.

Chunk 281 was published in the combined batch 272–281. [ADR-271](DECISIONS.md#adr-271--operator-supplied-synthetic-consumption-for-the-offline-report) keeps optional input selection in the two scripts. The report validates the local output directory before resolving the destination and injects a frozen declaration through `_run_scenario` and `_execute_walkthrough`. Only `prepare_and_run_forecasting` invokes its file resolver, after the authorized transition and market checks. One `ConsumptionCsvAdapter` acquires one batch. The snapshot binds the declaration, state, consumer, adapter and exact result. The existing plan receives the original record tuple. The successful scenario exposes only the declared instant as operator provenance. A stopped scenario exposes none. No shared port, graph, model, second forecast read or proposal handoff changes.

## Parallel Phase 2 ingestion concept

Phase 2 agents have no inherent sequential dependency on each other. The orchestrator should run their ingestion/normalization work **in parallel**, then join on canonical outputs (and DLQ diagnostics) before forecasting. A failure in one source must not block unrelated sources; it must surface as diagnostics + DLQ, with fallback policy owned by the orchestrator.

Chunk 35 adds only the typed fan-out plan. Application-owned `ParallelIngestionPlan` is a frozen composition DTO with exactly:

- `weather_and_renewable_forecast: WeatherAndRenewableForecastRequest`
- `hydro_resources: HydroResourcesRequest`
- `generation_availability: GenerationAvailabilityRequest`
- `news_intelligence: NewsIntelligenceRequest`
- `market_monitoring: MarketMonitoringRequest`

It reuses the existing request DTOs. It is not `WorkflowState`. It does not execute agents, use LangGraph, or derive `location_id` / `resource_id` / `asset_id` / `market_id` from `portfolio_id`. Horizons are not required to be equal.

Chunk 36 adds only the typed all-five-success fan-in aggregate. Application-owned `ParallelIngestionSuccess` is a frozen composition DTO with exactly:

- `weather_and_renewable_forecast: WeatherAndRenewableForecastResult`
- `hydro_resources: HydroResourcesResult`
- `generation_availability: GenerationAvailabilityResult`
- `news_intelligence: NewsIntelligenceResult`
- `market_monitoring: MarketMonitoringResult`

It reuses the existing result DTOs. It is not `WorkflowState`. It does not execute agents, use LangGraph, merge/sort/deduplicate records, or encode partial/failure/degraded/skipped branch semantics.

Chunk 37 adds only the typed execution boundary. Application-owned `ParallelIngestionExecutionPort` is a non-generic `typing.Protocol` with exactly one public operation:

```text
async execute(self, plan: ParallelIngestionPlan) -> ParallelIngestionSuccess
```

Chunk 38 adds the first concrete implementation. Application-owned `ConcurrentParallelIngestionExecutor` structurally satisfies that port:

```text
ParallelIngestionPlan
  → ConcurrentParallelIngestionExecutor
  → ParallelIngestionSuccess
```

Constructor dependencies are exactly the five existing application agents. `execute` creates five `asyncio.TaskGroup` tasks, one per attributed `agent.run(plan.<branch>)`, before waiting for completion. `ParallelIngestionSuccess` is returned only after all five succeed, preserving the result DTO objects. A branch exception is wrapped as `ParallelIngestionAgentFailure` with that branch's canonical `AgentName` and `raise ... from` chaining; sibling cancellation is not wrapped. Native TaskGroup `ExceptionGroup` aggregation still propagates. This slice does not retry, fall back, degrade, invent a partial aggregate, or interpret the `ExceptionGroup`. The executor does not import LangGraph, does not consult `FailurePolicyPort`, and does not expand `WorkflowState`. It is not wired into `graph.py` or `create_app()`.

Chunk 39 adds the typed workflow-context boundary. Application-owned `ParallelIngestionWorkflowContextPort` is a non-generic `typing.Protocol` with exactly:

```text
async resolve_plan(self, workflow_id: str) -> ParallelIngestionPlan
async record_success(self, workflow_id: str, success: ParallelIngestionSuccess) -> None
```

`workflow_id` reuses the published `WorkflowState.workflow_id` type (`str`). The port does not embed plan or success on `WorkflowState` and does not choose storage technology. LangGraph remains `START → workflow_entry → END` in that historical slice.

Chunk 40 adds the first framework-neutral composition of those seams. Application-owned `ParallelIngestionWorkflowStep` injects exactly `ParallelIngestionWorkflowContextPort` and `ParallelIngestionExecutionPort`. Its only public operation is:

```text
async run(self, state: WorkflowState) -> WorkflowState
```

Successful `run` is exactly `resolve_plan` → `execute` → `record_success`, then return of the original `WorkflowState` object by identity. The step does not construct a replacement snapshot, mutate phase/status/diagnostics, consult `FailurePolicyPort`, or import LangGraph. Failures propagate naturally and skip remaining operations. The concrete executor remains a composition-root concern.

Chunk 41 wires that step into LangGraph. Factory `build_workflow_graph(*, parallel_ingestion_step: ParallelIngestionWorkflowStep)` compiles:

```text
START → workflow_entry → parallel_ingestion → END
```

`parallel_ingestion` awaits the injected step and returns the resulting `WorkflowState`. Chunk 41 did not import the executor, context port, five agents, `FailurePolicyPort`, or `advance_after_parallel_ingestion`. There is no concrete context implementation and no `create_app()` wiring. Actual orchestrator Phase 2 join remains future work.

Chunk 42 adds the LangGraph-free successful Phase 2 control-state transition. Application-owned `advance_after_parallel_ingestion(state: WorkflowState) -> WorkflowState` is a Phase-2-specific function, not a generic workflow engine and not a method on `WorkflowState`:

```text
advance_after_parallel_ingestion
  requires: phase=ingestion, status=running
  returns: new WorkflowState(phase=forecasting, status=running)
  preserves: workflow_id, portfolio_id, delivery_date, correlation_id, diagnostics
```

Wrong phase or status fails closed as `InvalidRequestError`. The input snapshot is not mutated. Phase 3 agents are not invoked.

Chunk 43 wires that published function into LangGraph as a thin node. Factory `build_workflow_graph(*, parallel_ingestion_step: ParallelIngestionWorkflowStep)` now compiles:

```text
START → workflow_entry → parallel_ingestion → parallel_ingestion_success_transition → END
```

`parallel_ingestion_success_transition` applies `advance_after_parallel_ingestion(state)` and returns that `WorkflowState`. It does not reimplement preconditions or `dataclasses.replace`. A successful graph path therefore ends at `forecasting`/`running`. If the workflow step raises, the transition node does not run and the exception propagates without retry or fallback. Phase 3 forecasting is still not executed.

Chunk 44 adds the first concrete context adapter outside application. Infrastructure `InMemoryParallelIngestionWorkflowContext` copies constructor-prepared plans, fails closed on missing workflow identity, records success idempotently for equal retries, and rejects conflicting content. Coroutine-level writes use `asyncio.Lock`. The adapter is local/dev reference infrastructure only: not durable, not Redis/PostgreSQL, and not wired into LangGraph or `create_app()`.

Chunk 130 adds the matching Phase-3 local/dev adapter. Infrastructure `InMemoryForecastingWorkflowContext` copies constructor-prepared `ForecastingPlan` values keyed by `workflow_id`, fails closed on missing identity as `ResourceNotFoundError`, records `ForecastingSuccess` idempotently for equal retries, and rejects conflicting content as `ConflictError`. Coroutine-level writes use `asyncio.Lock`. The adapter does not execute forecasts, choose Consumer → DAM ordering, or mutate `WorkflowState`. It is not durable, not Redis/PostgreSQL, and not wired into LangGraph or `create_app()`.

Chunk 45 adds the LangGraph-free terminal Phase 2 failure transition. Application-owned `fail_parallel_ingestion(state: WorkflowState) -> WorkflowState` is a Phase-2-specific function, not a generic workflow engine and not a method on `WorkflowState`:

```text
fail_parallel_ingestion
  requires: phase=ingestion, status=running
  returns: new WorkflowState(phase=ingestion, status=failed)
  preserves: workflow_id, portfolio_id, delivery_date, correlation_id, diagnostics
```

Wrong phase or status fails closed as `InvalidRequestError`. The input snapshot is not mutated. Diagnostics are not rewritten. Exceptions are not mapped. `FailurePolicyPort` is not consulted. LangGraph does not import or call this function. If the workflow step raises, the exception still propagates without a failure node or conditional edge.

Chunk 46 adds the LangGraph-free Phase 2 failure-policy decision boundary. Application-owned `ParallelIngestionFailureDecisionService` injects exactly `FailurePolicyPort` and exposes `async decide(context: FailurePolicyContext) -> FailureAction`:

```text
already-constructed FailurePolicyContext
  → ParallelIngestionFailureDecisionService.decide
  → FailurePolicyPort.decide
  → FailureAction unchanged
```

The service does not construct context, does not interpret or execute the action, and does not call `fail_parallel_ingestion`. Policy exceptions propagate unchanged. There is no concrete policy. LangGraph does not import or call this service.

Chunk 47 adds the LangGraph-free Phase 2 failure-policy context constructor. Application-owned `build_parallel_ingestion_failure_policy_context` is a synchronous function, not a service class and not a Protocol:

```text
typed phase / error_code / attempt_number / optional AgentName
  → build_parallel_ingestion_failure_policy_context
  → published FailurePolicyContext
```

The function does not inspect exceptions, does not invent an agent identity, does not read `WorkflowState`, and does not call the decision service or `fail_parallel_ingestion`. Existing `FailurePolicyContext` validation runs unchanged. LangGraph does not import or call this function.

Chunk 48 adds the LangGraph-free Phase 2 terminal `FAIL` action executor. Application-owned `execute_parallel_ingestion_failure_action` is a synchronous function, not a service class and not a Protocol:

```text
already-decided FailureAction + current WorkflowState
  → execute_parallel_ingestion_failure_action
  → FAIL: fail_parallel_ingestion(state)
  → RETRY / FALLBACK: InvalidRequestError (not implemented)
```

Decision, context construction, and terminal-transition ownership remain separate. `FAIL` does not duplicate Chunk 45 preconditions or `dataclasses.replace`. `RETRY` and `FALLBACK` reject explicitly rather than silently no-op. Diagnostics are not rewritten. LangGraph does not import or call this function. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 49 adds the LangGraph-free Phase 2 prepared failure-handling composition. Application-owned `ParallelIngestionFailureHandlingService` injects exactly `ParallelIngestionFailureDecisionService` and exposes `async handle(*, state: WorkflowState, context: FailurePolicyContext) -> WorkflowState`:

```text
WorkflowState + already-built FailurePolicyContext
  → ParallelIngestionFailureHandlingService.handle
  → ParallelIngestionFailureDecisionService.decide
  → execute_parallel_ingestion_failure_action
  → resulting WorkflowState
```

The service does not construct context, does not branch on `FailureAction`, and does not call `fail_parallel_ingestion` directly. Policy exceptions propagate unchanged. `FAIL` still delegates through the published executor to `fail_parallel_ingestion`. `RETRY` and `FALLBACK` still fail closed as not implemented. LangGraph does not import or call this service. Runtime Phase 2 exceptions still propagate from the graph because this composition is not graph-wired and does not build failure facts. The runtime gap still begins before sanitized failure facts exist.

Chunk 50 adds LangGraph-free Phase 2 agent-failure attribution at the concurrent executor boundary. Application-owned `ParallelIngestionAgentFailure` carries canonical `AgentName` only:

```text
agent runtime failure
  → ConcurrentParallelIngestionExecutor attributes AgentName
  → ParallelIngestionAgentFailure (cause chained)
  → TaskGroup aggregation/propagation
  → still-unimplemented runtime interpretation
  → sanitized facts
  → context construction
  → decision
  → handling/action
```

Sibling cancellation is not classified as agent failure. `ExceptionGroup` interpretation, error-code mapping, attempt tracking, and Chunk 46–49 policy/handling invocation remain deferred. The graph does not catch or route these exceptions.

Chunk 51 adds LangGraph-free attributed-leaf extraction after TaskGroup aggregation. Application-owned `extract_parallel_ingestion_agent_failures` recursively traverses a possibly nested `BaseExceptionGroup` and returns exact original `ParallelIngestionAgentFailure` objects in depth-first left-to-right encounter order:

```text
agent runtime failure
→ ParallelIngestionAgentFailure attribution
→ TaskGroup / ExceptionGroup aggregation
→ attributed-leaf extraction
→ still-unimplemented classification / failure selection
→ sanitized failure facts
→ context construction
→ decision
→ action handling
```

Only the first extraction stage after aggregation exists. The helper does not classify leaves, select a primary failure, map `error_code`, construct `FailurePolicyContext`, or invoke Chunk 46–49 policy/handling. Unattributed leaves fail closed as `InvalidRequestError`. The graph does not call this function. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 52 adds LangGraph-free sanitized one-leaf failure classification after attributed-leaf extraction. Application-owned `classify_parallel_ingestion_agent_failure` converts exactly one `ParallelIngestionAgentFailure` into frozen `ParallelIngestionFailureFact`:

```text
agent runtime failure
→ canonical AgentName attribution
→ TaskGroup / ExceptionGroup aggregation
→ attributed-leaf extraction
→ sanitized one-leaf failure classification
→ still-unimplemented multi-failure selection
→ attempt number
→ FailurePolicyContext
→ decision
→ handling/action
```

`ApplicationError` causes reuse their published application error code. Non-application and missing causes collapse to `parallel_ingestion_unexpected_failure`. Exception text, class names, and tracebacks never become policy facts. The classifier does not select among multiple failures, does not assign attempt numbers, does not construct `FailurePolicyContext`, and does not invoke Chunk 46–49 policy/handling. The graph does not call this function. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 53 adds LangGraph-free tuple-level failure-fact classification after attributed-leaf extraction. Application-owned `classify_parallel_ingestion_agent_failures` converts `tuple[ParallelIngestionAgentFailure, ...]` into `tuple[ParallelIngestionFailureFact, ...]` by delegating each already-extracted leaf to the existing one-leaf classifier:

```text
agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ tuple[ParallelIngestionFailureFact, ...]
→ still-unimplemented multi-failure selection
→ attempt-number source still missing
→ FailurePolicyContext
→ prepared handling
→ LangGraph routing still missing
```

Chunk 53 operates only after extraction has already produced attributed failures. It preserves encounter order, cardinality, and duplicate agent identities. An empty input tuple returns an empty output tuple. It does not inspect `__cause__`, does not duplicate Chunk 52 error-code mapping, does not select a primary failure, does not assign attempt numbers, does not construct `FailurePolicyContext`, and does not invoke Chunk 46–49 policy/handling. The graph does not call this function. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 54 adds a LangGraph-free Phase-2-specific selection contract after tuple-level classification. Application owns non-generic `ParallelIngestionFailureSelectionPort` with a single synchronous operation `select(facts: tuple[ParallelIngestionFailureFact, ...]) -> ParallelIngestionFailureFact`:

```text
agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ tuple[ParallelIngestionFailureFact, ...]
→ selection boundary exists, concrete selection policy still missing
→ attempt-number source still missing
→ FailurePolicyContext
→ prepared decision/action handling
→ LangGraph routing still missing
```

The Protocol consumes already-sanitized facts only and returns one fact. There is no first/last/agent/error/retryability/severity winner rule and no empty-tuple production default in this contract. Chunk 57 later implements the unambiguous one-fact case structurally; simultaneous multi-failure policy remains undefined here. Selection remains separate from attribution, extraction, classification, context construction, failure policy, action execution, and LangGraph. The graph does not import or call this port. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 55 adds a LangGraph-free Phase-2-specific attempt-number source contract after the selection boundary. Application owns non-generic `ParallelIngestionAttemptNumberPort` with a single async operation `get_attempt_number(workflow_id: str) -> int`:

```text
agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ failure-fact selection contract
→ concrete selector still missing
→ attempt-number source contract
→ concrete attempt tracking/source implementation still missing
→ FailurePolicyContext
→ prepared decision/action handling
→ LangGraph routing still missing
```

The Protocol accepts only workflow identity and returns the current 1-based attempt. There is no concrete implementation, no increment/reset/set/record write API, no persistence, no retry ownership, and no empty or invalid-number production default. Attempt-number reading remains separate from classification, selection, context construction, failure policy, action execution, and LangGraph. The graph does not import or call this port. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 56 adds a LangGraph-free Phase-2-specific failure-policy context resolution service after the selection and attempt-number contracts. Application owns concrete `ParallelIngestionFailureContextResolutionService` that injects `ParallelIngestionFailureSelectionPort` and `ParallelIngestionAttemptNumberPort`, then:

```text
agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ failure-context resolution service
→ selection port
→ attempt-number port
→ existing context builder
→ FailurePolicyContext
→ prepared decision/action handling
→ LangGraph routing still missing
```

`async resolve(*, workflow_id, phase, facts)` selects once, awaits attempt lookup once, and delegates construction to `build_parallel_ingestion_failure_policy_context`. Application owns this composition; the service implements no selection algorithm, no attempt tracking, no policy decision, no action execution, and no LangGraph coupling. Context construction is not duplicated. The service is callable only when concrete implementations are injected. Chunk 57 adds `StrictSingleParallelIngestionFailureSelector` as a structural implementation of the selection port; it is not auto-wired into this service. Chunk 58 adds `InitialParallelIngestionAttemptNumberSource` as a structural implementation of the attempt-number port; it is not auto-wired into this service. Retry-capable attempt tracking still does not exist. The graph does not import or call this service. Runtime Phase 2 exceptions still propagate from the graph.

Chunk 57 adds a LangGraph-free Phase-2-specific strict single-failure selector after the published selection contract. Application owns concrete `StrictSingleParallelIngestionFailureSelector` that structurally satisfies `ParallelIngestionFailureSelectionPort` without inheriting it:

```text
agent runtime failure
→ attribution
→ ExceptionGroup
→ attributed-leaf extraction
→ tuple-level sanitized classification
→ strict single-failure selector
   exactly one fact → same fact instance
   zero or multiple facts → fail closed
→ attempt-number source contract
→ initial attempt-number source (`1`)
→ failure-context resolution service
→ FailurePolicyContext
→ prepared decision/action handling
→ LangGraph routing still missing
```

Exactly one sanitized fact is returned unchanged. Zero facts and two-or-more facts raise sanitized `InvalidRequestError`. There is no first/last winner, no agent/error/severity priority, no ranking, no deduplication, and no aggregation. Simultaneous multi-failure resolution remains deliberately unresolved. The selector is not wired into LangGraph. Retry-capable attempt tracking remains absent.

Chunk 58 adds a LangGraph-free Phase-2-specific initial attempt-number source after the published attempt-number contract. Application owns concrete `InitialParallelIngestionAttemptNumberSource` that structurally satisfies `ParallelIngestionAttemptNumberPort` without inheriting it:

```text
sanitized failure tuple
→ strict single selector
→ selected fact
→ initial attempt-number source (`1`)
→ failure-context resolution service
→ FailurePolicyContext
→ prepared failure handling
→ LangGraph routing still missing
```

The source is async and stateless. It returns the literal integer `1` for every workflow identity because the published runtime has no retry execution. It is storage-neutral because it has no storage. It is not a tracker and is not suitable as a future retry tracker. There is no increment, reset, persistence, or graph wiring. Future retry support requires separately reviewed tracking semantics.

Chunk 59 adds a LangGraph-free Phase-2-specific failure-context preparation service after the published extraction, classification, and context-resolution stages. Application owns concrete `ParallelIngestionFailureContextPreparationService` that injects `ParallelIngestionFailureContextResolutionService`, then:

```text
agent runtime failure
→ attribution
→ TaskGroup / ExceptionGroup
→ failure-context preparation service
→ extraction
→ tuple classification
→ context-resolution service
→ strict single selector
→ initial attempt-number source (`1`)
→ context builder
→ FailurePolicyContext
→ prepared policy/action handling
→ LangGraph runtime failure routing still missing
```

`async prepare(*, workflow_id, phase, failure_group)` extracts once, classifies once, and awaits context resolution once. Application owns this composition; the service does not traverse exception groups itself, does not inspect causes, does not select among facts, does not resolve attempt numbers, does not invoke policy, does not execute an action, and has no LangGraph coupling. One attributed failure is fully preparable into context at application level. Multiple attributed failures still fail closed. Runtime graph invocation is still absent.

Chunk 60 adds a LangGraph-free Phase-2-specific initial terminal-fail failure policy after the published `FailurePolicyPort`. Application owns concrete `InitialParallelIngestionFailurePolicy` that structurally satisfies that port without inheriting it:

```text
ExceptionGroup
→ failure-context preparation
→ FailurePolicyContext
→ initial failure policy
→ FailureAction.FAIL
→ prepared action execution exists downstream
→ LangGraph runtime failure routing still missing
```

The policy is async and stateless. It returns exactly `FailureAction.FAIL` for every valid context and does not inspect `phase`, `error_code`, `attempt_number`, or `agent_name`. It has no side effects and does not execute the returned action. It is intentionally conservative because retry and fallback execution do not exist. Future richer policy requires separate architectural review and supporting runtime mechanisms. The graph does not import or call this policy.

Chunk 61 adds a LangGraph-free Phase-2-specific outer runtime failure-handling composition after the published preparation and handling services. Application owns concrete `ParallelIngestionFailureRuntimeHandlingService` that coordinates those services without duplicating them:

```text
Phase 2 ExceptionGroup
→ runtime handling service
→ failure-context preparation
→ FailurePolicyContext
→ existing failure handling
→ initial policy = FAIL
→ existing terminal action
→ INGESTION / FAILED
→ LangGraph routes ingestion/failed to END
```

Keyword-only `async handle(*, state, failure_group)` derives context from `state.workflow_id`, `state.phase`, and the supplied group, then forwards that context plus the original state into `ParallelIngestionFailureHandlingService`. The service does not inspect exception groups, classify error codes, select facts, resolve attempt numbers, call `FailurePolicyPort`, branch on `FailureAction`, or construct a failed `WorkflowState`. One attributed failure is executable end-to-end at application level into terminal `ingestion`/`failed`. Multiple attributed failures still fail closed.

Chunk 62 wires that published runtime handler into LangGraph at the Phase 2 workflow-step boundary. Factory `build_workflow_graph` now requires both `ParallelIngestionWorkflowStep` and `ParallelIngestionFailureRuntimeHandlingService` through keyword-only injection. The graph factory does not construct the handler or any of its dependencies. After `parallel_ingestion`:

```text
START → workflow_entry → parallel_ingestion
  BaseExceptionGroup → runtime handler → INGESTION / FAILED → END
  success → parallel_ingestion_success_transition → FORECASTING / RUNNING → END
```

The node catches only `BaseExceptionGroup`. It does not inspect `.exceptions`, `__cause__`, messages, or traceback. Direct non-group exceptions still propagate. Unexpected post-Phase-2 phase/status combinations fail closed as `InvalidRequestError`. `WorkflowState` remains seven fields. There is no checkpointer, store, reducer, retry/fallback execution, multi-failure selector, Phase 3 execution, or `create_app()` wiring.

## Storage responsibilities

| Store | Responsibility | Not for |
| --- | --- | --- |
| PostgreSQL / TimescaleDB | Relational records and time-series (canonical facts, forecasts, bids, settlements, DLQ/outbox) | Unstructured document search |
| Qdrant | Regulatory/document retrieval embeddings and payloads. Chunk 22 added an infrastructure-only HTTP client foundation (`qdrant-client>=1.19,<2`, typed `QdrantSettings`, lazy `create_qdrant_client()` → `AsyncQdrantClient`, REST/`prefer_grpc=False`, `cloud_inference=False`). Chunk 23 added `QdrantDocumentVectorIndex` / `QdrantDocumentVectorSearch` with deterministic UUID point identity, a closed normalized payload plus SHA-256 entry fingerprint, `INSERT_ONLY` verified writes, and score-discarding `query_points` search. Chunk 24 added an on-demand Compose `qdrant` profile pinning `qdrant/qdrant:v1.19.1`, loopback-only REST port 6333, required local API-key authentication, disabled telemetry, and named volume `qdrant-data`. This local HTTP+API-key profile is development/test infrastructure, not the production Qdrant security architecture. No global client, no `create_app()` wiring, and no local embedded mode. Chunk 111 gives the existing Document Vector Index managed runtime ownership of Chunk 110 collection ensure on that same managed Qdrant client, so production application lifespan indirectly provisions the Document Vector Index collection. Chunk 113 gives the existing Regulatory managed runtime ownership of Chunk 112 verify-existing collection readiness on that same managed Qdrant client, so production application lifespan indirectly fails closed if the Regulatory collection is missing or incompatible. It does not create a missing Regulatory collection. Regulatory collection automatic provisioning, shared Regulatory/index collection identity, collection migration, and production distance defaults remain absent. Chunk 105 added read-only `verify_qdrant_document_collection_ready`. Chunk 106 added explicit create-only `create_qdrant_document_collection` that forwards a caller-supplied `Distance` into unnamed dense `VectorParams` without existence lookup. Chunk 107 evolved that verifier so unnamed dense size and caller-supplied expected `Distance` must both match. Live tests create unique ephemeral collections with test-only size `3` and `Distance.DOT`. Embeddings remain behind `DocumentEmbeddingPort`. | Authoritative time-series or financial books |
| Redis | Ephemeral TTL-bound cache (ADR-006, ADR-026, ADR-027, ADR-028). Application owns vendor-neutral `CachePort[TValue]`. Infrastructure `RedisCache[TValue]` uses redis-py async, an injected `CacheCodec`, and hashed backend keys. Local Compose `redis` profile pins `redis:8.2.9-alpine`, publishes loopback-only, requires a password, and disables RDB/AOF. Cache values are ephemeral; loss, flush, eviction, or expiry is acceptable. This adapter is not an orchestration-state or distributed-lock abstraction. No API wiring. | System of record |
| n8n (outer infrastructure) | Future source acquisition / scheduling only (ADR-035). Local Compose `n8n` profile pins `n8nio/n8n:2.37.10`, publishes loopback-only HTTP 5678, requires `N8N_ENCRYPTION_KEY`, disables diagnostics/version/templates/personalization, and uses named volume `n8n-data`. n8n's internal SQLite/local metadata is not platform energy-data persistence. No workflows or API handoff yet. | Canonical facts, forecasts, bids, settlements, document retrieval, LangGraph/application orchestration |

PostgreSQL/TimescaleDB remains the system-of-record direction (ADR-004). Chunk 13 added typed `DatabaseSettings`, SQLAlchemy async engine/session factories, psycopg 3, Alembic, and a bootstrap migration for the TimescaleDB extension plus the `energy_trading` schema. Chunk 14 added the first canonical persistence slice: application-owned `ConsumptionRepositoryPort`, SQLAlchemy Core table `energy_trading.consumption_observations`, Alembic revision `0002_consumption`, a Timescale hypertable partitioned by `timestamp`, and unwired `PostgresConsumptionRepository`. Chunk 15 added an on-demand Compose `postgres` profile pinning `timescale/timescaledb:2.29.2-pg17` (PostgreSQL 17, TimescaleDB 2.29.2), localhost-only port publishing, a named volume, `pg_isready` health, host-side Alembic execution, and opt-in live migration/repository/concurrency tests. Persistence identity is `(consumer_id, timestamp)`. Exact retries are idempotent; a different canonical value at an existing identity is `ConflictError`. No engine is created on import or in `create_app()`, and ingestion adapters do not call the repository. Chunk 16 added application-owned `CachePort[TValue]` (async get/set/delete, mandatory positive TTL, miss/expiry returns `None`). Chunk 17 added concrete offline Redis infrastructure: `redis>=8,<9`, typed `RedisSettings`, `create_redis_client()` returning `redis.asyncio.Redis` without an eager network command, infrastructure-local `CacheCodec[TValue]`, and unwired `RedisCache[TValue]`. Serialization and Redis bytes stay in infrastructure. Backend keys are `energy-trading:cache:` plus SHA-256 of the normalized application key. Positive TTL converts to Redis `PX` milliseconds with sub-millisecond values rounded up to 1 ms. Redis and codec failures become sanitized `DependencyUnavailableError`. A future composition root owns `await client.aclose()`. Chunk 18 added an on-demand Compose `redis` profile pinning `redis:8.2.9-alpine`, loopback-only `REDIS_PORT` publishing, required `REDIS_PASSWORD`, disabled RDB/AOF, `redis-cli`/`REDISCLI_AUTH` health, and opt-in live `redis_integration` tests. There is still no `create_app()` cache wiring, Redis readiness endpoint, Redis-backed workflow checkpoint, or distributed lock. Application `WorkflowState` is an in-memory snapshot contract only. Application code stays vendor-neutral. TimescaleDB, Redis, and Qdrant Compose profiles are independent. Chunk 24 added an on-demand Compose `qdrant` profile pinning `qdrant/qdrant:v1.19.1`, loopback-only REST 6333, required `QDRANT_API_KEY`, disabled telemetry, named `qdrant-data`, and opt-in live `qdrant_integration` tests. Production Document Vector Index collection provisioning now occurs indirectly through the existing managed runtime. Production Regulatory collection readiness verification now occurs indirectly through the existing managed runtime as verify-existing/fail-closed, not create-if-missing. Regulatory collection automatic provisioning remains absent, and production distance selection remains unresolved. Chunk 25 added an on-demand Compose `n8n` profile pinning `n8nio/n8n:2.37.10`, loopback-only HTTP 5678, required `N8N_ENCRYPTION_KEY`, disabled diagnostics/version/templates/personalization, named `n8n-data`, and opt-in live `n8n_integration` readiness tests. n8n is not a platform store and is not wired into application/API/LangGraph. Canonical DLQ metadata can be written to a local filesystem directory by `FilesystemDeadLetterQueue` when an application caller invokes `DeadLetterQueuePort`; that adapter is not composed into the API or ingestion runtime yet.

## API boundary

FastAPI is the HTTP surface (`/api/v1`). The application factory `create_app` in `src/energy_trading/api/app.py` is the current composition root: it constructs a testable FastAPI app, registers versioned routers, and will later wire infrastructure and ML implementations into application ports. It must not contain business logic and must not initialize databases, caches, vector stores, ML models, agents, or LangGraph.

Implemented now: process/application health at `GET /api/v1/health`, standard error envelope, correlation middleware, and structured request logs. The health endpoint does not report infrastructure readiness. Remaining business endpoints are TBD (`API_CONTRACTS.md`). Routers translate HTTP ↔ canonical contracts and call application use cases. The API layer must not parse vendor CSV/Excel/PDF formats.

## Configuration and secrets

- Configuration through environment variables and typed settings (`pydantic-settings`). `AppSettings` remains process-health configuration (name, environment, API prefix, log level) and does not require database, Redis, Qdrant, OpenAI, or n8n credentials. `DatabaseSettings` is a separate object loaded only when PostgreSQL runtime or Alembic needs it. `RedisSettings` is a separate object loaded only when Redis cache infrastructure is constructed. `QdrantSettings` is a separate object loaded only when Qdrant client infrastructure is constructed. `OpenAISettings` is a separate object loaded only when OpenAI client infrastructure is constructed; it contains only `api_key: SecretStr` and no model selection. There is no `N8nSettings` object; Compose interpolates `N8N_ENCRYPTION_KEY` for the optional n8n service only. ML and remaining LLM settings remain reserved.
- No hardcoded business configuration in domain or agents.
- Secrets never in source control. `.env.example` is the committed template; `.env` is local-only.

## Error handling

Keep these four responsibilities separate:

| Concern | Owner | Role |
| --- | --- | --- |
| Domain diagnostics | `AdapterDiagnostic` / `DLQRecord` | Canonical ingestion diagnostics. Not HTTP exceptions. |
| Application errors | `ApplicationError` hierarchy | Transport-neutral use-case failure semantics. No HTTP status codes. |
| API error responses | API exception translator | HTTP status + standard envelope (`API_CONTRACTS.md`). |
| Operational logs | structured JSON logger | Internal observability. May include exception traces. Never returned to clients. |

Application errors currently implemented: `InvalidRequestError`, `ResourceNotFoundError`, `ConflictError`, `DependencyUnavailableError`. The API translator maps only those explicit subclasses. Bare `ApplicationError` and any unmapped subclass fail closed to a sanitized HTTP 500 (`internal_error`) so a missing mapping cannot be mistaken for a client error. Unexpected programming exceptions are not modeled as application errors; the API boundary also converts them to a sanitized HTTP 500.

Never silently swallow exceptions.

Ingestion (later): retry transient I/O; DLQ for unrecoverable normalization failures. Orchestration: a framework-neutral `FailurePolicyPort` exists for future retry/fallback *decisions*; application-owned `execute_parallel_ingestion_failure_action` executes terminal `FAIL` by delegating to `fail_parallel_ingestion`. Application-owned `ParallelIngestionFailureHandlingService` composes that decision then execution for an already-built context. `RETRY` / `FALLBACK` *execution* remains later work. Chunk 50 attributes failing Phase 2 agents at the executor boundary. Chunk 51 extracts those attributed leaves from a possibly nested exception group. Chunk 52 classifies one extracted leaf into a sanitized `ParallelIngestionFailureFact`. Chunk 53 classifies an already-extracted attributed-failure tuple by delegating to that one-leaf classifier. Chunk 54 defines the Phase-2-specific selection contract over that sanitized fact tuple without a concrete selector or winner semantics. Chunk 57 implements that contract structurally with `StrictSingleParallelIngestionFailureSelector` for the unambiguous one-fact case only; zero or multiple facts fail closed, and simultaneous multi-failure policy remains unresolved. Chunk 55 defines the Phase-2-specific read-only attempt-number source contract over workflow identity without increment/reset semantics on the port. Chunk 58 implements that contract structurally with `InitialParallelIngestionAttemptNumberSource` for the current no-retry runtime only; it returns exactly `1` and is not a tracker. Chunk 56 composes that selection port, attempt-number port, and the published context builder into `ParallelIngestionFailureContextResolutionService` without auto-wiring a selector, tracker, policy decision, or action execution. Chunk 59 composes extraction, tuple classification, and that resolution service into `ParallelIngestionFailureContextPreparationService` without invoking policy, executing an action, or wiring LangGraph. Chunk 60 implements `FailurePolicyPort` structurally with `InitialParallelIngestionFailurePolicy` for the current no-retry runtime only; it returns exactly `FailureAction.FAIL` and does not inspect context fields. Chunk 61 composes that prepared context path with existing handling through `ParallelIngestionFailureRuntimeHandlingService` without duplicating policy or action ownership. Concrete multi-failure selection policy, retry-capable attempt tracking, runtime graph invocation of that composition, and graph routing remain later work. None of that handling is graph-wired.

### Request failure flow

```text
HTTP Request
→ Correlation Middleware
→ API
→ Application
→ ApplicationError (if expected, mapped failure)
→ API Exception Translator
→ Standard Error Envelope

Unmapped ApplicationError
→ Internal structured diagnostic log
→ sanitized HTTP 500

Unexpected Exception
→ Internal structured exception log
→ sanitized HTTP 500
```

## Observability

- Structured JSON logging via the Python standard library (`logging` + `json`). Configured from `create_app`, not on import. No operational `print()`. Third-party telemetry (OpenTelemetry, Sentry, Prometheus, structlog) is deferred.
- Per-request correlation IDs use `contextvars.ContextVar`. Incoming `X-Correlation-ID` is reused when valid; otherwise a UUID is generated. The same ID is written to the response header, error envelope, and log records. The ID is also stored on ASGI request state so Starlette's outer unhandled-exception handler can recover it after the ContextVar scope ends.
- HTTP request completion is logged as `event=http_request_completed` with method, path, status code, duration, and correlation ID. Path only — no query string, body, Authorization header, cookies, or API keys.
- Adapter diagnostics (`AdapterDiagnostic`) remain first-class canonical records, not a substitute for HTTP errors or log lines.
- Metrics/tracing exporters are optional later; local RAM budget argues against heavy always-on stacks.

## Testing boundaries

See `TESTING_STRATEGY.md`. Default tests use fixtures, not live external APIs. Architecture tests lock domain and application import rules, the structured-ingestion ACL boundary, the infrastructure schema-mapping provider/file-I/O boundary, the Consumption CSV adapter provider boundary, the Consumption Excel adapter provider boundary, the Consumption unit/timezone normalization boundary, the Consumption time-series validation and gap-reporting boundary, the filesystem DLQ persistence boundary, the unstructured document extraction boundary, the PDF text-extraction adapter boundary, the document embedding boundary, the document vector indexing boundary, the document vector retrieval boundary, the PostgreSQL persistence foundation boundary, the Consumption repository boundary, the Compose TimescaleDB profile, the application cache-port boundary, the Redis cache infrastructure boundary, the Compose Redis profile, the Qdrant client-foundation boundary, the Qdrant document-vector adapter boundary, the Qdrant document collection readiness boundary, the Qdrant document collection creation boundary, the Qdrant document collection ensure boundary, the Compose Qdrant profile / live-integration boundary, the Compose n8n profile / live-readiness boundary, the application agent-execution-contract boundary, the application orchestration-state boundary, the LangGraph import-ownership boundary, the application failure-policy boundary, the Weather agent / weather-source-port boundary, the Hydro agent / hydro-source-port boundary, the Generation Availability agent / generation-source-port boundary, the News Intelligence agent / news-source-port boundary, the Market Monitoring agent / market-source-port boundary, the Regulatory Intelligence agent / regulatory-inference-port boundary, the document query-text embedding boundary, the document vector-search query-preparation boundary, the document vector index-entry preparation boundary, the document vector index execution boundary, the Regulatory Intelligence query-execution composition boundary, the Regulatory Intelligence runtime composition-root boundary, the parallel-ingestion plan, execution-port, and successful fan-in boundary, the concurrent parallel-ingestion executor boundary, the parallel-ingestion workflow-context boundary, the in-memory parallel-ingestion workflow-context adapter boundary, the parallel-ingestion workflow-step boundary, the parallel-ingestion success-transition boundary, the LangGraph Phase 2 success-transition wiring boundary, the parallel-ingestion terminal-failure-transition boundary, the parallel-ingestion failure-policy decision boundary, the parallel-ingestion failure-policy context-construction boundary, the parallel-ingestion terminal-FAIL action-execution boundary, the parallel-ingestion prepared failure-handling composition boundary, the parallel-ingestion agent-failure attribution boundary, the parallel-ingestion ExceptionGroup attributed-leaf extraction boundary, the parallel-ingestion sanitized failure-fact classification boundary, the parallel-ingestion tuple-level failure-fact classification boundary, the forecasting tuple-level failure-fact classification boundary, the forecasting failure-fact selection-contract boundary, and the forecasting strict-single failure-selector boundary, and the parallel-ingestion failure-fact selection-contract boundary, the parallel-ingestion attempt-number source-contract boundary, and the parallel-ingestion failure-policy context-resolution boundary, and the Chunk 188 forecasting execution composition boundary, and the Chunk 189 forecasting workflow-step composition boundary. Default tests do not require a running PostgreSQL/TimescaleDB, Redis, Qdrant, or n8n process. Live persistence tests are opt-in (`ENERGY_RUN_POSTGRES_INTEGRATION=1`) after `docker compose --profile postgres up -d timescaledb`. Live Redis cache tests are opt-in (`ENERGY_RUN_REDIS_INTEGRATION=1`) after `docker compose --profile redis up -d redis`. Live Qdrant vector tests are opt-in (`ENERGY_RUN_QDRANT_INTEGRATION=1`) after `docker compose --profile qdrant up -d qdrant`. Live n8n readiness tests are opt-in (`ENERGY_RUN_N8N_INTEGRATION=1`) after `docker compose --profile n8n up -d n8n`.

## Runtime baseline (implemented)

- **Python 3.12** is the interpreter baseline (`.python-version`, `requires-python = ">=3.12,<3.13"`). Chosen as a mature, ML-stack-friendly release that remains practical on Windows 11 and WSL2.
- **uv** is the project and dependency manager. `uv.lock` is the source of truth for resolved versions. Local `.venv` is gitignored. Do not introduce `requirements.txt`, Poetry, Pipenv, or Conda files unless a future ADR changes this.
- Quality toolchain: pytest, pytest-asyncio, HTTPX (ASGI), Ruff, mypy. Commands run via `uv run` so a separately activated virtualenv is not required.

## Windows / WSL development constraints

| Constraint | Implication |
| --- | --- |
| 16 GB system RAM; WSL2 capped at 8 GB RAM and 8 processors | Do not run PostgreSQL, Redis, Qdrant, n8n, and Jupyter all the time. Compose profiles / on-demand services later. |
| NVIDIA RTX 5060 Laptop GPU, 8 GB VRAM | GPU is for optional local ML, not for always-resident LLM servers. |
| Windows 11 + WSL2 | Application code must not assume bash-only paths, `fork`, or Linux-only shells. Use pathlib and asyncio-friendly I/O. |

## Future Docker deployment approach

Docker Compose is the intended local/dev packaging for PostgreSQL/TimescaleDB, Redis, Qdrant, n8n, and later the API. Chunk 15 introduced the on-demand `postgres` profile (`timescaledb` service, image `timescale/timescaledb:2.29.2-pg17`, loopback bind, named volume). Chunk 18 introduced the on-demand `redis` profile (`redis` service, image `redis:8.2.9-alpine`, loopback bind, required password, no volume, RDB/AOF disabled). Chunk 24 introduced the on-demand `qdrant` profile (`qdrant` service, image `qdrant/qdrant:v1.19.1`, loopback REST 6333, required API key, telemetry disabled, named `qdrant-data`). Chunk 25 introduced the on-demand `n8n` profile (`n8n` service, image `n8nio/n8n:2.37.10`, loopback HTTP 5678, required encryption key, telemetry/template/version/personalization disabled, named `n8n-data`). The four profiles are independent. The FastAPI application is not containerized. Remaining Compose services remain later chunks. Production topology, GPU passthrough, and WSL2 memory interaction with Docker Desktop are open deployment questions — see `DECISIONS.md`. Prefer profiles so unused services stay down. The local Qdrant HTTP+API-key profile is not the production security architecture; production requires appropriately secured networking/TLS. The local n8n HTTP profile is likewise development/test infrastructure, not production n8n security.

## Chunk 282 — Synthetic reference day

Chunks 272–281 were Architect-accepted and published together in one commit `06e17d6fc637f53bac126f2322e29beb5a64e16a` with one direct lightweight tag `chunk-281`. AramArch8 accepted Chunk 282, published as `516128f9c1cf71fd37d0413263f3070c8448a5ac` with direct lightweight tag `chunk-282`, tree `43a4dde0a6ebe0ebf8787852c1cd25085f3f9cc1` and sole parent `06e17d6fc637f53bac126f2322e29beb5a64e16a`.

Under [ADR-272](DECISIONS.md#adr-272--optional-synthetic-reference-day), the [report command](scripts/run_offline_demo_report.py) selects one daily fixture before calling `run_full_day_forecast(fixture=...)` once. Both [builders](scripts/run_full_day_forecast.py) use the same UTC roster, canonical requests and snapshot declarations. The reference builder owns the [approved observations](DATA_CONTRACTS.md#synthetic-reference-day). Only the script selects models. The executor runs both agents, and the renderer reads the returned `ForecastingSuccess` for both plots and the table. The selection changes the evidence note only on the reference path. It never enters the separate walkthrough, CSV resolver, graph, proposal handoff or production composition.

## Chunk 283 — Windows launcher

Chunk 283 was published as `c875c4f39e0a7e30932a292bb71590fd08f638ce` with direct lightweight tag `chunk-283`, tree `357ad358b43899e493baa53886e5196f145d02e2` and sole parent `516128f9c1cf71fd37d0413263f3070c8448a5ac`.

The [Windows entry point](scripts/launch_offline_demo.cmd) starts the [Tk launcher](scripts/launch_offline_demo.py) with the checkout's Python interpreter. A single child process invokes the [existing report CLI](scripts/run_offline_demo_report.py) with fixed arguments and a limited environment. Tk polls the child on its event loop. Controls prevent duplicate launches and closing waits for completion. The launcher reuses the report's Windows path checks on every route, including ordinary stops. It requests opening only after a successful exit and verification of the expected new file.

Under [ADR-273](DECISIONS.md#adr-273--interactive-windows-launcher-for-the-standalone-synthetic-offline-report) the presentation layer never acquires consumption, sequences phases, calculates results or parses terminal output. The report selects ADR-272 histories. The walkthrough retains ADR-271 acquisition after the existing gates. Provider runtimes, shared contracts, graph topology and the immutable handoff are unchanged.

## Chunk 284 — ARAM Editorial

Chunk 284 was published as `385d97cc9856de051b542dd7c50be8a5b0bb8888` with direct lightweight tag `chunk-284`, tree `694b03bbbfc86e2ad620e6c50b798868cc4ec669` and sole parent `c875c4f39e0a7e30932a292bb71590fd08f638ce`.

[ADR-274](DECISIONS.md#adr-274--editorial-presentation-for-the-reference-profile) changes the reference profile's HTML inside the [existing renderer](scripts/run_offline_demo_report.py). A single document carries embedded styles, inline SVG and a native disclosure under the existing restrictive content security policy. The launcher, CLI grammar, path checks, exclusive publication and decision ordering are unchanged.

The one-hour headline reads the returned reconciliation. Load, contract terms, price, expected margin and hypothetical proposals remain with the one-hour evidence. Only the daily section reads the two validated 24-point series for chart coordinates, annotations and table cells. A shared page layout introduces no join between those executions. The renderer adds no acquisition, inference, assessment or financial calculation.

## Chunk 285 — Partner data intake and ML pilot preparation

Documentation-only Chunk 285 was published as `069dd0d54b3d6772eebc99ffb732273dd41ca236` with direct lightweight tag `chunk-285`, tree `6d41ee40c295b41b7390d6bc76c706330a63df2d` and sole parent `385d97cc9856de051b542dd7c50be8a5b0bb8888`.

The [proposed pilot](PARTNER_DATA_REQUEST.md#mapping-to-the-current-implementation) keeps external evidence behind the [Anti-Corruption Layer](#anti-corruption-layer). The worksheet adds no adapter, model selection, runtime wiring or change to immutable handoffs.

## Chunk 286 — Synthetic Consumer Load holdout qualification

Chunk 286 was published as `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` with direct lightweight tag `chunk-286`, tree `b9e627d0a7c02fe8b1d482f3cd49683ce8bbc4cb`, sole parent `069dd0d54b3d6772eebc99ffb732273dd41ca236` and subject `feat: qualify synthetic consumer load holdout evidence`.

The [qualification module](src/energy_trading/ml/consumer_load/synthetic_holdout.py) owns one synchronous operation, `qualify_synthetic_consumer_load_holdout`. It accepts immutable canonical consumption records with synthetic availability declarations and explicit window boundaries. It validates the complete request and indexes normalized UTC observations before walking the independently declared hourly roster. It returns a tuple of frozen, slotted target evidence records. The caller owns dataset identity and versioning.

The operation depends on canonical contracts, `InvalidRequestError` and the Python standard library. It performs no I/O, reads no clock and invokes no forecast or historical ML component. At the close of Chunk 286, only the [holdout tests](tests/unit/ml/consumer_load/test_synthetic_holdout.py) passed individual qualified pairs and triples into the existing builders and then passed the resulting rows to the separate splitters. The two inference adapters, application ports, graph, API composition and standalone demonstrations retain their existing boundaries. See [ADR-275](DECISIONS.md#adr-275--synthetic-consumer-load-holdout-qualification).

## Chunk 287 — Historical Consumer Load arithmetic

Chunk 287 was published as `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` with direct lightweight tag `chunk-287`, tree `898230f65fd68280f81a19033c941ae8d5ee734f`, sole parent `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` and subject `fix: reject overflow in consumer load persistence MAE and lag-24h OLS`.

Under [ADR-276](DECISIONS.md#adr-276--historical-consumer-load-arithmetic), the [persistence evaluator](src/energy_trading/ml/consumer_load/previous_day_persistence_evaluation.py) checks the absolute-error total before division using built-ins. The [one-feature OLS fitter](src/energy_trading/ml/consumer_load/lag_24h_linear_regression.py) uses its existing `math.isfinite` dependency and translates `OverflowError` only around the centered sum of squares. Checking the denominator before target arithmetic preserves the zero-variance error.

Both operations remain synchronous and ML-owned. Their signatures, frozen result types and import boundaries are unchanged. Aligned comparisons still delegate scoring and propagate evaluator errors. The fitter remains separate from prediction, comparison and live inference.

## Chunk 288 — Synthetic Consumer Load experiment

Chunk 288 was published as `6728b46b10fce828db407f2c51fe1b7973ca8631` with direct lightweight tag `chunk-288`, tree `67c902c28b3627f6138dc1b1941ac9a31c6185ab`, sole parent `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` and subject `feat: run reproducible synthetic consumer load holdout comparison`.

The [standalone runner](scripts/run_synthetic_consumer_load_experiment.py) owns the versioned observations, fingerprint, fixed synthetic schedule and JSON presentation. It calls `run_synthetic_consumer_load_experiment` in the offline [experiment operation](src/energy_trading/ml/consumer_load/synthetic_experiment.py) once. The operation has no I/O or clock dependency. It qualifies once, declares both eligible populations and the common scoring hours, then passes each authorized pair or triple separately to the published historical builders. A record usable for one issue may still be late for another.

Each chronological splitter must return the declared partitions. The respective fitter and predictor run once each. The operation checks every labeled output, including daily-only cases, before selecting the predeclared positions. The ADR-158 comparator delegates all three aggregate MAEs. Only the runner derives per-target absolute errors for display. The frozen result retains the complete qualification roster and historical artifacts. See [ADR-277](DECISIONS.md#adr-277--synthetic-consumer-load-experiment). No runtime service, API route, model adapter, workflow or demonstration consumes it.

## Chunk 289 — Previous-week Consumer Load comparison

Chunk 289 was published as `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` with direct lightweight tag `chunk-289`, tree `95425666c88e6e060535fb3cbc8c5ce53abf4cbf`, sole parent `6728b46b10fce828db407f2c51fe1b7973ca8631` and subject `feat: compare weekly persistence with two-feature consumer load OLS`.

The standalone [weekly runner](scripts/run_synthetic_consumer_load_weekly_experiment.py) owns the pinned generation rule, fingerprint check, schedule, complete-coverage gate and strict JSON output for [EXP-20261223-02](EXPERIMENT_LOG.md#exp-20261223-02). It implements the published v1 rule independently. The earlier runner and experiment remain isolated. Tests compare both generators with the original fixture.

The synchronous [weekly experiment](src/energy_trading/ml/consumer_load/synthetic_weekly_experiment.py) calls ADR-275 qualification once. It keeps all intended targets and determines the weekly cases, OLS partitions and common positions before fitting. Each weekly case consumes only a qualified weekly observation and label. Each two-feature row consumes one qualified weekly, daily and actual triple. The existing chronological splitter, fitter and predictor each run once. The coordinator checks the split against both declared partitions and validates even the weekly cases outside the comparison.

A private check enforces exact positional identity and increasing UTC order before the two MAE evaluators score the common hours once each. The [weekly comparison contract](DATA_CONTRACTS.md#chunk-289--previous-week-consumer-load-comparison) retains the complete evidence separately from those scores. [ADR-278](DECISIONS.md#adr-278--independent-previous-week-persistence-and-aligned-two-feature-ols-evaluation-on-synthetic-consumer-load) adds no inference path, application dependency on ML, new agent or integration with the API, LangGraph or demonstrations.

## Chunk 290 — Seven rolling origins for synthetic Consumer Load

Chunk 290 was published as `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` with direct lightweight tag `chunk-290`, tree `060a764f9010e82cb94824136bebbbaf4501d9d4`, sole parent `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` and subject `feat: evaluate synthetic consumer load over seven rolling origins`.

The [walk-forward runner](scripts/run_synthetic_consumer_load_walk_forward.py) owns the v2 generator, both dataset identity checks, January 16 start and strict JSON presentation. It calls the synchronous, I/O-free [walk-forward coordinator](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) once. The coordinator constructs seven UTC schedules and passes the same immutable observations to the existing weekly experiment once per day. Each invocation owns its qualification, split, fit, predictions and daily scores. Only raw history crosses origins. The coordinator verifies the returned roster, role provenance, case copies, signed predictions and alignment before delegating the two pooled scores. See [ADR-279](DECISIONS.md#adr-279--seven-rolling-origins-for-synthetic-consumer-load) and the [result contract](DATA_CONTRACTS.md#chunk-290--seven-rolling-origins-for-synthetic-consumer-load).

The [weekly boundary](tests/architecture/test_consumer_load_synthetic_weekly_experiment_boundary.py) allows only `src/energy_trading/ml/consumer_load/synthetic_walk_forward.py` to add these absolute, unaliased imports under `energy_trading.ml.consumer_load`.

| Module | Permitted names |
| --- | --- |
| `synthetic_weekly_experiment` | `run_synthetic_consumer_load_weekly_experiment`, `SyntheticConsumerLoadWeeklyExperimentResult` |
| `previous_week_persistence_backtest` | `PreviousWeekPersistenceBacktestCase` |
| `previous_week_persistence_evaluation` | `evaluate_previous_week_persistence_mae`, `PreviousWeekPersistenceMAEResult` |

The scanner still checks every statement. The new runner has no exception. The [walk-forward boundary](tests/architecture/test_consumer_load_synthetic_walk_forward_boundary.py) confines the new operation and result to this offline path. Historical generators, production runtimes, agents, workflows and demonstrations remain isolated.

## Chunk 291 — Paired persistent level-shift stress experiment for synthetic Consumer Load

Chunk 291 was published as `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` with direct lightweight tag `chunk-291`, tree `c6860afa543db64b287d729b00fef8168709f6af`, sole parent `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` and subject `feat: measure synthetic consumer load response to a persistent level shift`.

The offline [level-shift runner](scripts/run_synthetic_consumer_load_level_shift.py) constructs an immutable v2 control and derives the shifted history from it. It checks all four fingerprint inputs and the exact intervention before calling the published [walk-forward operation](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) twice. Each call receives only its own raw history, the consumer and the first evaluation midnight. The weekly experiment owns daily fits and scores. The walk-forward operation delegates pooled scores over the original chronological artifacts. The script validates both complete rosters against their respective sources before projecting the [paired report contract](DATA_CONTRACTS.md#chunk-291--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load).

Under [ADR-280](DECISIONS.md#adr-280--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load), the [walk-forward boundary](tests/architecture/test_consumer_load_synthetic_walk_forward_boundary.py) permits one additional caller, `scripts/run_synthetic_consumer_load_level_shift.py`. For each protected import it must use an absolute, unaliased `from energy_trading.ml.consumer_load.synthetic_walk_forward import …` with only `run_synthetic_consumer_load_walk_forward` and `SyntheticConsumerLoadWalkForwardResult` eligible. The original runner retains its one-call rule. The [permission tests](tests/architecture/test_consumer_load_synthetic_level_shift_boundary.py) check both directions. No direct weekly, numerical or historical runner access was added. No runtime imports the new script.

## Chunk 292 — Shifted weekly lag arrival in synthetic Consumer Load

Chunk 292 was published as `134bd53724914d9ac5aa49e809e538017676c888` with direct lightweight tag `chunk-292`, tree `cbc4e88ec9b4fba8d104f9e1fa1be0fa64257f55`, sole parent `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` and subject `feat: evaluate shifted weekly lags in synthetic consumer load forecasts`.

The offline [weekly lag arrival runner](scripts/run_synthetic_consumer_load_weekly_lag_arrival.py) validates both immutable histories and all six fingerprint inputs before calling the [walk-forward coordinator](src/energy_trading/ml/consumer_load/synthetic_walk_forward.py) once per scenario. Each call receives its raw tuple, the consumer and the January 22 evaluation midnight. No other caller supplies a forecast or a fit. The weekly experiment requalifies each day and owns the split, fit, prediction and two daily scores. The coordinator delegates pooled scoring on the chronological common hours. The runner checks every role against its own source and projects the [paired report](DATA_CONTRACTS.md#chunk-292--shifted-weekly-lag-arrival-in-synthetic-consumer-load) only after both results pass.

Under [ADR-281](DECISIONS.md#adr-281--shifted-weekly-lag-arrival-in-synthetic-consumer-load), the [walk-forward boundary](tests/architecture/test_consumer_load_synthetic_walk_forward_boundary.py) extends the existing exact path set with only `scripts/run_synthetic_consumer_load_weekly_lag_arrival.py`. Both paired scripts may import only `SyntheticConsumerLoadWalkForwardResult` and `run_synthetic_consumer_load_walk_forward` from `energy_trading.ml.consumer_load.synthetic_walk_forward` by absolute unaliased name. The original rolling runner retains its one-call rule. The [permission tests](tests/architecture/test_consumer_load_synthetic_weekly_lag_arrival_boundary.py) require two calls per paired runner and prohibit reverse imports, historical runner access, direct numerical operations and score replacement in the new script. Historical comparisons and additional period statistics belong to tests and external evidence. No runtime depends on this experiment.

## Chunk 293 — File-driven 24-hour Consumer Load forecasting

Chunk 293 was published as `0be97b7773af062b13bb44a3b30cfacc11d054ff` with direct lightweight tag `chunk-293`, tree `2cb31e7eff7194d5bd33cd368b3444e26f9295b5`, sole parent `134bd53724914d9ac5aa49e809e538017676c888` and subject `feat: forecast a full UTC day of consumer load from a local CSV`.

Under [ADR-282](DECISIONS.md#adr-282--file-driven-24-hour-consumer-load-forecasting) the [operator command](scripts/run_consumer_load_forecast.py) is a standalone composition root. It checks the operator's Windows location and file, constructs the opt-in strict [CSV adapter](src/energy_trading/infrastructure/adapters/structured/csv/consumption.py) with an hourly UTC grid, awaits ingestion once and passes that exact batch, expected source, consumer, run, issue and complete-snapshot declaration to [forecast_consumer_load_day](src/energy_trading/application/orchestration/consumer_load_day.py). The adapter owns source representation, normalization and structural diagnostics. Its default profile and the Excel route keep their existing behavior.

The asynchronous application function accepts the canonical batch and an injected `AgentPort`. It checks the entire snapshot against an independently built UTC day, forwards the original history tuple in one `ConsumerLoadForecastModelRequest`, awaits one Consumer Load Forecast Agent call and validates the full result before rendering. The existing `PreviousDayPersistenceConsumerLoadForecastModel` owns all numerical inference. There is no change to `WorkflowState`, production wiring, DAM Price Forecast Agent, trading, providers or research runners.

Both commands use [local Windows checks](scripts/_local_operator_files.py). The report retains its own platform lookup, file policy, decision order and HTML publication. Direct execution of the new script loads the exact sibling by script location even under isolated Python. Module execution uses the package import. The command assumes a trusted primary checkout, locked environment and stable operator directory throughout acquisition.

## Chunk 294 — File-driven retrospective Consumer Load persistence evaluation

Chunk 294 is local, unpublished and pending AramArch10 review.

The [benchmark script](scripts/run_consumer_load_benchmark.py) is an offline composition root. The operator supplies the local CSV, consumer, date range, issue schedule, delay and run prefix. The script checks Windows paths with the existing local primitives and constructs one strict Consumer Load CSV adapter. Infrastructure alone parses external observations. There is no second CSV read.

1. [Application](src/energy_trading/application/orchestration/consumer_load_history.py) checks the original envelope and independently counts contiguous internal holes among unique sorted UTC keys. Only matching missing-interval diagnostics survive ADR-283. The original tuple and record identities are retained.
2. [ML](src/energy_trading/ml/consumer_load/historical_persistence.py) freezes each daily roster before inference. It qualifies each exact lag and actual separately. The operator assigns distinct daily run IDs. Truth never controls forecast production.
3. Application validates each chronological target subset and its lag records against the issue and delay. It constructs a Consumer Load model request only for a nonempty subset and calls the Consumer Load Forecast Agent once. The injected previous-day persistence model owns prediction. Application checks the entire response tuple against the requested consumer, run, issue, ordered targets and MW constraints.
4. ML aligns those same returned objects by position, validates the schedule and retains unscored positions. It constructs backtest cases only where a returned forecast has eligible truth. Daily and pooled MAE use the existing evaluator on original chronological cases. ML also computes signed errors, maximum absolute errors, counts and fractions. The script renders the complete result before printing.

The benchmark has no dependency on the daily command, synthetic experiments, provider runtimes, DAM, trading workflows or graph. No pair builder, training path or live ingestion is involved. See [ADR-283](DECISIONS.md#adr-283--file-driven-retrospective-consumer-load-persistence-evaluation) and the [boundary tests](tests/architecture/test_consumer_load_benchmark_boundary.py).
