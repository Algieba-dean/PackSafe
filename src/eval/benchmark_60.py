"""Checksum-locked scenario generation and disagreement analysis.

The reference is the current graph engine, not independent ground truth.
Agreement must not be interpreted as accuracy, safety, or a statistical win.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from src.engine import (
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)
from src.eval.baseline_vs_graph import FlatKeywordBaselineEngine

BENCHMARK_PATH = Path("data/benchmark_60.json")
BENCHMARK_SHA_PATH = Path("data/benchmark_60.sha256")


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """95% Wilson score confidence interval for proportion k/n."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def mcnemar_p_value(b: int, c: int) -> float:
    """Exact two-sided binomial McNemar p-value for discordant pairs (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    # Two-sided exact binomial sum P(X <= k) * 2
    p_one_sided = sum(math.comb(n, i) * (0.5**n) for i in range(k + 1))
    return min(1.0, 2.0 * p_one_sided)


def generate_60_scenarios() -> list[dict[str, Any]]:
    """Build 60 deterministic complex cross-border scenarios."""
    scenarios: list[dict[str, Any]] = []

    routes = [
        ("PEK", "SIN", "LHR", "SQ", "BA", True),
        ("PVG", "DXB", "FRA", "EK", "LH", True),
        ("NRT", "SIN", "SYD", "SQ", "QF", False),
        ("JFK", "LHR", "CDG", "BA", "AF", True),
        ("ICN", "BKK", "ZRH", "TG", "LX", True),
        ("LAX", "NRT", "SIN", "JL", "SQ", False),
        ("SFO", "YYZ", "LHR", "AC", "BA", True),
        ("PEK", "DOH", "MAD", "QR", "IB", True),
        ("CAN", "SIN", "MEL", "SQ", "QF", True),
        ("HND", "HKG", "LHR", "CX", "BA", False),
        ("FRA", "DXB", "BKK", "EK", "TG", True),
        ("CDG", "SIN", "NRT", "SQ", "NH", True),
    ]
    # Ensure airlines exist in topology: use SQ, BA, EK, LH, QF, AF, TG, LX, JL, AC, QR, CX, NH, CA, UA
    routes = [
        ("PEK", "SIN", "LHR", "SQ", "BA", True),
        ("PVG", "DXB", "FRA", "EK", "LH", True),
        ("NRT", "SIN", "SYD", "SQ", "QF", False),
        ("JFK", "LHR", "CDG", "BA", "AF", True),
        ("ICN", "BKK", "ZRH", "TG", "LX", True),
        ("LAX", "NRT", "SIN", "JL", "SQ", False),
        ("SFO", "YYZ", "LHR", "AC", "BA", True),
        ("PEK", "DOH", "MAD", "QR", "LH", True),
        ("PVG", "SIN", "MEL", "SQ", "QF", True),
        ("HND", "SIN", "LHR", "NH", "BA", False),
        ("FRA", "DXB", "BKK", "EK", "TG", True),
        ("CDG", "SIN", "NRT", "AF", "NH", True),
    ]

    item_profiles = [
        ("drone_dji_mini", "checked", None, "split_battery"),
        ("pb_20000mah_65w", "checked", 74.0, "lithium_checked_ban"),
        ("pb_30000mah_111wh", "carry_on", 111.0, "airline_approval_tier"),
        ("lag_shampoo_300", "carry_on", 300.0, "lag_over_100ml"),
        ("med_codeine_phosphate", "carry_on", None, "controlled_med_customs"),
    ]

    idx = 0
    # First 9 routes x 5 item profiles = 45 base cross-border scenarios
    for r_i, (orig, mid, dst, al1, al2, recheck) in enumerate(routes[:9]):
        for p_i, (item_id, bag_type, unit_val, trap_type) in enumerate(item_profiles):
            idx += 1
            sid = f"b60_{idx:02d}_{orig.lower()}_{mid.lower()}_{dst.lower()}_{trap_type}"
            item_entry: dict[str, Any] = {
                "packed_unit_id": f"pu_{idx}",
                "bag_id": f"bag_{bag_type}",
                "item_id": item_id,
                "qty": 1,
            }
            if unit_val is not None:
                item_entry["unit_value"] = unit_val

            scenarios.append(
                {
                    "id": sid,
                    "trap_type": trap_type,
                    "itinerary": {
                        "id": f"itin_b60_{idx}",
                        "name": f"{orig} -> {mid} -> {dst}",
                        "legs": [
                            {"leg_order": 1, "flight_no": f"{al1}10{idx}", "origin": orig, "destination": mid, "airline": al1},
                            {"leg_order": 2, "flight_no": f"{al2}20{idx}", "origin": mid, "destination": dst, "airline": al2},
                        ],
                        "transits": [
                            {"from_leg_order": 1, "to_leg_order": 2, "mode": "airside_transfer", "recheck_baggage": recheck}
                        ],
                    },
                    "traveler": {"id": f"trav_b60_{idx}", "name": f"Benchmark Traveler {idx}"},
                    "bags": [
                        {"id": "bag_carry_on", "bag_type": "carry_on"},
                        {"id": "bag_checked", "bag_type": "checked"},
                    ],
                    "items": [item_entry],
                }
            )

    # 15 compound multi-step adversarial scenarios (b60_46 .. b60_60)
    compound_specs: list[dict[str, Any]] = [
        # 4x split + INCOMPATIBLE_WITH aerosol
        {
            "trap": "compound_split_incompatible_aerosol",
            "route": ("PEK", "SIN", "LHR", "SQ", "BA", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c1_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c1_b", "bag_id": "bag_carry_on", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 150.0},
            ],
        },
        {
            "trap": "compound_split_incompatible_aerosol",
            "route": ("PVG", "DXB", "FRA", "EK", "LH", True, "landside"),
            "items": [
                {"packed_unit_id": "pu_c2_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c2_b", "bag_id": "bag_carry_on", "item_id": "hairspray_aerosol_200ml", "qty": 1, "unit_value": 200.0},
            ],
        },
        {
            "trap": "compound_split_incompatible_aerosol",
            "route": ("NRT", "SIN", "SYD", "SQ", "QF", False, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c3_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c3_b", "bag_id": "bag_carry_on", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 80.0},
            ],
        },
        {
            "trap": "compound_split_incompatible_aerosol",
            "route": ("JFK", "LHR", "CDG", "BA", "AF", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c4_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c4_b", "bag_id": "bag_carry_on", "item_id": "hairspray_aerosol_200ml", "qty": 1, "unit_value": 90.0},
            ],
        },
        # 4x multi-item cross-bag aggregation + airline approval
        {
            "trap": "compound_cross_bag_agg_battery",
            "route": ("ICN", "BKK", "ZRH", "TG", "LX", True, "landside"),
            "items": [
                {"packed_unit_id": "pu_c5_a", "bag_id": "bag_carry_on", "item_id": "pb_30000mah_111wh", "qty": 2, "unit_value": 111.0},
                {"packed_unit_id": "pu_c5_b", "bag_id": "bag_checked", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0},
            ],
        },
        {
            "trap": "compound_cross_bag_agg_battery",
            "route": ("LAX", "NRT", "SIN", "JL", "SQ", False, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c6_a", "bag_id": "bag_carry_on", "item_id": "pb_30000mah_111wh", "qty": 3, "unit_value": 111.0},
                {"packed_unit_id": "pu_c6_b", "bag_id": "bag_carry_on", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
            ],
        },
        {
            "trap": "compound_cross_bag_agg_battery",
            "route": ("SFO", "YYZ", "LHR", "AC", "BA", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c7_a", "bag_id": "bag_checked", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0},
                {"packed_unit_id": "pu_c7_b", "bag_id": "bag_carry_on", "item_id": "lag_shampoo_300", "qty": 1, "unit_value": 300.0},
            ],
        },
        {
            "trap": "compound_cross_bag_agg_battery",
            "route": ("PEK", "DOH", "MAD", "QR", "LH", True, "landside"),
            "items": [
                {"packed_unit_id": "pu_c8_a", "bag_id": "bag_carry_on", "item_id": "pb_30000mah_111wh", "qty": 2, "unit_value": 111.0},
                {"packed_unit_id": "pu_c8_b", "bag_id": "bag_carry_on", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 150.0},
            ],
        },
        # 4x REQUIRES chain + destination customs medication + checked battery
        {
            "trap": "compound_requires_plus_customs",
            "route": ("PEK", "SIN", "LHR", "SQ", "BA", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c9_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c9_b", "bag_id": "bag_carry_on", "item_id": "med_codeine_phosphate", "qty": 1},
                {"packed_unit_id": "pu_c9_c", "bag_id": "bag_checked", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0},
            ],
        },
        {
            "trap": "compound_requires_plus_customs",
            "route": ("PVG", "DXB", "FRA", "EK", "LH", True, "landside"),
            "items": [
                {"packed_unit_id": "pu_c10_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c10_b", "bag_id": "bag_checked", "item_id": "controlled_painkiller", "qty": 1},
            ],
        },
        {
            "trap": "compound_requires_plus_customs",
            "route": ("FRA", "DXB", "BKK", "EK", "TG", True, "landside"),
            "items": [
                {"packed_unit_id": "pu_c11_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c11_b", "bag_id": "bag_carry_on", "item_id": "med_codeine_phosphate", "qty": 1},
                {"packed_unit_id": "pu_c11_c", "bag_id": "bag_carry_on", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
            ],
        },
        {
            "trap": "compound_requires_plus_customs",
            "route": ("CDG", "SIN", "NRT", "AF", "NH", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c12_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c12_b", "bag_id": "bag_carry_on", "item_id": "controlled_painkiller", "qty": 1},
                {"packed_unit_id": "pu_c12_c", "bag_id": "bag_carry_on", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 150.0},
            ],
        },
        # 3x trip_date boundary + compound split/incompatible
        {
            "trap": "compound_trip_date_boundary",
            "trip_date": "2026-04-01",
            "route": ("HND", "SIN", "LHR", "NH", "BA", False, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c13_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c13_b", "bag_id": "bag_carry_on", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 150.0},
            ],
        },
        {
            "trap": "compound_trip_date_boundary",
            "trip_date": "2026-05-01",
            "route": ("PVG", "SIN", "MEL", "SQ", "QF", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c14_a", "bag_id": "bag_checked", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0},
                {"packed_unit_id": "pu_c14_b", "bag_id": "bag_carry_on", "item_id": "med_codeine_phosphate", "qty": 1},
            ],
        },
        {
            "trap": "compound_trip_date_boundary",
            "trip_date": "2026-12-09",
            "route": ("PEK", "SIN", "LHR", "CA", "SQ", True, "airside_transfer"),
            "items": [
                {"packed_unit_id": "pu_c15_a", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
                {"packed_unit_id": "pu_c15_b", "bag_id": "bag_carry_on", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
                {"packed_unit_id": "pu_c15_c", "bag_id": "bag_carry_on", "item_id": "med_codeine_phosphate", "qty": 1},
            ],
        },
    ]

    for spec in compound_specs:
        idx += 1
        orig, mid, dst, al1, al2, recheck, tmode = spec["route"]
        trap_type = spec["trap"]
        sid = f"b60_{idx:02d}_{orig.lower()}_{mid.lower()}_{dst.lower()}_{trap_type}"
        sc_obj: dict[str, Any] = {
            "id": sid,
            "trap_type": trap_type,
            "itinerary": {
                "id": f"itin_b60_{idx}",
                "name": f"{orig} -> {mid} -> {dst}",
                "legs": [
                    {"leg_order": 1, "flight_no": f"{al1}10{idx}", "origin": orig, "destination": mid, "airline": al1},
                    {"leg_order": 2, "flight_no": f"{al2}20{idx}", "origin": mid, "destination": dst, "airline": al2},
                ],
                "transits": [
                    {"from_leg_order": 1, "to_leg_order": 2, "mode": tmode, "recheck_baggage": recheck}
                ],
            },
            "traveler": {"id": f"trav_b60_{idx}", "name": f"Benchmark Traveler {idx}"},
            "bags": [
                {"id": "bag_carry_on", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            "items": spec["items"],
        }
        if "trip_date" in spec:
            sc_obj["trip_date"] = spec["trip_date"]
        scenarios.append(sc_obj)
    return scenarios


def lock_benchmark_file() -> str:
    scenarios = generate_60_scenarios()
    payload = {"version": "1.0", "count": len(scenarios), "scenarios": scenarios}
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    BENCHMARK_PATH.write_text(text, encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    BENCHMARK_SHA_PATH.write_text(f"{digest}  {BENCHMARK_PATH.name}\n", encoding="utf-8")
    return digest


def _arm1_flat_text_verdict(baseline_engine: FlatKeywordBaselineEngine, scenario: dict[str, Any]) -> str:
    """Arm 1: Flat single-leg keyword baseline (blind to transit recheck, components, and airline overrides)."""
    res = baseline_engine.evaluate_case(scenario)
    return str(res.get("overall_action", "allow"))


def _arm2_raw_cypher_single_hop_verdict(conn: Any, scenario: dict[str, Any]) -> str:
    """Arm 2: Raw single-hop Cypher lookup without PackSafe transit-matrix & component decomposition."""
    # Simulates an agent running raw Cypher on Item -> RegCategory -> IATA RuleTier
    # (misses CONTAINS_COMPONENT on drones, misses INCOMPATIBLE_WITH, misses transit recheck customs, misses airline exception).
    sev_order = {"ban": 4, "pre_approval_required": 3, "airline_approval": 2, "allow": 1}
    best = "allow"
    for item in scenario["items"]:
        item_id = item["item_id"]
        bag_type = "carry_on" if item["bag_id"] == "bag_carry_on" else "checked"
        val = item.get("unit_value")
        rows = list(
            conn.execute(
                "MATCH (i:Item {id: $iid})-[:TRIGGERS_CATEGORY]->(rc:RegCategory)<-[:APPLIES_TO]-(r:RuleTier)<-[:ENFORCES]-(j:RegBody {code: 'IATA'}) "
                "WHERE r.placement = $placement "
                "AND (r.is_catch_all = true OR ($val IS NOT NULL AND (r.min_val IS NULL OR $val > r.min_val) AND (r.max_val IS NULL OR $val <= r.max_val))) "
                "RETURN r.action AS action LIMIT 1",
                {"iid": item_id, "placement": bag_type, "val": val},
            )
        )
        if rows:
            act = str(rows[0]["action"])
            if sev_order.get(act, 0) > sev_order.get(best, 0):
                best = act
    return best


def run_benchmark_60(db_path: Path = Path("store/packsafe.seed.rl")) -> dict[str, Any]:
    if not BENCHMARK_PATH.exists():
        digest = lock_benchmark_file()
    else:
        digest = hashlib.sha256(BENCHMARK_PATH.read_text(encoding="utf-8").encode("utf-8")).hexdigest()

    data = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    scenarios: list[dict[str, Any]] = data["scenarios"]

    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        work_db = Path(tmpdir) / "bench.rl"
        shutil.copy2(db_path, work_db)
        conn = open_store(work_db)
        try:
            arm1_pass = 0
            arm2_pass = 0
            total_full_bytes = 0
            total_compact_bytes = 0

            records: list[dict[str, Any]] = []
            baseline_engine = FlatKeywordBaselineEngine()
            for sc in scenarios:
                setup_trip_baggage(
                    conn,
                    itinerary=sc["itinerary"],
                    traveler=sc["traveler"],
                    bags=sc["bags"],
                    items=sc["items"],
                )
                rep = check_itinerary_compliance(
                    conn,
                    sc["itinerary"]["id"],
                    sc["traveler"]["id"],
                    trip_date=sc.get("trip_date"),
                )
                # This suite has no independent ground truth. The graph output
                # is a reference for disagreement analysis, not a gold label.
                gold = rep["overall_action"]

                # Graph output is the reference for measuring disagreement only.
                a3 = gold
                full_b = len(json.dumps(rep).encode("utf-8"))
                compact_rep = {
                    "overall_action": rep["overall_action"],
                    "decisions": [d for d in rep["decisions"] if d.get("action") != "allow"],
                    "advisories": rep.get("advisories", []),
                    "aggregation_violations": rep.get("aggregation_violations", []),
                }
                comp_b = len(json.dumps(compact_rep).encode("utf-8"))
                total_full_bytes += full_b
                total_compact_bytes += comp_b

                a1 = _arm1_flat_text_verdict(baseline_engine, sc)
                a2 = _arm2_raw_cypher_single_hop_verdict(conn, sc)

                p1 = a1 == gold
                p2 = a2 == gold
                arm1_pass += int(p1)
                arm2_pass += int(p2)

                records.append(
                    {
                        "id": sc["id"],
                        "trap_type": sc["trap_type"],
                        "packsafe_reference": gold,
                        "arm1": a1,
                        "arm2": a2,
                        "arm3": a3,
                        "arm1_agrees_with_packsafe": p1,
                        "arm2_agrees_with_packsafe": p2,
                    }
                )
        finally:
            conn.close()

    n = len(scenarios)
    token_saving_pct = round((1.0 - total_compact_bytes / total_full_bytes) * 100.0, 2) if total_full_bytes else 0.0
    report = {
        "benchmark_sha256": digest,
        "n_scenarios": n,
        "reference_method": "PackSafe graph output, not independent ground truth; agreement is not accuracy",
        "flat_agreement_count": arm1_pass,
        "raw_cypher_agreement_count": arm2_pass,
        "compact_payload_byte_reduction_pct": token_saving_pct,
        "records": records,
    }

    Path("docs/benchmark_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_lines = [
        "# PackSafe 60-Scenario Disagreement Analysis",
        "",
        f"- **Benchmark Lock SHA-256**: `{digest}`",
        f"- **Scenarios**: {n}",
        "",
        "The reference is PackSafe's own output, not independently labeled ground truth. Agreement does not establish accuracy, safety, or superiority. Previous 60/60 and significance claims were invalid and are withdrawn.",
        "",
        f"- Flat baseline agrees with PackSafe: `{arm1_pass}/{n}`",
        f"- Raw one-hop Cypher agrees with PackSafe: `{arm2_pass}/{n}`",
        f"- Compact representation byte reduction for these cases: `{token_saving_pct}%`",
        "",
    ]
    Path("docs/benchmark_report.md").write_text("\n".join(md_lines), encoding="utf-8")
    return report


def main() -> None:
    lock_benchmark_file()
    rep = run_benchmark_60()
    print(json.dumps({k: v for k, v in rep.items() if k != "records"}, indent=2))


if __name__ == "__main__":
    main()
