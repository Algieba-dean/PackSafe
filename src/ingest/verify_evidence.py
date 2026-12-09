"""Compare a recorded quotation with a locally supplied source snapshot.

This checks text containment, not authenticity, legal applicability, or currency.
The reviewer must obtain the snapshot from the source URL and preserve its origin.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from pypdf import PdfReader

from src.ingest.validate_rules import load_all_rules


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(
        str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"})
    )
    text = re.sub(r"\s+", " ", text).strip().casefold()
    return re.sub(r"\s+([.,;:!?])", r"\1", text)


def visible_text(snapshot: bytes, *, html: bool = False) -> str:
    if snapshot.startswith(b"%PDF"):
        reader = PdfReader(io.BytesIO(snapshot))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    text = snapshot.decode("utf-8", errors="strict")
    if html:
        parser = _VisibleText()
        parser.feed(text)
        text = " ".join(parser.parts)
    return text


def compare_snapshot(evidence: dict[str, Any], snapshot: bytes, *, html: bool = False) -> dict[str, Any]:
    """Check exact_quote against a supplied snapshot without promoting a rule."""
    text = visible_text(snapshot, html=html)
    quote = evidence.get("exact_quote")
    normalized_quote = normalize_text(quote) if isinstance(quote, str) else ""
    matched = bool(normalized_quote) and normalized_quote in normalize_text(text)
    return {
        "evidence_id": evidence.get("id"),
        "source_url": evidence.get("source_url"),
        "snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
        "quote_status": "match" if matched else ("missing_quote" if not normalized_quote else "mismatch"),
        "scope": "Text containment only; snapshot origin, applicability, and currency require independent review.",
    }


def make_cache_record(evidence: dict[str, Any], snapshot: bytes, *, html: bool) -> dict[str, Any]:
    comparison = compare_snapshot(evidence, snapshot, html=html)
    if comparison["quote_status"] != "match":
        raise ValueError(f"Cannot cache {evidence.get('id')}: exact quotation was not found")
    text = normalize_text(visible_text(snapshot, html=html))
    quote = normalize_text(evidence["exact_quote"])
    start = text.index(quote)
    return {
        "evidence_id": evidence["id"],
        "url": evidence["source_url"],
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "snapshot_sha256": comparison["snapshot_sha256"],
        "quote": evidence["exact_quote"],
        "normalized_context": text[max(0, start - 200):start + len(quote) + 200],
    }


def check_cache(evidence: dict[str, Any], cache_dir: Path) -> dict[str, Any]:
    """Check a saved excerpt, not the source's authenticity or legal meaning."""
    evidence_id = str(evidence.get("id") or "")
    result: dict[str, Any] = {"evidence_id": evidence_id, "status": "invalid"}
    if not re.fullmatch(r"[A-Za-z0-9_-]+", evidence_id):
        return {**result, "reason": "invalid evidence id"}
    path = cache_dir / f"{evidence_id}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        quote = evidence.get("exact_quote")
        if not isinstance(quote, str) or not quote.strip():
            raise ValueError("missing exact quote")
        if record.get("evidence_id") != evidence_id or record.get("url") != evidence.get("source_url"):
            raise ValueError("cache identity or URL does not match evidence")
        if urlparse(str(record.get("url") or "")).scheme != "https":
            raise ValueError("source URL must use HTTPS")
        if record.get("quote") != quote:
            raise ValueError("cache quote does not match evidence")
        if not re.fullmatch(r"[0-9a-f]{64}", str(record.get("snapshot_sha256") or "")):
            raise ValueError("invalid snapshot hash")
        retrieved = datetime.fromisoformat(str(record.get("retrieved_at") or ""))
        if retrieved.tzinfo is None:
            raise ValueError("retrieval timestamp must include a timezone")
        if normalize_text(quote) not in str(record.get("normalized_context") or ""):
            raise ValueError("quote is missing from cached context")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return {**result, "reason": str(exc)}
    return {**result, "status": "match", "snapshot_sha256": record["snapshot_sha256"],
            "retrieved_at": record["retrieved_at"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-dir", type=Path, default=Path("data/rules"))
    parser.add_argument("--evidence-id")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path, help="Locally obtained UTF-8 HTML or text")
    source.add_argument("--live", action="store_true", help="Retrieve source URLs over HTTPS")
    source.add_argument("--cache", action="store_true", help="Check retained excerpt records offline")
    parser.add_argument("--cache-dir", type=Path, default=Path("data/evidence_cache"))
    parser.add_argument("--write-cache", action="store_true", help="Save matching excerpts from --live or --snapshot")
    parser.add_argument("--strict", action="store_true", help="Require each primary evidence record to pass")
    parser.add_argument("--html", action="store_true", help="Extract visible text from an HTML snapshot")
    args = parser.parse_args()

    if args.snapshot and not args.evidence_id:
        parser.error("--snapshot requires --evidence-id")
    if args.write_cache and args.cache:
        parser.error("--write-cache requires --live or --snapshot")
    records: dict[str, dict[str, Any]] = {}
    for rule in load_all_rules(args.rules_dir):
        ev = rule.get("evidence") or {}
        if args.evidence_id and ev.get("id") != args.evidence_id:
            continue
        if not args.evidence_id and ev.get("provenance_tier") != "primary_excerpt":
            continue
        eid = ev.get("id")
        if eid in records and records[eid] != ev:
            parser.error(f"Evidence id has conflicting records: {eid}")
        records[eid] = ev
    if not records:
        parser.error("No matching evidence records")
    results = []
    for eid, ev in records.items():
        if args.cache:
            result = check_cache(ev, args.cache_dir)
            if args.strict and result["status"] == "match":
                if (ev.get("verification_status") != "verbatim_verified"
                    or not ev.get("publisher") or not ev.get("quote_locator")
                    or ev.get("date_basis") not in {"stated_effective", "page_last_updated", "retrieved"}
                    or ev.get("retrieved_at") != result.get("retrieved_at")
                    or ev.get("snapshot_sha256") != result["snapshot_sha256"]):
                    result = {**result, "status": "invalid", "reason": "missing or inconsistent review metadata"}
            results.append(result)
            continue
        try:
            if args.live:
                url = ev.get("source_url") or ""
                if urlparse(url).scheme != "https":
                    raise ValueError("live retrieval requires HTTPS")
                req = Request(url, headers={
                    "User-Agent": "Mozilla/5.0 PackSafe evidence review",
                    "Referer": f"{urlparse(url).scheme}://{urlparse(url).netloc}/",
                })
                with urlopen(req, timeout=30) as response:
                    if urlparse(response.geturl()).scheme != "https":
                        raise ValueError("source redirected to a non-HTTPS URL")
                    snapshot = response.read()
                is_html = True
            else:
                snapshot = args.snapshot.read_bytes()
                is_html = args.html
            result = compare_snapshot(ev, snapshot, html=is_html)
            if args.write_cache and result["quote_status"] == "match":
                if not re.fullmatch(r"[A-Za-z0-9_-]+", eid):
                    raise ValueError("invalid evidence id")
                record = make_cache_record(ev, snapshot, html=is_html)
                args.cache_dir.mkdir(parents=True, exist_ok=True)
                (args.cache_dir / f"{eid}.json").write_text(
                    json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            results.append(result)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            results.append({"evidence_id": eid, "quote_status": "unreachable", "reason": str(exc)})
    output = results[0] if args.evidence_id else {
        "results": results,
        "scope": "Offline caches and text matches do not establish source authenticity, legal applicability, or current validity.",
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0 if all(r.get("status", r.get("quote_status")) == "match" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
