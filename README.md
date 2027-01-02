# ClaimsIQ: end-to-end healthcare claims analytics

![CI](https://github.com/vinithaappanna/claims-intelligence-platform/actions/workflows/ci.yml/badge.svg)

Health plan operations teams need to see where claims are denied, where spend lands out of network, and which small group of members drives a large share of cost. ClaimsIQ is a complete, reproducible analytics product for those problems. It generates realistic **synthetic** claims (no PHI), ingests and validates them, builds a star schema in DuckDB, trains leakage-free models, and turns the results into a ranked list of recommendations with dollar impact and stated assumptions, all in an interactive dashboard.

**Live dashboard: https://vinithaappanna.github.io/claims-intelligence-platform/** (try `?plan=HMO`)

![Overview](docs/screenshots/overview.png)

## The business problem

A mid-size plan (6,000 members, 320 providers, 22 months of claims) wants to know: what is driving cost, which denials can be prevented, who needs outreach, and what should the operations team do first? The answer has to be trustworthy, so the pipeline proves its own data quality before anyone sees a number.

## What it does

| Stage | What happens | Code |
|---|---|---|
| Generate | Members with chronic conditions and persistent "frailty", providers (some upcode, some file late), claims with denial causes, duplicate resubmissions, and 6 types of injected raw defects | `src/claimsiq/generate.py` |
| Ingest + ETL | Raw CSV to DuckDB; SQL staging, rejects table, `fact_claim`, dimensions, marts | `sql/`, `ingest.py` |
| Data quality | Reject counts per rule (must equal the injected defects) plus 10 gates, including claim counts and cent totals reconciled by plan and service month against the monthly mart. Failed gates stop model training and dashboard generation | `quality.py` |
| Data contracts | Column names, order, types, allowed values, keys and references on the raw files, checked before the ETL. Structural breaches always fail; the claims feed tolerates up to 2% bad rows (the deliberate corruption), dimensions tolerate none. Run `PYTHONPATH=src python -m claimsiq.contracts`; CI runs it and the pipeline stops on a breach. Shape only, not truth. | `contracts.py` |
| Incremental loads | Applies claim feeds batch by batch against a ledger of row hashes: new, revised, unchanged, cross-batch conflict and in-batch duplicate rows are counted separately. Duplicate precedence is explicit: first row in file order inside a batch, first-loaded across feed batches, and only a correction batch may replace content. The demo splits the extract by submit month and compares canonical full-row raw text (SHA-256 over all columns, sorted by claim_id) three ways: incremental vs a full load, after replaying a batch, and after a synthetic late correction vs a full recomputation of the corrected inputs. Run `PYTHONPATH=src python -m claimsiq.incremental`; CI runs it. Scope: raw text only, not typed values, marts or models; the correction batch is synthetic and tests mechanics. | `incremental.py` |
| Synthetic X12 837 ingest | Writes a simplified 837P-style file from 200 clean-looking raw claims (`docs/sample_837.txt`), parses it back with a strict parser and checks the round trip reproduces all 9 mapped fields. Structural faults (ISA/IEA, ST/SE count or control number mismatch, wrong transaction set) refuse the whole file; a bad claim loop (impossible date, negative amount, CLM/SV1 amount mismatch, unsupported place of service, malformed codes, duplicate segment) is rejected and counted while the rest load. Run `PYTHONPATH=src python -m claimsiq.x12`; CI runs it. Scope: a simplified subset, not validated against the implementation guide; paid, allowed and denial fields belong to an 835 remittance, which is not modelled; the round trip proves writer and parser agree, not that real payer files would parse. | `x12.py` |
| Models | Denial classifier, high-cost member model, PMPM forecast, each with an honest baseline | `models.py` |
| Validation | Paired bootstrap intervals, seasonal-naive and rolling-origin forecast checks, subgroup error diagnostic, review-flag diagnostic (who a fixed review budget flags and what share of actual denials it catches) | `validation.py` |
| Insights | 7 ranked recommendations with annual impact and assumptions | `insights.py` |
| Dashboard | Single-file HTML, 8 tabs, plan filter; a headless-Chrome check that every tab renders | `dashboard.py`, `scripts/render_check.py` |

```mermaid
flowchart LR
  G[Synthetic generator] --> R[(raw CSV)]
  R --> S[Stage + reject rules<br/>DuckDB SQL]
  S --> F[fact_claim + dims]
  F --> M[Marts]
  F --> Q[Quality gates]
  F --> ML[Models<br/>denial, high-cost, forecast]
  M --> I[Insights engine]
  ML --> I
  Q --> D[Dashboard]
  I --> D
```

## Results (seed 20261129)

**Data cut-off: 2026-12-31.** The extract is what would be known on that day. A claim decided later is pending: it counts as a claim and as billed, not as paid or denied. A service submitted later is not in the extract. No date is moved. The last service months (through October 2026) are therefore incomplete, above all for late-filing denials, which need more than 90 days to happen. That censoring makes the held-out months harder to score and less representative than older ones.

| Measure | Result |
|---|---|
| Raw rows / clean rows / rejected | 133,845 / 133,047 / 798 (every injected defect caught, none missed or over-rejected) |
| Data cut-off | 2026-12-31: 102 claims still pending, 380 services not yet submitted and so not in the extract |
| Quality gates | 12 of 12 pass |
| Denial model, ROC AUC (time split, tested on later months) | 0.740 vs 0.663 for a three-rule baseline |
| Denial model, precision in riskiest 5% of claims | 44.0% (base rate 6.7%) |
| High-cost member model, top-decile lift | 3.2x vs 3.2x for ranking by prior spend |
| PMPM forecast, 3-month backtest MAPE | 12.6% (a seasonal-naive baseline scores 6.8% on the same months; over 10 rolling one-month-ahead origins the model scores 8.0% vs 12.8%, but the original residual-only 80% band held the next month in only 5 of 10) |
| 95% bootstrap interval, denial AUC | 0.726 to 0.757 |
| 95% bootstrap interval, high-cost lift minus prior-spend lift | -1.02 to +0.95 (includes zero) |

At the top decile the high-cost model does no better than "rank by last year's spend" in this data, and the bootstrap interval on the difference includes zero, so this test set cannot separate them. That is reported as is: prior spend is already a strong signal when frailty is persistent, and the dashboard shows both lines. The Cost & trend tab shows the held-out months side by side with actual, model and seasonal-baseline PMPM. The forecast comparison depends on the evaluation window, and 22 months of history is short, so no winner is claimed. The Models tab also shows denial-model error and calibration by plan and age band, with the observed denial count behind each rate and a distinct reason when AUC cannot be shown. Those tables are diagnostics only: small gaps do not show the model is fair. The fixed-budget review diagnostic also shows what changing the choice among exact cutoff ties could have done to the number of denials captured, using observed outcomes on the synthetic holdout only.

### Plans compared after allowing for age and chronic conditions

The Cost & trend tab compares each plan's allowed dollars with what its mix of age band and chronic-condition count would cost at all-plan rates (12 service months to October 2026). Observed over expected runs from 0.97 (EPO) to 1.02 (PPO), and all four 95% member-bootstrap intervals include 1.00, so no plan can be told apart from its mix here. Paid PMPM differs far more ($152 HDHP to $213 HMO), while allowed PMPM runs $282 to $295; paid also moves with each plan's cost sharing, which the synthetic generator sets. This adjusts for age and condition count only and is not a ranking of plan quality.

### Recommendations (planning scenarios, hypothetical annual values)

These are scenarios for human review on synthetic data, not forecasts or directives. Denied billed amounts are charges, not collectible savings, so they are converted to allowed-amount terms before sizing. Nothing blocks submissions or restricts clinical care; ED and care-management items need clinical review.

The Providers tab lists providers whose denial-rate interval sits above their specialty peers, with network status and the most common reason. It is a review list: many providers are tested at once and some flags can be chance.

The Denials tab also sizes the filing-deadline alert: for alert days 30 to 75 it shows the queue length and how much of the queue later passed 90 days. It looks back over submitted claims only, so it likely understates late filing.

The dashboard's Recommendations tab lists seven items: prior-authorization status review before submission, filing-deadline monitoring, out-of-network use review, plan access support for non-emergency ED use (moderate severity is not low acuity), outlier-provider billing review, voluntary care-management outreach, and routing high denial-risk claims to a coder. Each shows its assumption, a caveat and a dollar value that is hypothetical.

Every figure comes with the assumption that produced it (for example "60% of missing-PA denials are preventable"). Change them in `config.py`.

| | |
|---|---|
| ![Denials](docs/screenshots/denials.png) | ![Members](docs/screenshots/members.png) |
| ![Models](docs/screenshots/models.png) | ![Quality](docs/screenshots/quality.png) |

## The plan filter changes the data

The Plan selector recomputes every KPI and chart in the browser, and `?plan=HMO` deep-links to a plan. Same dashboard, same build:

| All plans | HMO only (`?plan=HMO`) |
|---|---|
| Paid $21.64M, PMPM $176, denial rate 7.3%, 133,047 claims | Paid $5.27M, PMPM $208, denial rate 6.6%, 28,302 claims |

![HMO view](docs/screenshots/overview-HMO.png)

A test checks that the per-plan slices add up to the total.

## Walkthrough: ten minutes, in order

1. `pip install -r requirements.txt`, then `make test` (about 30 seconds). The tests cover the generator, ETL rejects, models, validation, contracts, incremental loads, X12 and the dashboard totals.
2. `make run` builds everything: raw files, DuckDB, gates, models, `docs/index.html` and `reports/results.json`. The last lines print the headline numbers.
3. Open `docs/index.html` (or the live link). Start on Overview, then Denials, then Models. On Models, read the baseline next to each model and the subgroup table, which is a diagnostic and not proof of fairness.
4. `PYTHONPATH=src python -m claimsiq.contracts` checks the raw files against their contract. Edit a column name in `data/raw/claims.csv` and run it again to watch it fail.
5. `PYTHONPATH=src python -m claimsiq.incremental` loads the claims in monthly batches and compares the result with a full load. `PYTHONPATH=src python -m claimsiq.x12` writes and re-reads `docs/sample_837.txt`.
6. `python scripts/render_check.py` opens each dashboard tab in headless Chrome and checks it filled in (needs Chrome and network for the Plotly CDN). CI runs it. It shows the page renders, not that a chart is readable; look at the screenshots for that.

## Working demo vs production

This is a working, tested, reproducible demo. What it is not:

- **Static hosting only.** The dashboard is a static HTML file built by the pipeline and served from GitHub Pages (live link at the top). There is no scheduler, no auth, no hosted warehouse and no monitoring.
- **Batch only.** No streaming. The main pipeline regenerates and rebuilds everything in DuckDB each run; incremental loading exists only as a separate demo (`claimsiq.incremental`) and is not wired into the pipeline.
- **Synthetic inputs.** The main ingest reads CSV in one fixed schema. The X12 837 reader handles only a simplified synthetic subset (see the table above) and has not been tried against real payer files or FHIR feeds.
- **Models are not served.** They are trained and evaluated inside the pipeline; there is no registry, drift monitoring or retraining policy.
- **Browser-side filtering.** The dashboard embeds the results as JSON, which is fine for a demo and would not scale to real claim volumes.

## Design choices worth knowing

- **No target leakage.** Provider denial history is an out-of-fold encoding; the model is trained on earlier months and tested on later ones.
- **Defects are measured, not hoped for.** The generator records what it corrupted, and a test asserts the ETL rejects exactly that.
- **Deterministic.** Same seed gives identical results and dashboard data (tested).
- **Honest baselines** next to every model.

## Run it

```bash
pip install -r requirements.txt
PYTHONPATH=src python -m claimsiq.pipeline      # about 10 seconds, writes docs/index.html and reports/results.json
PYTHONPATH=src python -m pytest -q
```

Open `docs/index.html` in a browser (Plotly loads from a CDN). Options: `--members`, `--seed`, `--out`.

## Tech stack

Python 3.12, DuckDB (SQL ETL and marts), pandas, NumPy, scikit-learn (gradient boosting), Plotly.js, pytest, GitHub Actions.

## Limitations

- All data is synthetic. Model metrics describe the generator, not real-world performance, and the dollar estimates are scenarios, not forecasts.
- The PMPM series is noisy from big-ticket claims. The original residual-only 80% band held the next month in 5 of 10 rolling origins. The drawn band uses the larger of the in-sample spread and the one-month-ahead RMSE from those same origins. Its coverage on those origins is not an independent test.
- Provider outlier flags are screens for review, not findings of fault. The denial-rate screen marks which flags pass a Benjamini-Hochberg check across all screened providers; that check assumes independent claims and a fixed peer rate.

## Roadmap

Appeal workflow metrics, network adequacy. See `docs/` for the data dictionary, model card and the generated [product brief](docs/product_brief.md) (every number in it is rendered from the pipeline results).
