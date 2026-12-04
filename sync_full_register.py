"""Import the complete CRO company register snapshot into the OpenEconomy MVP.
Place this file alongside store.py. Uses only Python's standard library.
"""
import argparse
import csv
import io
import shutil
import urllib.request
import zipfile
from pathlib import Path
from store import DB, connect, init, meta, setmeta, stamp, company_tuple

URL = ('https://opendata.cro.ie/dataset/bf6f837d-0946-4c14-9a99-82cd6980c121/'
       'resource/3fef41bc-b8f4-4b10-8434-ce51c29b1bba/download/companies.csv.zip')
REQUIRED = {'company_num', 'company_name', 'company_status', 'company_type',
            'company_reg_date', 'company_address_1', 'company_address_2',
            'company_address_3', 'company_address_4', 'nace_v2_code', 'last_accounts_date'}


def ingest(path, minimum=100000):
    with zipfile.ZipFile(path) as archive:
        members = [x for x in archive.infolist() if not x.is_dir() and x.filename.lower().endswith('.csv')]
        if len(members) != 1:
            raise ValueError(f'Expected exactly one CSV in archive; found {len(members)}')
        with archive.open(members[0]) as raw, io.TextIOWrapper(raw, encoding='utf-8-sig', newline='') as stream, connect() as db:
            init(db)
            if meta(db, 'mode') == 'demo':
                raise ValueError('Refusing to overwrite demonstration data; set OPENECONOMY_DB to a separate live database.')
            reader = csv.DictReader(stream)
            missing = REQUIRED - set(reader.fieldnames or [])
            if missing:
                raise ValueError(f'Unexpected CSV schema, missing: {sorted(missing)}')
            db.execute('CREATE TEMP TABLE staged(id TEXT NOT NULL, name TEXT NOT NULL, county TEXT, sector TEXT NOT NULL, status TEXT NOT NULL, registered TEXT, company_type TEXT, last_accounts TEXT, source TEXT NOT NULL, source_line INTEGER NOT NULL, status_date TEXT, name_date TEXT, type_date TEXT, completeness INTEGER NOT NULL)')
            count = 0
            batch = []
            for row in reader:
                values = company_tuple(row)
                if not values[0] or not values[1]:
                    raise ValueError(f'Missing company number or name on CSV line {reader.line_num}')
                completeness = sum(bool(v) and v not in ('Unknown', 'Unclassified') for v in values[1:-1])
                batch.append((*values, reader.line_num,
                              str(row.get('company_status_date') or '')[:10],
                              str(row.get('company_name_eff_date') or '')[:10],
                              str(row.get('company_type_eff_date') or '')[:10], completeness))
                count += 1
                if len(batch) == 5000:
                    db.executemany('INSERT INTO staged VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', batch)
                    batch.clear()
                if count % 100000 == 0:
                    print(f'Validated {count:,} rows', flush=True)
            if batch:
                db.executemany('INSERT INTO staged VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', batch)
            db.execute('CREATE INDEX staged_id ON staged(id)')
            unique = db.execute('SELECT COUNT(DISTINCT id) FROM staged').fetchone()[0]
            previous = db.execute('SELECT COUNT(*) FROM companies').fetchone()[0]
            if unique < minimum or (previous >= minimum and unique < previous * .9):
                raise ValueError(f'Suspiciously small snapshot ({unique:,}; previous {previous:,}); existing records retained.')
            # Keep every duplicate occurrence locally for audit, including identical rows.
            db.execute("""CREATE TABLE IF NOT EXISTS cro_duplicate_records (
                id TEXT, name TEXT, county TEXT, sector TEXT, status TEXT, registered TEXT,
                company_type TEXT, last_accounts TEXT, source TEXT, source_line INTEGER,
                status_date TEXT, name_date TEXT, type_date TEXT, completeness INTEGER)""")
            db.execute('DELETE FROM cro_duplicate_records')
            db.execute('INSERT INTO cro_duplicate_records SELECT * FROM staged WHERE id IN (SELECT id FROM staged GROUP BY id HAVING COUNT(*) > 1)')
            conflicts = db.execute("""SELECT COUNT(*) FROM (
                SELECT id FROM (SELECT DISTINCT id,name,county,sector,status,registered,company_type,last_accounts FROM cro_duplicate_records)
                GROUP BY id HAVING COUNT(*) > 1)""").fetchone()[0]
            db.execute('DELETE FROM companies')
            # Provisional selection: prefer recent effective dates and more complete records.
            # Source line is a stable tiebreaker within this snapshot, not evidence of recency.
            db.execute("""INSERT INTO companies
                SELECT id,name,county,sector,status,registered,company_type,last_accounts,source
                FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY
                    status_date DESC,name_date DESC,type_date DESC,last_accounts DESC,completeness DESC,source_line ASC) AS rn FROM staged)
                WHERE rn=1""")
            setmeta(db, 'duplicate_rows', str(count-unique))
            setmeta(db, 'duplicate_conflicts', str(conflicts))
            setmeta(db, 'mode', 'live')
            setmeta(db, 'coverage', 'CRO full bulk snapshot; includes historical and dissolved companies, not all trading businesses')
            setmeta(db, 'register_updated', stamp())
            unmapped = db.execute('SELECT COUNT(*) FROM companies WHERE county IS NULL').fetchone()[0]
            statuses = db.execute('SELECT status, COUNT(*) FROM companies GROUP BY status ORDER BY COUNT(*) DESC').fetchall()
        print(f'Imported {unique:,} unique companies from {count:,} source rows. County unknown: {unmapped:,}.')
        print(f'Duplicate rows: {count-unique:,}; company IDs with conflicting imported fields: {conflicts:,}.')
        print('Duplicate occurrences retained locally in cro_duplicate_records for review.')
        for status, n in statuses:
            print(f'  {status}: {n:,}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, help='Use a locally downloaded official companies.csv.zip instead of downloading again')
    args = p.parse_args()
    if args.archive:
        ingest(args.archive)
        return
    archive = Path(DB).parent / 'companies.csv.zip'
    archive.parent.mkdir(parents=True, exist_ok=True)
    partial = archive.with_suffix('.zip.part')
    print('Downloading official CRO company register snapshot...', flush=True)
    req = urllib.request.Request(URL, headers={'User-Agent': 'OpenEconomy/0.3 (public CRO bulk dataset)'})
    with urllib.request.urlopen(req, timeout=120) as response, partial.open('wb') as out:
        shutil.copyfileobj(response, out, length=1024*1024)
    if not zipfile.is_zipfile(partial):
        raise ValueError('Downloaded file is not a ZIP archive')
    partial.replace(archive)
    print(f'Downloaded {archive.stat().st_size / 1024**2:.1f} MiB to {archive}', flush=True)
    ingest(archive)


if __name__ == '__main__':
    main()
