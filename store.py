import csv, json, os, re, sqlite3, urllib.parse, urllib.request, time
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('OPENECONOMY_DB',ROOT/'data'/'economy.sqlite3'))
API='https://opendata.cro.ie/api/3/action/'
REGISTER='3fef41bc-b8f4-4b10-8434-ce51c29b1bba'
COUNTIES={'Carlow':(52.72,-6.84),'Cavan':(53.99,-7.36),'Clare':(52.87,-8.98),'Cork':(51.96,-8.73),'Donegal':(54.95,-7.94),'Dublin':(53.35,-6.26),'Galway':(53.32,-8.91),'Kerry':(52.15,-9.62),'Kildare':(53.16,-6.81),'Kilkenny':(52.59,-7.25),'Laois':(53.04,-7.3),'Leitrim':(54.11,-8.0),'Limerick':(52.49,-8.75),'Longford':(53.73,-7.79),'Louth':(53.93,-6.47),'Mayo':(53.9,-9.3),'Meath':(53.65,-6.69),'Monaghan':(54.23,-6.96),'Offaly':(53.24,-7.67),'Roscommon':(53.77,-8.22),'Sligo':(54.21,-8.55),'Tipperary':(52.67,-7.98),'Waterford':(52.18,-7.52),'Westmeath':(53.54,-7.46),'Wexford':(52.48,-6.55),'Wicklow':(53.03,-6.37)}
SECTORS=[(1,3,'Agriculture'),(5,9,'Mining'),(10,33,'Manufacturing'),(35,35,'Energy'),(36,39,'Water & waste'),(41,43,'Construction'),(45,47,'Wholesale & retail'),(49,53,'Transport'),(55,56,'Hospitality'),(58,63,'Information & communications'),(64,66,'Finance'),(68,68,'Real estate'),(69,75,'Professional services'),(77,82,'Administrative services'),(84,84,'Public administration'),(85,85,'Education'),(86,88,'Health & social care'),(90,93,'Arts & recreation'),(94,96,'Other services'),(97,98,'Household activities'),(99,99,'Extraterritorial organisations')]
def sector(code):
    s=str(code or '').strip(); s=re.sub(r'\.0+$','',s); s=s.zfill(4) if s.isdigit() and len(s)==3 else s; m=re.match(r'^(\d{2})(?:\.|\d|$)',s)
    if not m:return 'Unclassified'
    n=int(m.group(1)); return next((v for lo,hi,v in SECTORS if lo<=n<=hi),'Unclassified')
def county(row):
    # Only explicit county/city names in the final address lines; no street-level disclosure.
    for i in (4,3,2,1):
        s=str(row.get(f'company_address_{i}') or '').strip().lower()
        for c in COUNTIES:
            if re.fullmatch(r'(?:co\.?\s+|county\s+)?'+c.lower()+r'(?:\s+(?:city|\d{1,2}|6w))?(?:\s*,?\s*ireland)?',s):return c
    return None
class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try: return super().__exit__(exc_type, exc_value, traceback)
        finally: self.close()
def connect(path=DB):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(path,timeout=30,factory=ClosingConnection);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
def init(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS companies(id TEXT PRIMARY KEY,name TEXT NOT NULL,county TEXT,sector TEXT NOT NULL,status TEXT NOT NULL,registered TEXT,company_type TEXT,last_accounts TEXT,source TEXT NOT NULL); CREATE INDEX IF NOT EXISTS idx_county ON companies(county); CREATE INDEX IF NOT EXISTS idx_sector ON companies(sector); CREATE INDEX IF NOT EXISTS idx_status ON companies(status); CREATE INDEX IF NOT EXISTS idx_name ON companies(name COLLATE NOCASE); CREATE TABLE IF NOT EXISTS filings(company_id TEXT NOT NULL,submission TEXT NOT NULL,accounts_to TEXT,received TEXT,filename TEXT,source TEXT,PRIMARY KEY(company_id,submission)); CREATE INDEX IF NOT EXISTS idx_filings ON filings(company_id,accounts_to); CREATE TABLE IF NOT EXISTS financials(company_id TEXT NOT NULL,period_end TEXT NOT NULL,currency TEXT NOT NULL,revenue REAL,profit REAL,source TEXT NOT NULL,PRIMARY KEY(company_id,period_end,currency)); CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);''')
def meta(c,key,default=None):
    r=c.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone();return r[0] if r else default
def setmeta(c,k,v):c.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',(k,v))
def stamp():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def request(action,**params):
    url=API+action+'?'+urllib.parse.urlencode(params)
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'OpenEconomy-MVP/0.1'}),timeout=45) as f: data=json.load(f)
            if not data.get('success'):raise RuntimeError(str(data.get('error')))
            return data['result']
        except Exception:
            if i==2:raise
            time.sleep(2**i)
def records(resource,limit=None):
    offset=0
    while limit is None or offset<limit:
        size=min(1000,limit-offset) if limit is not None else 1000
        result=request('datastore_search',resource_id=resource,limit=size,offset=offset,sort='_id asc')
        rows=result['records']
        if not rows:return
        yield from rows
        offset+=len(rows)
        if len(rows)<size or offset>=result.get('total',float('inf')):return
        time.sleep(.2)
def cid(v):
    s=str(v or '').strip();return re.sub(r'\.0+$','',s)
def company_tuple(r):
    return (cid(r.get('company_num')),str(r.get('company_name') or '').strip(),county(r),sector(r.get('nace_v2_code')),str(r.get('company_status') or 'Unknown'),str(r.get('company_reg_date') or '')[:10],str(r.get('company_type') or ''),str(r.get('last_accounts_date') or '')[:10],'CRO')
def sync_companies(limit=None):
    with connect() as c:
        init(c)
        if meta(c,'mode')=='demo':raise ValueError('Use a separate database for live data, or remove the demo database first.')
        c.execute('CREATE TEMP TABLE staged AS SELECT * FROM companies WHERE 0');count=0
        for r in records(REGISTER,limit):
            v=company_tuple(r)
            if v[0] and v[1]:c.execute('INSERT INTO staged VALUES (?,?,?,?,?,?,?,?,?)',v);count+=1
            if count and count%10000==0:print(f'Fetched {count:,}',flush=True)
        if not count:raise RuntimeError('Empty response; existing data preserved.')
        c.execute('DELETE FROM companies');c.execute('INSERT INTO companies SELECT * FROM staged')
        setmeta(c,'mode','live');setmeta(c,'register_updated',stamp());setmeta(c,'coverage','limited sample' if limit else 'full register snapshot');print(f'Imported {count:,} companies')
def sync_filings(limit=None):
    with connect() as c:
        init(c)
        if meta(c,'mode')!='live':raise ValueError('Import the live register first.')
        res=request('package_show',id='financial-statements')['resources'];sources=[r for r in res if r.get('datastore_active') and str(r.get('format','')).upper()=='CSV']
        if not sources:raise RuntimeError('No filing datasets found')
        c.execute('CREATE TEMP TABLE staged AS SELECT * FROM filings WHERE 0');count=0
        for r in sources:
            for f in records(r['id'],limit):
                k=cid(f.get('company_num'));sub=cid(f.get('submission_num'))
                if k and sub:
                    c.execute('INSERT INTO staged VALUES (?,?,?,?,?,?)',(k,sub,str(f.get('submissions_accounts_to_date') or '')[:10],str(f.get('submission_rec_date') or '')[:10],str(f.get('file_name') or ''),r['id']));count+=1
        if not count:raise RuntimeError('Empty filing response; existing data preserved.')
        c.execute('DELETE FROM filings');c.execute('INSERT OR REPLACE INTO filings SELECT * FROM staged');setmeta(c,'filings_updated',stamp());setmeta(c,'filings_coverage','limited sample per dataset' if limit else 'all available dataset records');print(f'Imported {count:,} filing rows')
def import_financials(path):
    from decimal import Decimal
    from datetime import date
    with connect() as c,open(path,encoding='utf-8-sig',newline='') as f:
        init(c)
        if meta(c,'mode')!='live':raise ValueError('Use a live company database.')
        count=0
        for r in csv.DictReader(f):
            k=cid(r['company_id']);period=date.fromisoformat(r['period_end']).isoformat();currency=r['currency'].upper().strip();source=r['source'].strip()
            if not re.fullmatch('[A-Z]{3}',currency) or not source or not c.execute('SELECT 1 FROM companies WHERE id=?',(k,)).fetchone():raise ValueError('Invalid currency, company ID or source')
            def amount(s):
                if not s.strip():return None
                d=Decimal(s)
                if not d.is_finite() or abs(d)>10**16:raise ValueError('Invalid amount')
                return float(d)
            revenue,profit=amount(r['revenue']),amount(r['profit'])
            if revenue is None and profit is None:raise ValueError('At least one amount required')
            c.execute('INSERT OR REPLACE INTO financials VALUES (?,?,?,?,?,?)',(k,period,currency,revenue,profit,source));count+=1
        print(f'Imported {count} financial observations')
