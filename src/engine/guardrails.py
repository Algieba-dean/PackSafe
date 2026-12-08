"""Post-generation Claim Checker & Numeric Verifier for PackSafe Agent outputs.

Re-verifies cited RuleTier nodes (verified status & effective_date) against the
Relate .rl store and cross-checks all numeric limits (e.g. 100ml, 160Wh) in the
agent's response text against the deterministic graph compliance report.
"""

from __future__ import annotations

import re
from typing import Any

import relate

_RULE_ID_RE = re.compile(
    r"\b((?:rule_|iata_|bloc_|sg_|uk_|eu_|jp_|us_|ca_|au_|ae_|qa_|kr_|th_|ch_|cn_|sq_|caac_|lh_|ua_|nh_|ba_|ek_|af_|dl_|aa_|fr_|de_|nz_|hk_|my_|vn_)[a-zA-Z0-9_]+)\b"
)
_NUMERIC_LIMIT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(ml|wh)\b", re.IGNORECASE)
_HARD_BAN_RE = re.compile(
    r"\b(strictly\s+banned|strictly\s+prohibited|prohibited|forbidden|illegal|banned)\b",
    re.IGNORECASE,
)


def _collect_allowed_numbers(compliance_report: dict[str, Any]) -> set[tuple[float, str]]:
    """Collect all (value, unit_lower) pairs present in the graph compliance report."""
    allowed: set[tuple[float, str]] = set()
    for dec in compliance_report.get("decisions", []):
        uv = dec.get("unit_value")
        cat = str(dec.get("reg_category", ""))
        if uv is not None:
            unit = "wh" if cat == "lithium_battery" else ("ml" if cat == "liquid_aerosol_gel" else "")
            if unit:
                allowed.add((float(uv), unit))
        for field in ("notes", "evidence_quote"):
            txt = dec.get(field) or ""
            for val_s, unit_s in _NUMERIC_LIMIT_RE.findall(str(txt)):
                allowed.add((float(val_s), unit_s.lower()))
        for ev in dec.get("evidence", []) or []:
            for val_s, unit_s in _NUMERIC_LIMIT_RE.findall(str(ev.get("quote") or "")):
                allowed.add((float(val_s), unit_s.lower()))

    for adv in compliance_report.get("advisories", []):
        for field in ("notes", "evidence_quote"):
            txt = adv.get(field) or ""
            for val_s, unit_s in _NUMERIC_LIMIT_RE.findall(str(txt)):
                allowed.add((float(val_s), unit_s.lower()))

    for agg in compliance_report.get("aggregation_violations", []):
        mv = agg.get("max_agg_val")
        tv = agg.get("total_val")
        cat = str(agg.get("reg_category", ""))
        unit = "wh" if cat == "lithium_battery" else ("ml" if cat == "liquid_aerosol_gel" else "")
        if unit:
            if mv is not None:
                allowed.add((float(mv), unit))
            if tv is not None:
                allowed.add((float(tv), unit))
        for val_s, unit_s in _NUMERIC_LIMIT_RE.findall(str(agg.get("notes") or "")):
            allowed.add((float(val_s), unit_s.lower()))

    return allowed


def verify_agent_claims(
    conn: relate.Connection,
    response_text: str,
    compliance_report: dict[str, Any],
    *,
    trip_date: str | None = None,
) -> dict[str, Any]:
    """Verify rule citations, verified status, effective_date, and numeric limits in response_text."""
    cited_set = set(_RULE_ID_RE.findall(response_text))
    for dec in compliance_report.get("decisions", []):
        rid = dec.get("rule_id")
        if rid and rid in response_text:
            cited_set.add(str(rid))
    cited_rule_ids = sorted(cited_set)
    issues: list[dict[str, Any]] = []
    verified_rules: list[dict[str, Any]] = []

    if cited_rule_ids:
        rows = list(
            conn.execute(
                "MATCH (r:RuleTier) WHERE r.id IN $ids "
                "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence) "
                "RETURN r.id AS rule_id, r.verified AS verified, r.action AS action, "
                "ev.effective_date AS effective_date",
                {"ids": cited_rule_ids},
            )
        )
        by_id = {str(r["rule_id"]): dict(r) for r in rows}
        for rid in cited_rule_ids:
            info = by_id.get(rid)
            if info is None:
                issues.append(
                    {
                        "type": "unknown_rule_id",
                        "rule_id": rid,
                        "message": f"Cited rule_id '{rid}' does not exist in Relate store.",
                    }
                )
            else:
                verified_rules.append(info)
                if not info.get("verified") and _HARD_BAN_RE.search(response_text):
                    issues.append(
                        {
                            "type": "unverified_rule_as_hard_ban",
                            "rule_id": rid,
                            "message": f"Unverified rule '{rid}' (verified=false) must not be stated as a hard ban.",
                        }
                    )
                eff_date = info.get("effective_date")
                if trip_date and eff_date and str(eff_date)[:10] > str(trip_date)[:10]:
                    issues.append(
                        {
                            "type": "future_effective_date",
                            "rule_id": rid,
                            "effective_date": str(eff_date)[:10],
                            "trip_date": str(trip_date)[:10],
                            "message": f"Cited rule '{rid}' is not effective until {str(eff_date)[:10]} (trip_date={str(trip_date)[:10]}).",
                        }
                    )

    # Also check any unverified advisories in compliance_report if response claims a hard ban
    # when overall_action is allow
    if compliance_report.get("overall_action") == "allow" and _HARD_BAN_RE.search(response_text):
        issues.append(
            {
                "type": "verdict_mismatch",
                "message": "Response uses hard-ban language even though graph overall_action is 'allow'.",
            }
        )

    # Numeric limit verification
    allowed_nums = _collect_allowed_numbers(compliance_report)
    claimed_nums = [
        (float(val_s), unit_s.lower(), f"{val_s}{unit_s}")
        for val_s, unit_s in _NUMERIC_LIMIT_RE.findall(response_text)
    ]
    for val_f, unit_l, raw_tok in claimed_nums:
        if (val_f, unit_l) not in allowed_nums:
            issues.append(
                {
                    "type": "numeric_mismatch",
                    "token": raw_tok,
                    "message": f"Numeric limit '{raw_tok}' was not returned by the graph compliance report.",
                }
            )

    return {
        "passed": len(issues) == 0,
        "cited_rule_ids": cited_rule_ids,
        "verified_rules": verified_rules,
        "claimed_numbers": [tok for _, _, tok in claimed_nums],
        "issues": issues,
    }
