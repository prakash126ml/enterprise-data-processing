import copy
import json
from pathlib import Path
import pandas as pd
import pytest
from insurance_processing.model import Graph, asset_id
from insurance_processing.sql_extract import references,discover_sql
from insurance_processing.quality import clean,quality,summary,reconcile,log_summary
from insurance_processing.retrieval import BM25,documents,impact,evaluate
from insurance_processing.catalog_compare import compare
from insurance_processing.extract import extract

ROOT=Path(__file__).resolve().parents[1]; WS=ROOT.parent

def data():
    return {'customers':pd.DataFrame([{'customer_id':1,'full_name':' Asha ','email':'a@example.invalid'}]),'policies':pd.DataFrame([{'policy_id':2,'customer_id':1,'policy_type':'health','premium_cents':100}]),'claims':pd.DataFrame([{'claim_id':3,'policy_id':2,'claim_amount_cents':25,'claim_status':' approved '}]),'payments':pd.DataFrame([{'payment_id':4,'policy_id':2,'payment_amount_cents':100}])}

def test_clean_preserves_raw():
    d=data(); c=clean(d); assert c['claims'].iloc[0].claim_status=='APPROVED'; assert d['customers'].iloc[0].full_name==' Asha '

def test_quality_and_summary():
    d=clean(data()); assert quality(d)['passed']; assert summary(d)==[dict(customer_id=1,policy_count=1,claim_amount_cents=25,payment_amount_cents=100)]

@pytest.mark.parametrize('table,col,value,rule',[('customers','customer_id',0,'invalid_customer_id'),('claims','claim_amount_cents',-1,'invalid_claim_amount_cents'),('claims','claim_status','BOGUS','invalid_status'),('policies','customer_id',99,'orphan_customers'),('payments','policy_id',99,'orphan_policies'),('customers','full_name',None,'null_rows')])
def test_quality_failure(table,col,value,rule):
    d=clean(data()); d[table][col]=value; assert rule in [x['rule'] for x in quality(d)['issues']]; assert not quality(d)['passed'];
    with pytest.raises(ValueError): summary(d)

def test_duplicate():
    d=clean(data()); d['customers']=pd.concat([d['customers']]*2); assert any(x['rule']=='duplicate_key_rows' for x in quality(d)['issues'])

def test_reconciliation():
    d=clean(data()); mart=pd.DataFrame(summary(d)); assert reconcile(d,d,d,mart)['passed']; stage=copy.deepcopy(d); stage['payments']['payment_amount_cents']=200; assert not reconcile(d,stage,d,mart)['passed']

def test_mart_error():
    d=clean(data()); mart=pd.DataFrame(summary(d)); mart['payment_amount_cents']=101; assert not reconcile(d,d,d,mart)['passed']

def test_sql_comments_literals_and_alias():
    sql="-- SELECT * FROM fake\nUPDATE h SET x=1 FROM dbo.holders h JOIN dbo.policies p ON h.id=p.id; SELECT 'FROM fake2';"
    refs=[(v,n) for v,n,_ in references(sql)]; assert ('UPDATE','dbo.holders') in refs; assert ('JOIN','dbo.policies') in refs; assert not any('fake' in n for _,n in refs)

def test_stable_id(): assert asset_id('sqlserver','[dbo].[Customers]')=='table:sqlserver:insurance_core:dbo:customers'

def test_graph_deduplicates_and_tracks_evidence(tmp_path):
    root=tmp_path/'enterprise-data-factory'; root.mkdir(); p=root/'test.sql'; p.write_text('SELECT 1'); g=Graph(tmp_path); ev=g.evidence(p); g.node('a','Table','a',ev); g.node('b','Pipeline','b',ev); g.edge('b','READS_FROM','a',ev); g.edge('b','READS_FROM','a',ev); assert len(g.export()['relationships'])==1
    with pytest.raises(ValueError): g.edge('a','CALLS','missing',ev)

def test_sql_unresolved_not_invented(tmp_path):
    root=tmp_path/'enterprise-database-platform'; root.mkdir(); p=root/'test.sql'; p.write_text('CREATE TABLE dbo.t (id INT);\nGO\nCREATE VIEW dbo.v AS SELECT * FROM dbo.t JOIN dbo.unknown u ON 1=1;'); g=Graph(tmp_path); discover_sql(g,[(p,'sqlserver')]); assert len(g.issues)==1; assert not any(n.endswith(':unknown') for n in g.nodes)

def test_bm25():
    docs=[{'id':'a','title':'customer','text':'customer insurance','entity_id':'a'},{'id':'b','title':'claim','text':'claim insurance','entity_id':'b'}]; assert BM25(docs).search('customer')[0]['entity_id']=='a'; assert BM25(docs).search('unrelated')==[]

def test_direction_and_excluded_control():
    g={'nodes':[{'id':x,'kind':'Table' if x in 'ab' else 'JavaMethod','name':x} for x in 'abcd'],'relationships':[{'id':str(i),'source':s,'target':t,'relation':r,'confidence':'INFERRED','evidence':[]} for i,(s,r,t) in enumerate([('c','READS_FROM','a'),('c','WRITES_TO','b'),('d','DEPENDS_ON','c')])]}; assert {x['entity_id'] for x in impact(g,'a')}=={'b','c'}; assert {x['entity_id'] for x in impact(g,'b',direction='upstream')}=={'a','c'}; assert impact(g,'a',depth=0)==[]

def test_catalog_compare(tmp_path):
    p=tmp_path/'inventory.json'; p.write_text(json.dumps({'evidence_kind':'live_database_catalog','assets':[{'id':'a','kind':'Table'},{'id':'b','kind':'View'}]})); r=compare({'nodes':[{'id':'a','kind':'Table'},{'id':'c','kind':'Table'}]},p); assert r['matched']==['a']; assert r['declared_not_observed']==['c']; assert r['observed_not_declared']==['b']

def test_log_mode_and_status(tmp_path):
    events=[dict(run_id='a',mode='demo',event='PIPELINE_STARTED',pipeline='p'),dict(run_id='a',mode='demo',event='ACTIVITY_SUCCEEDED',pipeline='p',rows_copied=3),dict(run_id='a',mode='demo',event='PIPELINE_SUCCEEDED',pipeline='p')]; (tmp_path/'a.jsonl').write_text('\n'.join(json.dumps(x) for x in events)); r=log_summary(tmp_path)[0]; assert (r['mode'],r['status'],r['rows_copied'])==('demo','SUCCEEDED',3)

@pytest.fixture(scope='module')
def actual():
    if not all((WS/n).exists() for n in ['enterprise-data-factory','enterprise-database-platform','enterprise-java-backend']): pytest.skip('Sibling repositories not present')
    return extract(WS)

def test_real_repository_counts(actual):
    from collections import Counter
    c=Counter(n['kind'] for n in actual['nodes']); assert c['Pipeline']==12; assert c['Dataset']==13; assert c['API']==22; assert c['Table']==19; assert c['StoredProcedure']==8; assert c['View']==7

def test_real_paths(actual):
    for c in json.loads((ROOT/'evaluation/path_cases.json').read_text()): assert (c['target'] in {x['entity_id'] for x in impact(actual,c['start'])})==c['reachable'],c['id']

def test_real_evidence(actual):
    ids={n['id'] for n in actual['nodes']}; assert len(ids)==len(actual['nodes']); assert all(e['source'] in ids and e['target'] in ids and e['evidence'] for e in actual['relationships']); assert all(not k.endswith('.env') for k in actual['source_manifest'])

def test_real_retrieval(actual):
    r=evaluate(actual,json.loads((ROOT/'evaluation/retrieval_cases.json').read_text())); assert r['cases']==25; assert r['hit_rate']>=0.7
