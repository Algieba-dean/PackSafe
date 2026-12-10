"""Evaluate frozen FAA-derived single-checkpoint labels without treating them as trip clearance."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from src.engine import check_itinerary_compliance, open_store, setup_trip_baggage
from src.engine.contracts import ACTION_SEVERITY
from src.ingest.verify_evidence import normalize_text, visible_text

LABELS = Path("data/faa_checkpoint_labels.json")


def load_cases(path: Path = LABELS) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Verify the retained source bytes and expand frozen, source-linked variants."""
    data = json.loads(path.read_text(encoding="utf-8"))
    source = data["source"]
    if not str(source["url"]).startswith("https://www.faa.gov/"):
        raise ValueError("The label source must be the recorded FAA HTTPS page")
    raw = gzip.decompress(Path(source["snapshot"]).read_bytes())
    if hashlib.sha256(raw).hexdigest() != source["snapshot_sha256"]:
        raise ValueError("FAA source snapshot hash does not match the frozen label metadata")
    text = normalize_text(visible_text(raw, html=True))
    for key, quote in data["quotes"].items():
        if not quote or normalize_text(quote) not in text:
            raise ValueError(f"FAA quote {key!r} is not in the retained source")

    catalog = {
        item["id"]: item
        for item in json.loads(Path("data/items_catalog.json").read_text(encoding="utf-8"))["items"]
    }
    cases: list[dict[str, Any]] = []
    ids: set[str] = set()
    for group in data["groups"]:
        if set(group["labels"]) != {"carry_on", "checked"} or set(group["quote_keys"]) != {"carry_on", "checked"}:
            raise ValueError(f"Both baggage placements need labels and quotes: {group['id']}")
        for item in group["items"]:
            item_id = item["id"]
            if item_id not in catalog or not isinstance(item["wh"], (int, float)) or item["wh"] <= 0:
                raise ValueError(f"Invalid catalog item or Wh value: {item_id}")
            if group["id"] != "electronic_smoking_device":
                if (catalog[item_id].get("battery_state") != group["battery_state"]
                        or catalog[item_id].get("default_unit_value") != item["wh"]):
                    raise ValueError(f"Frozen item facts differ from catalog: {item_id}")
            elif catalog[item_id].get("reg_category") != "e_cigarette":
                raise ValueError(f"Not an electronic smoking device: {item_id}")
            for placement, expected in group["labels"].items():
                case_id = f"{group['id']}:{item_id}:{placement}"
                if case_id in ids or expected not in {"allow", "ban", "airline_approval"}:
                    raise ValueError(f"Duplicate or invalid case: {case_id}")
                ids.add(case_id)
                cases.append({
                    "id": case_id,
                    "group": group["id"],
                    "item_id": item_id,
                    "unit_value": item["wh"],
                    "battery_state": group["battery_state"],
                    "placement": placement,
                    "expected": expected,
                    "label_source_url": source["url"],
                    "label_quote": data["quotes"][group["quote_keys"][placement]],
                })
    if not cases:
        raise ValueError("No FAA label variants found")
    return data, cases


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    answered = [row for row in rows if row["actual"] != "VERIFY_OFFICIAL_PORTAL"]
    hazardous = [row for row in rows if row["expected"] in {"ban", "airline_approval"}]
    return {
        "total": len(rows),
        "decided": len(answered),
        "abstained": len(rows) - len(answered),
        "coverage": len(answered) / len(rows) if rows else None,
        "correct_decided": sum(row["actual"] == row["expected"] for row in answered),
        "selective_accuracy": (
            sum(row["actual"] == row["expected"] for row in answered) / len(answered)
            if answered else None
        ),
        "false_allow": sum(row["actual"] == "allow" and row["expected"] != "allow" for row in rows),
        "false_allow_denominator": len(hazardous),
        "false_ban": sum(row["actual"] == "ban" and row["expected"] != "ban" for row in rows),
    }


def evaluate(seed_db: Path = Path("store/packsafe.seed.rl")) -> dict[str, Any]:
    data, cases = load_cases(LABELS)
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "faa-eval.rl"
        shutil.copyfile(seed_db, db_path)
        conn = open_store(db_path)
        try:
            for case in cases:
                setup_trip_baggage(
                    conn,
                    {"id": "faa_eval_trip", "legs": [
                        {"leg_order": 1, "origin": "JFK", "destination": "LHR", "airline": "CA"}
                    ]},
                    {"id": "faa_eval_traveler"},
                    [{"id": "faa_eval_bag", "bag_type": case["placement"]}],
                    [{"bag_id": "faa_eval_bag", "item_id": case["item_id"], "qty": 1,
                      "unit_value": case["unit_value"], "battery_state": case["battery_state"]}],
                )
                report = check_itinerary_compliance(
                    conn, "faa_eval_trip", "faa_eval_traveler", trip_date=data["source"]["label_date"],
                )
                decisions = [
                    decision for decision in report["decisions"]
                    if decision.get("checkpoint_type") == "origin_security"
                    and decision.get("airport") == "JFK"
                ]
                if not decisions:
                    raise ValueError(f"No US origin checkpoint decision for {case['id']}")
                if any(decision["action"] not in ACTION_SEVERITY for decision in decisions):
                    raise ValueError(f"Unrecognized decision action for {case['id']}")
                winner = max(decisions, key=lambda decision: ACTION_SEVERITY[decision["action"]])
                results.append({
                    **case,
                    "actual": winner["action"],
                    "rule_id": winner.get("rule_id"),
                    "missing_reasons": winner.get("missing_evidence_reasons") or [],
                    "missing_fields": (winner.get("missing_facts") or {}).get("missing_fields", []),
                })
        finally:
            conn.close()

    return {
        "label_sha256": hashlib.sha256(LABELS.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "seed_sha256": hashlib.sha256(seed_db.read_bytes()).hexdigest(),
        "source": data["source"],
        "scope": data["scope"],
        "purpose": data["purpose"],
        "revision_note": data["revision_note"],
        "common_facts": data["common_facts"],
        "summary": _metrics(results),
        "groups": {
            group["id"]: _metrics([row for row in results if row["group"] == group["id"]])
            for group in data["groups"]
        },
        "abstention_reasons": dict(Counter(
            reason
            for row in results if row["actual"] == "VERIFY_OFFICIAL_PORTAL"
            for reason in (row["missing_reasons"] or ["unspecified"])
        )),
        "cases": results,
    }


def _ratio(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator}" if denominator else "N/A"


def write_reports(report: dict[str, Any]) -> None:
    Path("docs/faa_checkpoint_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
    )
    source = report["source"]
    summary = report["summary"]
    lines = [
        "# FAA-Sourced Checkpoint Evaluation",
        "",
        "The labels are author-derived from one FAA FAQ. "
        "They are not independently annotated, representative, or a blind holdout: the same source family "
        "was available during development, and product variants reuse a small set of answers.",
        report["revision_note"] + " Git timestamps alone do not establish wall-clock ordering; "
        "the source retrieval time is recorded separately.",
        "",
        report["scope"],
        "",
        "The 58 variants are 29 catalog items in two placements across five closely related battery "
        "groups, not 58 independent FAA questions. Vape Wh values are hypothetical case facts, "
        "not product specifications. All cases stipulate lithium-ion chemistry, personal use, an undamaged battery and "
        "short-circuit protection; checked laptops are also powered off and protected from activation. "
        "The current engine does not model all these facts.",
        "",
        f"Source: <{source['url']}> (retrieved {source['retrieved_at']}); "
        f"retained snapshot SHA-256: `{source['snapshot_sha256']}`. "
        "Quote matching checks text containment, not legal interpretation or source authenticity.",
        "",
        f"Frozen label file SHA-256 (LF-normalized): `{report['label_sha256']}`. "
        f"Seed SHA-256: `{report['seed_sha256']}`.",
        "",
        "## Results",
        "",
        f"- Coverage: {_ratio(summary['decided'], summary['total'])}; abstentions: "
        f"{_ratio(summary['abstained'], summary['total'])}.",
        f"- Selective accuracy: {_ratio(summary['correct_decided'], summary['decided'])} among decided cases.",
        f"- False allows: {_ratio(summary['false_allow'], summary['false_allow_denominator'])} "
        "among FAA labels requiring a ban or airline approval.",
        f"- False bans: {summary['false_ban']} cases.",
        "- Abstention reasons can overlap: " + (", ".join(
            f"`{reason}` {count}" for reason, count in sorted(report["abstention_reasons"].items())
        ) or "none") + ".",
        "",
        "| Group | Cases | Decided | Correct Decided | False Allow | False Ban |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, metrics in report["groups"].items():
        lines.append(
            f"| `{name}` | {metrics['total']} | {metrics['decided']} | "
            f"{_ratio(metrics['correct_decided'], metrics['decided'])} | "
            f"{metrics['false_allow']} | {metrics['false_ban']} |"
        )
    lines.extend([
        "",
        "## Case Results",
        "",
        "The full source quote and missing-fact details for every variant are in "
        "[the machine-readable report](./faa_checkpoint_report.json).",
        "",
        "| Case | FAA Label | PackSafe | Rule or Missing Reasons |",
        "| --- | --- | --- | --- |",
    ])
    for case in report["cases"]:
        reason = case["rule_id"] or ", ".join(case["missing_reasons"] or case["missing_fields"]) or "not reported"
        lines.append(f"| `{case['id']}` | `{case['expected']}` | `{case['actual']}` | {reason} |")
    lines.extend([
        "",
        "Reproduce: `python -m src.eval.faa_checkpoint_eval --write-report`. "
        "An abstention does not establish safety, and an FAA-only allow does not establish carrier approval.",
    ])
    Path("docs/faa_checkpoint_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("store/packsafe.seed.rl"))
    parser.add_argument("--write-report", action="store_true")
    args = parser.parse_args()
    report = evaluate(args.db)
    if args.write_report:
        write_reports(report)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
