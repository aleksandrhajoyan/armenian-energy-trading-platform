# Implementation Roadmap

Small, reviewable chunks. High-level **phases are not implementation units** — each phase is split into the chunks below (and further chunks if a slice does not fit a single review).

Checkbox legend: `[x]` done · `[ ]` not started.

---

## Phase 0 — Foundation

- [x] **Chunk 0** — Documentation and repository skeleton (this chunk)
- [x] **Chunk 1** — Python Project Bootstrap, Dependency Management, Typed Configuration, and Minimal Application Health Check
- [x] **Chunk 2** — Canonical Domain Contracts and Value Objects
- [x] **Chunk 3** — Error Contracts, Diagnostics, and Observability Foundation

## Phase 1 — Anti-Corruption Layer

Split into reviewable chunks; do not implement as one drop.

- [x] **Chunk 4** — Adapter Ports and Structured Ingestion Boundary
- [x] **Chunk 5** — Semantic Schema Mapping and Field Resolution Engine
- [x] **Chunk 6** — CSV Structured Ingestion Adapter
- [x] **Chunk 7** — Excel Structured Ingestion Adapter
- [x] **Chunk 8** — Deterministic Consumption Unit and Timezone Normalization
- [x] **Chunk 9** — Duplicate Timestamp Policy and Interval Validation
- [x] **Chunk 10** — Missing-Interval Detection and Gap Reporting
- [x] **Chunk 11** — DLQ Persistence Boundary
- [x] **Chunk 12** — Unstructured Document Extraction Boundary

## Phase 2 — Infrastructure

Split into reviewable chunks. Start services only when a chunk needs them (RAM budget).

- [x] **Chunk 13** — Async PostgreSQL/TimescaleDB Persistence Foundation
- [x] **Chunk 14** — Consumption PostgreSQL Persistence Slice
- [x] **Chunk 15** — PostgreSQL/TimescaleDB Service Profile and Live Persistence Integration
- [x] **Chunk 16** — Application Cache Port Boundary (Redis-free)
- [x] **Chunk 17** — Async Redis Cache Infrastructure (Offline)
- [x] **Chunk 18** — Redis Service Profile and Live Cache Integration
- [x] **Chunk 19** — Application Document Embedding Port Boundary
- [x] **Chunk 20** — Application Document Vector Indexing Boundary
- [x] **Chunk 21** — Application Document Vector Retrieval Boundary
- [x] **Chunk 22** — Async Qdrant Client Foundation (Offline)
- [x] Chunk 23 — Qdrant Document Vector Index/Search Adapter (Offline)
- [x] Chunk 24 — Qdrant Service Profile and Live Vector Integration
- [x] **Chunk 25** — n8n Local Service Foundation and Live Readiness

The currently justified local service foundations are complete: TimescaleDB/PostgreSQL, Redis, Qdrant, and n8n. Do not mark any ingestion workflow or agent complete.

## Phase 3 — Application orchestration foundation

- [x] **Chunk 26** — Application Agent Execution Contract Boundary
- [x] **Chunk 27** — Application Orchestration State Contract — LangGraph-free
- [x] **Chunk 28** — Minimal LangGraph Skeleton
- [x] **Chunk 29** — Retries / fallback policy hooks (policy hook only; concrete execution/rules remain later workflow work)

Phase 3 foundation is complete at the roadmap/contract level. That checkbox is not retry execution.

## Phase 4 — Ingestion agents

- [ ] Weather & Renewable Forecast Agent
  - [x] **Chunk 30** — Weather & Renewable Forecast Agent Application Boundary and First Concrete Agent
- [ ] Hydro Resources Agent
  - [x] **Chunk 31** — Hydro Resources Agent Application Boundary and First Concrete Hydro Agent
- [ ] Generation Availability Agent
  - [x] **Chunk 32** — Generation Availability Agent Application Boundary and First Concrete Generation Agent
- [ ] News Intelligence Agent
  - [x] **Chunk 33** — News Intelligence Agent Application Boundary and First Concrete News Agent
- [ ] Market Monitoring Agent
  - [x] **Chunk 34** — Market Monitoring Agent Application Boundary and First Concrete Market Agent
- [ ] Parallel Phase 2 join in the orchestrator
  - [x] **Chunk 35** — Parallel Ingestion Fan-Out Plan Contract — LangGraph-free
  - [x] **Chunk 36** — Parallel Ingestion Successful Fan-In Contract — LangGraph-free
  - [x] **Chunk 37** — Parallel Ingestion Execution Boundary — LangGraph-free
  - [x] **Chunk 38** — Concurrent Parallel Ingestion Executor — All-Success Path, LangGraph-free
  - [x] **Chunk 39** — Parallel Ingestion Workflow Context Boundary — LangGraph-free
  - [x] **Chunk 40** — Parallel Ingestion Workflow Step — Framework-neutral
  - [x] **Chunk 41** — LangGraph Phase 2 Workflow-Step Invocation — all-success path
  - [x] **Chunk 42** — Parallel Ingestion Success Phase Transition — LangGraph-free
  - [x] **Chunk 43** — LangGraph Phase 2 Success Transition Wiring
  - [x] **Chunk 44** — In-Memory Parallel Ingestion Workflow Context Adapter — Local/Dev Reference
  - [x] **Chunk 45** — Parallel Ingestion Terminal Failure Transition — LangGraph-free
  - [x] **Chunk 46** — Parallel Ingestion Failure-Policy Decision Boundary — Application-only
  - [x] **Chunk 47** — Parallel Ingestion Failure-Policy Context Construction — Application-only
  - [x] **Chunk 48** — Parallel Ingestion Terminal FAIL Action Execution — Application-only
  - [x] **Chunk 49** — Prepared Parallel-Ingestion Failure Handling Composition — Application-only, LangGraph-free
  - [x] **Chunk 50** — Parallel Ingestion Agent Failure Attribution — Application-only, LangGraph-free
  - [x] **Chunk 51** — Parallel Ingestion ExceptionGroup Attribution Extraction — Application-only, LangGraph-free
  - [x] **Chunk 52** — Parallel Ingestion Sanitized Failure Fact Classification — Application-only, LangGraph-free
  - [x] **Chunk 53** — Parallel Ingestion Tuple Failure-Fact Classification Composition — Application-only, LangGraph-free
  - [x] **Chunk 54** — Parallel Ingestion Failure-Fact Selection Contract — Application-only, LangGraph-free
  - [x] **Chunk 55** — Parallel Ingestion Attempt-Number Source Contract — Application-only, LangGraph-free
  - [x] **Chunk 56** — Parallel Ingestion Failure-Policy Context Resolution Service — Application-only, LangGraph-free
  - [x] **Chunk 57** — Strict Single-Failure Fact Selector — Application-only, LangGraph-free
  - [x] **Chunk 58** — Initial Parallel Ingestion Attempt-Number Source — Application-only, LangGraph-free
  - [x] **Chunk 59** — Parallel Ingestion Failure Context Preparation Service — Application-only, LangGraph-free
  - [x] **Chunk 60** — Initial Terminal-Fail Parallel Ingestion Failure Policy — Application-only, LangGraph-free
  - [x] **Chunk 61** — Parallel Ingestion Failure Handling Composition Service — Application-only, LangGraph-free
  - [x] **Chunk 62** — LangGraph Phase 2 Single-Failure Terminal Routing

## Phase 5 — Regulatory + pricing

- [ ] Regulatory Intelligence Agent (retrieval against Qdrant when ready)
  - [x] **Chunk 63** — Regulatory Intelligence Agent Application Boundary and First Concrete Regulatory Agent
  - [x] **Chunk 64** — Document Query Embedding Application Boundary
  - [x] **Chunk 65** — Document Vector Search Query Preparation Service — Application-only
  - [x] **Chunk 66** — Regulatory Intelligence Query Execution Service — Application-only
  - [x] **Chunk 67** — Regulatory Intelligence Runtime Composition Root
  - [x] **Chunk 68** — OpenAI Query Embedding Infrastructure Adapter
  - [x] **Chunk 69** — OpenAI Regulatory Constraint Inference Infrastructure Adapter
  - [x] **Chunk 70** — Async OpenAI Client & Typed Settings Foundation — Offline
  - [x] **Chunk 71** — Regulatory Intelligence Provider Runtime Composition — Offline
  - [x] **Chunk 72** — Regulatory Intelligence Runtime Settings Boundary — Offline
  - [x] **Chunk 73** — Regulatory Intelligence Configured Runtime Composition — Offline
  - [x] **Chunk 74** — Managed Regulatory Intelligence Runtime Lifecycle — Offline
  - [x] **Chunk 75** — Regulatory Intelligence Settings-Loaded Managed Runtime Composition — Offline
  - [x] **Chunk 76** — Regulatory Intelligence FastAPI Lifespan Boundary — Unwired
  - [x] **Chunk 77** — Regulatory Intelligence `create_app()` Lifespan Installation — No Service Exposure
  - [x] **Chunk 78** — Regulatory Intelligence FastAPI Lifespan Service Exposure
  - [x] **Chunk 79** — Regulatory Intelligence FastAPI Service Accessor Boundary — No HTTP Route
  - [x] **Chunk 80** — Regulatory Intelligence HTTP Query Transport Contracts — Offline
  - [x] **Chunk 81** — Regulatory Intelligence HTTP Query Route Boundary — Unwired
  - [x] **Chunk 82** — Regulatory Intelligence Production Router Installation
  - [x] **Chunk 83** — OpenAI Document Chunk Embedding Infrastructure Adapter
  - [x] **Chunk 84** — Document Vector Index Entry Preparation Service — Application-only
  - [x] **Chunk 85** — Document Vector Index Execution Service — Application-only
  - [x] **Chunk 86** — Document Vector Index Provider-Neutral Composition Root
  - [x] **Chunk 87** — Provider-Aware Document Vector Index Composition — Offline
  - [x] **Chunk 88** — Document Vector Index Runtime Settings Boundary — Offline
  - [x] **Chunk 89** — Document Vector Index Configured Runtime Composition — Offline
  - [x] **Chunk 90** — Managed Document Vector Index Runtime Lifecycle — Offline
  - [x] **Chunk 91** — Settings-Loaded Document Vector Index Runtime — Offline
  - [x] **Chunk 92** — Document Vector Index Lifespan Boundary — Offline
  - [x] **Chunk 93** — Production FastAPI Lifespan Composition Boundary — Unwired
  - [x] **Chunk 94** — Production create_app Composite Lifespan Installation
  - [x] **Chunk 95** — Document Vector Index FastAPI Lifespan Service Exposure
  - [x] **Chunk 96** — Document Vector Index FastAPI Service Accessor Boundary — No HTTP Route
  - [x] **Chunk 97** — Document Vector Index HTTP Request Transport Contract — Offline, No Route
  - [x] **Chunk 98** — Document Vector Index HTTP Route Boundary — Unwired
  - [x] **Chunk 99** — Document Vector Index Production Router Installation
  - [x] **Chunk 100** — Concrete PDF Text Extraction Infrastructure Adapter — No OCR, Unwired
  - [x] **Chunk 101** — Document Extraction → Vector Index Execution Service — Application-only, Unwired
  - [x] **Chunk 102** — PDF Extraction-to-Index Composition Root — API-owned, Unwired
  - [x] **Chunk 103** — Settings-Loaded PDF Extraction-to-Index Runtime Composition — Offline, Unwired
  - [x] **Chunk 104** — One-Shot Loaded PDF Extraction-to-Index Execution — Explicit-call only, Unwired
  - [x] **Chunk 105** — Qdrant Document Collection Readiness Verification — Verify-only, Unwired
  - [x] **Chunk 106** — Qdrant Document Collection Creation — Explicit Distance, Create-only, Unwired
  - [x] **Chunk 107** — Qdrant Document Collection Readiness with Explicit Expected Distance — Verify-only, Unwired
  - [x] **Chunk 108** — Qdrant Document Collection Ensure — Create-if-Missing, Verify-if-Present, Explicit Distance, Unwired
  - [x] **Chunk 109** — Explicit Qdrant Document-Vector Distance Configuration — No Default, Unwired
  - [x] **Chunk 110** — Configured Document-Index Qdrant Collection Ensure Composition — Unwired
  - [x] **Chunk 111** — Document Vector Index Runtime Collection Provisioning — Same Managed Qdrant Client
  - [x] **Chunk 112** — Configured Regulatory Qdrant Collection Readiness Verification — Unwired
  - [x] **Chunk 113** — Regulatory Runtime Collection Readiness Verification — Same Managed Qdrant Client
  - [x] **Chunk 114** — Regulatory Intelligence Workflow Step Contract — Unwired
  - [x] **Chunk 115** — Regulatory Intelligence Workflow Context Port — Unwired
  - [x] **Chunk 116** — Regulatory Intelligence Workflow Node Adapter — Application-only, LangGraph-unwired
  - [x] **Chunk 117** — Regulatory Intelligence LangGraph Contract-Phase Node Wiring — Terminal Slice
- [x] **Chunk 223** — CONTRACT completion ownership and evidence decision ([ADR-231](DECISIONS.md#adr-231--application-caller-owns-entry-into-ingestion), documentation-only, published).
- [x] **Chunk 224** — Armenian wholesale market sources and pre-bid commercial evidence decision ([ADR-232](DECISIONS.md#adr-232--pricing--sales-uses-evidence-available-before-bidding), documentation-only, published).
- [x] **Chunk 242** — Record the [minimum result](DATA_CONTRACTS.md#minimum-result-for-one-synthetic-sale) for one synthetic sale and [two acceptance cases](TESTING_STRATEGY.md#chunk-242-future-acceptance-for-the-synthetic-commercial-result) ([ADR-242](DECISIONS.md#adr-242--minimum-pricing--sales-result-for-one-synthetic-sale), documentation-only, published at `bf1addfbf6e91c68dda6451d6790246fc064e179`, tag `chunk-242`).
- [x] **Chunk 243** — Implement the [direct-call offline qualifier](DATA_CONTRACTS.md#offline-python-interface) and its four behavioral cases (published at `a08afd43caaf5351c8e1deb45e76d11e453c233a`, tag `chunk-243`).
- [x] **Chunk 244** — Record the offline scenario operator as decision issuer in [ADR-244](DECISIONS.md#adr-244--the-scenario-operator-issues-the-offline-contract-completion-decision) and specify the [identity comparison](TESTING_STRATEGY.md#chunk-244-future-acceptance-for-decision-identity) (documentation-only, published at `60fafddf6c339635acb5cb83cf8d3d52a2c0f654`, tag `chunk-244`).
- [x] **Chunk 245** — Implement the [offline decision record and standalone ingestion entry](DATA_CONTRACTS.md#offline-contract-completion-decision) and exercise the [ADR-244 comparison](TESTING_STRATEGY.md#chunk-245-offline-contract-completion-validation) (published at `31df041ab55472eac7280a327ba1635f5c3eb708`, tag `chunk-245`).
- [x] **Chunk 246** — Exercise [direct delegation to the existing ingestion step](TESTING_STRATEGY.md#chunk-246-offline-contract-to-ingestion-step-validation) (test-only, published).
- [ ] Pricing & Sales Agent implementation for production commercial evidence
- [ ] Contract-phase graph slice and production CONTRACT-to-INGESTION transition

## Phase 6 — ML feature pipelines and forecasting

Phase 6 forecasting work is experimental and evidence-driven. This is a **future planning requirement**, not an implementation authorization.

For both Consumer Load Forecast Agent and DAM Price Forecast Agent, the future process should include:

```text
data preparation
→ simple time-series baselines
→ feature engineering
→ walk-forward / rolling backtesting
→ LightGBM experiments
→ XGBoost experiments
→ justified hyperparameter experiments
→ comparison
→ champion model selection
→ serialization
→ inference integration
→ monitoring/retraining policy
```

Do not use naive random train/test splitting if it leaks future information. Prefer chronological expanding/rolling validation. Complex models must beat meaningful simple baselines before being considered successful.

Example baseline families (planning only):

- **Load:** same hour yesterday; same hour previous week; rolling/seasonal baseline
- **Price:** appropriate naive/seasonal DAM-price baselines

No model is considered complete merely because it trains or runs.

Future evaluation should not rely only on one aggregate metric. Where data supports it, evaluate regimes such as peak/off-peak, weekday/weekend, seasonality, extreme temperatures, high-volatility price periods, and generation/hydro stress periods. Later, after risk/trading contracts exist, forecast evaluation should connect to controlled downstream business outcomes:

```text
forecast
→ risk decision
→ bid
→ historical/simulated market outcome
→ P&L / penalties / risk
```

Do not implement trading-objective optimization now.

- [x] **Chunk 118** — Consumer Load Forecast Model Port — Typed ML Boundary, Unwired
- [x] **Chunk 119** — Consumer Load Forecast Agent — Typed Model-Port Delegation, Unwired
- [x] **Chunk 120** — DAM Price Forecast Model Port — Typed ML Boundary, Unwired
- [x] **Chunk 121** — DAM Price Forecast Agent — Typed Model-Port Delegation, Unwired
- [x] **Chunk 122** — Forecasting Plan Contract — Application-only, Framework-neutral, Unwired
- [x] **Chunk 123** — Forecasting Success Aggregate Contract — Application-only, Framework-neutral, Unwired
- [x] **Chunk 124** — Forecasting Execution Port — Async, Application-only, Framework-neutral, Unwired
- [x] **Chunk 125** — Forecasting Workflow Context Port — Typed Plan/Success Context Boundary, Unwired
- [x] **Chunk 126** — Forecasting Workflow Step — Application-only orchestration composition, Unwired
- [x] **Chunk 127** — Forecasting Success Transition — Pure application state transition, Unwired
- [x] **Chunk 128** — LangGraph Phase 3 Forecasting Workflow-Step Invocation — All-Success Path, Success Transition Still Unwired
- [x] **Chunk 129** — LangGraph Phase 3 Forecasting Success Transition Wiring
- [x] **Chunk 130** — In-Memory Forecasting Workflow Context Adapter — Local/Dev Reference
- [x] **Chunk 131** — Consumer Load Forecast Explicit Inference Identity Contract
- [x] **Chunk 132** — Consumer Load Forecast Previous-Day Persistence Baseline — ML-owned, Unwired
- [x] **Chunk 133** — Consumer Load Previous-Day Persistence Backtest Cases — ML-owned, Unwired
- [x] **Chunk 134** — Consumer Load Previous-Day Persistence MAE Evaluation — ML-owned, Unwired
- [x] **Chunk 135** — Consumer Load 24-Hour Lag Feature Rows — ML-owned, Unwired
- [x] **Chunk 136** — Consumer Load Chronological Feature Split — ML-owned, Unwired
- [x] **Chunk 137** — Consumer Load Lag-24h Linear Regression Fit — ML-owned, Unwired
- [x] **Chunk 138** — Consumer Load Lag-24h Linear Regression Prediction — ML-owned, Unwired
- [x] **Chunk 139** — Consumer Load Lag-24h Linear Regression MAE Evaluation — ML-owned, Unwired
- [x] **Chunk 140** — Consumer Load Persistence-vs-Trained OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 141** — Consumer Load Lag-24h + Lag-168h Feature Rows — ML-owned, Unwired
- [x] **Chunk 142** — Consumer Load Lag-24h + Lag-168h Chronological Feature Split — ML-owned, Unwired
- [x] **Chunk 143** — Consumer Load Lag-24h + Lag-168h Linear Regression Fit — ML-owned, Unwired
- [x] **Chunk 144** — Consumer Load Lag-24h + Lag-168h Linear Regression Prediction — ML-owned, Unwired
- [x] **Chunk 145** — Consumer Load Lag-24h + Lag-168h Linear Regression MAE Evaluation — ML-owned, Unwired
- [x] **Chunk 146** — Consumer Load One-Feature OLS vs Two-Feature OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 147** — Consumer Load Persistence vs Two-Feature OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 148** — Consumer Load Three-Way Persistence vs One-Feature OLS vs Two-Feature OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 149** — Consumer Load Lag-24h + Lag-168h OLS Forecast Model Adapter — ML-owned Candidate Live Model, Unwired
- [x] **Chunk 150** — Parallel Forecasting Execution Service — Application-owned Concurrent ForecastingExecutionPort Implementation, Unwired
- [x] **Chunk 151** — Forecasting Failure Transition — Application-owned, Framework-neutral, Unwired
- [x] **Chunk 152** — Forecasting Agent Failure Attribution — Application-owned, LangGraph-free
- [x] **Chunk 153** — Forecasting ExceptionGroup Attribution Extraction — Application-owned, LangGraph-free
- [x] **Chunk 154** — Forecasting Failure Fact and Single-Leaf Classification — Application-owned, Framework-neutral
- [x] **Chunk 155** — Forecasting Tuple Failure Classification — Application-owned, Framework-neutral
- [x] **Chunk 156** — Forecasting Failure Selection Port — Application-owned, Framework-neutral
- [x] **Chunk 157** — Strict Single Forecasting Failure Selector — Application-owned, Framework-neutral
- [x] **Chunk 158** — Forecasting Attempt-Number Source Contract — Application-owned, Framework-neutral
- [x] **Chunk 159** — Forecasting Failure-Policy Context Builder — Application-owned, Framework-neutral
- [x] **Chunk 160** — Forecasting Failure Context Resolution Service — Application-owned, Framework-neutral
- [x] **Chunk 161** — Forecasting Failure Context Preparation Service — Application-owned, Framework-neutral
- [x] **Chunk 162** — Initial Forecasting Attempt Number Source — Application-owned, Stateless, Framework-neutral
- [x] **Chunk 163** — Initial Forecasting Failure Policy — Application-owned, Stateless, Framework-neutral
- [x] **Chunk 164** — Forecasting Failure Decision Service — Application-owned, Framework-neutral
- [x] **Chunk 165** — Forecasting Failure Action Execution — Terminal FAIL Only
- [x] **Chunk 166** — Forecasting Failure Handling Service — Prepared Context to State
- [x] **Chunk 167** — Forecasting Failure Runtime Handling Service — Raw Exception Group to Terminal State
- [x] **Chunk 168** — LangGraph Forecasting Failure Capture and Terminal Routing
- [x] **Chunk 169** — DAM Price Forecast Explicit Inference Identity Contract
- [x] **Chunk 170** — DAM Price Forecast Previous-Day Persistence Baseline
- [x] **Chunk 171** — DAM Price Previous-Day Persistence Backtest Cases — ML-owned, Unwired
- [x] **Chunk 172** — DAM Price Previous-Day Persistence MAE Evaluation — ML-owned, Unwired
- [x] **Chunk 173** — DAM Price Exact 24-Hour Lag Feature Rows — ML-owned, Unwired
- [x] **Chunk 174** — DAM Price Chronological Feature Split — ML-owned, Unwired
- [x] **Chunk 175** — DAM Price Lag-24h Linear Regression Fit — ML-owned, Unwired
- [x] **Chunk 176** — DAM Price Lag-24h Linear Regression Prediction — ML-owned, Unwired
- [x] **Chunk 177** — DAM Price Lag-24h Linear Regression MAE Evaluation — ML-owned, Unwired
- [x] **Chunk 178** — DAM Price Persistence-vs-Trained OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 179** — DAM Price Exact 24-Hour + 168-Hour Lag Feature Rows — ML-owned, Unwired
- [x] **Chunk 180** — DAM Price 24h+168h Chronological Feature Split — ML-owned, Unwired
- [x] **Chunk 181** — DAM Price 24h+168h Linear Regression Fit — ML-owned, Unwired
- [x] **Chunk 182** — DAM Price 24h+168h Linear Regression Prediction — ML-owned, Unwired
- [x] **Chunk 183** — DAM Price 24h+168h Linear Regression MAE Evaluation — ML-owned, Unwired
- [x] **Chunk 184** — DAM Price One-Feature OLS vs Two-Feature OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 185** — DAM Price Persistence vs Two-Feature OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 186** — DAM Price Three-Way Persistence vs One-Feature vs Two-Feature OLS Aligned MAE Comparison — ML-owned, Unwired
- [x] **Chunk 187** — DAM Price 24h+168h OLS Candidate Live Adapter — ML-owned, Unwired
- [x] **Chunk 188** — Forecasting Execution Composition from Injected Model Ports — API-owned, Unwired
- [x] **Chunk 189** — Forecasting Workflow Step Composition from Injected Ports — API-owned, Unwired
- [x] **Chunk 190** — Forecasting Stack Composition from Injected Model and Context Ports — API-owned, Unwired
- [x] **Chunk 191** — Forecasting Failure Runtime Composition from Injected Policy Ports — API-owned, Unwired
- [x] **Chunk 192** — Offline Phase-3 Forecasting Vertical Slice — Integration Verification, No Production Wiring
- [x] **Chunk 193** — Forecasting Success Read Port — Application-owned, Unwired
- [x] **Chunk 194** — In-Memory Forecasting Success Snapshot Reader — Infrastructure-owned, Unwired
- [x] **Chunk 195** — In-Memory Forecasting Read-After-Write Context — Infrastructure-owned, Unwired
- [x] **Chunk 196** — Offline Forecasting Graph Read-After-Write Integration Verification — Test-only, No Production Wiring
- [ ] Shared ML utilities (`ml/common`)
- [ ] Load feature pipeline + model training/inference path
- [ ] Price feature pipeline + model training/inference path
- [ ] Consumer Load Forecast Agent (ML-backed)
- [ ] DAM Price Forecast Agent (ML-backed)
- [ ] LightGBM/XGBoost
- [ ] Generic ML framework
- [ ] DAM ML adapters
- [ ] Phase-3 runtime execution

## Phase 7 — Risk + trading

- [x] **Chunk 197** — Portfolio & Risk Assessment Request and Port Boundary — Application-owned, Unwired (published at `58b61091dbf18948c0e746f4d3181b9ddfb21640`, tag `chunk-197`)
- [x] **Chunk 198** — Portfolio & Risk Agent — Typed Assessment-Port Delegation, Application-owned, Unwired (published at `9df9913d2b4ec4e3eeaaf70dc9dc4561d9c12e11`, tag `chunk-198`)
- [x] **Chunk 199** — Portfolio & Risk Forecast-to-Assessment Execution Service — Application-owned, Unwired (published at `8fb8bf163f8789b7268e1aa00ddff0fb9089aa28`, tag `chunk-199`)
- [x] **Chunk 200** — Offline Forecasting-to-Portfolio Risk Handoff Vertical Slice — Integration Verification, No Production Wiring (published at `25efd7688e25ee8690a9e734f504be7d0af332fb`, tag `chunk-200`)
- [x] **Chunk 201** — Portfolio & Risk Execution Composition Builder — API-owned, Caller-supplied Ports, Unwired (published at `33a143c54265d7b4535ea1f948d8bb05fd33be51`, tag `chunk-201`)
- [x] **Chunk 202** — Trading Strategy Bid Proposal Request and Port Boundary — Application-owned, Unwired (published at `7ca2c3688b39ae3a245740b3231eafef58c35a3e`, tag `chunk-202`)
- [x] **Chunk 203** — Trading Strategy Agent — Typed Bid-Port Delegation, Application-owned, Unwired (published at `ff23382d95193f9cabc8f92649b3bef07f46d5cb`, tag `chunk-203`)
- [x] **Chunk 204** — Trading Strategy Bid Proposal Execution Service — Application-owned, Explicit Inputs, Unwired (published at `4d9a2540d728d45057adbd26b364aa151d1ed8bf`, tag `chunk-204`)
- [x] **Chunk 205** — Offline Forecasting-to-Trading Strategy Vertical Slice — Real Graph and Application Services, Test-only Decision Ports (published at `0941bec11e01259bcd828775631e22a4b758ed05`, tag `chunk-205`)
- [x] **Chunk 206** — Trading Strategy Execution Composition Builder — API-owned, Caller-supplied Bid Port, Unwired (published at `d6b98148f51322f43cfaf655d0598ee00950afd5`, tag `chunk-206`)
- [x] **Chunk 207** — Risk & Bid Proposal Handoff Result Contract — Immutable, Application-owned, Unwired (published at `d04fdf4dbc14ad5b9072100dd2837bc46a1eda13`, tag `chunk-207`)
- [x] **Chunk 208** — Trading Strategy Proposal Handoff Execution Service — Explicit Upstream Results, Unwired (published at `8c71a22f0e1513c8981583170c2ce9026cbeecd8`, tag `chunk-208`)
- [x] **Chunk 209** — Trading Strategy Proposal Handoff Composition Builder — API-owned, Reuses Existing Stack, Unwired (published at `926c0dd2d2632433cc94b4db8076a8d5ca04cda3`, tag `chunk-209`)
- [x] **Chunk 210** — Offline Forecasting-to-Risk-and-Bid Proposal Handoff Integration Verification — Test-only, No Production Wiring (published at `befb3d02f86f895e492761a9b65dbc52b41ff297`, tag `chunk-210`)
- [x] **Chunk 211** — Portfolio Risk Explicit-Forecast Execution Path — Application-owned, Legacy Reader API Preserved, Unwired (published at `8915d88f24dc9d8a5412135081742ac715ffff32`, tag `chunk-211`)
- [x] **Chunk 212** — Offline caller-owned single-read Risk & Bid proposal handoff coverage (published at `cae3db005c3288956dacb6ff1eec6f757df0a134`, tag `chunk-212`). Production orchestration and durable-store snapshot guarantees remain open.
- [x] **Chunk 213** — Single-read Risk & Bid proposal execution service (published at `a5b0effaf29f116076dbc2b32c6fce976a66e438`, tag `chunk-213`). The unwired service owns forecast read → explicit risk execution → proposal handoff. Local validation passed after the five authorized architecture-test amendments.
- [x] **Chunk 214** — Offline single-read coordinator verification with both real downstream services (published at `d9a41edf1e2ee776a63f5896c44d89feb33ec704`, tag `chunk-214`). One success scenario uses the published builders, a shared recording reader, and deterministic assessment and bid ports.
- [x] **Chunk 215** — Separate application-owned `ParallelIngestionSuccessReadPort` (published at `e999d6c9c6852c064b90d73323399b6514c39708`, tag `chunk-215`). Defines workflow-keyed ingestion lookup and exercises the contract through a structural fake.
- [x] **Chunk 216** — Same-instance ingestion read-after-write (published at `71e19846a81ff6c6f894bf18da7ef44fba4213fc`, tag `chunk-216`). The existing local/dev context reads the first accepted aggregate by exact workflow ID through its shared mapping and lock. Offline coverage runs the real workflow step and checks missing success, object identity, equal retry, and conflict.
- [x] **Chunk 217** — Separate application-owned `RegulatoryIntelligenceResultReadPort` (published at `52719f5266d0874eca1191f3b812bd9e0d3c31e4`, tag `chunk-217`). The real regulatory node and step exercise populated, empty, and absent workflow IDs through a shared test-only recorder and reader.
- [x] **Chunk 218** — Same-instance regulatory result retrieval (published at `ee877367f6320b2acc9a9e7d7298a9855947beb4`, tag `chunk-218`). The offline caller supplies prepared requests. The in-memory adapter retains the first result, accepts equal retries, and rejects conflicts.
- [x] **Chunk 219** — Offline recorded-input proposal handoff (published at `b97baf742258792ca4f319fc4ecaf2b472f76848`, tag `chunk-219`). A test caller reads the recorded ingestion and regulatory results by the post-forecasting state key, invokes the existing coordinator, and returns its exact handoff. Coverage includes two workflows, each absent input, and a recorded empty regulatory result.
- [x] **Chunk 220** — Application-owned recorded-input proposal continuation (published at `b933bf621d22296e4336c751cef3983ff6018ee3`, tag `chunk-220`). The unwired function checks `risk_and_bid` / `running` before any dependency call and passes both successful workflow-keyed reads to the existing single-forecast-read coordinator. Offline callers receive the exact handoff. The graph still ends after forecasting.
- [x] **Chunk 221** — Standalone offline proposal walkthrough (published at `34283211f0522139937ee1d173a6cd47bf8eea66`, tag `chunk-221`). One explicit invocation retains all three result contexts, runs the existing steps and forecasting graph with deterministic fixture ports, then calls the guarded continuation and returns the exact handoff.
- [x] **Chunk 222** — Offline walkthrough ingestion-to-forecasting graph handoff (published at `2e1759e37d10023e66fef4c778cb4827c170c69e`, tag `chunk-222`). The caller runs regulatory work directly, invokes the existing graph at `ingestion/running`, and uses the complete returned `forecasting/running` snapshot as the next graph input. An ineligible first result raises `InvalidRequestError` at the caller boundary. Graph exceptions propagate unchanged.
- [x] **Chunk 225** — Consumer-load persistence in the standalone offline walkthrough (published, [ADR-233](DECISIONS.md#adr-233--the-offline-walkthrough-selects-previous-day-load-persistence)). The handoff carries the exact 24-hour-lag forecast from fixture history.
- [x] **Chunk 226** — DAM price persistence in the standalone offline walkthrough (published, [ADR-234](DECISIONS.md#adr-234--the-offline-walkthrough-selects-previous-day-dam-price-persistence)). The handoff carries the exact 24-hour-lag price from synthetic history at the fixed delivery horizon.
- [x] **Chunk 227** — Document one caller-supplied synthetic pre-bid position and its margin acceptance cases (published, [ADR-235](DECISIONS.md#adr-235--synthetic-pre-bid-position-for-one-delivery-interval)).
- [x] **Chunk 228** — Calculate the ADR-235 margin for the eligible position in the standalone walkthrough and carry the optional result in the existing handoff (published).
- [x] **Chunk 229** — Display the returned synthetic position margin and fixture proposal terms in the standalone CLI (published).
- [x] **Chunk 230** — Document the explicit synthetic position evidence needed to consider purchase coverage (published, [ADR-236](DECISIONS.md#adr-236--explicit-synthetic-position-evidence-for-purchase-shortfall-coverage)).
- [x] **Chunk 231** — Exercise the three ADR-236 examples through the standalone strategy fixture and its coverage callback (published).
- [x] **Chunk 232** — Document sizing for the single synthetic purchase-shortfall example (documentation-only, published, [ADR-237](DECISIONS.md#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval)).
- [x] **Chunk 233** — Display the coverage finding and derived MW through the opt-in standalone CLI under [ADR-237](DECISIONS.md#adr-237--size-the-synthetic-purchase-shortfall-over-its-delivery-interval) (published).
- [x] **Chunk 234** — Record the caller-supplied ceiling for the synthetic purchase coverage example (documentation-only, published, [ADR-238](DECISIONS.md#adr-238--caller-supplies-the-synthetic-purchase-ceiling)).
- [x] **Chunk 235** — Expose the applicable caller-supplied ceiling in the standalone Python coverage callback under ADR-238 (published at `8c19a46064c19209d4f527869cbb343469fdc997`, tag `chunk-235`).
- [x] **Chunk 236** — Display the strategy callback's observed synthetic purchase ceiling in the standalone `--show-coverage` CLI under ADR-238 (published at `defea3ceb7e11a3ad04305adf93525da3840e070`, tag `chunk-236`).
- [x] **Chunk 237** — Document the hypothetical BUY limit using the applicable ceiling's amount and currency for the single fixture ([ADR-239](DECISIONS.md#adr-239--use-the-applicable-purchase-ceiling-as-the-synthetic-buy-limit), published at `fc0c12f5d6ef1c77652bae9bf28a8ee49aa427de`, tag `chunk-237`).
- [x] **Chunk 238** — Display the hypothetical cost of full coverage at the ADR-239 limit on the existing opt-in coverage line (published at `c05f9df9f6bc4ce7203f936c76b241f4bbf84c07`, tag `chunk-238`).
- [x] **Chunk 239** — Record Alex's [ADR-240](DECISIONS.md#adr-240--append-the-offline-coverage-buy-in-both-approved-forecast-cases) and its [future acceptance criteria](TESTING_STRATEGY.md#chunk-239-future-acceptance-for-the-offline-coverage-buy) (documentation-only, published at `fae39d410f833692b86d41c83e1a7aaa127b80c8`, tag `chunk-239`).
- [x] **Chunk 240** — Implement the two approved offline coverage BUY examples and preserve the existing SELL-only return and coverage semantics for other inputs (published at `fd092be29307e5e2321e5a2898a0b6f7dda4400b`, tag `chunk-240`).
- [x] **Chunk 241** — Record Alex's [ADR-241](DECISIONS.md#adr-241--omit-the-offline-coverage-buy-without-an-applicable-purchase-ceiling) for the existing offline behavior when the documented position qualifies and no purchase ceiling applies (documentation-only, published at `234e15776b71e4111b700283651f179020dfc20a`, tag `chunk-241`).
- [ ] Portfolio & Risk Agent (parent capability; Chunk 198 adds only the thin delegate Chunk 199 only the unwired forecast-read-to-agent use case, Chunk 200 only offline test-only handoff evidence with a deterministic assessment fake, Chunk 201 only an API-owned, construction-only builder over caller-supplied ports, Chunk 205 only offline test-only forecast-to-risk-to-bid handoff evidence, Chunk 210 only offline test-only forecast-to-risk-to-proposal-handoff evidence, Chunk 211 only an explicit-forecast `execute_with_forecast` entry point on the unwired execution service (legacy reader-based `execute` preserved and delegating to it), and Chunk 207 only an immutable, unwired `RiskAndBidProposalHandoff` record that can carry an already-obtained `RiskAssessment` without implying approval — a real assessment implementation and Phase 4 integration remain absent)
- [ ] Trading Strategy Agent (parent capability; Chunk 202 adds only the application-owned, unwired bid proposal request/port boundary, Chunk 203 only the thin, unwired `TradingStrategyAgent` delegate over that port, Chunk 204 only the unwired `TradingStrategyExecutionService` request-assembly and delegation use case over explicit caller-supplied inputs, Chunk 205 only offline test-only forecast-to-risk-to-bid handoff evidence with a deterministic bid fake, and Chunk 206 only an API-owned, unwired, construction-only `build_trading_strategy_execution_service` over one caller-supplied bid port that selects no bid engine or market policy, and Chunk 207 only the immutable, unwired `RiskAndBidProposalHandoff` data record over the forecasting result, risk assessment, and `tuple[MarketBid, ...]` proposals with no coordinator, approval, eligibility, or submission semantics, and Chunk 208 only the unwired `TradingStrategyProposalHandoffService` that awaits the published execution service once and wraps its exact proposals in one `RiskAndBidProposalHandoff` from caller-supplied forecasting and risk results, with no forecast retrieval, risk calculation, coordinator, approval, eligibility, or submission semantics, and Chunk 209 only an API-owned, unwired, construction-only `build_trading_strategy_proposal_handoff_service` that reuses the Chunk 206 builder and wraps its execution service in one `TradingStrategyProposalHandoffService` without executing anything, and Chunk 210 only offline test-only evidence that test-sequenced real Portfolio Risk and proposal handoff stacks return the published `RiskAndBidProposalHandoff` with deterministic assessment and bid fakes — production Risk & Bid orchestration, durable forecast snapshot consistency, a concrete bid-generation port implementation, bidding algorithms, risk-approval and bid-eligibility policy, full Risk & Bid execution, production execution, actual bid formation, quantitative risk, market gateway, settlement, and production graph integration remain absent)
- [ ] Bid canonical persistence

## Phase 8 — Clearing + settlement

- [ ] Market clearing result ingestion (ACL)
- [ ] Billing & Settlement Agent
- [ ] Settlement canonical persistence

## Phase 9 — FastAPI surface

- [ ] `/api/v1` app shell, error envelope, correlation IDs
- [ ] Endpoints as specified in an updated `API_CONTRACTS.md` (currently TBD)

## Phase 10 — End-to-end workflow

- [ ] Chief Orchestrator Agent wiring across all five business phases
  - Alex approved application-layer coordination through successive graph invocations and application continuations under [ADR-256](DECISIONS.md#adr-256--chief-orchestrator-owns-cross-phase-sequencing-through-application-level-coordination). Published Chunk 257 implements offline coordination from prepared CONTRACT evidence through the hypothetical proposal handoff. Published Chunk 258 makes the decision-aware one-hour walkthrough its first executable offline caller and retains the ADR-230 legacy entry. Published Chunk 259 first composed the real five-agent concurrent executor for both offline entries using synthetic sources. Published Chunk 260 links recorded Market Monitoring observations to the one-hour DAM forecast under [ADR-257](DECISIONS.md#adr-257--one-hour-synthetic-market-snapshot-availability-before-forecast-issue). Published Chunk 261 connects the existing Consumption CSV adapter to the independent one-hour load history under [ADR-258](DECISIONS.md#adr-258--one-hour-csv-backed-consumption-history). Production providers, persistence-to-forecast reads and load-sensitive commercial position calculations remain separate work. A separate evidence and authority contract for Phase 5 entry remains pending. See the [Chunk 258 walkthrough validation](TESTING_STRATEGY.md#chunk-258-decision-aware-chief-orchestrator-adoption).
  - Published documentation-only Chunk 262 records [ADR-259](DECISIONS.md#adr-259--synthetic-consumer-demand-and-contract-reconciliation). Published Chunk 263 implements the exact-hour, opt-in offline comparison under [ADR-260](DECISIONS.md#adr-260--one-hour-synthetic-forecast-energy-and-signed-demand-reconciliation). Portfolio exposure, load-sensitive procurement, supply allocation, variance valuation, generalized risk and production execution remain open. See [Chunk 263 validation](TESTING_STRATEGY.md#chunk-263-offline-demand-reconciliation).
- [x] Fixture-driven DAM day walkthrough (no live vendor APIs required)
  - Alex accepted the walkthrough under [ADR-255](DECISIONS.md#adr-255--close-the-fixture-driven-dam-day-walkthrough). [ADR-251](DECISIONS.md#adr-251--synthetic-full-day-forecast-roster-and-issue-time) and [Chunk 252 offline validation](TESTING_STRATEGY.md#chunk-252-offline-full-day-forecast-validation) cover both full-day forecasts in one invocation. The [Chunk 253–254 operator command](TESTING_STRATEGY.md#chunk-253-full-day-forecast-operator-command) prints 24 forecast rows and the fixed commercial note dated 2026-10-01 10:30 UTC. The separate [ADR-250 one-hour CLI](TESTING_STRATEGY.md#chunk-250-decision-aware-offline-walkthrough) evaluates the operator decision and produces hypothetical proposals on the positive path.
  - Daily proposal output, aggregation, positions, and the scope or timing of an operator decision across intervals remain open. Phase 10 remains open with the five-phase Chief Orchestrator Agent milestone unchecked.

## Phase 11 — Evaluation / hardening

- [ ] Architecture tests, DLQ replay, ML backtesting hooks
- [ ] Resource-usage pass for WSL2 8 GB constraint
- [ ] Failure-mode drills (missing source, duplicate hours)

## Phase 12 — Demo / presentation / deployment documentation

- [ ] Compose demo profile documentation
- [ ] Presentation artifacts (`PRESENTATION_NOTES.md`)
- [ ] Deployment notes (production topology still TBD)

---

## Current pointer

- **Completed:** Chunks 0–222, 225, 226, 228, 229, 231, 233, 235, 236, 238, 240, 243, 245, 249, 250, 252, 257, and 258 are implemented and published. Chunks 223, 224, 227, 230, 232, 234, 237, 239, 241, 242, 244, 248, 251, 253, 254, 255, and 256 are documentation-only and published. Test-only Chunks 246 and 247 are published.
- **Previous published checkpoint.** Chunk 258 / `f712e96c7abbf1a2b25c933b48f48a3cd8472c25` (direct lightweight tag `chunk-258`, subject `feat: route decision-aware offline walkthrough through Chief Orchestrator Agent`, tree `e4da6768b6c64f315ccf8bb0b7328b217ea6d883`, sole parent `e8765179b99f1520e53347314ac45fdfff8a5417`).
- **Published checkpoint.** Chunk 259 / `fd1b6813e0607f4454865d699aac919916da66d6` (direct lightweight tag `chunk-259`, subject `feat: execute five concurrent ingestion agents in offline proposal walkthrough`, tree `5ebc5cf5cae5acd4959426c4141d6ceda36d320d`, sole parent `f712e96c7abbf1a2b25c933b48f48a3cd8472c25`).
- **Published checkpoint.** Chunk 260 / `a58cb0d865497e3199bb37310ad930f27268f6d6` (direct lightweight tag `chunk-260`, subject `feat: feed recorded market ingestion into offline DAM price forecasting`, tree `db30ebefc6a0ee8f302f69277041b7604faddd27`, sole parent `fd1b6813e0607f4454865d699aac919916da66d6`).
- **Published checkpoint.** Chunk 261 / `b132a85bf9c1362f25efb57ffdf087797fcb4934` (direct lightweight tag `chunk-261`, subject `feat: feed CSV consumption history into offline load forecasting`, tree `49848c9be8d27769651c3f26ec1b691bd1eb8ee4`, sole parent `a58cb0d865497e3199bb37310ad930f27268f6d6`).
- **Published checkpoint (documentation-only).** Chunk 262 / `c9826a4350a9708ee9afca131a975c2c86a6310a` (direct lightweight tag `chunk-262`, subject `docs: define synthetic consumer demand and contract reconciliation`, tree `8a3cc473fe765986a4c6deacc794dcc45f40d886`, sole parent `b132a85bf9c1362f25efb57ffdf087797fcb4934`).
- **Previous published checkpoint.** Chunk 263 / `fd336598306df47859a026706736902f135ce862` (direct lightweight tag `chunk-263`, subject `feat: reconcile offline consumer demand with confirmed sale energy`, tree `f59bc0d8c2af359c383b07f79d340e2f8db8602d`, sole parent `c9826a4350a9708ee9afca131a975c2c86a6310a`).
- **Previous published checkpoint.** Chunk 264 / `e9944c2ae1acd8bbeb44160ab5a6a9728dafde2b` (direct lightweight tag `chunk-264`, subject `feat: display offline consumer demand reconciliation in CLI`, tree `7da548e1507a1619bfcb8670f981f547a588f637`, sole parent `fd336598306df47859a026706736902f135ce862`). The standalone one-hour CLI can display the ADR-260 comparison with `--print-reconciliation`. See [Chunk 264 validation](TESTING_STRATEGY.md#chunk-264-opt-in-demand-reconciliation-display).
- **Previous published checkpoint.** Documentation-only Chunk 265 is published at `0ddef0769764fdc12cf6f0f3b1da149d990ad085` (direct lightweight tag `chunk-265`, subject `docs: define synthetic secured supply and allocation evidence`, tree `01b4097c4f7417c5bc4b8d93869e3479bc9fcbb5`, sole parent `e9944c2ae1acd8bbeb44160ab5a6a9728dafde2b`).
- **Previous published checkpoint.** Chunk 266 / `4d8dc71b20f957219c8bfdef678e346f38bcbcf9` (direct lightweight tag `chunk-266`, subject `feat: qualify synthetic secured supply evidence for one source`, tree `d0e9ca3ec13ec0f4de3e3b32eee7360c429af84d`, sole parent `0ddef0769764fdc12cf6f0f3b1da149d990ad085`). Published Chunk 266 implements standalone source qualification under [ADR-261](DECISIONS.md#adr-261--minimum-synthetic-secured-supply-and-allocation-evidence).
- **Previous published checkpoint.** Chunk 267 is published on `main` and `origin/main` at `42147ec486a1fb3ddee66ed647944ef793455f1a` under direct lightweight tag `chunk-267`. Its tree is `0f46b6d79bcefbb2dcacbefb10bee9095af2697f`, its sole parent is `4d8dc71b20f957219c8bfdef678e346f38bcbcf9` (`chunk-266`), and its subject is `feat: resolve repeated and conflicting synthetic supply assertions`. [ADR-262](DECISIONS.md#adr-262--resolve-assertions-for-one-synthetic-secured-supply-source) implements repeat and conflict resolution for one independently identified source at the original cutoff. Allocation, portfolio exposure and production integration remain open. See [Chunk 267 validation](TESTING_STRATEGY.md#chunk-267-one-source-assertion-resolution).
- **Previous published checkpoint.** Chunk 270 is published on `main` and `origin/main` at `11833d131ca252cc50a2cc0570181fe018fe1f0d` under direct lightweight tag `chunk-270`. Its tree is `e81dfae3d6cb098c92f7d80fca02e1c8a3552083`, its sole parent is `25a4fac325e03a627e46355069bf5f8ce2b1404d` (`chunk-269`), and its subject is `test: request source-derived rule identifiers in OpenAI verification`.

- **Previous OpenAI verification checkpoint.** Chunk 269 is published at `25a4fac325e03a627e46355069bf5f8ce2b1404d` under direct lightweight tag `chunk-269`. Its tree is `8ac3f0aab64cca5a8cb6a5f57f6d08df9dae7f8e`, its sole parent is `fa3dabbed3ab4cfd95e8ae068a40d77bc9952309` (`chunk-268`), and its subject is `test: report field-level OpenAI regulatory inference mismatches`.

- **Previous published checkpoint.** Published Chunk 271 (`dd495a17b850518c304bc8052bc976fbe415bfe6`, tag `chunk-271`, subject `fix: reject incomplete OpenAI regulatory inference responses`) requires an explicitly completed response and explicitly completed output messages before accepting parsed output. It preserves refusal rejection and translates a Pydantic `ValidationError` from `responses.parse` to the existing sanitized `DependencyUnavailableError`. A valid completed empty result remains distinct from dependency failure. [Chunk 271 checkpoint and offline verification](TESTING_STRATEGY.md#chunk-271-regulatory-inference-completion-and-error-translation).
- **Chunk 272, published with Chunk 281.** The adapter checks explicit source attribution against retrieved citations under [ADR-079](DECISIONS.md#adr-079--openai-regulatory-constraint-inference-is-an-infrastructure-adapter-behind-the-agent-specific-application-port). Alex authorized one batch of ten independently reviewed increments with documentation, offline validation and recoverable patches. The temporary exception ended with publication of Chunk 281. [Chunk 272 offline verification](TESTING_STRATEGY.md#chunk-272-regulatory-source-document-consistency)

- **Chunk 273, published with Chunk 281.** [ADR-263](DECISIONS.md#adr-263--resolve-a-declared-roster-of-synthetic-secured-supply-sources-without-aggregation) implements standalone roster resolution. Independence evidence, allocation and conservation remain future work.

- **Chunk 274, published with Chunk 281.** [ADR-264](DECISIONS.md#adr-264--qualify-synthetic-commercial-overlap-and-physical-backing-evidence-for-one-secured-supply-source-pair) qualifies explicit synthetic relationship evidence for one unordered source pair. Commercial overlap and physical backing remain independent. The standalone operation confers no permission to combine energy.

- **Chunk 275, published with Chunk 281.** ADR-265 limits the increment to one explicit synthetic allocation claim and its independent source and outgoing obligation evidence. Complete claim-set resolution, conservation and authority require separate decisions.

- **Chunk 276, published with Chunk 281.** ADR-266 adds single-allocation assertion resolution. Chunk 277 builds on that resolver for caller-declared rosters. Claim-set completeness and aggregate conservation remain separate future decisions.

- **Chunk 277, published with Chunk 281.** ADR-267 implements ordered allocation roster resolution. Completeness of competing claims, cross-identity commercial independence, aggregate conservation and coverage remain separate future decisions.

- **Chunk 278 (documentation only), published with Chunk 281.** [ADR-268](DECISIONS.md#adr-268--synthetic-allocation-claim-set-completeness-and-aggregate-conservation-evidence) records the evidence policy for the one-sale fixture. The remaining dependencies include consistent synthetic declaration evidence, population-wide individual qualification with independent inputs, cross-identity adjudication, exact revision applicability for source relationships, and separate evidence for commercial overlap and simultaneous deliverability. General competing obligations require independent identity, qualification and exact commitment terms. Exact arithmetic and residuals require an approved quantity policy. Economic or operational use requires separate authority.

- **Chunk 279 (documentation only), published with Chunk 281.** Chunk 277 was the latest executable increment through Chunk 279. [ADR-269](DECISIONS.md#adr-269--minimum-synthetic-allocation-completeness-declaration-for-one-exact-endpoint-revision) defines the minimum declaration for one exact endpoint revision. A canonical representation and application evaluation require separate approval.
- **Chunk 280, published with Chunk 281.** The [offline demonstration report](TESTING_STRATEGY.md#chunk-280-offline-demonstration-report) presents the approved synthetic day and one commercial hour in a portable local file. Interactive dashboards, general user-selected datasets, partner acquisition, operational validation and five-phase production execution remain separate work.
- **Chunk 281, published.** The [report-only CSV option](TESTING_STRATEGY.md#chunk-281-operator-csv-validation) covers one synthetic observation for one consumer. General dataset import, partner validation, five-phase execution and allocation completeness remain open.

- **Live fixture history.** Alex's first two reported runs passed the evidence gate and failed before canonical conversion. The first mismatch categories and usage remain unknown. The second reported only `rule_identity_mismatch`. Alex reported that the third separately authorized live request completed through canonical conversion using Chunk 270's additional test-local instruction to use the source rule identifier. Generic production identity determinism, semantic extraction completeness, correctness of real Armenian electricity-market rules, complete production RAG operation, live validation of Chunk 271, and trading or execution readiness remain unverified. [Chunk 270 fixture verification](TESTING_STRATEGY.md#chunk-270-source-derived-fixture-identifier).

Published Chunk 210 baseline: 5717 passed, 38 skipped, 1 known warning (Starlette BlockingPortal deprecation); architecture suite 1983 passed; Ruff passed; format 732 files already formatted; mypy 255 source files clean; uv lock check passed; diff check passed. Published Chunk 211 validation: 5732 passed, 38 skipped, 1 known warning (Starlette BlockingPortal deprecation); architecture suite 1986 passed (1983 baseline + 3 net from the narrowly amended `tests/architecture/test_portfolio_risk_execution_boundary.py`, now 18 tests: its single historical read-construct-delegate body test is replaced by four tests covering the explicit-forecast signature, legacy read-once/forward-once delegation, explicit-path construct-once/run-once/no-read, and a single request-assembly owner with no per-execution `self` writes); Ruff passed; format 733 files already formatted; mypy 255 source files clean; uv lock check passed; diff check passed; targeted Chunk 211 unit module 12 passed (strict mypy clean); Chunk 199 execution 16, Chunk 200 vertical slice 6, Chunk 201 stack 11, Chunk 205 vertical slice 8, and Chunk 210 vertical slice 11 regressions passed unchanged (52 total). Superseded Chunk 210 local validation (now published): 5717 passed, 38 skipped, 1 known warning (Starlette BlockingPortal deprecation); architecture suite 1983 passed (unchanged; no architecture test added or amended); Ruff passed; format 732 files already formatted; mypy 255 source files clean (production source unchanged); uv lock check passed; diff check passed; targeted Chunk 210 test module 11 passed (mypy clean); Chunk 205 vertical slice 8 passed; Chunk 201 Portfolio Risk stack 11 passed; Chunk 209 proposal handoff stack 19 passed; Chunk 208 proposal handoff service 19 passed; Chunk 196 graph read-after-write 9 passed; Chunk 192 Phase 3 vertical slice 13 passed; Chunk 200 forecasting-to-Portfolio Risk vertical slice 6 passed. Superseded Chunk 209 local validation (now published): 5706 passed, 38 skipped, 1 known warning (Starlette BlockingPortal deprecation); architecture suite 1983 passed (1967 baseline + 12 new Chunk 209 proposal-handoff-stack-boundary tests + 1 new positive test in each of the four amended historical modules `tests/architecture/test_trading_strategy_bid_boundary.py`, `tests/architecture/test_trading_strategy_proposal_handoff_boundary.py`, `tests/architecture/test_trading_strategy_stack_boundary.py`, and `tests/architecture/test_trading_strategy_execution_boundary.py`); Ruff passed; format 731 files already formatted; mypy 255 source files clean; uv lock check passed; diff check passed; targeted Chunk 209 unit 19 passed; targeted Chunk 209 architecture 12 passed; amended `test_trading_strategy_bid_boundary.py` 16 passed, `test_trading_strategy_proposal_handoff_boundary.py` 16 passed, `test_trading_strategy_stack_boundary.py` 16 passed, and `test_trading_strategy_execution_boundary.py` 19 passed; Chunk 202 bid request 43 unit passed; Chunk 203 agent 13 unit passed; Chunk 204 execution 23 unit passed; Chunk 205 vertical slice 8 passed; Chunk 206 stack 12 unit passed; Chunk 207 handoff 46 unit + 15 architecture passed; Chunk 208 proposal handoff 19 unit passed; `test_orchestration_state_boundary.py` 6 passed; both new test modules and the four amended test modules mypy clean. The parent Risk & Bid workflow, quantitative risk, bidding algorithms, eligibility, submission, and settlement remain incomplete.

---

## Project Completion Targets / Planning Horizon

These figures are **estimates**, **planning targets**, and **subject to revision**. They are not guarantees or architecture invariants. `chunk-240` is not a mandatory stopping point; the project ends when required engineering goals are actually complete.

Approximate milestone bands (planning estimates; later chunks must not be forced to match these bands):

- **~Chunk 120–150** — the system should begin looking like a real integrated platform
- **~Chunk 170–200** — large portions of the 13-agent end-to-end flow should be runnable
- **~Chunk 220+** — experiments, hardening, observability, edge cases, production quality

Do not create checkboxes for all numbers through 240.

The first 80+ chunks established reusable patterns (ports, canonical DTOs, error contracts, async conventions, composition roots, provider adapters, settings patterns, lifespan patterns, architecture tests, publication discipline). Some later agents/features may therefore implement faster. Velocity will still vary and will slow in empirical areas: ML experiments, real datasets, feature engineering, backtesting, market validation, live integrations, edge cases, and production hardening. Do not assume linear acceleration.

**Engineering/platform completion** (planning target: roughly first half / middle of October 2026) is distinct from **Armenia-specific live trading validation**. The latter requires authoritative real data and market validation; its date cannot honestly be predicted until those sources are available. Future status wording may be: `Armenia-specific model calibration and live-market validation pending authoritative data access.`

Lack of authoritative Armenian market data must not stop unrelated platform engineering. Preserve the ACL: API / Excel / CSV / manual file / scraper / public dataset / synthetic dataset → source-specific Adapter / ACL → canonical internal model → rest of platform. Source schemas remain replaceable.

Three planning data levels (not implemented by this chunk):

1. **Level 1 — Synthetic / fixture data** validates engineering (ingestion, forecast pipelines, risk, trading, settlement, orchestration). It may include realistic seasonality, hourly peaks, weather influence, noise, missing intervals, anomalies, and price volatility. Synthetic data proves that the engineering system works. It does **not** prove that the model performs well on the real Armenian market.
2. **Level 2 — Public / proxy datasets** may validate ML engineering, backtesting infrastructure, and general forecasting behavior. They are not Armenia-specific model-quality evidence.
3. **Level 3 — File-first future integration** of authoritative data through messy Excel, CSV, API, manual files, or scraped sources must enter via source-specific adapters/ACL. Unreadable/unmappable inputs follow existing diagnostic/DLQ policy.

## Chunk 282 — Synthetic reference day

Chunks 272–281 were Architect-accepted and published together in one commit `06e17d6fc637f53bac126f2322e29beb5a64e16a` with one direct lightweight tag `chunk-281`. AramArch8 accepted Chunk 282, published as `516128f9c1cf71fd37d0413263f3070c8448a5ac` with direct lightweight tag `chunk-282`, tree `43a4dde0a6ebe0ebf8787852c1cd25085f3f9cc1` and sole parent `06e17d6fc637f53bac126f2322e29beb5a64e16a`.

The temporary batch approval ended at Chunk 281. Normal per-chunk publication resumes after Architect acceptance and Alex's approval. The [ADR-272](DECISIONS.md#adr-272--optional-synthetic-reference-day) demonstration adds a selectable synthetic day to the [operator commands](TESTING_STRATEGY.md#chunk-282-reference-day-validation). Partner calibration, operational acquisition, daily commercial positions and production orchestration remain open. ADR-268 and ADR-269 remain prospective.

## Chunk 283 — Windows launcher

Chunk 283 was published as `c875c4f39e0a7e30932a292bb71590fd08f638ce` with direct lightweight tag `chunk-283`, tree `357ad358b43899e493baa53886e5196f145d02e2` and sole parent `516128f9c1cf71fd37d0413263f3070c8448a5ac`.

The Windows launcher under [ADR-273](DECISIONS.md#adr-273--interactive-windows-launcher-for-the-standalone-synthetic-offline-report) makes the accepted fixture walkthrough repeatable for the December 25 meeting. The reference day and one-hour commercial scope remain independent. Five-phase production orchestration, partner data, calibration and daily commercial decisions remain open. Custom MW entry and runtime CSV generation are deferred.

## Chunk 284 — ARAM Editorial

Chunk 284 was published as `385d97cc9856de051b542dd7c50be8a5b0bb8888` with direct lightweight tag `chunk-284`, tree `694b03bbbfc86e2ad620e6c50b798868cc4ec669` and sole parent `c875c4f39e0a7e30932a292bb71590fd08f638ce`.

[ADR-274](DECISIONS.md#adr-274--editorial-presentation-for-the-reference-profile) prepares the reference report for the December 25 demonstration. The presentation changes no delivery milestone for the underlying platform. Partner evidence, calibration, predictive evaluation, integration and operational workflows remain open. ADR-268 and ADR-269 remain prospective.

## Chunk 285 — Partner data intake and ML pilot preparation

Documentation-only Chunk 285 was published as `069dd0d54b3d6772eebc99ffb732273dd41ca236` with direct lightweight tag `chunk-285`, tree `6d41ee40c295b41b7390d6bc76c706330a63df2d` and sole parent `385d97cc9856de051b542dd7c50be8a5b0bb8888`.

The [discovery worksheet](PARTNER_DATA_REQUEST.md#meeting-worksheet) prepares for authorized data acquisition and normalization. Real-data evaluation, model selection, forecasting integration, commercial policy, regulatory integration, operational controls and trading authorization remain open.

## Chunk 286 — Synthetic Consumer Load holdout qualification

Chunk 286 was published as `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` with direct lightweight tag `chunk-286`, tree `b9e627d0a7c02fe8b1d482f3cd49683ce8bbc4cb`, sole parent `069dd0d54b3d6772eebc99ffb732273dd41ca236` and subject `feat: qualify synthetic consumer load holdout evidence`.

Phase 6 now has [ADR-275](DECISIONS.md#adr-275--synthetic-consumer-load-holdout-qualification) and an executable [qualification module](src/energy_trading/ml/consumer_load/synthetic_holdout.py) for one synthetic consumer. The [holdout tests](tests/unit/ml/consumer_load/test_synthetic_holdout.py) connect qualified inputs to the published historical builders and chronological splitters.

At the close of Chunk 286, remaining work included a separately authorized reproducible experiment, fitting on qualified training evidence, historical prediction, coverage reporting and the strict ADR-158 three-way comparison. DAM evaluation requires its own currency and timing rules. Rolling evaluation, real version histories, model acceptance and runtime integration remain open. No performance or training result is recorded here.

## Chunk 287 — Historical Consumer Load arithmetic

Chunk 287 was published as `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` with direct lightweight tag `chunk-287`, tree `898230f65fd68280f81a19033c941ae8d5ee734f`, sole parent `bfbf6e0719b26862ef2431bcf9c9ac72fd5c2ac9` and subject `fix: reject overflow in consumer load persistence MAE and lag-24h OLS`.

Phase 6 now covers unsafe intermediate arithmetic in historical persistence MAE and one-feature OLS under [ADR-276](DECISIONS.md#adr-276--historical-consumer-load-arithmetic). Recovery of representable results after overflow is deferred. At the close of Chunk 287, the reproducible synthetic comparison still required separate authorization, coverage reporting and exact ADR-158 alignment of qualified evidence. No experiment or model selection occurred.

## Chunk 288 — Synthetic Consumer Load experiment

Chunk 288 was published as `6728b46b10fce828db407f2c51fe1b7973ca8631` with direct lightweight tag `chunk-288`, tree `67c902c28b3627f6138dc1b1941ac9a31c6185ab`, sole parent `a5088687dfe37c0ec03176b91cd8aff6d5e871d1` and subject `feat: run reproducible synthetic consumer load holdout comparison`.

Phase 6 completed its first reproducible synthetic comparison in [EXP-20261223-01](EXPERIMENT_LOG.md#exp-20261223-01) under [ADR-277](DECISIONS.md#adr-277--synthetic-consumer-load-experiment). The [standalone runner](scripts/run_synthetic_consumer_load_experiment.py) reports model-specific coverage and a common evaluation day. Future work includes longer chronological validation, appropriately authorized version histories and separate DAM timing and currency decisions. Production selection and operational integration remain open. ADR-268 and ADR-269 remain prospective.

## Chunk 289 — Previous-week Consumer Load comparison

Chunk 289 was published as `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` with direct lightweight tag `chunk-289`, tree `95425666c88e6e060535fb3cbc8c5ce53abf4cbf`, sole parent `6728b46b10fce828db407f2c51fe1b7973ca8631` and subject `feat: compare weekly persistence with two-feature consumer load OLS`.

The bounded [weekly experiment](src/energy_trading/ml/consumer_load/synthetic_weekly_experiment.py) and [weekly runner](scripts/run_synthetic_consumer_load_weekly_experiment.py) reproduced the existing synthetic v1 day and measured an independent previous-week baseline alongside two-feature OLS. See [EXP-20261223-02](EXPERIMENT_LOG.md#exp-20261223-02) and [ADR-278](DECISIONS.md#adr-278--independent-previous-week-persistence-and-aligned-two-feature-ols-evaluation-on-synthetic-consumer-load). This closes the engineering comparison for that day only. Independent real-data evaluation, model selection and deployment remain open. ADR-268 and ADR-269 remain prospective.

## Chunk 290 — Seven rolling origins for synthetic Consumer Load

Chunk 290 was published as `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` with direct lightweight tag `chunk-290`, tree `060a764f9010e82cb94824136bebbbaf4501d9d4`, sole parent `bd9f5d7c575b6b8c3f68336105631ace572f7cdd` and subject `feat: evaluate synthetic consumer load over seven rolling origins`.

The bounded offline comparison in [EXP-20261223-03](EXPERIMENT_LOG.md#exp-20261223-03) extends the series to January 22, preserves its v1 prefix and reuses the weekly experiment across seven daily origins. Independent checks cover qualification, sliding training windows, predictions and pooled common-hour MAE. See [ADR-279](DECISIONS.md#adr-279--seven-rolling-origins-for-synthetic-consumer-load). The training windows overlap and the generator imposes a synthetic weekly pattern. Evaluation on real observations, operational readiness and model selection remain open. No production or commercial decision follows.

## Chunk 291 — Paired persistent level-shift stress experiment for synthetic Consumer Load

Chunk 291 was published as `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` with direct lightweight tag `chunk-291`, tree `c6860afa543db64b287d729b00fef8168709f6af`, sole parent `46db883bfb4bd4f3658cb5f7347f9e5526f7ddd6` and subject `feat: measure synthetic consumer load response to a persistent level shift`.

Phase 6 measured the initial response to a persistent synthetic increase in [EXP-20261224-01](EXPERIMENT_LOG.md#exp-20261224-01) under [ADR-280](DECISIONS.md#adr-280--paired-persistent-level-shift-stress-experiment-for-synthetic-consumer-load). Three evaluation days had shifted daily inputs. The first shifted weekly evaluation input would occur on January 26, beyond the fixed horizon. Longer-term response, real-data evaluation and production selection remain open. This comparison changes no demonstration or commercial workflow.

## Chunk 292 — Shifted weekly lag arrival in synthetic Consumer Load

Chunk 292 was published as `134bd53724914d9ac5aa49e809e538017676c888` with direct lightweight tag `chunk-292`, tree `cbc4e88ec9b4fba8d104f9e1fa1be0fa64257f55`, sole parent `64cf3a7bdb37caa5fb5aaaffeb8bc3cbb6e3c8c9` and subject `feat: evaluate shifted weekly lags in synthetic consumer load forecasts`.

Phase 6 followed the existing synthetic increase through the first shifted weekly evaluation inputs on January 26 and their first entry into training on January 27. The 168-hour window in [EXP-20261224-02](EXPERIMENT_LOG.md#exp-20261224-02) includes one historical day and 144 new hours. The final training window still contains 120 unchanged weekly inputs. Under [ADR-281](DECISIONS.md#adr-281--shifted-weekly-lag-arrival-in-synthetic-consumer-load), steady-state response, real-load validation and model selection remain open. Demonstrations and commercial workflows are unchanged.

## Chunk 293 — File-driven 24-hour Consumer Load forecasting

Chunk 293 was published as `0be97b7773af062b13bb44a3b30cfacc11d054ff` with direct lightweight tag `chunk-293`, tree `2cb31e7eff7194d5bd33cd368b3444e26f9295b5`, sole parent `134bd53724914d9ac5aa49e809e538017676c888` and subject `feat: forecast a full UTC day of consumer load from a local CSV`.

The [operator command](scripts/run_consumer_load_forecast.py) under [ADR-282](DECISIONS.md#adr-282--file-driven-24-hour-consumer-load-forecasting) gives an operator a reproducible offline route from one local CSV to one UTC day of Consumer Load forecasts. The [PowerShell example](README.md#forecast-one-utc-day-from-a-local-csv) uses invented observations.

Future evaluation on authorized real data needs verified measurement definitions, receipt and revision evidence, and held-out outcomes. Commercial integration would separately require an eligible forecast issue window, price inputs, risk and approval rules. End-to-end production workflows remain open. ADR-268 and ADR-269 remain prospective.

## Chunk 294 — File-driven retrospective Consumer Load persistence evaluation

Chunk 294 is local, unpublished and pending AramArch10 review.

The [standalone benchmark](README.md#benchmark-a-consumers-historical-load) adds historical error and coverage measurement to the file-driven Consumer Load baseline. It accepts a single hourly instantaneous MW history, keeps all 24 targets for each of up to 31 UTC days and exposes how the declared issue and delay restrict forecasts. It preserves the complete-history daily forecast command and the earlier synthetic experiment series.

Operational replay would require actual receipt and revision history and independently established decision deadlines. Partner-data validation, production model choice and commercial assessment remain open. No forecast selection or workflow integration follows from these invented examples.
