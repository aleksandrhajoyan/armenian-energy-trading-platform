# ARAM | Partner demonstration

Chunk 283 was published as `c875c4f39e0a7e30932a292bb71590fd08f638ce` with direct lightweight tag `chunk-283`, tree `357ad358b43899e493baa53886e5196f145d02e2` and sole parent `516128f9c1cf71fd37d0413263f3070c8448a5ac`.

Chunk 284 was published as `385d97cc9856de051b542dd7c50be8a5b0bb8888` with direct lightweight tag `chunk-284`, tree `694b03bbbfc86e2ad620e6c50b798868cc4ec669` and sole parent `c875c4f39e0a7e30932a292bb71590fd08f638ce`.

Chunk 285 is documentation-only, local, unpublished and pending AramArch8 review.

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

## Five-minute presentation

| Elapsed time | Show | Explain |
| --- | --- | --- |
| 0:00–0:30 | Open the local launcher | Everything shown is synthetic. The operator authorizes offline ingestion only. |
| 0:30–1:20 | Runs 1 and 2 | Compare the same 3 MW forecast with and without hypothetical coverage. Point out the independent SELL. |
| 1:20–2:10 | Run 3 | Follow 7 MW over one hour to 7 MWh and the +5 MWh comparison. The stipulated purchase and estimated margin stay fixed. |
| 2:10–2:50 | Runs 4 and 5 | Show equality and a real zero in the synthetic input. Neither changes the purchase need. |
| 2:50–3:30 | Expand all 24 hours | The day has its own history and issue time. Both forecast runs copy observations from exactly 24 hours earlier. |
| 3:30–4:15 | Runs 6 and 7 | Contrast a refusal with an absent decision. Both stop the commercial workflow and leave the independent day visible. |
| 4:15–5:00 | Open the [meeting worksheet](PARTNER_DATA_REQUEST.md#meeting-worksheet) | Ask which historical measurements and market releases could actually be seen when a forecast was due. |

If local generation fails, say so. Open a previously generated synthetic report only as a clearly labelled **earlier sample**. Identify its scenario and explain that the current attempt failed. If only automatic opening failed, use the newly named file as described above.

## From demonstration to data discovery

> Could we follow one delivery interval through your records? What was available before the forecast deadline, what changed later, and which value became final?

Use the [partner request](PARTNER_DATA_REQUEST.md) to agree on a feasible scope, permissions and one next step. Share only the partner-facing sections. Keep the internal appendix with the engineering team.

ARAM can fit and compare ordinary least squares models offline using the previous day alone or the previous day and week together. The demo runs persistence. A future authorized study would compare forecasts on the same historical cases, using only evidence available at issue and scoring against final actuals. Synthetic results establish neither predictive accuracy nor commercial performance.
