"""Synthetic X12 837P-style claim file: writer, strict parser and a round-trip check.

SCOPE, stated plainly: this is a simplified subset of the professional claim layout, built to show how
an EDI feed maps to the raw claims table. It is NOT validated against the full 837P implementation
guide, has no payer-specific rules, no real identifiers and no trading-partner envelope logic. IDs,
names and amounts are synthetic. Only the fields an 837 carries are mapped (claim id, member,
provider, service and received dates, procedure, diagnosis, place of service, billed amount).
Paid, allowed and denial fields come from adjudication (an 835 remittance), not the 837, so the
parser does not produce them.

Parser behaviour: structural faults (missing ISA/IEA, wrong SE segment count, mismatched control
numbers) raise X12Error and the whole file is refused. A claim loop with a bad field (unparseable
date, non-numeric amount, missing segment) is skipped and counted in `rejected`, with the reason.
Run: `PYTHONPATH=src python -m claimsiq.x12` (exit 1 if the round trip does not reproduce the input).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import DOCS_DIR, RAW_DIR, REPORTS_DIR

FIELDS = ["claim_id", "member_id", "provider_id", "service_date", "submit_date", "procedure_code",
          "diagnosis_code", "place_of_service", "billed_amount"]
POS_CODE = {"office": "11", "hospital": "21"}
POS_NAME = {v: k for k, v in POS_CODE.items()}
SEG, ELEM, SUB = "~", "*", ":"


class X12Error(ValueError):
    """The file is structurally unusable."""


def _d8(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%Y%m%d")


def _from_d8(s: str) -> str:
    return datetime.strptime(s, "%Y%m%d").strftime("%Y-%m-%d")


def _money(x) -> str:
    return f"{float(x):.2f}"


def to_837(claims: pd.DataFrame, control: int = 1) -> str:
    """Render claims (columns FIELDS) as one interchange, one claim loop each."""
    ctl = f"{control:09d}"
    segs = [f"ISA*00*          *00*          *ZZ*SYNTHSUBMITTER *ZZ*SYNTHPAYER     *261204*1200*^*00501*{ctl}*0*T*:",
            f"GS*HC*SYNTHSUBMITTER*SYNTHPAYER*20261204*1200*{control}*X*005010X222A1",
            f"ST*837*{control:04d}*005010X222A1", f"BHT*0019*00*{control:04d}*20261204*1200*CH"]
    for r in claims[FIELDS].itertuples(index=False):
        c = dict(zip(FIELDS, r))
        segs += [f"NM1*IL*1*SYNTHETIC*MEMBER****MI*{c['member_id']}",
                 f"CLM*{c['claim_id']}*{_money(c['billed_amount'])}***{POS_CODE[c['place_of_service']]}:B:1*Y*A*Y*Y",
                 f"DTP*472*D8*{_d8(c['service_date'])}", f"DTP*050*D8*{_d8(c['submit_date'])}",
                 f"HI*ABK:{c['diagnosis_code'].replace('.', '')}",
                 f"NM1*82*2*SYNTHETIC PROVIDER*****XX*{c['provider_id']}",
                 f"SV1*HC:{c['procedure_code']}*{_money(c['billed_amount'])}*UN*1"]
    n_in_st = len(segs) - 2 + 1          # ST..SE inclusive, SE counted
    segs += [f"SE*{n_in_st}*{control:04d}", f"GE*1*{control}", f"IEA*1*{ctl}"]
    return "".join(s + SEG + "\n" for s in segs)


def _segments(text: str) -> list[list[str]]:
    segs = [s.strip() for s in text.split(SEG) if s.strip()]
    return [s.split(ELEM) for s in segs]


def parse_837(text: str) -> tuple[pd.DataFrame, list[dict]]:
    """Return (claims, rejected). Raises X12Error on structural faults."""
    segs = _segments(text)
    ids = [s[0] for s in segs]
    if not ids or ids[0] != "ISA" or ids[-1] != "IEA":
        raise X12Error("interchange must start with ISA and end with IEA")
    if ids.count("ST") != 1 or ids.count("SE") != 1:
        raise X12Error("exactly one ST/SE transaction set is expected")
    st, se = ids.index("ST"), ids.index("SE")
    if segs[st][1] != "837":
        raise X12Error(f"transaction set {segs[st][1]!r} is not 837")
    if int(segs[se][1]) != se - st + 1:
        raise X12Error(f"SE01 says {segs[se][1]} segments but ST..SE holds {se - st + 1}")
    if segs[st][2] != segs[se][2]:
        raise X12Error("ST02 and SE02 control numbers differ")
    if segs[0][13] != segs[-1][2]:
        raise X12Error("ISA13 and IEA02 control numbers differ")
    rows, rejected, cur = [], [], None
    body = segs[st + 1:se]
    starts = [i for i, s in enumerate(body) if s[0] == "NM1" and s[1] == "IL"]
    for a, b in zip(starts, starts[1:] + [len(body)]):
        loop = body[a:b]
        try:
            rows.append(_claim(loop))
        except (ValueError, KeyError, IndexError) as e:
            clm = next((s[1] for s in loop if s[0] == "CLM"), "?")
            rejected.append({"claim_id": clm, "reason": f"{type(e).__name__}: {e}"})
    return pd.DataFrame(rows, columns=FIELDS), rejected


def _claim(loop: list[list[str]]) -> dict:
    by = {}
    for s in loop:
        key = (s[0], s[1]) if s[0] in ("NM1", "DTP") else (s[0],)
        if key in by:
            raise ValueError(f"duplicate {'*'.join(key)} segment")
        by[key] = s
    clm, sv1 = by[("CLM",)], by[("SV1",)]
    billed = float(clm[2])
    if billed < 0 or clm[2] != sv1[2]:
        raise ValueError("CLM02 must be a non-negative amount equal to SV102")
    pos = clm[5].split(SUB)[0]
    if pos not in POS_NAME:
        raise ValueError(f"unsupported place of service {pos!r}")
    dx = by[("HI",)][1].split(SUB)[1]
    if not re.fullmatch(r"[A-Z]\d{2}[A-Z0-9]{0,4}", dx):
        raise ValueError(f"diagnosis {dx!r} is not an ICD-10-shaped code")
    dx = dx if len(dx) <= 3 else dx[:3] + "." + dx[3:]
    proc = sv1[1].split(SUB)
    if proc[0] != "HC" or not re.fullmatch(r"[0-9A-Z]{5}", proc[1]):
        raise ValueError("SV101 must be HC:<5-character procedure code>")
    d = {"claim_id": clm[1], "member_id": by[("NM1", "IL")][9], "provider_id": by[("NM1", "82")][9],
         "service_date": _from_d8(by[("DTP", "472")][3]), "submit_date": _from_d8(by[("DTP", "050")][3]),
         "procedure_code": proc[1], "diagnosis_code": dx, "place_of_service": POS_NAME[pos],
         "billed_amount": billed}
    if not d["claim_id"] or not d["member_id"] or not d["provider_id"]:
        raise ValueError("claim, member and provider ids are required")
    return d


def sample_claims(raw_dir: Path = RAW_DIR, n: int = 200) -> pd.DataFrame:
    """First n clean-looking claims by id from the raw extract (rows that fail basic shape checks are skipped)."""
    df = pd.read_csv(raw_dir / "claims.csv", dtype=str).sort_values("claim_id", kind="mergesort")
    ok = df[FIELDS].notna().all(axis=1)
    for c in ("service_date", "submit_date"):
        ok &= df[c].str.fullmatch(r"\d{4}-\d{2}-\d{2}", na=False)
    ok &= pd.to_numeric(df["billed_amount"], errors="coerce").ge(0)
    ok &= df["place_of_service"].isin(POS_CODE) & df["diagnosis_code"].str.fullmatch(r"[A-Z]\d{2}(\.[A-Z0-9]{1,4})?", na=False)
    ok &= df["procedure_code"].str.fullmatch(r"[0-9A-Z]{5}", na=False)
    for c in ("service_date", "submit_date"):
        ok &= pd.to_datetime(df[c], errors="coerce", format="%Y-%m-%d").notna()
    out = df[ok].head(n)[FIELDS].reset_index(drop=True)
    out["billed_amount"] = out["billed_amount"].astype(float)
    return out


def round_trip(claims: pd.DataFrame) -> dict:
    text = to_837(claims)
    parsed, rejected = parse_837(text)
    same = (not rejected and len(parsed) == len(claims)
            and parsed.astype(str).reset_index(drop=True).equals(claims[FIELDS].astype(str).reset_index(drop=True)))
    return {"claims_in": len(claims), "claims_parsed": len(parsed), "rejected": rejected,
            "round_trip_identical": bool(same), "segments": text.count(SEG),
            "scope": "Simplified synthetic 837P-style subset; not validated against the implementation guide. "
                     "A round trip proves the writer and parser agree with each other, not that real payer files would parse."}, text


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    claims = sample_claims(Path(argv[0]) if argv else RAW_DIR)
    out, text = round_trip(claims)
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / "x12_roundtrip.json").write_text(json.dumps(out, indent=1))
    (DOCS_DIR / "sample_837.txt").write_text(text)
    print(json.dumps({k: v for k, v in out.items() if k != "scope"}, indent=1))
    return 0 if out["round_trip_identical"] and out["claims_parsed"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
