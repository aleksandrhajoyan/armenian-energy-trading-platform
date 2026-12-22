# ARAM | Partner demonstration

Chunk 283 was published as `c875c4f39e0a7e30932a292bb71590fd08f638ce` with direct lightweight tag `chunk-283`, tree `357ad358b43899e493baa53886e5196f145d02e2` and sole parent `516128f9c1cf71fd37d0413263f3070c8448a5ac`.

Chunk 284 is local, unpublished and pending AramArch8 technical and visual review.

## December 25 rehearsal

Open [launch_offline_demo.cmd](scripts/launch_offline_demo.cmd). For runs 1–5 choose **Authorize offline ingestion**, set coverage as shown and confirm the synthetic snapshot was available at 09:00 UTC on 1 October 2026. Select **Run and open report** each time.

| Run | Selection | Hypothetical coverage | What to show |
| --- | --- | --- | --- |
| 1 | 3 MW — Baseline | Off | Demand exceeds the sale by 1 MWh. Only SELL appears. |
| 2 | 3 MW — Baseline | On | The same +1 MWh comparison now accompanies an eligible BUY. |
| 3 | 7 MW — Higher demand | On | Demand is 7 MWh. The +5 MWh variance leaves the purchase need unchanged. |
| 4 | 2 MW — Equal to commitment | On | Demand matches the sale. The 2 MWh purchase need remains. |
| 5 | 0 MW — Zero demand | On | Demand is 2 MWh below the sale. The signed variance is −2 MWh. |
| 6 | Decline offline ingestion | Inapplicable | Show the explicit refusal and independent day. |
| 7 | Demonstrate missing decision | Inapplicable | Show the missing-decision explanation and independent day. |

Use Tab and Enter to reveal all 24 hours. The daily forecast issued at 23:30 UTC on September 30 repeats observations from its own invented histories. At 16:00 it shows 3.625 MW and 48.00 AMD/MWh in every run. The separate commercial forecast issued at 10:00 UTC on October 1 uses the selected CSV and a separate market observation of 42.00 AMD/MWh. Neither stop acquires the CSV or produces a commercial forecast.

Each attempt clears consent. Reports accumulate in `%USERPROFILE%\AramOfflineDemo`. If opening fails, open the named HTML there. If generation fails, check the prepared inputs and local folder. Never present a prior file as the current result.

## What the audience is seeing

The real CSV adapter, forecasting agents, previous-day persistence models and graph run locally. The Chief Orchestrator Agent coordinates the one-hour workflow through hypothetical proposals. The histories, regulatory evidence, position, risk and strategy inputs are synthetic.

Only 16:00–17:00 UTC has commercial evidence. The prior-confirmed 2 MWh sale at 45.00 AMD/MWh gives 90.00 AMD revenue. The outstanding 2 MWh at forecast price gives 84.00 AMD expected cost and +6.00 AMD estimated margin. The independent SELL is 5 MW at 46.00 AMD/MWh. Coverage adds a hypothetical BUY of 2 MW at the 44.00 AMD/MWh ceiling, costing 88.00 AMD at the limit. Demand variance creates no automatic purchase.

## What remains open

Partner observation histories, actual receipt times, market rules, contract terms and API details are needed for integration and evaluation. Predictive performance is unmeasured. No bid is submitted. No clearing, delivery, settlement or realized profit is demonstrated.
