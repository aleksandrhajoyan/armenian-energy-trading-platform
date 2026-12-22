# ARAM | Partner demonstration

Chunk 283 is local, unpublished and pending AramArch8 technical and visual review.

## December 25 rehearsal

1. Double-click [launch_offline_demo.cmd](scripts/launch_offline_demo.cmd). Choose **3 MW — Baseline** and **Authorize offline ingestion**. Confirm the synthetic snapshot was available at 09:00 UTC on 1 October 2026. Select **Run and open report**.
2. Show the two daily charts. Use Tab and Enter to expand all 24 hours. The models copy the observations from exactly one day earlier. The daily forecast issued at 23:30 UTC on September 30. At 16:00 it shows 3.625 MW and 48.00 AMD/MWh.
3. Return to the launcher. Authorize the baseline again, select hypothetical coverage and confirm availability last. The separate one-hour forecast issued at 10:00 UTC on October 1 uses the selected CSV and an independent 42.00 AMD/MWh market observation.
4. Repeat at 7, 2 and 0 MW. The signed demand variance moves from +1 MWh at baseline to +5, 0 and −2 MWh. The confirmed sale, purchase need and daily charts stay fixed.
5. Choose **Decline offline ingestion**, then run **Demonstrate missing decision** separately. Show each explanation and the independent daily forecast. Neither stop acquires consumption.

Each attempt clears consent. Reports accumulate in `%USERPROFILE%\AramOfflineDemo`. If opening fails, open the named HTML there. If generation fails, check the prepared inputs and local folder. Never present a prior file as the current result.

## What the audience is seeing

The real CSV adapter, forecasting agents, previous-day persistence models and graph run locally. The Chief Orchestrator Agent coordinates the one-hour workflow through hypothetical proposals. The histories, regulatory evidence, position, risk and strategy inputs are synthetic.

Only 16:00–17:00 UTC has commercial evidence. The prior-confirmed 2 MWh sale at 45.00 AMD/MWh gives 90.00 AMD revenue. The outstanding 2 MWh at forecast price gives 84.00 AMD expected cost and +6.00 AMD estimated margin. The independent SELL is 5 MW at 46.00 AMD/MWh. Coverage adds a hypothetical BUY of 2 MW at the 44.00 AMD/MWh ceiling, costing 88.00 AMD at the limit. Demand variance creates no automatic purchase.

## What remains open

Partner observation histories, actual receipt times, market rules, contract terms and API details are needed for integration and evaluation. Predictive performance is unmeasured. No bid is submitted. No clearing, delivery, settlement or realized profit is demonstrated.
