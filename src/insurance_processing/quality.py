"""Non-destructive data preparation, quality gates and independent reconciliation."""
import json
from pathlib import Path
from collections import Counter
import pandas as pd

SPECS={'customers':('customer_id',['customer_id','full_name','email']), 'policies':('policy_id',['policy_id','customer_id','policy_type','premium_cents']), 'claims':('claim_id',['claim_id','policy_id','claim_amount_cents','claim_status']), 'payments':('payment_id',['payment_id','policy_id','payment_amount_cents'])}

def fixture(workspace):
    data=json.loads((Path(workspace)/'enterprise-data-factory/fixtures/demo_seed.json').read_text())
    return {name:pd.DataFrame(data[name],columns=cols) for name,(_,cols) in SPECS.items()}

def clean(data):
    """Trim text and normalize categorical casing; no deletion or silent numeric coercion."""
    result={name:df.copy(deep=True) for name,df in data.items()}
    for name,df in result.items():
        for col in ('full_name','email','policy_type','claim_status'):
            if col in df:
                df[col]=df[col].map(lambda v: v.strip() if isinstance(v,str) else v)
                if col in ('policy_type','claim_status'): df[col]=df[col].map(lambda v:v.upper() if isinstance(v,str) else v)
    return result

def quality(data):
    issues=[]
    def add(table,rule,count):
        if count: issues.append({'table':table,'rule':rule,'count':int(count)})
    for name,(key,cols) in SPECS.items():
        df=data[name]
        if not set(cols)<=set(df): add(name,'missing_columns',len(set(cols)-set(df))); continue
        add(name,'null_rows',df[cols].isna().any(axis=1).sum()); add(name,'duplicate_key_rows',df[key].duplicated(keep=False).sum())
        for c in cols:
            if c.endswith('_id') or c.endswith('_cents'):
                # Reject nonnumeric values, floats and booleans; amounts are integer cents.
                import numbers
                bad=df[c].map(lambda x: not isinstance(x,numbers.Integral) or isinstance(x,bool) or (x<=0 if c.endswith('_id') else x<0))
                add(name,'invalid_'+c,bad.sum())
            else:
                add(name,'invalid_'+c,df[c].map(lambda x:not isinstance(x,str) or not x.strip()).sum())
        if name=='claims': add(name,'invalid_status',(~df.claim_status.isin(['APPROVED','PENDING','REJECTED'])).sum())
    for child,parent,key in [('policies','customers','customer_id'),('claims','policies','policy_id'),('payments','policies','policy_id')]:
        if key in data[child] and key in data[parent]: add(child,'orphan_'+parent,(~data[child][key].isin(data[parent][key])).sum())
    return {'passed':not issues,'row_counts':{k:len(v) for k,v in data.items()},'issues':issues}

def summary(data):
    if not quality(data)['passed']: raise ValueError('Data quality failed; no reporting transformation')
    policies=data['policies']; claims=data['claims']; payments=data['payments']; result=[]
    for cid in sorted(data['customers'].customer_id):
        ids=set(policies.loc[policies.customer_id==cid,'policy_id'])
        result.append({'customer_id':int(cid),'policy_count':len(ids),'claim_amount_cents':sum(int(v) for v in claims.loc[claims.policy_id.isin(ids),'claim_amount_cents']),'payment_amount_cents':sum(int(v) for v in payments.loc[payments.policy_id.isin(ids),'payment_amount_cents'])})
    return result

def reconcile(source,stage,core,mart):
    checks=[]
    for name,(key,cols) in SPECS.items():
        def rows(d): return Counter(tuple(row) for row in d[name][cols].itertuples(index=False,name=None))
        a,b,c=rows(source),rows(stage),rows(core); checks.append({'entity':name,'source_stage_match':a==b,'stage_missing_or_changed_in_core':sum((b-c).values()),'retained_or_extra_core_rows':sum((c-b).values())})
    expected=summary(core); cols=['customer_id','policy_count','claim_amount_cents','payment_amount_cents']; actual=mart[cols].sort_values('customer_id').to_dict('records'); good=all(c['source_stage_match'] and c['stage_missing_or_changed_in_core']==0 for c in checks) and actual==expected
    return {'passed':good,'checks':checks,'mart_matches_core':actual==expected,'summary':expected}

def log_summary(folder):
    result=[]
    for p in sorted(Path(folder).glob('*.jsonl')):
        if p.is_symlink(): continue
        events=[json.loads(s) for s in p.read_text().splitlines() if s.strip()]
        if not events: continue
        first,last=events[0],events[-1]; good=first.get('event')=='PIPELINE_STARTED' and last.get('pipeline')==first.get('pipeline') and last.get('event') in ('PIPELINE_SUCCEEDED','PIPELINE_FAILED') and all(e.get('run_id')==first.get('run_id') and e.get('mode')==first.get('mode') for e in events)
        result.append({'run_id':first.get('run_id'),'mode':first.get('mode'),'pipeline':first.get('pipeline'),'status':last['event'].removeprefix('PIPELINE_') if good else 'INCOMPLETE','event_count':len(events),'rows_copied':sum(e.get('rows_copied',0) for e in events if e.get('event')=='ACTIVITY_SUCCEEDED')})
    return result
