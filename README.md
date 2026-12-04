# OpenEconomy | Ireland

A map-first corporate intelligence MVP. This repository is a local runnable prototype, not a public service. The standalone preview contains 64 explicitly fictional records. It can run offline using a schematic county map.

## Run the application

Requires Python 3.10+ and an internet connection to install dependencies. From this directory:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py demo
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Interactive API documentation is at /docs. The demo mode is separate from live data, and cannot be overwritten by the live importer accidentally.

## Import live CRO records

Stop the demo server first. Set a separate database path in your shell:

```bash
export OPENECONOMY_DB="$PWD/data/live.sqlite3"
# Windows PowerShell: $env:OPENECONOMY_DB = "$PWD/data/live.sqlite3"
python manage.py sync-companies --limit 5000
python manage.py sync-filings --limit 1000
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

The limits are explicitly marked as samples. To load the full register and filing datasets, repeat the import commands without `--limit`. Pagination uses the CRO CKAN API and retries failures. The importer stages a snapshot before replacing existing records in a transaction. The register is a daily snapshot: source changes during pagination, undocumented source caps, upstream schema changes and incomplete coverage need production validation. Prefer an immutable daily bulk download for a production-scale full import. No street addresses or Eircodes are retained. County inference is conservative and unclassified records remain searchable.

The official company records resource is `3fef41bc-b8f4-4b10-8434-ce51c29b1bba`; filing resource IDs are discovered from `package_show` on each import. Live endpoints and schemas were confirmed against published documentation, but external API execution was not possible in the build environment. The importer has been tested with mocked responses only.

## Financial data

The public financial statements CSVs contain filing metadata, **not revenue and profit amounts**. They cannot directly populate financial charts. Import independently verified figures from a CSV with the header in `data/financials_template.csv`. Use absolute currency units (not thousands); use blank for undisclosed figures. Include a document reference or source URL, period end and currency. Check standalone versus consolidated accounts and comparable accounting periods before publication. Figures are not automatically scraped from statements.

```bash
python manage.py import-financials data/verified_financials.csv
```

Financial data is kept separately from filing metadata; register refreshes preserve verified observations. The importer does not claim that a missing revenue is zero.

## Scheduling

Example Linux cron configuration, after successful full import and verification; replace `/absolute/path` with the project location. Set cron timezone as appropriate. These jobs are not already scheduled.

```cron
15 3 * * * cd /absolute/path/openeconomy && OPENECONOMY_DB=/absolute/path/openeconomy/data/live.sqlite3 .venv/bin/python manage.py sync-companies >> data/sync.log 2>&1
15 5 * * 0 cd /absolute/path/openeconomy && OPENECONOMY_DB=/absolute/path/openeconomy/data/live.sqlite3 .venv/bin/python manage.py sync-filings >> data/sync.log 2>&1
```

## Tests

```bash
python -m unittest discover -s tests -v
```

## Source and deployment notes

- Company register: https://opendata.cro.ie/dataset/companies
- Filing metadata: https://opendata.cro.ie/dataset/financial-statements
- Licence: https://creativecommons.org/licenses/by/4.0/ — Contains Irish Public Sector Data licensed under a Creative Commons Attribution 4.0 International (CC BY 4.0) licence.
- Map: Leaflet and OpenStreetMap tiles; the standalone offline schematic is illustrative, not a legal boundary map. Use a licensed production tile provider rather than assuming unlimited use of public tile servers. County points are approximate and not trading locations.
- Data store: SQLite with indexed server-side queries, suitable for validating the MVP; migrate to PostgreSQL/PostGIS for larger multi-user workloads, exact verified commercial locations and spatial indexing. FastAPI serves the responsive plain JavaScript frontend, avoiding a frontend build step.
- Before public release: complete GDPR assessment, accurate location verification, source-specific redistribution checks, correction process and privacy notice; introduce rate limits, monitored imports, backups and production hosting. Owners and directors are intentionally excluded from this release. No external service, repository or deployment was created.
