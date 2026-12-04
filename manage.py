import argparse
from store import *
p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True)
for name in ('sync-companies','sync-filings'):
    q=sub.add_parser(name);q.add_argument('--limit',type=int)
q=sub.add_parser('import-financials');q.add_argument('csv')
sub.add_parser('demo')
a=p.parse_args()
if getattr(a,'limit',None) is not None and a.limit<=0:p.error('--limit must be positive')
if a.cmd=='sync-companies':sync_companies(a.limit)
elif a.cmd=='sync-filings':sync_filings(a.limit)
elif a.cmd=='import-financials':import_financials(a.csv)
else:
    data=json.loads((ROOT/'static'/'demo.json').read_text())
    with connect() as c:
        init(c)
        if meta(c,'mode')=='live':raise ValueError('Refusing to overwrite live database')
        for x in data:
            c.execute('INSERT OR REPLACE INTO companies VALUES (?,?,?,?,?,?,?,?,?)',tuple(x[k] for k in ('id','name','county','sector','status','registered','company_type','last_accounts','source')))
            for f in x['financials']:c.execute('INSERT OR REPLACE INTO financials VALUES (?,?,?,?,?,?)',(x['id'],f['period_end'],f['currency'],f['revenue'],f['profit'],f['source']))
            for f in x['filings']:c.execute('INSERT OR REPLACE INTO filings VALUES (?,?,?,?,?,?)',(x['id'],f['submission'],f['accounts_to'],f['received'],f['filename'],f['source']))
        setmeta(c,'mode','demo');setmeta(c,'coverage','fictional demonstration');print(f'Loaded {len(data)} fictional companies')
