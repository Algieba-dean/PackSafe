"""Post-generation Claim Checker & Numeric Verifier for PackSafe Agent outputs.

Re-verifies cited RuleTier nodes (verified status & effective_date) against the
Relate .rl store and cross-checks all numeric limits (e.g. 100ml, 160Wh) in the
agent's response text against the deterministic graph compliance report.
"""

from __future__ import annotations

import re
from typing import Any

import relate

_FIXED_RULE_PREFIXES = {"rule", "iata", "bloc", "caac", "tsa", "faa", "easa", "icao"}
_ISO_COUNTRY_CODES = {
    "ad", "ae", "af", "ag", "ai", "al", "am", "ao", "aq", "ar", "as", "at", "au", "aw", "ax", "az",
    "ba", "bb", "bd", "be", "bf", "bg", "bh", "bi", "bj", "bl", "bm", "bn", "bo", "bq", "br", "bs",
    "bt", "bv", "bw", "by", "bz", "ca", "cc", "cd", "cf", "cg", "ch", "ci", "ck", "cl", "cm", "cn",
    "co", "cr", "cu", "cv", "cw", "cx", "cy", "cz", "de", "dj", "dk", "dm", "do", "dz", "ec", "ee",
    "eg", "eh", "er", "es", "et", "eu", "fi", "fj", "fk", "fm", "fo", "fr", "ga", "gb", "gd", "ge",
    "gf", "gg", "gh", "gi", "gl", "gm", "gn", "gp", "gq", "gr", "gs", "gt", "gu", "gw", "gy", "hk",
    "hm", "hn", "hr", "ht", "hu", "id", "ie", "il", "im", "in", "io", "iq", "ir", "is", "it", "je",
    "jm", "jo", "jp", "ke", "kg", "kh", "ki", "km", "kn", "kp", "kr", "kw", "ky", "kz", "la", "lb",
    "lc", "li", "lk", "lr", "ls", "lt", "lu", "lv", "ly", "ma", "mc", "md", "me", "mf", "mg", "mh",
    "mk", "ml", "mm", "mn", "mo", "mp", "mq", "mr", "ms", "mt", "mu", "mv", "mw", "mx", "my", "mz",
    "na", "nc", "ne", "nf", "ng", "ni", "nl", "no", "np", "nr", "nu", "nz", "om", "pa", "pe", "pf",
    "pg", "ph", "pk", "pl", "pm", "pn", "pr", "ps", "pt", "pw", "py", "qa", "re", "ro", "rs", "ru",
    "rw", "sa", "sb", "sc", "sd", "se", "sg", "sh", "si", "sj", "sk", "sl", "sm", "sn", "so", "sr",
    "ss", "st", "sv", "sx", "sy", "sz", "tc", "td", "tf", "tg", "th", "tj", "tk", "tl", "tm", "tn",
    "to", "tr", "tt", "tv", "tw", "tz", "ua", "ug", "uk", "um", "us", "uy", "uz", "va", "vc", "ve",
    "vg", "vi", "vn", "vu", "wf", "ws", "ye", "yt", "za", "zm", "zw",
}
_RULE_TOKEN_RE = re.compile(r"\b([a-zA-Z0-9]{2,6}_[a-zA-Z0-9_]+)\b")


def _extract_cited_rule_ids(conn: relate.Connection, response_text: str) -> set[str]:
    """Extract cited RuleTier IDs using fixed prefixes + all Jurisdiction codes in Relate."""
    jurisdiction_prefixes: set[str] = set(_ISO_COUNTRY_CODES)
    try:
        rows = conn.execute(
            "MATCH (j:Jurisdiction) WHERE j:Country OR j:Airline OR j:Bloc OR j:RegBody "
            "RETURN DISTINCT toLower(j.code) AS code"
        )
        for r in rows:
            code = r.get("code")
            if code:
                jurisdiction_prefixes.add(str(code))
    except Exception:
        pass

    cited: set[str] = set()
    for tok in _RULE_TOKEN_RE.findall(response_text):
        low = tok.lower()
        prefix = low.split("_", 1)[0]
        if prefix in _FIXED_RULE_PREFIXES:
            cited.add(tok)
        elif prefix in jurisdiction_prefixes and tok.count("_") >= 2:
            cited.add(tok)
    return cited
_NUMERIC_LIMIT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(ml|wh)\b", re.IGNORECASE)
_CHECKPOINT_ID_RE = re.compile(r"\b(cp:(?:leg\d+|catalog):[A-Za-z0-9_:-]+)\b")
_HARD_BAN_RE = re.compile(
    r"\b(strictly\s+banned|strictly\s+prohibited|prohibited|forbidden|illegal|banned)\b",
    re.IGNORECASE,
)


def _contains_airport_token(text_upper: str, airport_code: str) -> bool:
    """Match 3-letter IATA airport code only on whole-word boundaries (blocks 'SIN' inside 'single'/'since')."""
    ap = str(airport_code or "").strip().upper()
    if not ap:
        return False
    return bool(re.search(rf"\b{re.escape(ap)}\b", text_upper))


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
    cited_decision_ids: list[str] | None = None,
    cited_checkpoint_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Verify structured decision/checkpoint IDs, rule citations, verified status, effective_date, and numeric limits."""
    cited_set = _extract_cited_rule_ids(conn, response_text)
    report_decisions = compliance_report.get("decisions", []) if compliance_report is not None else []
    for dec in report_decisions:
        rid = dec.get("rule_id")
        if rid and rid in response_text:
            cited_set.add(str(rid))
    cited_rule_ids = sorted(cited_set)
    issues: list[dict[str, Any]] = []
    verified_rules: list[dict[str, Any]] = []

    report_rule_ids = {str(d["rule_id"]) for d in report_decisions if d.get("rule_id")}
    report_decision_ids = {str(d["decision_id"]) for d in report_decisions if d.get("decision_id")}
    report_checkpoint_ids = {str(d["checkpoint_id"]) for d in report_decisions if d.get("checkpoint_id")}
    for u in (compliance_report or {}).get("unresolved_items", []):
        if u.get("decision_id"):
            report_decision_ids.add(str(u["decision_id"]))
        if u.get("checkpoint_id"):
            report_checkpoint_ids.add(str(u["checkpoint_id"]))

    extracted_cp_ids = set(_CHECKPOINT_ID_RE.findall(response_text))
    all_cited_cp_ids = sorted(extracted_cp_ids | set(cited_checkpoint_ids or []))
    all_cited_dec_ids = sorted(set(cited_decision_ids or []))

    for cid in all_cited_cp_ids:
        if cid not in report_checkpoint_ids:
            issues.append(
                {
                    "type": "unknown_checkpoint_id",
                    "checkpoint_id": cid,
                    "message": f"Cited checkpoint_id '{cid}' is not present in this compliance report.",
                }
            )
    for did in all_cited_dec_ids:
        if did not in report_decision_ids:
            issues.append(
                {
                    "type": "unknown_decision_id",
                    "decision_id": did,
                    "message": f"Cited decision_id '{did}' is not present in this compliance report.",
                }
            )

    pending_vop_decisions = [d for d in report_decisions if d.get("action") == "VERIFY_OFFICIAL_PORTAL"]
    has_pending_verification = len(pending_vop_decisions) > 0
    all_clear_re = re.compile(
        r"\b(everything is allowed|all items are allowed|all clear|fully compliant|no restrictions apply|completely allowed)\b",
        re.IGNORECASE,
    )

    if cited_rule_ids:
        rows = list(
            conn.execute(
                "MATCH (r:RuleTier) WHERE r.id IN $ids "
                "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence) "
                "RETURN r.id AS rule_id, r.verified AS verified, r.action AS action, "
                "r.enforces_scope AS enforces_scope, ev.id AS evidence_id, "
                "ev.effective_date AS effective_date, ev.provenance_tier AS provenance_tier",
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
                if compliance_report is not None and rid not in report_rule_ids:
                    issues.append(
                        {
                            "type": "out_of_scope_rule_citation",
                            "rule_id": rid,
                            "message": (
                                f"Cited rule_id '{rid}' was not matched for this itinerary's "
                                "checkpoints, scope, or trip_date."
                            ),
                        }
                    )
                if info.get("provenance_tier") not in ("primary_excerpt", "verified_exception") or not info.get("evidence_id"):
                    if _HARD_BAN_RE.search(response_text) or info.get("provenance_tier") == "baseline_template":
                        issues.append(
                            {
                                "type": "template_cited_as_binding",
                                "rule_id": rid,
                                "message": f"Rule '{rid}' lacks authoritative primary_excerpt/verified_exception evidence and cannot be cited as a binding ruling.",
                            }
                        )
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

    if has_pending_verification:
        if all_clear_re.search(response_text):
            issues.append(
                {
                    "type": "contradictory_all_clear_with_pending_verification",
                    "message": "Response claims everything is allowed/clear even though checkpoints require VERIFY_OFFICIAL_PORTAL.",
                }
            )
        if not any(
            kw in response_text.lower() for kw in ("verify", "verification", "portal", "unverified", "official")
        ):
            issues.append(
                {
                    "type": "missing_verification_warning",
                    "message": "Compliance report requires official portal verification, but response omits verification warning.",
                }
            )
        else:
            resp_upper = response_text.upper()
            resp_lower = response_text.lower()
            vop_airports = {str(d["airport"]).upper() for d in pending_vop_decisions if d.get("airport")}
            missing_airports = sorted(ap for ap in vop_airports if not _contains_airport_token(resp_upper, ap))
            if missing_airports:
                issues.append(
                    {
                        "type": "missing_verification_checkpoint",
                        "airports": missing_airports,
                        "message": f"Response omits pending verification checkpoint airport(s) as whole tokens: {', '.join(missing_airports)}.",
                    }
                )
            # Check same-airport multi-scope distinction (e.g. SIN security_airside vs SIN customs_landside)
            scopes_by_airport: dict[str, set[str]] = {}
            cps_by_airport: dict[str, set[str]] = {}
            for d in pending_vop_decisions:
                ap = str(d.get("airport") or "").upper()
                sc = str(d.get("enforces_scope") or "")
                cp_id = str(d.get("checkpoint_id") or "")
                if ap and sc:
                    scopes_by_airport.setdefault(ap, set()).add(sc)
                if ap and cp_id:
                    cps_by_airport.setdefault(ap, set()).add(cp_id)
            for ap, cp_ids in sorted(cps_by_airport.items()):
                if len(cp_ids) > 1:
                    cited_cps_for_ap = {c for c in all_cited_cp_ids if c in cp_ids}
                    if len(cited_cps_for_ap) < len(cp_ids):
                        ap_decs = [d for d in pending_vop_decisions if str(d.get("airport") or "").upper() == ap]
                        unaddressed = []
                        multi_scope = len(scopes_by_airport.get(ap, set())) > 1
                        for d in ap_decs:
                            cid = str(d.get("checkpoint_id") or "")
                            if cid in cited_cps_for_ap:
                                continue
                            cp_type = str(d.get("checkpoint_type") or "")
                            has_type_kw = (
                                ("origin" in cp_type and "origin" in resp_lower)
                                or ("transit" in cp_type and "transit" in resp_lower)
                                or ("destination" in cp_type and "destination" in resp_lower)
                                or (multi_scope and "security" in cp_type and ("security" in resp_lower or "airside" in resp_lower))
                                or (multi_scope and "customs" in cp_type and ("customs" in resp_lower or "landside" in resp_lower))
                            )
                            if not has_type_kw:
                                unaddressed.append(cid or cp_type)
                        if unaddressed:
                            issues.append(
                                {
                                    "type": "missing_verification_scope_distinction",
                                    "airport": ap,
                                    "scopes": sorted(scopes_by_airport.get(ap, set())),
                                    "checkpoint_ids": sorted(cp_ids),
                                    "unaddressed_checkpoints": unaddressed,
                                    "message": (
                                        f"Airport {ap} has {len(cp_ids)} distinct pending verification checkpoints "
                                        f"({', '.join(sorted(cp_ids))}); response must distinguish each checkpoint or cite all checkpoint_ids."
                                    ),
                                }
                            )
            # If caller explicitly provided structured checkpoint_ids, ensure every pending VOP checkpoint is covered
            if all_cited_cp_ids:
                pending_cp_ids = {str(d["checkpoint_id"]) for d in pending_vop_decisions if d.get("checkpoint_id")}
                uncovered_cps = sorted(pending_cp_ids - set(all_cited_cp_ids))
                if uncovered_cps:
                    issues.append(
                        {
                            "type": "missing_verification_checkpoint_id",
                            "checkpoint_ids": uncovered_cps,
                            "message": f"Structured checkpoint_id citation omits pending verification(s): {', '.join(uncovered_cps)}.",
                        }
                    )

    # Also check any unverified advisories in compliance_report if response claims a hard ban
    # when overall_action is allow or report has no decisions
    overall_act = (compliance_report or {}).get("overall_action")
    if (overall_act == "allow" or not report_decisions) and _HARD_BAN_RE.search(response_text):
        issues.append(
            {
                "type": "verdict_mismatch",
                "message": "Response uses hard-ban language even though graph compliance report has no ban verdict.",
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
        "cited_checkpoint_ids": all_cited_cp_ids,
        "cited_decision_ids": all_cited_dec_ids,
        "verified_rules": verified_rules,
        "claimed_numbers": [tok for _, _, tok in claimed_nums],
        "issues": issues,
    }
