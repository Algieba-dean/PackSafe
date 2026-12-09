"""Compare a recorded quotation with a locally supplied source snapshot.

This checks text containment, not authenticity, legal applicability, or currency.
The reviewer must obtain the snapshot from the source URL and preserve its origin.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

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


def compare_snapshot(evidence: dict[str, Any], snapshot: bytes, *, html: bool = False) -> dict[str, Any]:
    """Check exact_quote against a supplied snapshot without promoting a rule."""
    text = snapshot.decode("utf-8", errors="strict")
    if html:
        parser = _VisibleText()
        parser.feed(text)
        text = " ".join(parser.parts)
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-dir", type=Path, default=Path("data/rules"))
    parser.add_argument("--evidence-id", required=True)
    parser.add_argument("--snapshot", type=Path, required=True, help="Locally obtained UTF-8 HTML or text")
    parser.add_argument("--html", action="store_true", help="Extract visible text from an HTML snapshot")
    args = parser.parse_args()

    evidence = [rule["evidence"] for rule in load_all_rules(args.rules_dir)
                if rule.get("evidence", {}).get("id") == args.evidence_id]
    if not evidence:
        parser.error(f"Unknown evidence id: {args.evidence_id}")
    if any(entry != evidence[0] for entry in evidence[1:]):
        parser.error(f"Evidence id has conflicting records: {args.evidence_id}")
    result = compare_snapshot(evidence[0], args.snapshot.read_bytes(), html=args.html)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["quote_status"] == "match" else 1


if __name__ == "__main__":
    raise SystemExit(main())
