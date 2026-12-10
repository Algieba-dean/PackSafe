"""Standalone independent pure-Python compliance oracle for PackSafe.

Loads raw JSON rules (data/rules/*.json) and items (data/items_catalog.json)
directly into Python dicts without Cypher or Relate DB, and independently
computes a subset of decisions to cross-check the graph engine. It does not
implement all fact predicates, conflicting-rule handling or packing constraints;
agreement on its tested scenarios is not comprehensive semantic parity.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ACTION_SEVERITY = {
    "allow": 1,
    "documentation_required": 2,
    "airline_approval": 3,
    "pre_approval_required": 4,
    "VERIFY_OFFICIAL_PORTAL": 5,
    "ban": 6,
}

_AIRSIDE_ONLY_CATEGORIES = frozenset({"lithium_battery", "li_battery", "liquid_aerosol_gel", "liquid_aerosol", "liquid"})
_CUSTOMS_ONLY_CATEGORIES = frozenset({"controlled_medication", "controlled_med"})


class PurePythonOracle:
    """Independent pure-Python reference oracle (no Cypher, no Relate)."""

    def __init__(
        self,
        rules_dir: str | Path = "data/rules",
        catalog_path: str | Path = "data/items_catalog.json",
    ) -> None:
        rdir = Path(rules_dir)
        topo = json.loads((rdir / "topology.json").read_text(encoding="utf-8"))
        self.airline_baseline: dict[str, str] = {
            al["code"]: al["baseline"] for al in topo.get("airlines", [])
        }
        self.airport_country: dict[str, str] = {
            ap["code"]: ap["country_code"] for ap in topo.get("airports", [])
        }
        self.country_bloc: dict[str, str] = {
            ct["code"]: ct["bloc_code"]
            for ct in topo.get("countries", [])
            if ct.get("bloc_code")
        }

        self.rules: list[dict[str, Any]] = []
        for p in sorted(rdir.glob("*.json")):
            if p.name == "topology.json":
                continue
            data = json.loads(p.read_text(encoding="utf-8"))
            self.rules.extend(data.get("rules", []))

        cat = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
        self.items: dict[str, dict[str, Any]] = {
            it["id"]: it for it in cat.get("items", [])
        }

    def _aviation_chain(self, airline: str) -> list[tuple[str, str, int]]:
        chain = [("Airline", airline, 0)]
        base = self.airline_baseline.get(airline)
        if base:
            chain.append(("RegBody", base, 1))
        return chain

    def _geography_chain(self, airport: str) -> list[tuple[str, str, int]]:
        chain = [("Airport", airport, 0)]
        ct = self.airport_country.get(airport)
        if ct:
            chain.append(("Country", ct, 1))
            bloc = self.country_bloc.get(ct)
            if bloc:
                chain.append(("Bloc", bloc, 2))
        return chain

    @staticmethod
    def _rule_matches(
        rule: dict[str, Any],
        enforces_scopes: list[str],
        placement: str,
        val: float | None,
        battery_state: str | None = None,
        is_power_bank: bool = False,
    ) -> bool:
        if rule["scope"] not in enforces_scopes:
            return False
        if rule["placement"] != placement:
            return False
        if rule.get("item_subtype") and (rule["item_subtype"] != "power_bank" or not is_power_bank):
            return False
        if rule.get("drug_schedule") or rule.get("substance_class"):
            return False
        r_state = rule.get("battery_state")
        if r_state is not None and r_state != "any":
            if r_state == "spare":
                if battery_state not in ("spare", "detached"):
                    return False
            elif r_state != battery_state:
                return False
        if rule.get("is_catch_all"):
            return True
        if val is None:
            return False
        v = float(val)
        if rule.get("min_val") is not None and not (v > float(rule["min_val"])):
            return False
        if rule.get("max_val") is not None and not (v <= float(rule["max_val"])):
            return False
        return True

    @staticmethod
    def _is_category_applicable_to_scopes(reg_category: str, cp_scopes: list[str]) -> bool:
        cat = str(reg_category or "").strip().lower()
        if "security_airside" in cp_scopes and cat not in _CUSTOMS_ONLY_CATEGORIES:
            return True
        if "customs_landside" in cp_scopes and cat not in _AIRSIDE_ONLY_CATEGORIES:
            return True
        if "all" in cp_scopes and "security_airside" not in cp_scopes and "customs_landside" not in cp_scopes:
            return True
        return False

    @staticmethod
    def _pick_domain_winner(rows: list[tuple[int, dict[str, Any]]]) -> dict[str, Any] | None:
        verified_rows = [
            (depth, r)
            for depth, r in rows
            if bool(r.get("verified", True))
            and bool((r.get("evidence") or {}).get("id"))
            and (r.get("evidence") or {}).get("provenance_tier") in {"primary_excerpt", "verified_exception"}
        ]
        if not verified_rows:
            return None
        verified_rows.sort(
            key=lambda x: (
                x[0],
                0 if x[1].get("override_mode") == "exception" else 1,
                -ACTION_SEVERITY.get(str(x[1]["action"]), 0),
            )
        )
        return verified_rows[0][1]

    @staticmethod
    def _temporal_unknown(rule: dict[str, Any], trip_date: str | None) -> bool:
        evidence = rule.get("evidence") or {}
        effective = str(rule.get("effective_from") or evidence.get("effective_date") or "").strip()
        if effective in ("", "Unknown", "None"):
            checked = str(evidence.get("last_checked_at") or "")[:10]
            return not checked or bool(trip_date and trip_date[:10] < checked)
        if trip_date:
            return effective[:10] > trip_date[:10]
        return effective[:10] > datetime.now(timezone.utc).date().isoformat()

    @staticmethod
    def _not_yet_effective(rule: dict[str, Any], trip_date: str | None) -> bool:
        effective = str(rule.get("effective_from") or (rule.get("evidence") or {}).get("effective_date") or "")
        return bool(trip_date and effective not in ("", "Unknown", "None") and effective[:10] > trip_date[:10])

    @staticmethod
    def _build_checkpoints(legs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cps: list[dict[str, Any]] = []
        for idx, leg in enumerate(legs):
            lo = int(leg["leg_order"])
            al = str(leg["airline"])
            orig = str(leg["origin"])
            dest = str(leg["destination"])
            for pl in ("carry_on", "checked"):
                cps.append(
                    {
                        "leg_order": lo,
                        "airport": orig,
                        "airline": al,
                        "placement": pl,
                        "enforces_scopes": ["security_airside", "all"],
                        "customs_entry_airport": None,
                    }
                )
            tm = leg.get("transit_mode")
            if tm is not None:
                recheck = bool(leg.get("recheck_baggage"))
                next_al = str(legs[idx + 1]["airline"]) if idx + 1 < len(legs) else al
                cps.append(
                    {
                        "leg_order": lo,
                        "airport": dest,
                        "airline": next_al,
                        "placement": "carry_on",
                        "enforces_scopes": ["security_airside", "all"],
                        "customs_entry_airport": None,
                    }
                )
                if recheck:
                    cps.append(
                        {
                            "leg_order": lo,
                            "airport": dest,
                            "airline": next_al,
                            "placement": "checked",
                            "enforces_scopes": ["security_airside", "all"],
                            "customs_entry_airport": None,
                        }
                    )
                if tm == "landside":
                    for pl in ("carry_on", "checked"):
                        cps.append(
                            {
                                "leg_order": lo,
                                "airport": dest,
                                "airline": next_al,
                                "placement": pl,
                                "enforces_scopes": ["customs_landside", "all"],
                                "customs_entry_airport": dest,
                            }
                        )
            if idx == len(legs) - 1:
                for pl in ("carry_on", "checked"):
                    cps.append(
                        {
                            "leg_order": lo,
                            "airport": dest,
                            "airline": al,
                            "placement": pl,
                            "enforces_scopes": ["customs_landside", "all"],
                            "customs_entry_airport": dest,
                        }
                    )
        return cps

    def evaluate(
        self,
        itinerary_id: str,
        traveler_id: str,
        legs: list[dict[str, Any]],
        bags: dict[str, str],
        packed_items: list[dict[str, Any]],
        trip_date: str | None = None,
    ) -> dict[str, Any]:
        """Pure-Python evaluation mirroring PackSafe semantics."""
        # 1. Expand exposures (with SUB_UNIT_OF support if parent_unit_id + component_id provided)
        split_counts: dict[tuple[str, str], int] = {}
        for pi in packed_items:
            if pi.get("parent_unit_id") and pi.get("component_id"):
                k = (str(pi["parent_unit_id"]), str(pi["component_id"]))
                split_counts[k] = split_counts.get(k, 0) + int(pi.get("qty", 1))

        exposures: list[dict[str, Any]] = []
        unresolved_count = 0
        carry_power_banks = 0
        for idx, pi in enumerate(packed_items):
            if pi.get("unresolved_query"):
                unresolved_count += 1
                continue
            placement = bags[pi["bag_id"]]
            qty = int(pi.get("qty", 1))
            uid = str(pi.get("id") or f"u_{idx}")
            if pi.get("component_id") and pi.get("parent_unit_id"):
                # Detached component
                comp_id = pi["component_id"]
                reg_cat = pi["reg_category"]
                exposures.append(
                    {
                        "uid": uid,
                        "comp_id": comp_id,
                        "placement": placement,
                        "reg_category": reg_cat,
                        "qty": qty,
                        "unit_value": pi.get("unit_value"),
                        "battery_state": "detached",
                    }
                )
                continue

            item = self.items[pi["item_id"]]
            item_id = str(pi["item_id"]).lower()
            is_power_bank = item_id.startswith(("power_bank_", "pb_")) or "power bank" in str(item.get("name") or "").lower()
            if is_power_bank and placement == "carry_on":
                carry_power_banks += qty
            comps = item.get("components") or []
            if comps:
                for c in comps:
                    rem = int(c.get("qty", 1)) - split_counts.get((uid, c["id"]), 0)
                    if rem > 0:
                        exposures.append(
                            {
                                "uid": uid,
                                "comp_id": c["id"],
                                "placement": placement,
                                "reg_category": c["reg_category"],
                                "qty": qty * rem,
                                "unit_value": c.get("unit_value"),
                                "battery_state": c.get("battery_state") or ("installed" if c["reg_category"] == "lithium_battery" else None),
                            }
                        )
            else:
                val = pi.get("unit_value")
                if val is None:
                    val = item.get("default_unit_value")
                exposures.append(
                    {
                        "uid": uid,
                        "comp_id": None,
                        "placement": placement,
                        "reg_category": item["reg_category"],
                        "qty": qty,
                        "unit_value": val,
                        "battery_state": pi.get("battery_state") or item.get("battery_state"),
                        "is_power_bank": is_power_bank,
                    }
                )

        checkpoints = self._build_checkpoints(legs)
        covered: set[tuple[str, str | None, str]] = set()
        actions: list[str] = []
        agg_buckets: dict[tuple[str, tuple[Any, ...], str], dict[str, Any]] = {}

        for cp in checkpoints:
            av_chain = self._aviation_chain(cp["airline"])
            geo_chain = self._geography_chain(cp["airport"])
            for exp in exposures:
                if exp["placement"] != cp["placement"]:
                    continue
                val = exp["unit_value"]

                av_matches = []
                for lbl, code, depth in av_chain:
                    for r in self.rules:
                        if (
                            r["jurisdiction_label"] == lbl
                            and r["jurisdiction_code"] == code
                            and r["reg_category"] == exp["reg_category"]
                            and self._rule_matches(r, cp["enforces_scopes"], cp["placement"], val, exp.get("battery_state"), exp.get("is_power_bank", False))
                            and not self._not_yet_effective(r, trip_date)
                        ):
                            # A generic baseline link does not establish airline adoption.
                            if depth == 0:
                                av_matches.append((depth, r))

                geo_matches = []
                for lbl, code, depth in geo_chain:
                    for r in self.rules:
                        if (
                            r["jurisdiction_label"] == lbl
                            and r["jurisdiction_code"] == code
                            and r["reg_category"] == exp["reg_category"]
                            and self._rule_matches(r, cp["enforces_scopes"], cp["placement"], val, exp.get("battery_state"), exp.get("is_power_bank", False))
                            and not self._not_yet_effective(r, trip_date)
                        ):
                            geo_matches.append((depth, r))

                av_win = self._pick_domain_winner(av_matches)
                geo_win = self._pick_domain_winner(geo_matches)
                candidates = [w for w in (av_win, geo_win) if w is not None]
                if not candidates:
                    if self._is_category_applicable_to_scopes(exp["reg_category"], cp["enforces_scopes"]):
                        actions.append("VERIFY_OFFICIAL_PORTAL")
                        covered.add((exp["uid"], exp["comp_id"], exp["reg_category"]))
                    continue

                covered.add((exp["uid"], exp["comp_id"], exp["reg_category"]))
                # The catalog lacks the airport policy and liquid exemption
                # facts required for a binding decision, including aggregation.
                if exp["reg_category"] == "liquid_aerosol_gel":
                    actions.append("VERIFY_OFFICIAL_PORTAL")
                    continue
                winner = max(candidates, key=lambda r: ACTION_SEVERITY.get(str(r["action"]), 0))
                if self._temporal_unknown(winner, trip_date):
                    actions.append("VERIFY_OFFICIAL_PORTAL")
                elif ("security_airside" in cp["enforces_scopes"]
                      and exp["reg_category"] in {"lithium_battery", "e_cigarette"}
                      and av_win is None and winner["action"] not in {"ban", "VERIFY_OFFICIAL_PORTAL"}):
                    actions.append("VERIFY_OFFICIAL_PORTAL")
                elif carry_power_banks > 2 and exp["placement"] == "carry_on" and exp.get("is_power_bank") and winner["action"] != "ban":
                    actions.append("VERIFY_OFFICIAL_PORTAL")
                else:
                    actions.append(str(winner["action"]))

                for dom_win in candidates:
                    if self._temporal_unknown(dom_win, trip_date):
                        continue
                    max_val = dom_win.get("max_agg_val")
                    max_qty = dom_win.get("max_qty_per_person")
                    if max_val is None and max_qty is None:
                        continue
                    agg_scope = str(dom_win["agg_scope"])
                    if agg_scope == "per_leg_bag":
                        gkey = (cp["leg_order"], exp["placement"], exp["reg_category"])
                    elif agg_scope == "per_leg_person":
                        gkey = (cp["leg_order"], traveler_id, exp["reg_category"], cp["placement"])
                    elif agg_scope == "per_customs_entry":
                        gkey = (cp["customs_entry_airport"] or cp["airport"], traveler_id, exp["reg_category"], cp["placement"])
                    else:
                        gkey = (itinerary_id, traveler_id, exp["reg_category"], cp["placement"])
                    bkey = (agg_scope, gkey, dom_win["id"])
                    if bkey not in agg_buckets:
                        agg_buckets[bkey] = {
                            "max_agg_val": max_val,
                            "max_qty_per_person": max_qty,
                            "seen": set(),
                            "total_qty": 0,
                            "total_val": 0.0,
                        }
                    b = agg_buckets[bkey]
                    sig = (exp["uid"], exp["comp_id"])
                    if sig not in b["seen"]:
                        b["seen"].add(sig)
                        b["total_qty"] += exp["qty"]
                        if exp["unit_value"] is not None:
                            b["total_val"] += exp["qty"] * float(exp["unit_value"])

        if unresolved_count > 0:
            actions.append("VERIFY_OFFICIAL_PORTAL")
        for exp in exposures:
            if (exp["uid"], exp["comp_id"], exp["reg_category"]) not in covered:
                actions.append("VERIFY_OFFICIAL_PORTAL")
        for b in agg_buckets.values():
            if (b["max_qty_per_person"] is not None and b["total_qty"] > int(b["max_qty_per_person"])) or (
                b["max_agg_val"] is not None and b["total_val"] > float(b["max_agg_val"])
            ):
                actions.append("ban")

        overall = max(actions, key=lambda a: ACTION_SEVERITY.get(a, 0)) if actions else "allow"
        return {"overall_action": overall, "decisions_count": len(actions)}


def cross_check_oracle_vs_graph(seed_db: str | Path = "store/packsafe.seed.rl") -> dict[str, Any]:
    """Cross-check PurePythonOracle against src.engine.check_itinerary_compliance."""
    import shutil
    import tempfile
    from src.engine import check_itinerary_compliance, open_store

    oracle = PurePythonOracle()
    scenarios = [
        {
            "name": "pek_sin_recheck_true_drone_checked",
            "legs": [
                {"leg_order": 1, "flight_no": "CA969", "origin": "PEK", "destination": "SIN", "airline": "CA", "transit_mode": "airside", "recheck_baggage": True},
                {"leg_order": 2, "flight_no": "SQ322", "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}, {"id": "bag_ch", "bag_type": "checked"}],
            "items": [{"id": "u1", "bag_id": "bag_ch", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0}],
        },
        {
            "name": "pek_sin_recheck_false_liquid_checked",
            "legs": [
                {"leg_order": 1, "flight_no": "CA969", "origin": "PEK", "destination": "SIN", "airline": "CA", "transit_mode": "airside", "recheck_baggage": False},
                {"leg_order": 2, "flight_no": "SQ322", "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
            "bags": [{"id": "bag_ch", "bag_type": "checked"}],
            "items": [{"id": "u1", "bag_id": "bag_ch", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0}],
        },
        {
            "name": "eu_3hop_landside_controlled_med",
            "legs": [
                {"leg_order": 1, "flight_no": "LH721", "origin": "PEK", "destination": "FRA", "airline": "LH", "transit_mode": "landside", "recheck_baggage": True},
                {"leg_order": 2, "flight_no": "UA961", "origin": "FRA", "destination": "JFK", "airline": "UA"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "item_id": "controlled_painkiller", "qty": 1}],
        },
        {
            "name": "carry_on_liquid_agg_over_1000ml",
            "legs": [
                {"leg_order": 1, "flight_no": "UA857", "origin": "SFO", "destination": "NRT", "airline": "UA"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "item_id": "perfume_100ml", "qty": 11, "unit_value": 100.0}],
        },
        {
            "name": "unknown_item_refusal",
            "legs": [
                {"leg_order": 1, "flight_no": "QF2", "origin": "SYD", "destination": "SIN", "airline": "QF"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "unresolved_query": "mystery canister", "qty": 1}],
        },
        {
            "name": "lithium_battery_100_160wh_airline_approval",
            "legs": [
                {"leg_order": 1, "flight_no": "AC855", "origin": "LHR", "destination": "YYZ", "airline": "AC"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "item_id": "power_bank_120wh", "qty": 1, "unit_value": 120.0}],
        },
        {
            "name": "lithium_battery_over_160wh_ban",
            "legs": [
                {"leg_order": 1, "flight_no": "KE018", "origin": "LAX", "destination": "ICN", "airline": "KE"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "item_id": "ebike_battery_250wh", "qty": 1, "unit_value": 250.0}],
        },
        {
            "name": "vape_checked_ban_ek_dxb",
            "legs": [
                {"leg_order": 1, "flight_no": "EK413", "origin": "SYD", "destination": "DXB", "airline": "EK"},
            ],
            "bags": [{"id": "bag_ch", "bag_type": "checked"}],
            "items": [{"id": "u1", "bag_id": "bag_ch", "item_id": "vape_device", "qty": 1}],
        },
        {
            "name": "carry_on_80ml_liquid_allow_zrh",
            "legs": [
                {"leg_order": 1, "flight_no": "LX161", "origin": "NRT", "destination": "ZRH", "airline": "LX"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "item_id": "facial_cleanser_80ml", "qty": 1, "unit_value": 80.0}],
        },
        {
            "name": "controlled_med_entering_ae_dxb",
            "legs": [
                {"leg_order": 1, "flight_no": "QR909", "origin": "SYD", "destination": "DOH", "airline": "QR", "transit_mode": "airside", "recheck_baggage": False},
                {"leg_order": 2, "flight_no": "QR1014", "origin": "DOH", "destination": "DXB", "airline": "QR"},
            ],
            "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
            "items": [{"id": "u1", "bag_id": "bag_co", "item_id": "adhd_stimulant_med", "qty": 1}],
        },
    ]

    comparisons = []
    with tempfile.TemporaryDirectory() as tmpdir:
        work_db = Path(tmpdir) / "oracle_check.rl"
        shutil.copy2(seed_db, work_db)
        conn = open_store(work_db)
        try:
            for idx, sc in enumerate(scenarios):
                itin_id = f"itin_oracle_{idx}"
                trav_id = f"trav_oracle_{idx}"
                graph_out = check_itinerary_compliance(
                    conn,
                    itin_id,
                    trav_id,
                    trip_payload={
                        "itinerary": {"id": itin_id, "name": sc["name"], "legs": sc["legs"]},
                        "traveler": {"id": trav_id, "name": "Oracle Traveler"},
                        "bags": sc["bags"],
                        "items": sc["items"],
                    },
                )
                oracle_out = oracle.evaluate(
                    itin_id,
                    trav_id,
                    sc["legs"],
                    {b["id"]: b["bag_type"] for b in sc["bags"]},
                    sc["items"],
                )
                matched = graph_out["overall_action"] == oracle_out["overall_action"]
                comparisons.append(
                    {
                        "scenario": sc["name"],
                        "graph_overall": graph_out["overall_action"],
                        "oracle_overall": oracle_out["overall_action"],
                        "matched": matched,
                    }
                )
        finally:
            conn.close()

    return {
        "total_scenarios": len(comparisons),
        "matched_scenarios": sum(1 for c in comparisons if c["matched"]),
        "all_matched": all(c["matched"] for c in comparisons),
        "comparisons": comparisons,
    }


if __name__ == "__main__":
    print(json.dumps(cross_check_oracle_vs_graph(), indent=2))
