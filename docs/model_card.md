# Model card

**Denial model.** HistGradientBoosting classifier. Target: claim denied. Features: plan, age, network status, prior auth required/obtained, submit lag, billed amount (log), possible resubmission flag, out-of-fold provider denial rate. Trained on service months before 2026-07, tested on later claims. Reports ROC AUC, average precision, Brier score, calibration deciles, permutation importance, and a three-rule baseline.

**High-cost member model.** Label: member lands in the top 5% of paid dollars in the final 6 months. Features come from the earlier 14 months only. Held-out 30% of members. Compared with ranking by prior spend; the gain is small in this data and reported as such.

**PMPM forecast.** OLS on a linear trend and one annual harmonic, 80% band from the larger of the in-sample residual spread and the one-month-ahead RMSE (the in-sample spread alone covered only half of the rolling origins; the widened band is calibrated on those same origins, so its coverage there is not a fresh test), 3-month backtest plus a rolling-origin one-month-ahead check, both against a seasonal-naive baseline (same month last year). The two windows disagree on which is better, so neither is declared the winner. Ten overlapping origins is a small check.

**Validation.** 95% percentile bootstrap intervals (200 resamples, fixed seed) on denial AUC, and on the high-cost model's AUC and top-decile lift relative to ranking by prior spend, resampling the same rows for both. Subgroup diagnostic (plan, age band): actual rate, mean predicted, calibration gap and AUC per group. This is a check of error patterns, not a fairness test; small gaps do not show the model is fair, and the intervals do not cover generator or real-world shift.

**Data cut-off.** 2026-12-31. Pending claims have no label and are left out of training and testing. Services submitted after the cut-off are absent, so the latest held-out months lack most late-filing denials (none for October 2026) and their metrics are not comparable with a fully run-out window.

**Intended use.** Portfolio demonstration on synthetic data. Not for clinical or coverage decisions. Performance does not transfer to real populations.

**Review-flag diagnostic.** `validation.review_flag_diagnostic` flags the overall top 10% of held-out claims by denial score (a hypothetical review budget) and reports, per plan and age band, the flag rate relative to the overall rate and precision among flagged claims. On this synthetic run the flag rate ratio ranges from 0.88 (HMO) to 1.11 (PPO) across plans and from 0.89 (0-17) to 1.07 (50-64) across age bands; the 0-17 group is flagged least often but has the highest precision (0.45). Groups differ in true denial rate, so a ratio away from 1.0 is not by itself evidence of bias, and a ratio near 1.0 does not show the model is fair. Results are stored in `reports/results.json` under `validation.review_flags`; the Models tab displays them.


**Input drift.** The Models tab compares training and held-out feature distributions with PSI. The tab shows the number of claims and share of missing values per window; numeric non-finite values count as missing. Missing values are a separate PSI bucket; a changed value after constant numeric training is measurable, and empty windows are unavailable rather than stable. The cutoffs are screening heuristics, not standards or evidence of model degradation. This is a one-time comparison on synthetic data, not production monitoring.

**Error by held-out month.** The Models tab shows AUC and Brier score for each held-out service month, next to the Brier score from guessing the training denial rate for every claim. These are point values without intervals on synthetic data. They do not show how the model would perform on real claims or after July to October 2026.

**Outreach list size.** The Members tab counts, for lists of 1%, 5%, 10% and 20% of held-out members, how many were in the high-cost group, for the model and for ranking by prior spend. At 10% and 20% the two are close (25 vs 25 and 36 vs 38 of 78 on this data). These are single counts without intervals and say nothing about whether outreach changes cost.

**Worklist reasons.** The Denials tab shows the value used by the model and the training reference for each one-at-a-time substitution, with the score change in percentage points. These comparisons describe the fitted model, not a cause or a proposed claim change. Substituted values need not describe a valid claim.

The worklist ranks the all-plan holdout by full denial score, breaking exact ties by claim ID. Displayed scores are rounded. The observed binary label is denied or not denied, not a payment status.

## Risk tiers

The Members tab sets the mean high-cost score of each risk tier beside the observed share with a 95% interval. On the default seed the bottom half is scored below its observed interval, so read the score as a ranking rather than a probability. One split only.
