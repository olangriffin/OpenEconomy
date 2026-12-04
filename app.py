from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from store import *
from contextlib import asynccontextmanager
@asynccontextmanager
async def lifespan(app):
    with connect() as c:init(c)
    yield
app=FastAPI(title='OpenEconomy',lifespan=lifespan)
def filters(q='',county='',sector='',status=''):
    clauses=[];params=[]
    if q:
        literal=q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_');clauses.append("(name LIKE ? ESCAPE '\\' OR id=?)");params.extend(['%'+literal+'%',q])
    for k,v in [('county',county),('sector',sector),('status',status)]:
        if v:clauses.append(k+'=?');params.append(v)
    return (' WHERE '+' AND '.join(clauses) if clauses else ''),params
@app.get('/api/meta')
def metadata():
    with connect() as c:
        return {'mode':meta(c,'mode','empty'),'coverage':meta(c,'coverage'),'register_updated':meta(c,'register_updated'),'filings_updated':meta(c,'filings_updated'),'filings_coverage':meta(c,'filings_coverage'),'counties':COUNTIES,'sectors':[r[0] for r in c.execute('SELECT DISTINCT sector FROM companies ORDER BY sector')],'statuses':[r[0] for r in c.execute('SELECT DISTINCT status FROM companies ORDER BY status')]}
@app.get('/api/companies')
def companies(q:str='',county:str='',sector:str='',status:str='',page:int=Query(1,ge=1),limit:int=Query(30,ge=1,le=100)):
    w,p=filters(q,county,sector,status)
    with connect() as c:
        total=c.execute('SELECT COUNT(*) FROM companies'+w,p).fetchone()[0]
        items=[dict(r) for r in c.execute('SELECT * FROM companies'+w+' ORDER BY name COLLATE NOCASE,id LIMIT ? OFFSET ?',p+[limit,(page-1)*limit])]
        counts=[dict(r) for r in c.execute('SELECT county,COUNT(*) AS count FROM companies'+w+' GROUP BY county',p)]
        return {'items':items,'total':total,'counts':counts}
@app.get('/api/companies/{company_id}')
def company(company_id:str):
    with connect() as c:
        x=c.execute('SELECT * FROM companies WHERE id=?',(company_id,)).fetchone()
        if not x:raise HTTPException(404,'Company not found')
        return dict(x)|{'financials':[dict(r) for r in c.execute('SELECT * FROM financials WHERE company_id=? ORDER BY period_end,currency',(company_id,))],'filings':[dict(r) for r in c.execute('SELECT * FROM filings WHERE company_id=? ORDER BY accounts_to DESC,received DESC LIMIT 100',(company_id,))]}
app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='static')
