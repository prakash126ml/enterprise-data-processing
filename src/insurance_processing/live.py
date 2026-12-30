"""Read-only local live snapshots. No table writes or raw row exports."""
import json
from pathlib import Path
from .quality import SPECS,quality,reconcile

def live_report(workspace,max_rows=100000):
    from sqlalchemy import create_engine, MetaData, Table, select, text
    from sqlalchemy.engine import make_url
    from dotenv import dotenv_values
    import pandas as pd
    root=Path(workspace)/'enterprise-data-factory'; config=dotenv_values(root/'.env',interpolate=False)
    engines={}; specs={'mysql':('MYSQL_URL','mysql+pymysql','insurance_source',3306),'postgresql':('POSTGRES_URL','postgresql+psycopg','insurance_partner',5432),'sqlserver':('SQLSERVER_URL','mssql+pyodbc','insurance_core',1433)}
    try:
        for name,(key,driver,db,port) in specs.items():
            try:
                url=make_url(config.get(key) or '')
                if url.drivername!=driver or url.database!=db or url.host not in ('localhost','127.0.0.1','::1') or url.port!=port or not url.username or not url.password: raise ValueError()
                if name!='sqlserver' and url.query: raise ValueError()
                if name=='sqlserver' and (set(url.query)-{'driver','Encrypt','TrustServerCertificate','encrypt','trustservercertificate'} or url.query.get('driver')!='ODBC Driver 18 for SQL Server' or any(not isinstance(v,str) or v.lower() not in ('yes','no','true','false') for k,v in url.query.items() if k!='driver')): raise ValueError()
            except Exception: raise ValueError(f'{key}: expected approved local database configuration') from None
            engines[name]=create_engine(url,hide_parameters=True,connect_args={'timeout':5} if name=='sqlserver' else {'connect_timeout':5})
        contract=json.loads((root/'contracts/tables.json').read_text()); result={}
        from contextlib import ExitStack
        with ExitStack() as stack:
            conn={name:stack.enter_context(e.connect()) for name,e in engines.items()}
            def read(dataset):
                d=contract['datasets'][dataset]; c=conn[d['engine']]; t=Table(d['table'],MetaData(),schema=d['schema'],autoload_with=c); rows=c.execute(select(*(t.c[col] for col in d['columns'])).limit(max_rows+1)).fetchall()
                if len(rows)>max_rows: raise ValueError('Local analysis row cap exceeded')
                return pd.DataFrame(rows,columns=d['columns'])
            for level in ('source','stage','core'):
                result[level]={name:read(contract['entities'][name][level]) for name in SPECS}
            mart=read('DS_MART_CUSTOMER_SUMMARY')
        q={level:quality(tables) for level,tables in result.items()}
        if not all(x['passed'] for x in q.values()): return {'mode':'live','passed':False,'quality':q,'reconciliation':None}
        rec=reconcile(result['source'],result['stage'],result['core'],mart)
        return {'mode':'live','passed':rec['passed'],'quality':q,'reconciliation':rec}
    finally:
        for e in engines.values(): e.dispose()
