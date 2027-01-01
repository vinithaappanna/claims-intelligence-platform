-- Clean claims joined to dimensions: the single analytical fact table.
CREATE OR REPLACE TABLE fact_claim AS
SELECT
    s.claim_id, s.member_id, s.provider_id, s.service_date,
    DATE_TRUNC('month', s.service_date)::DATE                  AS service_month,
    s.submit_date, s.adjudication_date,
    DATE_DIFF('day', s.service_date, s.submit_date)             AS submit_lag_days,
    s.procedure_code, pr.description AS procedure_desc, pr.category, pr.specialty AS proc_specialty,
    s.place_of_service, s.billed_amount, s.allowed_amount, s.paid_amount, s.member_responsibility,
    s.in_network, s.prior_auth_required, s.prior_auth_obtained,
    -- pending claims have no outcome yet: NULL keeps them out of every denial rate
    CASE WHEN s.claim_status <> 'pending' THEN (s.claim_status = 'denied')::INTEGER END AS is_denied,
    (s.claim_status = 'pending')::INTEGER                      AS is_pending,
    s.denial_reason,
    m.plan, m.region, m.age, m.sex, m.condition_count,
    pv.specialty AS provider_specialty
FROM stg_claims s
JOIN dim_procedure pr USING (procedure_code)
JOIN dim_member m USING (member_id)
JOIN dim_provider pv USING (provider_id)
WHERE s.dq_reason IS NULL;

CREATE OR REPLACE TABLE dq_rejects AS
SELECT claim_id, member_id, provider_id, service_date, billed_amount, paid_amount, dq_reason
FROM stg_claims WHERE dq_reason IS NOT NULL;
