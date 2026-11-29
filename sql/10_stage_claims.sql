-- Typed staging of the raw claims extract with one data-quality verdict per row.
-- Rules run in priority order; the first failing rule becomes dq_reason. Rows with
-- dq_reason IS NULL are clean and flow to fact_claim. The raw table is never modified.
CREATE OR REPLACE TABLE stg_claims AS
WITH typed AS (
    SELECT
        claim_id,
        NULLIF(TRIM(member_id), '')                         AS member_id,
        provider_id,
        TRY_CAST(service_date AS DATE)                      AS service_date,
        TRY_CAST(submit_date AS DATE)                       AS submit_date,
        TRY_CAST(adjudication_date AS DATE)                 AS adjudication_date,
        procedure_code, diagnosis_code, place_of_service,
        TRY_CAST(billed_amount AS DOUBLE)                   AS billed_amount,
        TRY_CAST(allowed_amount AS DOUBLE)                  AS allowed_amount,
        TRY_CAST(paid_amount AS DOUBLE)                     AS paid_amount,
        TRY_CAST(member_responsibility AS DOUBLE)           AS member_responsibility,
        TRY_CAST(in_network AS INTEGER)                     AS in_network,
        TRY_CAST(prior_auth_required AS INTEGER)            AS prior_auth_required,
        TRY_CAST(prior_auth_obtained AS INTEGER)            AS prior_auth_obtained,
        claim_status,
        NULLIF(denial_reason, '')                           AS denial_reason,
        ROW_NUMBER() OVER (PARTITION BY claim_id)           AS claim_id_occurrence
    FROM raw_claims
)
SELECT t.*,
    CASE
        WHEN t.claim_id_occurrence > 1                                   THEN 'duplicate_claim_id'
        WHEN t.member_id IS NULL                                         THEN 'missing_member'
        WHEN t.service_date IS NULL OR t.submit_date IS NULL               THEN 'unparseable_date'
        WHEN t.service_date > DATE '{as_of}'                             THEN 'future_service_date'
        WHEN t.billed_amount IS NULL OR t.billed_amount < 0                THEN 'negative_billed'
        WHEN t.paid_amount > t.allowed_amount + 0.01                       THEN 'paid_exceeds_allowed'
        WHEN pr.procedure_code IS NULL                                 THEN 'unknown_procedure'
        WHEN m.member_id IS NULL                                       THEN 'orphan_member'
        WHEN pv.provider_id IS NULL                                    THEN 'orphan_provider'
    END AS dq_reason
FROM typed t
LEFT JOIN dim_procedure pr ON pr.procedure_code = t.procedure_code
LEFT JOIN dim_member m ON m.member_id = t.member_id
LEFT JOIN dim_provider pv ON pv.provider_id = t.provider_id;
