"""Authoritative open-data ETL for PackSafe topology (OurAirports + OpenFlights).

Fetches global airport, country, and airline datasets from OurAirports and
OpenFlights, normalizes ISO country codes (mapping GB -> UK and assigning EU
member states to bloc_code='EU'), and merges them into data/rules/topology.json
while preserving all existing curated entries and seed_itinerary.
"""

from __future__ import annotations

import csv
import io
import json
import urllib.request
from pathlib import Path
from typing import Any

OURAIRPORTS_AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
OURAIRPORTS_COUNTRIES_URL = "https://davidmegginson.github.io/ourairports-data/countries.csv"
OPENFLIGHTS_AIRLINES_URL = "https://raw.githubusercontent.com/jpatokal/openflights/master/data/airlines.dat"

EU_MEMBER_CODES = {
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR",
    "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
    "PL", "PT", "RO", "SK", "SI", "ES", "SE",
}


def _fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "PackSafe-ETL/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _normalize_country_code(iso_code: str) -> str:
    code = (iso_code or "").strip().upper()
    if code == "GB":
        return "UK"
    return code


def _ascii_clean(text: str) -> str:
    """Keep printable ASCII/Latin text clean for English-only validation."""
    return " ".join(text.replace("\u3000", " ").split()).strip()


def fetch_and_merge_topology(
    topology_path: Path,
    *,
    max_airports: int = 3500,
    max_airlines: int = 250,
) -> dict[str, Any]:
    """Fetch OurAirports & OpenFlights data and merge into topology_path."""
    existing = json.loads(topology_path.read_text(encoding="utf-8"))

    countries_by_code: dict[str, dict[str, Any]] = {
        c["code"]: dict(c) for c in existing.get("countries", [])
    }
    airports_by_code: dict[str, dict[str, Any]] = {
        a["code"]: dict(a) for a in existing.get("airports", [])
    }
    airlines_by_code: dict[str, dict[str, Any]] = {
        a["code"]: dict(a) for a in existing.get("airlines", [])
    }

    # 1. Countries from OurAirports
    countries_csv = _fetch_text(OURAIRPORTS_COUNTRIES_URL)
    for row in csv.DictReader(io.StringIO(countries_csv)):
        raw_code = (row.get("code") or "").strip().upper()
        name = _ascii_clean(row.get("name") or "")
        if not raw_code or not name or len(raw_code) != 2 or raw_code == "ZZ":
            continue
        code = _normalize_country_code(raw_code)
        if code not in countries_by_code:
            entry: dict[str, Any] = {"code": code, "name": name}
            if code in EU_MEMBER_CODES:
                entry["bloc_code"] = "EU"
            countries_by_code[code] = entry
        elif code in EU_MEMBER_CODES and "bloc_code" not in countries_by_code[code]:
            countries_by_code[code]["bloc_code"] = "EU"

    # 2. Airports from OurAirports (scheduled commercial / large & medium with IATA)
    airports_csv = _fetch_text(OURAIRPORTS_AIRPORTS_URL)
    candidates: list[tuple[int, dict[str, Any]]] = []
    for row in csv.DictReader(io.StringIO(airports_csv)):
        iata = (row.get("iata_code") or "").strip().upper()
        if len(iata) != 3 or not iata.isalpha():
            continue
        ap_type = (row.get("type") or "").strip()
        scheduled = (row.get("scheduled_service") or "").strip().lower()
        if ap_type not in {"large_airport", "medium_airport"} and scheduled != "yes":
            continue
        country_code = _normalize_country_code(row.get("iso_country") or "")
        if not country_code or country_code not in countries_by_code:
            continue
        name = _ascii_clean(row.get("name") or "")
        if not name:
            continue
        priority = 0 if ap_type == "large_airport" else (1 if ap_type == "medium_airport" else 2)
        candidates.append(
            (
                priority,
                {
                    "code": iata,
                    "name": name,
                    "country_code": country_code,
                },
            )
        )

    candidates.sort(key=lambda pair: (pair[0], pair[1]["code"]))
    for _, ap in candidates:
        if len(airports_by_code) >= max_airports:
            break
        if ap["code"] not in airports_by_code:
            airports_by_code[ap["code"]] = ap

    # 3. Airlines from OpenFlights (active airlines with 2-char IATA code)
    airlines_dat = _fetch_text(OPENFLIGHTS_AIRLINES_URL)
    for row in csv.reader(io.StringIO(airlines_dat)):
        if len(airlines_by_code) >= max_airlines:
            break
        if len(row) < 8:
            continue
        name = _ascii_clean(row[1])
        iata = (row[3] or "").strip().upper()
        active = (row[7] or "").strip().upper()
        if active != "Y" or len(iata) != 2 or not iata.isalnum():
            continue
        if not name or name in {"-", "N/A", "Unknown"}:
            continue
        if iata not in airlines_by_code:
            airlines_by_code[iata] = {
                "code": iata,
                "name": name,
                "baseline": "IATA",
            }

    merged = dict(existing)
    merged["countries"] = sorted(countries_by_code.values(), key=lambda x: x["code"])
    merged["airports"] = sorted(airports_by_code.values(), key=lambda x: x["code"])
    merged["airlines"] = sorted(airlines_by_code.values(), key=lambda x: x["code"])

    topology_path.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "countries": len(merged["countries"]),
        "airports": len(merged["airports"]),
        "airlines": len(merged["airlines"]),
    }


def main() -> None:
    stats = fetch_and_merge_topology(Path("data/rules/topology.json"))
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
