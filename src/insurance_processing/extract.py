"""Parse actual sibling repositories. No credential files or raw business rows exported."""
import ast
import json
import re
from pathlib import Path
from .model import Graph, REPOS, DBS, asset_id
from .sql_extract import discover_sql, add_refs, resolve, line

CONNECTORS={'MySql':'mysql','PostgreSqlV2':'postgresql','SqlServer':'sqlserver'}

def read_json(path): return json.loads(path.read_text())
def located(text,key):
    hit=re.search(r'"'+re.escape(key)+r'"',text); return line(text,hit.start()) if hit else 1

def adf(graph,root):
    r=root/'adf'; links={}; datasets={}; pipes={}; acts={}
    contract=read_json(root/'contracts/tables.json')['datasets']
    for p in sorted((r/'linkedService').glob('*.json')):
        d=read_json(p); name=d['name']; prop=d['properties']; t=prop['typeProperties']; engine=CONNECTORS.get(prop['type']); ev=graph.evidence(p,1,len(p.read_text().splitlines()),'adf_link')
        if engine not in DBS or t['database']!=DBS[engine][0]: graph.issue('unknown_connection',ev,name); continue
        fid=graph.file(p); lid=graph.node('linkedservice:'+REPOS[0]+':'+name,'LinkedService',name,ev,engine=engine)
        db=graph.node('database:'+engine+':'+t['database'],'Database',t['database'],ev,engine=engine); graph.edge(fid,'CONTAINS',lid,ev); graph.edge(lid,'CONNECTS_TO',db,ev); links[name]=(lid,engine)
    for p in sorted((r/'dataset').glob('*.json')):
        d=read_json(p); n=d['name']; prop=d['properties']; t=prop['typeProperties']; link=prop['linkedServiceName']['referenceName']; ev=graph.evidence(p,1,len(p.read_text().splitlines()),'adf_dataset'); fid=graph.file(p)
        did=graph.node('dataset:'+REPOS[0]+':'+n,'Dataset',n,ev); graph.edge(fid,'CONTAINS',did,ev)
        if link not in links: graph.issue('unresolved_link',ev,link); continue
        lid,engine=links[link]; graph.edge(did,'USES',lid,ev)
        schema=t.get('schema',DBS[engine][1]); name=t.get('table',t.get('tableName')); c=contract.get(n,{})
        if not isinstance(name,str) or any(x in name for x in '@{}') or (c and (c['engine'],c['schema'],c['table'])!=(engine,schema,name)):
            graph.issue('dataset_contract_mismatch',ev,n); continue
        target=resolve(graph,engine,schema+'.'+name)
        if not target: graph.issue('unresolved_dataset_table',ev,n); continue
        graph.edge(did,'CONNECTS_TO',target,ev); datasets[n]=(did,target)
        for col in c.get('columns',[]):
            cev=graph.evidence(root/'contracts/tables.json',1,len((root/'contracts/tables.json').read_text().splitlines()),'dataset_contract')
            cid=graph.node('column:'+target.removeprefix('table:')+':'+col,'Column',col,cev,logical_type=c['types'][col]); graph.edge(target,'CONTAINS',cid,cev)
    for p in sorted((r/'pipeline').glob('*.json')):
        d=read_json(p); n=d['name']; ev=graph.evidence(p,1,len(p.read_text().splitlines()),'adf_pipeline'); fid=graph.file(p); pid=graph.node('pipeline:'+REPOS[0]+':'+n,'Pipeline',n,ev); graph.edge(fid,'CONTAINS',pid,ev); pipes[n]=(pid,p,d)
        for a in d['properties']['activities']:
            an=a['name']; ae=graph.evidence(p,located(p.read_text(),an),method='adf_activity'); aid=graph.node('activity:'+REPOS[0]+':'+n+':'+an,'Activity',an,ae,activity_type=a['type']); graph.edge(pid,'CONTAINS',aid,ae); acts[(n,an)]=aid
    for n,(pid,p,d) in pipes.items():
        for a in d['properties']['activities']:
            aid=acts[n,a['name']]; ev=graph.evidence(p,located(p.read_text(),a['name']),method='adf_activity'); t=a['typeProperties']
            for dep in a.get('dependsOn',[]):
                target=acts.get((n,dep['activity']))
                if target: graph.edge(aid,'DEPENDS_ON',target,ev)
                else: graph.issue('unresolved_activity',ev,dep['activity'])
            if a['type']=='Copy':
                for key,rel in [('inputs','READS_FROM'),('outputs','WRITES_TO')]:
                    for item in a.get(key,[]):
                        ref=item['referenceName']
                        if ref not in datasets: graph.issue('unresolved_dataset',ev,ref); continue
                        did,tid=datasets[ref]; graph.edge(aid,rel,did,ev); graph.edge(aid,rel,tid,ev); graph.edge(pid,rel,tid,ev)
            elif a['type']=='SqlServerStoredProcedure':
                link=a.get('linkedServiceName',{}).get('referenceName'); target=resolve(graph,links[link][1],t['storedProcedureName'],True) if link in links else None
                if target: graph.edge(aid,'EXECUTES',target,ev); graph.edge(pid,'EXECUTES',target,ev)
                else: graph.issue('unresolved_procedure',ev,a['name'])
            elif a['type']=='ExecutePipeline':
                child=t['pipeline']['referenceName']
                if child in pipes: graph.edge(aid,'EXECUTES',pipes[child][0],ev); graph.edge(pid,'EXECUTES',pipes[child][0],ev)
                else: graph.issue('unresolved_pipeline',ev,child)
            else: graph.issue('unsupported_activity',ev,a['type'])
    for p in sorted((r/'trigger').glob('*.json')):
        d=read_json(p); ev=graph.evidence(p,1,len(p.read_text().splitlines()),'adf_trigger'); fid=graph.file(p); tid=graph.node('trigger:'+REPOS[0]+':'+d['name'],'Trigger',d['name'],ev); graph.edge(fid,'CONTAINS',tid,ev)
        for entry in d['properties'].get('pipelines',[]):
            name=entry['pipelineReference']['referenceName']
            if name in pipes: graph.edge(tid,'EXECUTES',pipes[name][0],ev)

# Scoped Java extractor for the actual repository's Spring/JDBC conventions.
JAVA_MASK=re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',re.S)
METHOD=re.compile(r'\b(?:public|private|protected)\s+(?:static\s+)?(?:final\s+)?[\w<>,.?\[\] ]+?\s+(\w+)\s*\(')

def java_mask(text): return JAVA_MASK.sub(lambda m: ''.join('\n' if c=='\n' else ' ' for c in m.group()),text)
def matching(text,start,left,right):
    depth=0
    for i in range(start,len(text)):
        if text[i]==left: depth+=1
        elif text[i]==right:
            depth-=1
            if depth==0: return i
    return None

def java(graph,root):
    files={}; methods={}
    for p in sorted((root/'src/main/java').rglob('*.java')):
        text=p.read_text(); masked=java_mask(text); pkg=re.search(r'\bpackage\s+([\w.]+);',masked); cls=re.search(r'\b(?:class|record|interface|enum)\s+(\w+)',masked)
        if not pkg or not cls: continue
        name=cls[1]; qualified=pkg[1]+'.'+name; ev=graph.evidence(p,line(text,cls.start()),method='java_type'); fid=graph.file(p); cid=graph.node('java:'+qualified,'JavaClass',name,ev,qualified_name=qualified,role=p.parent.name); graph.edge(fid,'CONTAINS',cid,ev)
        files[name]=(p,text,masked,cid,qualified)
        for m in METHOD.finditer(masked):
            end=matching(masked,m.end()-1,'(',')')
            if end is None: continue
            brace=re.match(r'\s*\{',masked[end+1:])
            if not brace: continue
            start=end+1+brace.end()-1; stop=matching(masked,start,'{','}')
            if stop is None: continue
            mid='java_method:'+qualified+'#'+m[1]
            if (name,m[1]) in methods: graph.issue('java_overload',graph.evidence(p,line(text,m.start()),method='java_method'),m[1]); continue
            ev=graph.evidence(p,line(text,m.start()),line(text,stop),'java_method'); graph.node(mid,'JavaMethod',m[1],ev,owner=qualified); graph.edge(cid,'CONTAINS',mid,ev); methods[name,m[1]]=(mid,m.start(),start,stop)
    for name,(p,text,masked,cid,qualified) in files.items():
        fields={}
        for m in re.finditer(r'\bprivate\s+(?:final\s+)?(\w+)\s+([\w,\s]+);',masked):
            if m[1] not in files: continue
            for field in m[2].split(','): fields[field.strip()]=m[1]
        for field,typ in fields.items(): graph.edge(cid,'USES',files[typ][3],graph.evidence(p,located_java(text,field),method='java_field'),'INFERRED')
        constants={m[1]:(m[2],m.start(2)) for m in re.finditer(r'\bString\s+(\w+)\s*=\s*"((?:\\.|[^"\\])*)"',text) if re.search(r'\bSELECT\b',m[2],re.I)}
        base=re.search(r'@RequestMapping\("([^"]*)"\)',text); base=base[1] if base else ''
        for (owner,mname),(mid,decl,start,stop) in list(methods.items()):
            if owner!=name: continue
            body=text[start:stop+1]; code=masked[start:stop+1]
            for call in re.finditer(r'\b(\w+)\s*\.\s*(\w+)\s*\(',code):
                typ=fields.get(call[1]); target=methods.get((typ,call[2]))
                if target: graph.edge(mid,'CALLS',target[0],graph.evidence(p,line(text,start+call.start()),method='java_field_call'),'INFERRED')
            for call in re.finditer(r'(?<![.\w])([A-Za-z_]\w*)\s*\(',code):
                target=methods.get((name,call[1]))
                if target and target[0]!=mid: graph.edge(mid,'CALLS',target[0],graph.evidence(p,line(text,start+call.start()),method='java_local_call'),'INFERRED')
            if p.parent.name=='repository' and name!='MetadataRepository':
                engine='sqlserver'
                if name=='SourceRepository':
                    receiver=re.search(r'\b(mysql|postgres)\.query',code); engine={'mysql':'mysql','postgres':'postgresql'}.get(receiver[1]) if receiver else None
                if engine:
                    for const,(sql,pos) in constants.items():
                        if re.search(r'\b'+re.escape(const)+r'\b',code): add_refs(graph,mid,engine,sql,p,line(text,pos),'java_sql_constant')
                    for literal in JAVA_MASK.finditer(body):
                        token=literal.group()
                        if token.startswith(chr(34)) and re.search(r'\bSELECT\b',token,re.I): add_refs(graph,mid,engine,token[1:-1],p,line(text,start+literal.start()+1),'java_sql_literal')
            if p.parent.name=='controller':
                prefix=text[max(0,decl-250):decl]; hit=re.search(r'@GetMapping(?:\("([^"]*)"\))?\s*$',prefix)
                if hit:
                    route=base+(hit[1] or ''); ev=graph.evidence(p,line(text,decl),method='spring_get_mapping'); api=graph.node('api:GET:'+route,'API','GET '+route,ev,http_method='GET',route=route); graph.edge(cid,'EXPOSES',api,ev); graph.edge(api,'CALLS',mid,ev)
        if p.parent.name=='repository' and name=='MetadataRepository': graph.issue('dynamic_metadata_access',graph.evidence(p,1,method='java_review'),'JDBC catalog access is dynamic; no physical table dependency asserted')

def located_java(text,word):
    m=re.search(r'\b'+re.escape(word)+r'\b',text); return line(text,m.start()) if m else 1

def python_files(graph,roots):
    records=[]; modules={}
    for root in roots:
        repo=root.name
        for base in [root/'src',root/'scripts']:
            if not base.exists(): continue
            for p in sorted(base.rglob('*.py')):
                if p.is_symlink() or '__pycache__' in p.parts: continue
                text=p.read_text(); rel=p.relative_to(base).with_suffix(''); mod='.'.join(rel.parts); mod=mod.removesuffix('.__init__'); mid='python:'+repo+':'+mod; ev=graph.evidence(p,1,len(text.splitlines()) or 1,'python_ast'); fid=graph.file(p); graph.node(mid,'PythonModule',mod,ev); graph.edge(fid,'CONTAINS',mid,ev); modules[repo,mod]=mid
                try: tree=ast.parse(text)
                except SyntaxError: graph.issue('python_syntax',ev,'AST parse failed'); continue
                records.append((repo,p,mid,mod,tree))
                def visit(node, scope=(), parent=mid):
                    if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                        scope=scope+(node.name,); kind='PythonClass' if isinstance(node,ast.ClassDef) else 'PythonFunction'; ident=mid+':'+'.'.join(scope); e=graph.evidence(p,node.lineno,node.end_lineno,'python_ast'); graph.node(ident,kind,node.name,e,module=mod); graph.edge(parent,'CONTAINS',ident,e); parent=ident
                    for child in ast.iter_child_nodes(node): visit(child,scope,parent)
                visit(tree)
    for repo,p,mid,mod,tree in records:
        for n in ast.walk(tree):
            if isinstance(n,ast.Import): names=[a.name for a in n.names]
            elif isinstance(n,ast.ImportFrom):
                if n.level:
                    package=mod.split('.') if p.name=='__init__.py' else mod.split('.')[:-1]; prefix=package[:max(0,len(package)-n.level+1)]; names=['.'.join(prefix+([n.module] if n.module else []))]
                    if not n.module: names+=['.'.join(prefix+[a.name]) for a in n.names]
                else: names=[n.module or '']
            else: continue
            for name in names:
                target=modules.get((repo,name))
                if target and target!=mid: graph.edge(mid,'USES',target,graph.evidence(p,n.lineno,n.end_lineno,'python_import'))
        # Direct literal EXEC / qualified SELECT SQL, only when an actual execute call uses it.
        for n in ast.walk(tree):
            if not isinstance(n,ast.Call) or not n.args: continue
            if not isinstance(n.func,ast.Attribute) or n.func.attr not in ('execute','exec_driver_sql'): continue
            arg=n.args[0]
            if isinstance(arg,ast.Call) and isinstance(arg.func,ast.Name) and arg.func.id=='text' and arg.args: arg=arg.args[0]
            if isinstance(arg,ast.Constant) and isinstance(arg.value,str) and re.search(r'\b(?:dbo|stg|mart|audit)\.',arg.value,re.I):
                add_refs(graph,mid,'sqlserver',arg.value,p,arg.lineno,'python_sql_literal')
    for root in roots:
        for p in sorted((root/'notebooks').glob('*.ipynb')):
            d=read_json(p); fid=graph.file(p); ev=graph.evidence(p,1,method='notebook_document'); nid=graph.node('notebook:'+root.name+':'+p.stem,'Notebook',p.stem,ev); graph.edge(fid,'CONTAINS',nid,ev)
            for i,c in enumerate(d.get('cells',[])):
                if c.get('cell_type')!='code': continue
                try: tree=ast.parse(''.join(c['source']))
                except SyntaxError: graph.issue('notebook_syntax',graph.evidence(p,1,method='notebook_cell',cell=i),'Non-Python cell skipped'); continue
                for n in ast.walk(tree):
                    if isinstance(n,ast.ImportFrom) and n.module:
                        target=modules.get((root.name,n.module))
                        if target: graph.edge(nid,'USES',target,graph.evidence(p,n.lineno,n.end_lineno,'notebook_cell',cell=i))

def extract(workspace):
    workspace=Path(workspace).resolve(); graph=Graph(workspace); roots=[workspace/r for r in REPOS]
    for root in roots:
        if not root.is_dir(): raise ValueError('Missing sibling repository: '+root.name)
    db=roots[1]; files=[(p,engine) for engine in DBS for p in sorted((db/'sql'/engine).glob('*.sql'))]
    discover_sql(graph,files); adf(graph,roots[0]); java(graph,roots[2]); python_files(graph,roots)
    # Physical asset hierarchy, normalized without external connection details.
    for n in list(graph.nodes.values()):
        parts=n['id'].split(':')
        if n['kind'] not in ('Table','View','StoredProcedure') or len(parts)!=5: continue
        _,engine,db,schema,_=parts; ev=n['evidence'][0]; did=graph.node(f'database:{engine}:{db}','Database',db,ev,engine=engine); sid=graph.node(f'schema:{engine}:{db}:{schema}','Schema',schema,ev,engine=engine); graph.edge(did,'CONTAINS',sid,ev); graph.edge(sid,'CONTAINS',n['id'],ev)
    return graph.export()
