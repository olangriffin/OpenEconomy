"""Read-only coverage audit. No raw company names/addresses leave this machine.

Run from repository root:
  python assess_coverage.py
  python -m pip install overturemaps ijson
  overturemaps download --bbox=-10.7,51.3,-5.3,55.5 --type=place -f geojson -o data/places.geojson
  python assess_coverage.py --places data/places.geojson

The bounding box includes Northern Ireland and sea; only explicit IE address
country codes are included in the conservative matching sample. Unknown country
records are counted separately. Places include non-business amenities.
Exact normalized name + full Eircode matches are candidates, not verified links.
"""
import argparse
import csv
import io
import json
import re
import sqlite3
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from store import county

EIRCODE = re.compile(r"(?<![A-Z0-9])(?:[AC-FHKNPRTV-Y][0-9]{2}|D6W)\s?[0-9AC-FHKNPRTV-Y]{4}(?![A-Z0-9])", re.I)

def codes(value):
    return {re.sub(r"\s+", "", m.group().upper()) for m in EIRCODE.finditer(str(value or ""))}

def norm(value):
    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))

def present(value):
    return bool(str(value or "").strip())

def filled(value):
    return value is not None and value != "" and value != [] and value != {}

def cro_audit(path):
    all_fields, normal_fields, statuses = Counter(), Counter(), Counter()
    name_ids, name_postcode_ids = defaultdict(set), defaultdict(set)
    totals = Counter()
    with zipfile.ZipFile(path) as archive:
        members = [x for x in archive.namelist() if x.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError("Expected one CSV in CRO archive")
        with archive.open(members[0]) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fields = reader.fieldnames or []
            if not {"company_num", "company_name", "company_status"} <= set(fields):
                raise ValueError("Unexpected CRO schema")
            address_fields = [f for f in fields if "address" in f.lower() or "eircode" in f.lower() or "postcode" in f.lower()]
            for row in reader:
                totals["source_rows"] += 1
                status = (row["company_status"] or "").strip()
                statuses[status or "Unknown"] += 1
                normal = status.casefold() == "normal"
                all_fields.update(f for f in fields if present(row.get(f)))
                if not normal:
                    continue
                totals["normal_source_rows"] += 1
                normal_fields.update(f for f in fields if present(row.get(f)))
                if county(row):
                    totals["normal_county_recognised"] += 1
                if any(present(row.get(f)) for f in address_fields):
                    totals["normal_any_address_field"] += 1
                postcodes = set().union(*(codes(row.get(f)) for f in address_fields))
                if postcodes:
                    totals["normal_eircode_pattern_found"] += 1
                name, ident = norm(row["company_name"]), str(row["company_num"] or "").strip()
                if name and ident:
                    name_ids[name].add(ident)
                    for code in postcodes:
                        name_postcode_ids[name, code].add(ident)
    return {
        "totals": dict(totals),
        "status_counts_trimmed_source_rows": dict(statuses.most_common()),
        "field_completeness": {f: {"all_rows_populated": all_fields[f], "normal_rows_populated": normal_fields[f]} for f in fields},
        "address_fields": address_fields,
        "note": "Source-row counts, not deduplicated company counts. Normal is registration status, not proof of trading. Eircode pattern is not address verification."
    }, name_ids, name_postcode_ids

def database_audit(path):
    if not path.is_file():
        return {"available": False}
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        return {
            "unique_companies": db.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
            "normal_unique_companies": db.execute("SELECT COUNT(*) FROM companies WHERE lower(trim(status))='normal'").fetchone()[0],
            "normal_county_known": db.execute("SELECT COUNT(*) FROM companies WHERE lower(trim(status))='normal' AND county IS NOT NULL AND trim(county)<>''").fetchone()[0],
            "normal_sector_known": db.execute("SELECT COUNT(*) FROM companies WHERE lower(trim(status))='normal' AND sector NOT IN ('Unclassified','Unknown','')").fetchone()[0],
        }

def places_audit(path, name_ids, name_postcode_ids):
    try:
        import ijson
    except ImportError:
        raise SystemExit("Install ijson first: python -m pip install ijson")
    totals, statuses, categories, countries, completeness = (Counter() for _ in range(5))
    linked_ids = set()
    with path.open("rb") as stream:
        for feature in ijson.items(stream, "features.item", use_float=True):
            totals["bbox_places"] += 1
            p = feature.get("properties") or {}
            addresses = p.get("addresses") or []
            countries_found = {str(a.get("country") or "").upper() for a in addresses if isinstance(a, dict)} - {""}
            bucket = "IE" if countries_found == {"IE"} else "non_IE" if countries_found and "IE" not in countries_found else "ambiguous_or_unknown"
            countries[bucket] += 1
            if bucket != "IE":
                continue
            totals["explicit_IE_places"] += 1
            names = p.get("names") or {}
            name = norm(names.get("primary")) if isinstance(names, dict) else ""
            for field in ("names", "addresses", "websites", "phones", "emails", "socials", "basic_category", "taxonomy", "operating_status", "confidence", "sources"):
                if filled(p.get(field)):
                    completeness[field] += 1
            geometry = feature.get("geometry") or {}
            if geometry.get("type") == "Point" and len(geometry.get("coordinates") or []) >= 2:
                totals["IE_point_geometry"] += 1
            statuses[str(p.get("operating_status") or "unknown")] += 1
            categories[str(p.get("basic_category") or "unknown")] += 1
            postcodes = set().union(*(codes(a.get("postcode")) for a in addresses if isinstance(a, dict)))
            if postcodes:
                totals["IE_eircode_pattern_found"] += 1
            if name and name in name_ids:
                totals["IE_name_only_candidates"] += 1
                if len(name_ids[name]) > 1:
                    totals["IE_name_only_ambiguous"] += 1
            ids = set().union(*(name_postcode_ids.get((name, code), set()) for code in postcodes))
            if len(ids) == 1:
                totals["IE_unique_name_eircode_candidates"] += 1
                linked_ids.update(ids)
            elif len(ids) > 1:
                totals["IE_ambiguous_name_eircode_candidates"] += 1
    if not totals["bbox_places"]:
        raise ValueError("No GeoJSON features found; verify download format")
    totals["distinct_normal_CRO_ids_with_unique_candidate"] = len(linked_ids)
    return {"totals": dict(totals), "country_buckets": dict(countries), "operating_status": dict(statuses), "categories": dict(categories.most_common()), "field_completeness_IE": dict(completeness), "note": "Country filter uses source addresses, not authoritative boundaries. Places are not necessarily businesses. Candidates require validation; name-only matches must not be published."}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cro", type=Path, default=Path("data/companies.csv.zip"))
    parser.add_argument("--db", type=Path, default=Path("data/live.sqlite3"))
    parser.add_argument("--places", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/coverage_audit.json"))
    args = parser.parse_args()
    cro, names, name_codes = cro_audit(args.cro)
    report = {"cro": cro, "database": database_audit(args.db)}
    if args.places:
        report["overture"] = places_audit(args.places, names, name_codes)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("Aggregate report saved:", args.output)

if __name__ == "__main__":
    main()
