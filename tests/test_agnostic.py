import json
from pathlib import Path
import shutil
import pytest
from enterprise_knowledge.core import Config
from enterprise_knowledge.engine import ingest,snapshot_delta
from enterprise_knowledge.retrieval import impact,documents,BM25,evaluate
ROOT=Path(__file__).resolve().parents[1]

def create(tmp_path,count=1,project='demo',dbs=None,bindings=None):
    repos=[]
    for i in range(count):
        p=tmp_path/f'unusual-folder-{i}';p.mkdir(exist_ok=True);repos.append({'id':f'r{i}','path':str(p)})
    path=tmp_path/f'{project}.json';path.write_text(json.dumps({'project_id':project,'repositories':repos,'databases':dbs or [],'bindings':bindings or []}));return path,[Path(r['path']) for r in repos]
def put(p,text):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)
def db(k='db',name='another_db'):return {'id':k,'engine':'postgresql','database':name,'schema':'public'}
def rule(repo='r0',glob='*.sql',database='db'):return dict(repo=repo,glob=glob,database=database)
def ids(g):return {n['id'] for n in g['nodes']}
def reachable(g,start):return {x['entity_id'] for x in impact(g,start)}

@pytest.mark.parametrize('count',[1,2,3,4])
def test_variable_repo_count(tmp_path,count):
    c,roots=create(tmp_path,count)
    for i,r in enumerate(roots):put(r/'unusual'/'worker.py',f'def action_{i}():\n    pass\n')
    g=ingest(c);assert sum(n['kind']=='Repository' for n in g['nodes'])==count;assert sum(n['kind']=='PythonFunction' for n in g['nodes'])==count

def test_banking_cross_repo():
    g=ingest(ROOT/'configs/banking.json');start='project:banking:table:ledger-db:public:accounts';assert 'project:banking:view:ledger-db:public:balance_report' in reachable(g,start);assert not g['unresolved']

def test_retail_full_path():
    g=ingest(ROOT/'configs/retail.json'); start='project:retail:table:catalog:retail_catalog:products'; target=next(n['id'] for n in g['nodes'] if n['kind']=='API'); assert target in reachable(g,start);assert any(n['kind']=='Pipeline' for n in g['nodes']); assert not g['unresolved']

def test_db_collision(tmp_path):
    c,r=create(tmp_path,2,dbs=[db('one'),db('two')],bindings=[rule('r0',database='one'),rule('r1',database='two')]);
    for p in r:put(p/'x.sql','CREATE TABLE public.accounts(id INT);')
    assert {'project:demo:table:one:public:accounts','project:demo:table:two:public:accounts'}<=ids(ingest(c))

def test_api_collision(tmp_path):
    c,r=create(tmp_path,2)
    for p in r:put(p/'C.java','package common; public class C { @GetMapping("/items") public String get() { return "x"; }}')
    g=ingest(c);assert len([n for n in g['nodes'] if n['kind']=='API'])==2

def test_project_isolation(tmp_path):
    c,r=create(tmp_path);put(r[0]/'x.py','def run(): pass');a=ingest(c);d=json.loads(c.read_text());d['project_id']='other';c.write_text(json.dumps(d));b=ingest(c);assert not ids(a)&ids(b)
    with pytest.raises(ValueError):snapshot_delta(a,b)

def test_unbound_and_missing(tmp_path):
    c,r=create(tmp_path,dbs=[db()],bindings=[rule()]);put(r[0]/'x.sql','CREATE VIEW public.v AS SELECT * FROM public.missing;');put(r[0]/'y.py','def f(conn): conn.execute("SELECT * FROM public.v")');g=ingest(c);assert {'unresolved_sql_reference','unbound_sql_reference'}<={i['code'] for i in g['unresolved']};assert not any(n.endswith(':missing') for n in ids(g))

def test_ambiguous_binding(tmp_path):
    c,r=create(tmp_path,dbs=[db('a'),db('b')],bindings=[rule(database='a'),rule(database='b')]);put(r[0]/'x.sql','CREATE TABLE public.t(id INT);');g=ingest(c);assert not any(n['kind']=='Table' for n in g['nodes']);assert g['unresolved'][0]['code']=='sql_database_binding_required'

def test_failure_isolation(tmp_path):
    c,r=create(tmp_path);put(r[0]/'bad.py','def broken(');put(r[0]/'bad.json','{');put(r[0]/'good.py','def good(): pass');g=ingest(c);assert any(n['name']=='good' for n in g['nodes']);assert {'python_syntax','adapter_declaration_error'}<={i['code'] for i in g['unresolved']}

def test_secret_and_symlink(tmp_path):
    c,r=create(tmp_path);put(r[0]/'.env','SECRET=do-not-export');put(r[0]/'credentials.py','SECRET="do-not-export"');put(r[0]/'.git'/'hook.py','def hidden(): pass');put(tmp_path/'outside.py','def external(): pass');(r[0]/'link.py').symlink_to(tmp_path/'outside.py');put(r[0]/'safe.py','def clean():\n    x="do-not-export"\n');g=ingest(c);assert list(g['source_manifest'])==['r0/safe.py'];assert 'do-not-export' not in json.dumps(g)

def test_snapshot_delete_modify_rename(tmp_path):
    c,r=create(tmp_path);p=r[0]/'a.py';put(p,'def a(): pass');a=ingest(c);assert a==ingest(c);put(p,'def b(): pass');b=ingest(c);assert snapshot_delta(a,b)['changed']==['r0/a.py'];assert not any(n['name']=='a' and n['kind']=='PythonFunction' for n in b['nodes']);p.rename(r[0]/'b.py');d=ingest(c);delta=snapshot_delta(b,d);assert delta['added']==['r0/b.py'] and delta['removed']==['r0/a.py'];(r[0]/'b.py').unlink();assert not any(n['kind']=='PythonFunction' for n in ingest(c)['nodes'])

def test_repo_path_rename_preserves_ids(tmp_path):
    c,r=create(tmp_path);put(r[0]/'x.py','def f(): pass');a=ingest(c);p=tmp_path/'renamed';r[0].rename(p);d=json.loads(c.read_text());d['repositories'][0]['path']=str(p);c.write_text(json.dumps(d));assert ids(a)==ids(ingest(c))

def test_column_and_qualified_reference(tmp_path):
    c,r=create(tmp_path,dbs=[db()],bindings=[rule()]);put(r[0]/'x.sql','CREATE TABLE public.t(id INT, amount DECIMAL(10,2)); CREATE VIEW public.v AS SELECT * FROM public.t;');g=ingest(c);assert sum(n['kind']=='Column' for n in g['nodes'])==2;assert 'project:demo:view:db:public:v' in reachable(g,'project:demo:table:db:public:t')

def test_evidence_integrity():
    import hashlib
    c=Config(ROOT/'configs/retail.json');g=ingest(c);allids=ids(g)
    for e in g['relationships']:
        assert e['source'] in allids and e['target'] in allids and e['evidence']
        for ev in e['evidence']:
            raw=(c.repos[ev['repository']]/ev['path']).read_bytes();assert hashlib.sha256(raw).hexdigest()==ev['file_sha256'];assert 1<=ev['line_start']<=ev['line_end']<=max(1,len(raw.splitlines()))

def test_duplicate_roots_rejected(tmp_path):
    c,r=create(tmp_path);d=json.loads(c.read_text());d['repositories'].append({'id':'another','path':str(r[0])});c.write_text(json.dumps(d))
    with pytest.raises(ValueError):Config(c)

def test_custom_adapter(tmp_path):
    from enterprise_knowledge.adapters import Adapter
    class Extra(Adapter):
        def supports(self,s):return s.path.endswith('.py')
        def declare(self,g,s):g.file(s);g.node(g.id('custom',s.repo,s.path),'Custom','Custom',g.ev(s))
    c,r=create(tmp_path);put(r[0]/'a.py','pass');assert any(n['kind']=='Custom' for n in ingest(c,(Extra,))['nodes'])

def test_retrieval_independent():
    for name,q,expected in [('banking','balance report','balance_report'),('retail','refresh stock pipeline','refresh_stock')]:
        g=ingest(ROOT/f'configs/{name}.json');assert expected in [h['title'] for h in BM25(documents(g)).search(q,5)]

@pytest.fixture(scope='module')
def insurance():
    if not (ROOT.parent/'enterprise-data-factory').exists():pytest.skip('Original sibling repos unavailable')
    return ingest(ROOT/'configs/insurance.json')
def test_insurance_contract(insurance):
    from collections import Counter
    c=Counter(n['kind'] for n in insurance['nodes']);assert (c['Table'],c['StoredProcedure'],c['View'],c['Pipeline'],c['Dataset'],c['API'])==(19,8,7,12,13,22)
def test_insurance_paths(insurance):
    def api(route):return next(n['id'] for n in insurance['nodes'] if n['kind']=='API' and n['properties']['route']==route)
    source='project:insurance:table:source:insurance_source:customer_source';assert api('/api/v1/customers/{id}') in reachable(insurance,source);assert api('/api/v1/customers/{id}/portfolio') in reachable(insurance,source)
    assert 'project:insurance:table:core:dbo:transactions' in reachable(insurance,'project:insurance:table:source:insurance_source:payment_source')
    assert api('/api/v1/claims') in reachable(insurance,'project:insurance:table:partner:public:claim_source');assert api('/api/v1/customers/{id}') not in reachable(insurance,'project:insurance:table:partner:public:claim_source')
