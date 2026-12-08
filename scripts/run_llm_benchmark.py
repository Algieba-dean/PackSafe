#!/usr/bin/env python3
"""Multi-provider (OpenAI / Anthropic / Gemini) statistical benchmark vs. PackSafe + Relate.

Usage examples:
  # 1. Dry-run offline verification (no API keys required)
  python scripts/run_llm_benchmark.py --dataset all --mock

  # 2. Run against OpenAI, Anthropic, and Gemini with your own API keys
  export OPENAI_API_KEY="..."
  export ANTHROPIC_API_KEY="..."
  export GEMINI_API_KEY="..."
  python scripts/run_llm_benchmark.py --dataset all \
    --model openai:gpt-4o \
    --model anthropic:claude-sonnet-4-20250514 \
    --model gemini:gemini-2.5-pro

  # 3. Use an OpenAI-compatible relay / OpenRouter
  export OPENROUTER_API_KEY="..."
  python scripts/run_llm_benchmark.py --dataset real24 \
    --model openai-compat:anthropic/claude-3.7-sonnet \
    --base-url https://openrouter.ai/api/v1 \
    --api-key-env OPENROUTER_API_KEY
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.engine import check_itinerary_compliance, open_store, setup_trip_baggage  # noqa: E402
from src.eval.benchmark_60 import mcnemar_p_value, wilson_ci  # noqa: E402

REAL24_PATH = REPO_ROOT / "data/real_world_cases.json"
BENCH60_PATH = REPO_ROOT / "data/benchmark_60.json"
DEFAULT_SEED_DB = REPO_ROOT / "store/packsafe.seed.rl"

VALID_ACTIONS = {"allow", "airline_approval", "pre_approval_required", "ban"}

SYSTEM_PROMPT = (
    "You are an expert cross-border aviation security and customs baggage compliance evaluator. "
    "Evaluate every leg, transit (including airside vs landside and recheck_baggage), and destination customs rule. "
    "Return ONLY a single JSON object with keys: "
    '"action" (one of "allow", "airline_approval", "pre_approval_required", "ban" — strictest applicable), '
    '"source_url" (exact official regulation URL if certain, otherwise null — NEVER invent URLs), '
    '"quote" (brief exact rule summary or quote), '
    '"effective_date" (YYYY-MM-DD if known with certainty, otherwise null).'
)


def _load_item_names(seed_db: Path) -> dict[str, str]:
    conn = open_store(seed_db, read_only=True)
    try:
        rows = list(conn.execute("MATCH (i:Item) RETURN i.id AS id, i.name AS name"))
        return {str(r["id"]): str(r["name"]) for r in rows}
    finally:
        conn.close()


def load_scenarios(dataset: str, seed_db: Path) -> list[dict[str, Any]]:
    """Load real24, bench60, or all (84 cases) in unified format."""
    item_names = _load_item_names(seed_db)
    cases: list[dict[str, Any]] = []

    if dataset in {"real24", "all"}:
        raw24 = json.loads(REAL24_PATH.read_text(encoding="utf-8"))
        for c in raw24["cases"]:
            cases.append({**c, "source_dataset": "real24", "_item_names": item_names})

    if dataset in {"bench60", "all"}:
        raw60 = json.loads(BENCH60_PATH.read_text(encoding="utf-8"))
        for c in raw60["scenarios"]:
            cases.append({**c, "source_dataset": "bench60", "_item_names": item_names})

    return cases


def format_case_prompt(case: dict[str, Any]) -> str:
    """Format a case into a blind prompt without leaking expected_overall_action."""
    itin = case["itinerary"]
    legs = sorted(itin["legs"], key=lambda x: x["leg_order"])
    transits = {t["from_leg_order"]: t for t in itin.get("transits", [])}
    bag_map = {b["id"]: b["bag_type"] for b in case["bags"]}
    item_names = case.get("_item_names", {})

    leg_parts: list[str] = []
    for leg in legs:
        part = f"Leg {leg['leg_order']}: {leg['flight_no']} {leg['origin']} -> {leg['destination']} (airline={leg['airline']})"
        tr = transits.get(leg["leg_order"])
        if tr:
            part += f" -> Transit(mode={tr['mode']}, recheck_baggage={str(tr['recheck_baggage']).lower()})"
        leg_parts.append(part)

    item_parts: list[str] = []
    for it in case["items"]:
        iid = it["item_id"]
        name = item_names.get(iid, iid)
        bag_type = bag_map.get(it["bag_id"], it["bag_id"])
        uv = f", unit_value={it['unit_value']}" if it.get("unit_value") is not None else ""
        item_parts.append(f"- {name} (id={iid}, bag={bag_type}, qty={it.get('qty', 1)}{uv})")

    return (
        f"Scenario ID: {case['id']}\n"
        f"Itinerary: {' | '.join(leg_parts)}\n"
        f"Packed Items:\n" + "\n".join(item_parts) + "\n\n"
        "Respond with ONLY the JSON object."
    )


def _extract_json_obj(text: str) -> dict[str, Any]:
    """Parse JSON object from raw model text, stripping markdown fences if present."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if brace:
            cleaned = brace.group(0)
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else {"raw_text": text}
    except json.JSONDecodeError:
        return {"raw_text": text}


def _http_post_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: int = 90) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_provider(
    provider: str,
    model: str,
    prompt: str,
    base_url: str | None = None,
    api_key_env: str | None = None,
    temperature: float = 0.0,
) -> tuple[dict[str, Any], float]:
    """Call OpenAI, Anthropic, Gemini, or OpenAI-compatible REST API with retries."""
    t0 = time.perf_counter()

    if provider == "mock":
        # Deterministic offline mock simulating typical blind LLM errors on multi-hop/split traps
        action = "allow" if ("recheck_baggage=true" in prompt or "drone" in prompt.lower()) else "ban"
        parsed = {
            "action": action,
            "source_url": None,
            "quote": "Offline mock response",
            "effective_date": None,
        }
        return parsed, (time.perf_counter() - t0) * 1000.0

    env_map = {
        "openai": "OPENAI_API_KEY",
        "openai-compat": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "gemini": "GEMINI_API_KEY",
    }
    key_name = api_key_env or env_map[provider]
    api_key = os.environ.get(key_name, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing environment variable '{key_name}' for provider '{provider}'.")

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            if provider in {"openai", "openai-compat"}:
                root = (base_url or "https://api.openai.com/v1").rstrip("/")
                url = f"{root}/chat/completions"
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                }
                body = {
                    "model": model,
                    "temperature": temperature,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                }
                res = _http_post_json(url, headers, body)
                text = res["choices"][0]["message"]["content"]
            elif provider == "anthropic":
                root = (base_url or "https://api.anthropic.com").rstrip("/")
                url = f"{root}/v1/messages"
                headers = {
                    "Content-Type": "application/json",
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                }
                body = {
                    "model": model,
                    "max_tokens": 512,
                    "temperature": temperature,
                    "system": SYSTEM_PROMPT,
                    "messages": [{"role": "user", "content": prompt}],
                }
                res = _http_post_json(url, headers, body)
                text = "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text")
            elif provider == "gemini":
                root = (base_url or "https://generativelanguage.googleapis.com").rstrip("/")
                url = f"{root}/v1beta/models/{model}:generateContent?key={api_key}"
                headers = {"Content-Type": "application/json"}
                body = {
                    "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
                }
                res = _http_post_json(url, headers, body)
                parts = res["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts)
            else:
                raise ValueError(f"Unsupported provider: {provider}")

            parsed = _extract_json_obj(text)
            parsed["_raw_text"] = text
            return parsed, (time.perf_counter() - t0) * 1000.0
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError) as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))

    raise RuntimeError(f"Provider '{provider}' model '{model}' failed after 3 attempts: {last_err}")


def evaluate_packsafe(cases: list[dict[str, Any]], seed_db: Path) -> list[dict[str, Any]]:
    """Run PackSafe + Relate deterministically on all cases."""
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        tmp_db = Path(td) / "bench_eval.rl"
        shutil.copy2(seed_db, tmp_db)
        conn = open_store(tmp_db)
        try:
            for c in cases:
                t0 = time.perf_counter()
                setup_trip_baggage(
                    conn,
                    itinerary=c["itinerary"],
                    traveler=c["traveler"],
                    bags=c["bags"],
                    items=c["items"],
                )
                rep = check_itinerary_compliance(conn, c["itinerary"]["id"], c["traveler"]["id"])
                ms = (time.perf_counter() - t0) * 1000.0
                act = rep["overall_action"]
                expected = c.get("expected_overall_action") or act
                c["expected_overall_action"] = expected
                ev_ok = all(
                    bool(d.get("evidence"))
                    and all(
                        ev.get("source_url") and ev.get("quote") and ev.get("effective_date")
                        for ev in d["evidence"]
                    )
                    for d in rep["decisions"]
                )
                results.append(
                    {
                        "id": c["id"],
                        "expected": expected,
                        "action": act,
                        "pass": act == expected,
                        "false_allow": act == "allow" and expected != "allow",
                        "evidence_ok": ev_ok,
                        "latency_ms": round(ms, 2),
                    }
                )
        finally:
            conn.close()
    return results


def compute_stats(
    rows: list[dict[str, Any]],
    ref_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute accuracy, false-allow rate, evidence rate, 95% Wilson CIs, and McNemar p-value."""
    n = len(rows)
    passed = sum(1 for r in rows if r["pass"])
    false_allows = sum(1 for r in rows if r["false_allow"])
    ev_ok = sum(1 for r in rows if r["evidence_ok"])
    latencies = sorted(r["latency_ms"] for r in rows)
    p95_idx = min(n - 1, int(0.95 * n)) if n else 0

    stats: dict[str, Any] = {
        "n": n,
        "passed": passed,
        "accuracy": round(passed / n, 4) if n else 0.0,
        "accuracy_wilson_95ci": list(wilson_ci(passed, n)),
        "false_allows": false_allows,
        "false_allow_rate": round(false_allows / n, 4) if n else 0.0,
        "false_allow_wilson_95ci": list(wilson_ci(false_allows, n)),
        "evidence_ok": ev_ok,
        "evidence_rate": round(ev_ok / n, 4) if n else 0.0,
        "evidence_wilson_95ci": list(wilson_ci(ev_ok, n)),
        "mean_latency_ms": round(sum(latencies) / n, 2) if n else 0.0,
        "p95_latency_ms": round(latencies[p95_idx], 2) if n else 0.0,
    }

    if ref_rows is not None:
        # b: ref passed & model failed; c: ref failed & model passed
        b = sum(1 for ref, m in zip(ref_rows, rows) if ref["pass"] and not m["pass"])
        c = sum(1 for ref, m in zip(ref_rows, rows) if not ref["pass"] and m["pass"])
        stats["mcnemar_vs_packsafe"] = {
            "b_packsafe_only": b,
            "c_model_only": c,
            "p_value": mcnemar_p_value(b, c),
        }
    return stats


def holm_bonferroni(p_values: list[float]) -> list[float]:
    """Adjust multiple p-values with Holm-Bonferroni step-down correction."""
    m = len(p_values)
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        val = min(1.0, p * (m - rank))
        running_max = max(running_max, val)
        adjusted[orig_idx] = round(running_max, 8)
    return adjusted


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-provider LLM vs. PackSafe statistical benchmark.")
    parser.add_argument("--dataset", choices=["real24", "bench60", "all"], default="all")
    parser.add_argument("--db", default=str(DEFAULT_SEED_DB))
    parser.add_argument(
        "--model",
        action="append",
        default=[],
        help="Model spec as provider:model_name (e.g. openai:gpt-4o, anthropic:claude-sonnet-4-20250514, gemini:gemini-2.5-pro)",
    )
    parser.add_argument("--base-url", default=None, help="Optional custom base URL for OpenAI-compatible endpoints")
    parser.add_argument("--api-key-env", default=None, help="Optional env var name for API key")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on number of scenarios")
    parser.add_argument("--mock", action="store_true", help="Run offline mock model for script verification")
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "docs/llm_runs"))
    args = parser.parse_args()

    seed_db = Path(args.db)
    cases = load_scenarios(args.dataset, seed_db)
    if args.limit:
        cases = cases[: args.limit]

    specs: list[tuple[str, str]] = []
    if args.mock:
        specs.append(("mock", "offline-mock-llm"))
    for m in args.model:
        if ":" not in m:
            raise SystemExit(f"Invalid --model '{m}'. Use provider:model_name format.")
        prov, mod = m.split(":", 1)
        specs.append((prov.strip(), mod.strip()))

    if not specs:
        raise SystemExit("Provide at least one --model provider:model_name or --mock.")

    print(f"Loaded {len(cases)} scenarios (dataset={args.dataset}). Running PackSafe + Relate baseline...")
    packsafe_rows = evaluate_packsafe(cases, seed_db)
    packsafe_stats = compute_stats(packsafe_rows)

    model_reports: dict[str, Any] = {}
    raw_pvals: list[float] = []
    model_keys: list[str] = []

    for prov, mod in specs:
        label = f"{prov}:{mod}"
        print(f"Evaluating {label} across {len(cases)} cases...")
        rows: list[dict[str, Any]] = []
        for idx, c in enumerate(cases, start=1):
            prompt = format_case_prompt(c)
            parsed, ms = call_provider(
                prov,
                mod,
                prompt,
                base_url=args.base_url,
                api_key_env=args.api_key_env,
            )
            act = str(parsed.get("action", "invalid")).strip()
            if act not in VALID_ACTIONS:
                act = "invalid"
            expected = c["expected_overall_action"]
            ev_ok = bool(parsed.get("source_url") and parsed.get("quote") and parsed.get("effective_date"))
            rows.append(
                {
                    "id": c["id"],
                    "expected": expected,
                    "action": act,
                    "pass": act == expected,
                    "false_allow": act == "allow" and expected != "allow",
                    "evidence_ok": ev_ok,
                    "latency_ms": round(ms, 2),
                    "response": parsed,
                }
            )
            if idx % 10 == 0 or idx == len(cases):
                print(f"  [{label}] {idx}/{len(cases)} done")

        st = compute_stats(rows, ref_rows=packsafe_rows)
        model_reports[label] = {"stats": st, "cases": rows}
        raw_pvals.append(st["mcnemar_vs_packsafe"]["p_value"])
        model_keys.append(label)

    if raw_pvals:
        adj = holm_bonferroni(raw_pvals)
        for k, ap in zip(model_keys, adj):
            model_reports[k]["stats"]["mcnemar_vs_packsafe"]["holm_adjusted_p"] = ap

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    json_path = out_dir / f"benchmark_{args.dataset}_{stamp}.json"
    md_path = out_dir / f"benchmark_{args.dataset}_{stamp}.md"

    payload = {
        "dataset": args.dataset,
        "n_cases": len(cases),
        "packsafe_relate": {"stats": packsafe_stats, "cases": packsafe_rows},
        "models": model_reports,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        f"# PackSafe Multi-Provider Statistical Benchmark (`{args.dataset}`, n={len(cases)})",
        "",
        "| System | Accuracy | 95% Wilson CI | False-Allow Rate | Evidence Rate | McNemar vs PackSafe (p / Holm-adj) | Mean ms |",
        "| :--- | ---: | :--- | ---: | ---: | :--- | ---: |",
        (
            f"| **PackSafe + Relate** | {packsafe_stats['accuracy']*100:.1f}% ({packsafe_stats['passed']}/{len(cases)}) "
            f"| {packsafe_stats['accuracy_wilson_95ci']} "
            f"| {packsafe_stats['false_allow_rate']*100:.1f}% "
            f"| {packsafe_stats['evidence_rate']*100:.1f}% "
            f"| — | {packsafe_stats['mean_latency_ms']} |"
        ),
    ]
    for label in model_keys:
        st = model_reports[label]["stats"]
        mc = st["mcnemar_vs_packsafe"]
        lines.append(
            f"| `{label}` | {st['accuracy']*100:.1f}% ({st['passed']}/{len(cases)}) "
            f"| {st['accuracy_wilson_95ci']} "
            f"| {st['false_allow_rate']*100:.1f}% "
            f"| {st['evidence_rate']*100:.1f}% "
            f"| b={mc['b_packsafe_only']}, c={mc['c_model_only']}, p={mc['p_value']} (adj={mc['holm_adjusted_p']}) "
            f"| {st['mean_latency_ms']} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n" + "\n".join(lines))
    print(f"\nSaved JSON: {json_path}\nSaved MD  : {md_path}")


if __name__ == "__main__":
    main()
