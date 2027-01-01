# Data dictionary

All data is synthetic. No real person, provider or payer is represented.

| Table | Grain | Key columns |
|---|---|---|
| `raw_claims` | one raw submitted row, all text | as received, including defects |
| `dq_rejects` | one rejected raw row | claim id and reject rule |
| `fact_claim` | one clean claim line | `claim_id`, `member_id`, `provider_id`, `service_date`, `procedure_code`, `billed_amount`, `allowed_amount`, `paid_amount`, `is_denied` (empty while pending), `is_pending`, `denial_reason`, `in_network`, `prior_auth_required`, `prior_auth_obtained`, `submit_lag_days` |
| `dim_member` | member | `plan`, `age`, `sex`, `condition_count` |
| `dim_provider` | provider | `specialty`, `region`, `in_network` |
| `member_months` | member x month | enrollment |
| `mart_monthly_plan` | month x plan | `paid`, `member_months` (PMPM) |
| `mart_denials` | plan x reason | `claims`, `billed` |
| `mart_provider` | provider | `billed_to_allowed`, `denial_rate`, z-scores vs specialty peers |

Reject rules: negative_billed, missing_member, future_service_date, paid_exceeds_allowed, duplicate_claim_id, unknown_procedure.
