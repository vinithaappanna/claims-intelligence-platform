-- Member months: one row per member per enrolled month.
CREATE OR REPLACE TABLE member_months AS
SELECT m.member_id, m.plan, m.region, g.month
FROM dim_member m
JOIN (SELECT UNNEST(generate_series(DATE '{first_month}', DATE '{last_month}', INTERVAL 1 MONTH))::DATE AS month) g
  ON g.month BETWEEN m.enroll_start AND m.enroll_end;

CREATE OR REPLACE TABLE mart_monthly_plan AS
WITH mm AS (SELECT month, plan, COUNT(*) AS member_months FROM member_months GROUP BY 1, 2),
c AS (
    SELECT service_month AS month, plan,
           COUNT(*) AS claims, COUNT(is_denied) AS decided_claims, SUM(billed_amount) AS billed, SUM(allowed_amount) AS allowed, SUM(paid_amount) AS paid,
           SUM(is_denied) AS denied_claims, SUM(CASE WHEN is_denied = 1 THEN billed_amount ELSE 0 END) AS denied_billed,
           SUM(CASE WHEN category = 'emergency' THEN 1 ELSE 0 END) AS ed_visits,
           SUM(CASE WHEN category = 'inpatient' THEN 1 ELSE 0 END) AS admits
    FROM fact_claim GROUP BY 1, 2
)
SELECT mm.month, mm.plan, mm.member_months, COALESCE(c.claims, 0) AS claims, COALESCE(c.decided_claims, 0) AS decided_claims, COALESCE(c.billed, 0) AS billed,
       COALESCE(c.allowed, 0) AS allowed, COALESCE(c.paid, 0) AS paid, COALESCE(c.denied_claims, 0) AS denied_claims,
       COALESCE(c.denied_billed, 0) AS denied_billed, COALESCE(c.ed_visits, 0) AS ed_visits, COALESCE(c.admits, 0) AS admits,
       COALESCE(c.paid, 0) / mm.member_months AS pmpm,
       1000.0 * COALESCE(c.ed_visits, 0) * 12 / mm.member_months AS ed_per_1000,
       1000.0 * COALESCE(c.admits, 0) * 12 / mm.member_months AS admits_per_1000
FROM mm LEFT JOIN c USING (month, plan)
ORDER BY month, plan;

CREATE OR REPLACE TABLE mart_denials AS
SELECT service_month AS month, plan, denial_reason, COUNT(*) AS claims, SUM(billed_amount) AS billed
FROM fact_claim WHERE is_denied = 1 GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

CREATE OR REPLACE TABLE mart_provider AS
WITH p AS (
    SELECT f.provider_id, pv.specialty, pv.region, pv.in_network AS network_flag, COUNT(*) AS claims,
           SUM(f.billed_amount) AS billed, SUM(f.allowed_amount) AS allowed, SUM(f.paid_amount) AS paid,
           AVG(f.is_denied) AS denial_rate,
           SUM(f.billed_amount) FILTER (WHERE f.is_pending = 0) / NULLIF(SUM(f.allowed_amount), 0) AS billed_to_allowed,
           AVG(CASE WHEN f.procedure_code IN ('99214', '99285') THEN 1.0
                    WHEN f.procedure_code IN ('99213', '99283') THEN 0.0 END) AS high_severity_share,
           AVG(CASE WHEN f.submit_lag_days > 60 THEN 1.0 ELSE 0.0 END) AS late_submit_share
    FROM fact_claim f JOIN dim_provider pv USING (provider_id) GROUP BY 1, 2, 3, 4
    HAVING COUNT(*) >= 40
)
SELECT p.*,
    (billed_to_allowed - AVG(billed_to_allowed) OVER (PARTITION BY specialty))
        / NULLIF(STDDEV_SAMP(billed_to_allowed) OVER (PARTITION BY specialty), 0) AS billed_ratio_z,
    (denial_rate - AVG(denial_rate) OVER (PARTITION BY specialty))
        / NULLIF(STDDEV_SAMP(denial_rate) OVER (PARTITION BY specialty), 0) AS denial_z
FROM p;
