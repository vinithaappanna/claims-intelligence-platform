# Model card

**Denial model.** HistGradientBoosting classifier. Target: claim denied. Features: plan, age, network status, prior auth required/obtained, submit lag, billed amount (log), possible resubmission flag, out-of-fold provider denial rate. Trained on service months before 2026-07, tested on later claims. Reports ROC AUC, average precision, Brier score, calibration deciles, permutation importance, and a three-rule baseline.

**High-cost member model.** Label: member lands in the top 5% of paid dollars in the final 6 months. Features come from the earlier 14 months only. Held-out 30% of members. Compared with ranking by prior spend; the gain is small in this data and reported as such.

**PMPM forecast.** OLS on a linear trend and one annual harmonic, 80% band from residual spread, 3-month backtest plus a rolling-origin one-month-ahead check, both against a seasonal-naive baseline (same month last year). The two windows disagree on which is better, so neither is declared the winner.

**Validation.** 95% percentile bootstrap intervals (200 resamples, fixed seed) on denial AUC, and on the high-cost model's AUC and top-decile lift relative to ranking by prior spend, resampling the same rows for both. Subgroup diagnostic (plan, age band): actual rate, mean predicted, calibration gap and AUC per group. This is a check of error patterns, not a fairness test; small gaps do not show the model is fair, and the intervals do not cover generator or real-world shift.

**Intended use.** Portfolio demonstration on synthetic data. Not for clinical or coverage decisions. Performance does not transfer to real populations.
