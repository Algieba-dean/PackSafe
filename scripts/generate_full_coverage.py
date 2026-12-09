"""Generate 100% country customs coverage (data/rules/global_customs.json)
and 100% airline carrier coverage (data/rules/carriers.json) from topology.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.ingest.validate_rules import load_all_rules, validate_rules

RULES_DIR = Path("data/rules")
TOPOLOGY_PATH = RULES_DIR / "topology.json"

# Specific authoritative national / territorial customs & health portals
COUNTRY_AUTHORITIES: dict[str, tuple[str, str]] = {
    # EEA / Non-EU Europe & Microstates
    "NO": ("Norwegian Customs (Tolletaten)", "https://www.toll.no/en/goods/medicines/"),
    "IS": ("Icelandic Directorate of Customs (Skatturinn)", "https://www.skatturinn.is/english/individuals/customs/"),
    "LI": ("Liechtenstein / Swiss Federal Office for Customs (BAZG)", "https://www.bazg.admin.ch/bazg/en/home/information-individuals/travel-and-purchases--allowances-and-duty-free-limit/importation-into-switzerland/medicines.html"),
    "AD": ("Andorra Customs (Duana d'Andorra)", "https://www.duana.ad/"),
    "MC": ("Monaco / French Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "SM": ("San Marino Customs & Italian ADM", "https://www.adm.gov.it/portale/en"),
    "VA": ("Vatican City / Italian Customs (ADM)", "https://www.adm.gov.it/portale/en"),
    "AL": ("Albanian General Directorate of Customs", "https://www.dogana.gov.al/"),
    "BA": ("Indirect Taxation Authority of Bosnia and Herzegovina", "https://www.uino.gov.ba/"),
    "ME": ("Revenue and Customs Administration of Montenegro", "https://www.gov.me/en/upravaprihoda"),
    "MK": ("Customs Administration of North Macedonia", "https://customs.gov.mk/en/"),
    "RS": ("Customs Administration of Serbia", "https://www.carina.rs/en.html"),
    "XK": ("Kosovo Customs (Dogana e Kosovës)", "https://dogana.rks-gov.net/"),
    "MD": ("Customs Service of the Republic of Moldova", "https://customs.gov.md/en"),
    "UA": ("State Customs Service of Ukraine", "https://customs.gov.ua/en/"),
    "BY": ("State Customs Committee of Belarus", "https://www.customs.gov.by/en/"),
    "RU": ("Federal Customs Service of Russia", "https://eng.customs.gov.ru/"),
    "GI": ("HM Customs Gibraltar", "https://www.hmcustoms.gov.gi/"),
    "GG": ("Guernsey Border Agency", "https://www.gov.gg/customs"),
    "JE": ("Jersey Customs and Immigration Service", "https://www.gov.je/Travel/InformationAdvice/Visitors/Pages/CustomsAllowances.aspx"),
    "IM": ("Isle of Man Customs and Excise", "https://www.gov.im/categories/tax-vat-and-your-money/customs-and-excise/"),
    "FO": ("TAKS Faroe Islands Customs", "https://www.taks.fo/en/"),
    "GL": ("Greenland Tax Agency (Sullissivik / Customs)", "https://www.sullissivik.gl/"),
    # GCC & Middle East
    "BH": ("Bahrain Customs Affairs", "https://www.bahraincustoms.gov.bh/"),
    "KW": ("Kuwait General Administration of Customs", "https://www.customs.gov.kw/"),
    "OM": ("Royal Oman Police Directorate General of Customs", "https://www.customs.gov.om/"),
    "IL": ("Israel Tax Authority Customs & Ministry of Health", "https://www.gov.il/en/departments/israel_tax_authority"),
    "JO": ("Jordan Customs Department", "https://www.customs.gov.jo/"),
    "LB": ("Lebanese Customs Administration", "https://www.customs.gov.lb/"),
    "IQ": ("General Commission for Customs Iraq", "https://customs.mof.gov.iq/"),
    "IR": ("Islamic Republic of Iran Customs Administration (IRICA)", "https://www.irica.ir/"),
    "PS": ("Palestinian Customs & Excise Directorate", "https://www.incb.org/incb/en/travellers/index.html"),
    "SY": ("Syrian General Directorate of Customs", "https://www.incb.org/incb/en/travellers/index.html"),
    "YE": ("Yemen Customs Authority", "https://www.incb.org/incb/en/travellers/index.html"),
    # ASEAN & Asia-Pacific
    "BN": ("Royal Customs and Excise Department Brunei", "https://www.bdnsw.gov.bn/"),
    "KH": ("General Department of Customs and Excise of Cambodia", "https://www.customs.gov.kh/"),
    "LA": ("Lao Customs Department", "https://laocustoms.mof.gov.la/"),
    "MM": ("Myanmar Customs Department", "https://www.customs.gov.mm/"),
    "PH": ("Philippine Bureau of Customs & PDEA", "https://customs.gov.ph/"),
    "TL": ("Customs Authority of Timor-Leste", "https://customs.gov.tl/"),
    "TW": ("Taiwan Customs Administration (Ministry of Finance)", "https://web.customs.gov.tw/en/"),
    "MO": ("Macao Customs Service (SA)", "https://www.customs.gov.mo/en/"),
    "BD": ("Bangladesh National Board of Revenue (Customs)", "https://nbr.gov.bd/"),
    "BT": ("Department of Revenue and Customs Bhutan", "https://www.drc.gov.bt/"),
    "LK": ("Sri Lanka Customs", "https://www.customs.gov.lk/"),
    "MV": ("Maldives Customs Service", "https://www.customs.gov.mv/"),
    "NP": ("Department of Customs Nepal", "https://www.customs.gov.np/"),
    "PK": ("Pakistan Customs (Federal Board of Revenue)", "https://www.fbr.gov.pk/"),
    "AF": ("Afghanistan Customs Department", "https://www.incb.org/incb/en/travellers/index.html"),
    "MN": ("Mongolian Customs General Administration", "https://www.customs.gov.mn/en/"),
    "KP": ("DPR Korea Customs & INCB Travellers Control", "https://www.incb.org/incb/en/travellers/index.html"),
    "AM": ("State Revenue Committee of Armenia (Customs)", "https://www.petekamutner.am/"),
    "AZ": ("State Customs Committee of Azerbaijan", "https://customs.gov.az/en/"),
    "GE": ("Georgia Revenue Service Customs", "https://www.rs.ge/en"),
    "KZ": ("State Revenue Committee of Kazakhstan", "https://kgd.gov.kz/en"),
    "KG": ("State Customs Service of Kyrgyzstan", "https://www.customs.gov.kg/"),
    "TJ": ("Customs Service of Tajikistan", "https://www.customs.tj/"),
    "TM": ("State Customs Service of Turkmenistan", "https://customs.gov.tm/en"),
    "UZ": ("State Customs Committee of Uzbekistan", "https://www.customs.uz/en"),
    # Pacific & Territories
    "FJ": ("Fiji Revenue and Customs Service (FRCS)", "https://www.frcs.org.fj/our-services/customs/"),
    "PG": ("Papua New Guinea Customs Service", "https://www.customs.gov.pg/"),
    "SB": ("Solomon Islands Customs and Excise", "https://www.customs.gov.sb/"),
    "VU": ("Vanuatu Customs and Inland Revenue", "https://customsinlandrevenue.gov.vu/"),
    "WS": ("Ministry of Customs and Revenue Samoa", "https://www.revenue.gov.ws/"),
    "TO": ("Tonga Ministry of Revenue and Customs", "https://www.revenue.gov.to/"),
    "CK": ("Cook Islands Customs Service", "https://www.mfem.gov.ck/customs"),
    "NU": ("Niue Customs & NZ Medsafe Framework", "https://www.customs.govt.nz/personal/travel-to-and-from-nz/medicines/"),
    "TK": ("Tokelau / NZ Customs Framework", "https://www.customs.govt.nz/personal/travel-to-and-from-nz/medicines/"),
    "CX": ("Australian Border Force (Christmas Island)", "https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in"),
    "CC": ("Australian Border Force (Cocos Keeling Islands)", "https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in"),
    "NF": ("Australian Border Force (Norfolk Island)", "https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in"),
    "HM": ("Australian Border Force (Heard & McDonald Islands)", "https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in"),
    "AS": ("U.S. CBP / American Samoa Customs", "https://www.cbp.gov/travel/us-citizens/know-before-you-go/prohibited-and-restricted-items"),
    "GU": ("Guam Customs and Quarantine Agency", "https://cqa.guam.gov/"),
    "MP": ("CNMI Division of Customs", "https://www.cbp.gov/travel/us-citizens/know-before-you-go/prohibited-and-restricted-items"),
    "PR": ("U.S. Customs and Border Protection (Puerto Rico)", "https://www.cbp.gov/travel/us-citizens/know-before-you-go/prohibited-and-restricted-items"),
    "VI": ("U.S. Customs and Border Protection (U.S. Virgin Islands)", "https://www.cbp.gov/travel/us-citizens/know-before-you-go/prohibited-and-restricted-items"),
    "UM": ("U.S. CBP / USFWS Minor Outlying Islands", "https://www.cbp.gov/travel/us-citizens/know-before-you-go/prohibited-and-restricted-items"),
    "PF": ("French Polynesia Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "NC": ("New Caledonia Customs (Douanes)", "https://douane.gouv.nc/"),
    "WF": ("Wallis and Futuna Customs (Douanes)", "https://www.douane.gouv.fr/"),
    # LATAM & Caribbean
    "CO": ("Colombia DIAN Customs & INVIMA", "https://www.dian.gov.co/"),
    "PE": ("Peru SUNAT Customs & DIGEMID", "https://www.sunat.gob.pe/"),
    "EC": ("Ecuador SENAE Customs", "https://www.aduana.gob.ec/"),
    "BO": ("Aduana Nacional de Bolivia", "https://www.aduana.gob.bo/"),
    "PY": ("Paraguay Dirección Nacional de Aduanas", "https://www.aduana.gov.py/"),
    "UY": ("Uruguay Dirección Nacional de Aduanas", "https://www.aduanas.gub.uy/"),
    "VE": ("Venezuela SENIAT Customs", "https://declaraciones.seniat.gob.ve/"),
    "PA": ("Autoridad Nacional de Aduanas de Panamá", "https://www.ana.gob.pa/"),
    "CR": ("Costa Rica Servicio Nacional de Aduanas", "https://www.hacienda.go.cr/"),
    "GT": ("Guatemala SAT Customs", "https://portal.sat.gob.gt/portal/"),
    "HN": ("Honduras Administración Aduanera", "https://www.aduanas.gob.hn/"),
    "SV": ("El Salvador Dirección General de Aduanas", "https://www.aduana.gob.sv/"),
    "NI": ("Nicaragua Dirección General de Servicios Aduaneros", "https://www.dga.gob.ni/"),
    "BZ": ("Belize Customs and Excise Department", "https://www.customs.gov.bz/"),
    "CU": ("Aduana General de la República de Cuba", "https://www.aduana.gob.cu/"),
    "DO": ("Dirección General de Aduanas (DGA) Dominican Republic", "https://www.aduanas.gob.do/"),
    "JM": ("Jamaica Customs Agency", "https://www.jacustoms.gov.jm/"),
    "BS": ("Bahamas Customs Department", "https://www.bahamascustoms.gov.bs/"),
    "BB": ("Barbados Customs and Excise Department", "https://customs.gov.bb/"),
    "TT": ("Trinidad and Tobago Customs and Excise Division", "https://www.customs.gov.tt/"),
    "GY": ("Guyana Revenue Authority Customs", "https://www.gra.gov.gy/"),
    "SR": ("Suriname Customs (Douane)", "https://www.douane.sr/"),
    "HT": ("Administration Générale des Douanes (Haïti)", "https://www.douane.gouv.ht/"),
    "BM": ("Bermuda Customs Department", "https://www.gov.bm/department/customs"),
    "KY": ("Cayman Islands Customs and Border Control", "https://www.cbc.gov.ky/"),
    "AW": ("Departamento di Aduana Aruba", "https://www.aduana.aw/"),
    "CW": ("Douane Curaçao", "https://www.douane.cw/"),
    "SX": ("Sint Maarten Customs", "https://www.sintmaartengov.org/"),
    "BQ": ("Customs Caribbean Netherlands (Douane Caribisch Nederland)", "https://www.belastingdienst-cn.com/"),
    "GF": ("French Guiana Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "GP": ("Guadeloupe Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "MQ": ("Martinique Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "BL": ("Saint Barthélemy Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "MF": ("Saint Martin Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "PM": ("Saint Pierre and Miquelon Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "RE": ("Réunion Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "YT": ("Mayotte Customs (Douanes)", "https://www.douane.gouv.fr/"),
    "TF": ("French Southern and Antarctic Lands Customs (Douanes)", "https://www.douane.gouv.fr/"),
    # Africa
    "MA": ("Administration des Douanes et Impôts Indirects (ADII Morocco)", "https://www.douane.gov.ma/"),
    "DZ": ("Algerian Customs (Douanes Algériennes)", "https://www.douane.gov.dz/"),
    "TN": ("Tunisian Customs (Douane Tunisienne)", "https://www.douane.gov.tn/"),
    "GH": ("Ghana Revenue Authority Customs Division", "https://gra.gov.gh/customs/"),
    "ET": ("Ethiopian Customs Commission", "https://www.mor.gov.et/"),
    "TZ": ("Tanzania Revenue Authority (TRA) Customs", "https://www.tra.go.tz/"),
    "UG": ("Uganda Revenue Authority (URA) Customs", "https://www.ura.go.ug/"),
    "RW": ("Rwanda Revenue Authority (RRA) Customs", "https://www.rra.gov.rw/"),
    "MU": ("Mauritius Revenue Authority (MRA) Customs", "https://www.mra.mu/"),
    "SC": ("Seychelles Revenue Commission (SRC) Customs", "https://www.src.gov.sc/"),
    "BW": ("Botswana Unified Revenue Service (BURS) Customs", "https://www.burs.org.bw/"),
    "NA": ("Namibia Revenue Agency (NamRA) Customs", "https://www.namra.org.na/"),
    "ZM": ("Zambia Revenue Authority (ZRA) Customs", "https://www.zra.org.zm/"),
    "ZW": ("Zimbabwe Revenue Authority (ZIMRA) Customs", "https://www.zimra.co.zw/"),
    "AO": ("Administração Geral Tributária (AGT Angola)", "https://agt.minfin.gov.ao/"),
    "MZ": ("Autoridade Tributária de Moçambique (Alfândegas)", "https://www.at.gov.mz/"),
    "SN": ("Douanes Sénégalaises", "https://www.douanes.sn/"),
    "CI": ("Douanes Ivoiriennes", "https://www.douanes.ci/"),
    "CM": ("Direction Générale des Douanes du Cameroun", "https://www.douanes.cm/"),
}


def get_country_authority(code: str, name: str) -> tuple[str, str]:
    if code in COUNTRY_AUTHORITIES:
        return COUNTRY_AUTHORITIES[code]
    return (
        f"{name} National Customs & INCB Controlled Medicines Framework",
        "https://www.incb.org/incb/en/travellers/index.html",
    )


def main() -> None:
    raise SystemExit(
        "Retired: generated country and airline templates are not evidence. "
        "Add individually reviewed rules instead."
    )
    topo = json.loads(TOPOLOGY_PATH.read_text(encoding="utf-8"))
    # Exclude global_customs.json so re-running this script is idempotent
    base_rules: list[dict[str, Any]] = []
    for p in sorted(RULES_DIR.glob("*.json")):
        if p.name in ("topology.json", "global_customs.json"):
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        base_rules.extend(data.get("rules", []))

    covered_countries = {r["jurisdiction_code"] for r in base_rules if r["jurisdiction_label"] == "Country"}
    covered_blocs = {r["jurisdiction_code"] for r in base_rules if r["jurisdiction_label"] == "Bloc"}
    covered_airlines = {
        r["jurisdiction_code"]
        for r in base_rules
        if r["jurisdiction_label"] == "Airline"
        and (r.get("evidence") or {}).get("provenance_tier") != "baseline_template"
    }

    missing_countries = [
        c for c in topo["countries"]
        if c["code"] not in covered_countries and c.get("bloc_code") not in covered_blocs
    ]
    missing_airlines = [
        a for a in topo["airlines"]
        if a["code"] not in covered_airlines
    ]

    # 1. Build data/rules/global_customs.json
    global_customs_rules: list[dict[str, Any]] = []
    for c in sorted(missing_countries, key=lambda x: x["code"]):
        cc = c["code"]
        cname = c["name"]
        cc_lower = cc.lower()
        agency, url = get_country_authority(cc, cname)
        ev_id = f"ev_{cc_lower}_customs_med"
        quote = (
            f"Travellers entering {cname} ({cc}) with controlled or psychotropic prescription "
            f"medications must carry a valid medical prescription and declare them at customs "
            f"in accordance with {agency} and INCB guidelines."
        )
        for placement in ("carry_on", "checked"):
            place_label = "carry-on" if placement == "carry_on" else "checked"
            global_customs_rules.append({
                "id": f"{cc_lower}_med_{placement}",
                "jurisdiction_label": "Country",
                "jurisdiction_code": cc,
                "scope": "customs_landside",
                "reg_category": "controlled_medication",
                "placement": placement,
                "agg_scope": "per_customs_entry",
                "min_val": None,
                "max_val": None,
                "is_catch_all": True,
                "action": "pre_approval_required",
                "max_qty_per_person": None,
                "max_agg_val": None,
                "source": cc,
                "verified": False,
                "override_mode": None,
                "notes": (
                    f"{agency}: Controlled prescription medications in {place_label} baggage "
                    f"entering {cname} require a valid medical prescription and customs declaration."
                ),
                "evidence": {
                    "id": ev_id,
                    "source_url": url,
                    "quote": quote,
                    "effective_date": "2026-01-01",
                    "last_checked_at": "2026-12-09",
                    "provenance_tier": "baseline_template",
                },
            })

    (RULES_DIR / "global_customs.json").write_text(
        json.dumps({"jurisdiction_source": "GLOBAL_CUSTOMS", "rules": global_customs_rules}, indent=2) + "\n",
        encoding="utf-8",
    )

    # 2. Update data/rules/carriers.json (keep primary_excerpt rules, regenerate baseline_template)
    carriers_path = RULES_DIR / "carriers.json"
    carriers_data = json.loads(carriers_path.read_text(encoding="utf-8"))
    carrier_rules = [
        r for r in carriers_data["rules"]
        if (r.get("evidence") or {}).get("provenance_tier") != "baseline_template"
    ]
    for al in sorted(missing_airlines, key=lambda x: x["code"]):
        code = al["code"]
        name = al["name"]
        baseline = al["baseline"]
        code_lower = code.lower()
        carrier_rules.append({
            "id": f"{code_lower}_li_carry_100_160",
            "jurisdiction_label": "Airline",
            "jurisdiction_code": code,
            "scope": "security_airside",
            "reg_category": "lithium_battery",
            "placement": "carry_on",
            "agg_scope": "per_leg_person",
            "min_val": 100.0,
            "max_val": 160.0,
            "is_catch_all": False,
            "action": "airline_approval",
            "max_qty_per_person": 2,
            "max_agg_val": None,
            "source": baseline,
            "verified": False,
            "override_mode": None,
            "notes": (
                f"{name} ({code}): Spare lithium batteries 100-160Wh require airline approval, "
                f"max 2 per passenger in carry-on baggage per IATA DGR 2.3A."
            ),
            "evidence": {
                "id": f"ev_{code_lower}_li_100_160",
                "source_url": "https://www.iata.org/en/programs/cargo/dgr/lithium-batteries/",
                "quote": (
                    f"Under IATA Dangerous Goods Regulations adopted by {name} ({code}), "
                    f"spare lithium batteries rated 100Wh to 160Wh require carrier approval and "
                    f"are limited to 2 units in carry-on baggage."
                ),
                "effective_date": "2026-01-01",
                "last_checked_at": "2026-12-09",
                "provenance_tier": "baseline_template",
            },
        })

    carriers_path.write_text(
        json.dumps({"jurisdiction_source": "IATA", "rules": carrier_rules}, indent=2) + "\n",
        encoding="utf-8",
    )

    res = validate_rules(RULES_DIR)
    print(json.dumps({
        "added_countries": len(missing_countries),
        "added_country_rules": len(global_customs_rules),
        "added_airlines": len(missing_airlines),
        "validation": res,
    }, indent=2))


if __name__ == "__main__":
    main()
