import pandas as pd
import pytest

from claimsiq import x12


def claims(n=3):
    return pd.DataFrame([{"claim_id": f"C{i:07d}", "member_id": f"M{i:05d}", "provider_id": "P0001",
                          "service_date": "2025-03-0%d" % (i + 1), "submit_date": "2025-03-1%d" % i,
                          "procedure_code": "99213", "diagnosis_code": ["E11.9", "I10", "Z00.00"][i % 3],
                          "place_of_service": ["office", "hospital"][i % 2], "billed_amount": 100.5 + i}
                         for i in range(n)])


def test_round_trip_reproduces_every_field_including_dotted_and_undotted_diagnoses():
    out, text = x12.round_trip(claims(6))
    assert out["round_trip_identical"] and out["claims_parsed"] == 6 and not out["rejected"]
    assert "HI*ABK:E119~" in text and "HI*ABK:I10~" in text


def test_structural_faults_refuse_the_whole_file():
    text = x12.to_837(claims())
    for bad in (text.replace("SE*", "SE*9", 1),                      # wrong segment count
                text.replace("IEA*1*000000001", "IEA*1*000000002"),  # control mismatch
                text.split("ST*")[0],                                # truncated: no IEA
                text.replace("ST*837", "ST*835", 1)):
        with pytest.raises(x12.X12Error):
            x12.parse_837(bad)


def test_bad_claim_loop_is_rejected_and_counted_but_others_survive():
    text = x12.to_837(claims(3))
    text = text.replace("DTP*472*D8*20250302~", "DTP*472*D8*20251340~", 1)      # impossible date, claim 1
    parsed, rej = x12.parse_837(text)
    assert list(parsed.claim_id) == ["C0000000", "C0000002"]
    assert len(rej) == 1 and rej[0]["claim_id"] == "C0000001"


@pytest.mark.parametrize("old,new", [("CLM*C0000000*100.50", "CLM*C0000000*-5.00"),
                                      ("11:B:1", "99:B:1"),
                                      ("HC:99213", "XX:99213"),
                                      ("ABK:E119", "ABK:119E")])
def test_field_level_breaches_reject_only_that_claim(old, new):
    text = x12.to_837(claims(2))
    assert old in text
    parsed, rej = x12.parse_837(text.replace(old, new, 1))
    assert len(parsed) == 1 and len(rej) == 1


def test_amount_mismatch_between_clm_and_sv1_is_rejected():
    text = x12.to_837(claims(2)).replace("SV1*HC:99213*100.50", "SV1*HC:99213*100.51", 1)
    parsed, rej = x12.parse_837(text)
    assert len(parsed) == 1 and "SV102" in rej[0]["reason"]


def test_duplicate_segment_inside_a_loop_is_rejected():
    text = x12.to_837(claims(2)).replace("DTP*050*D8*20250310~", "DTP*050*D8*20250310~\nDTP*050*D8*20250311~", 1)
    # SE count is now wrong, so fix it to isolate the loop-level fault
    segs = text.split("~\n")
    st = next(i for i, s in enumerate(segs) if s.startswith("ST*"))
    se = next(i for i, s in enumerate(segs) if s.startswith("SE*"))
    segs[se] = f"SE*{se - st + 1}*0001"
    parsed, rej = x12.parse_837("~\n".join(segs))
    assert len(parsed) == 1 and "duplicate" in rej[0]["reason"]


def test_sample_claims_skips_corrupt_rows(tmp_path):
    good = {"claim_id": "C0000001", "member_id": "M1", "provider_id": "P1", "service_date": "2025-01-02",
            "submit_date": "2025-01-05", "procedure_code": "99213", "diagnosis_code": "I10",
            "place_of_service": "office", "billed_amount": "10.0"}
    rows = [good, dict(good, claim_id="C0000002", service_date="2025-13-45"), dict(good, claim_id="C0000003", billed_amount="x"),
            dict(good, claim_id="C0000004", member_id=""), dict(good, claim_id="C0000005", place_of_service="home")]
    pd.DataFrame(rows).to_csv(tmp_path / "claims.csv", index=False)
    assert list(x12.sample_claims(tmp_path).claim_id) == ["C0000001"]
