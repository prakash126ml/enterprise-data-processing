"""Built-in adapters. Declarations precede relationship resolution across repositories."""
import ast
import json
import re
from collections import defaultdict
from pathlib import PurePosixPath
from .syntax import mask, line, IDENT, java_mask, matching, METHOD, JAVA_MASK

NAME=IDENT+r'(?:\s*\.\s*'+IDENT+r')*'
DDL=re.compile(r'\bCREATE\s+(?:OR\s+(?:ALTER|REPLACE)\s+)?(TABLE|VIEW|PROCEDURE)\s+(?:IF\s+NOT\s+EXISTS\s+)?('+NAME+r')',re.I)
REF=re.compile(r'\b(FROM|JOIN|REFERENCES|INSERT\s+INTO|UPDATE|DELETE\s+FROM|EXEC(?:UTE)?)\s+('+NAME+r')',re.I)
SQL=re.compile(r'\b(?:SELECT\b.*\bFROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|EXEC(?:UTE)?\s+\w+)',re.I|re.S)

def clean(s): return re.sub(r'\s+','',s).replace('[','').replace(']','').replace('`','')
def ref_sql(g,s,owner,db,sql,base=1,method='sql_static',cell=None,only_fk=False):
    text=mask(sql); aliases=defaultdict(set)
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+('+NAME+r')\s+(?:AS\s+)?('+IDENT+r')',text,re.I):
        if m[2].lower() not in {'where','join','left','right','inner','outer','on','group','order','set','having','union','with','end','offset','limit','cross','full'}: aliases[clean(m[2])].add(clean(m[1]))
    # CTE names are local aliases, not physical tables.
    ctes={m[1].lower() for m in re.finditer(r'(?:\bWITH\s+|,\s*)(\w+)\s+AS\s*\(',text,re.I)}
    if re.search(r'\b(?:sp_executesql|MERGE\s+INTO|TRUNCATE\s+TABLE)\b|\bEXEC(?:UTE)?\s*\(',text,re.I): g.issue('unsupported_sql_construct',s,ev=g.ev(s,base,method=method,cell=cell))
    for m in REF.finditer(text):
        verb=' '.join(m[1].upper().split()); name=clean(m[2]); ev=g.ev(s,base+line(sql,m.start())-1,method=method,cell=cell)
        if only_fk and verb!='REFERENCES': continue
        if name.lower() in ctes: continue
        if verb=='UPDATE' and name in aliases:
            if len(aliases[name])!=1: g.issue('ambiguous_sql_alias',s,name,ev); continue
            name=next(iter(aliases[name]))
        proc=verb in ('EXEC','EXECUTE'); target=g.resolve(db,name,proc)
        if not target: g.issue('unresolved_sql_reference' if db else 'unbound_sql_reference',s,name,ev); continue
        rel='REFERENCES' if verb=='REFERENCES' else 'WRITES_TO' if verb in ('INSERT INTO','UPDATE','DELETE FROM') else 'EXECUTES' if proc else 'READS_FROM'
        g.edge(owner,rel,target,ev,'DECLARED' if rel=='REFERENCES' else 'INFERRED')

def columns(g,s,owner,chunk,base):
    text=mask(chunk); left=text.find('(')
    if left<0:return
    right=matching(text,left,'(',')')
    if right is None:g.issue('unbalanced_table_declaration',s);return
    depth=0; start=left+1; spans=[]
    for i in range(start,right):
        if text[i]=='(':depth+=1
        elif text[i]==')':depth-=1
        elif text[i]==',' and depth==0:spans.append((start,i));start=i+1
    spans.append((start,right))
    for a,b in spans:
        m=re.match(r'\s*('+IDENT+r')\s+([A-Za-z_][A-Za-z0-9_]*(?:\s*\(\s*(?:\d+|MAX)(?:\s*,\s*\d+)?\s*\))?)',text[a:b],re.I)
        if not m or clean(m[1]).upper() in {'CONSTRAINT','PRIMARY','FOREIGN','UNIQUE','CHECK','KEY','INDEX'}:continue
        name=clean(m[1]); ev=g.ev(s,base+line(chunk,a+m.start(1))-1,method='sql_column_declaration'); cid=g.node(owner+':column:'+name,'Column',name,ev,sql_type=m[2].upper(),table_id=owner);g.edge(owner,'CONTAINS',cid,ev)

class Adapter:
    def supports(self,s): raise NotImplementedError
    def declare(self,g,s): raise NotImplementedError
    def link(self,g,s,state): pass

class SQLAdapter(Adapter):
    def supports(self,s): return s.path.lower().endswith('.sql')
    def declare(self,g,s):
        db=g.cfg.binding(s); fid=g.file(s); matches=list(DDL.finditer(mask(s.text))); blocks=[]
        if not db: g.issue('sql_database_binding_required',s); return blocks
        for i,m in enumerate(matches):
            kind={'TABLE':'Table','VIEW':'View','PROCEDURE':'StoredProcedure'}[m[1].upper()]; end=matches[i+1].start() if i+1<len(matches) else len(s.text); chunk=s.text[m.start():end]
            sep=re.search(r'^\s*GO[ \t]*$',mask(chunk),re.M|re.I)
            if not sep and kind!='StoredProcedure': sep=re.search(';',mask(chunk))
            if sep: chunk=chunk[:sep.start()]
            start=line(s.text,m.start()); ev=g.ev(s,start,line(s.text,m.start()+len(chunk)),'sql_declaration'); owner=g.asset(db,clean(m[2]),kind,ev,True)
            if not owner: g.issue('unsupported_sql_identifier',s,ev=ev); continue
            g.edge(fid,'CONTAINS',owner,ev)
            if kind=='Table':columns(g,s,owner,chunk,start)
            blocks.append((owner,db,chunk,start,kind))
        if not matches and SQL.search(mask(s.text)): blocks.append((fid,db,s.text,1,'Script'))
        return blocks
    def link(self,g,s,state):
        for owner,db,chunk,start,kind in state: ref_sql(g,s,owner,db,chunk,start,only_fk=kind=='Table')

class ADFAdapter(Adapter):
    types={'MySql':'mysql','MySqlV2':'mysql','PostgreSql':'postgresql','PostgreSqlV2':'postgresql','SqlServer':'sqlserver','AzureSqlDatabase':'sqlserver'}
    def supports(self,s): return s.path.lower().endswith('.json')
    def declare(self,g,s):
        d=json.loads(s.text)
        if not isinstance(d,dict) or not isinstance(d.get('name'),str) or not isinstance(d.get('properties'),dict): return None
        n=d['name']; p=d['properties']; kind='Pipeline' if isinstance(p.get('activities'),list) else 'Dataset' if 'linkedServiceName' in p and 'type' in p else 'Trigger' if isinstance(p.get('pipelines'),list) else 'LinkedService' if p.get('type') in self.types or '/linkedService/' in '/'+s.path else None
        if not kind: return None
        # Identifier-like names only; do not copy config payloads or connection strings.
        if not re.fullmatch(r'[\w. -]{1,180}',n): g.issue('unsupported_adf_name',s); return None
        fid=g.file(s); ev=g.ev(s,1,len(s.text.splitlines()) or 1,'adf_artifact'); owner=g.id(kind.lower(),s.repo,n)
        if owner in g.nodes: g.issue('duplicate_adf_artifact',s,n); self.duplicates.add(owner); return None
        g.node(owner,kind,n,ev); g.edge(fid,'CONTAINS',owner,ev)
        if kind=='LinkedService':
            db=g.cfg.adf_binding(s,n,self.types.get(p.get('type')),p.get('typeProperties',{}).get('database'))
            if db:
                b=g.cfg.dbs[db]; g.nodes[owner]['properties']['connection_id']=db; target=g.node(g.id('database',db),'Database',b['database'],ev,engine=b['engine'],connection_id=db); g.edge(owner,'CONNECTS_TO',target,ev)
            else: g.issue('adf_database_binding_required',s,n)
        if kind=='Pipeline':
            for a in p['activities']:
                if not isinstance(a.get('name'),str): continue
                aid=g.node(g.id('activity',s.repo,n,a['name']),'Activity',a['name'],ev,activity_type=a.get('type','unknown')); g.edge(owner,'CONTAINS',aid,ev)
        return (kind,owner,n,p)
    def __init__(self): self.duplicates=set()
    def get(self,g,s,kind,name):
        i=g.id(kind,s.repo,name); return i if i in g.nodes and i not in self.duplicates else None
    def link(self,g,s,state):
        if not state: return
        kind,owner,n,p=state; ev=g.ev(s,1,len(s.text.splitlines()) or 1,'adf_artifact')
        if owner in self.duplicates: return
        if kind=='Dataset':
            lid=self.get(g,s,'linkedservice',p['linkedServiceName'].get('referenceName')); t=p.get('typeProperties',{}); name=t.get('table',t.get('tableName'))
            if lid: g.edge(owner,'USES',lid,ev)
            db=g.nodes[lid]['properties'].get('connection_id') if lid else None
            if db and isinstance(name,str) and isinstance(t.get('schema',''),str):
                name=(t['schema']+'.'+name) if t.get('schema') else name; target=g.resolve(db,name)
                if target: g.edge(owner,'CONNECTS_TO',target,ev); g.nodes[owner]['properties']['physical_id']=target; return
            g.issue('unresolved_adf_dataset',s,n)
        elif kind=='Pipeline':
            for a in p['activities']:
                aid=g.id('activity',s.repo,n,a.get('name')); t=a.get('typeProperties',{}); ae=g.ev(s,1,len(s.text.splitlines()) or 1,'adf_activity')
                if aid not in g.nodes: continue
                for dep in a.get('dependsOn',[]):
                    target=g.id('activity',s.repo,n,dep.get('activity'))
                    if target in g.nodes: g.edge(aid,'DEPENDS_ON',target,ae)
                    else: g.issue('unresolved_activity',s)
                typ=a.get('type')
                if typ=='Copy':
                    for key,rel in [('inputs','READS_FROM'),('outputs','WRITES_TO')]:
                        for item in a.get(key,[]):
                            did=self.get(g,s,'dataset',item.get('referenceName')); target=g.nodes[did]['properties'].get('physical_id') if did else None
                            if did: g.edge(aid,rel,did,ae)
                            if target:
                                g.edge(aid,rel,target,ae); g.edge(owner,rel,target,ae)
                            else: g.issue('unresolved_copy_target',s)
                elif typ=='SqlServerStoredProcedure':
                    lid=self.get(g,s,'linkedservice',a.get('linkedServiceName',{}).get('referenceName')); db=g.nodes[lid]['properties'].get('connection_id') if lid else None; name=t.get('storedProcedureName'); target=g.resolve(db,name,True) if isinstance(name,str) else None
                    if target: g.edge(aid,'EXECUTES',target,ae); g.edge(owner,'EXECUTES',target,ae)
                    else: g.issue('unresolved_adf_procedure',s)
                elif typ=='ExecutePipeline':
                    target=self.get(g,s,'pipeline',t.get('pipeline',{}).get('referenceName'))
                    if target: g.edge(aid,'EXECUTES',target,ae); g.edge(owner,'EXECUTES',target,ae)
                    else: g.issue('unresolved_child_pipeline',s)
                else: g.issue('unsupported_adf_activity',s)
        elif kind=='Trigger':
            for item in p['pipelines']:
                target=self.get(g,s,'pipeline',item.get('pipelineReference',{}).get('referenceName'))
                if target: g.edge(owner,'EXECUTES',target,ev)
                else: g.issue('unresolved_trigger_pipeline',s)

class JavaAdapter(Adapter):
    def __init__(self): self.types=defaultdict(list); self.methods=defaultdict(list)
    def supports(self,s): return s.path.lower().endswith('.java')
    def declare(self,g,s):
        text=s.text; masked=java_mask(text); pkg=re.search(r'\bpackage\s+([\w.]+);',masked); cls=re.search(r'\b(?:class|record|interface|enum)\s+(\w+)',masked)
        if not cls: g.issue('java_type_not_found',s); return None
        name=cls[1]; qualified=(pkg[1]+'.' if pkg else '')+name; ev=g.ev(s,line(text,cls.start()),method='java_type'); fid=g.file(s)
        # File scope avoids collision between duplicate FQCNs or source sets.
        cid=g.node(g.id('java',s.repo,s.path,qualified),'JavaClass',name,ev,qualified_name=qualified); g.edge(fid,'CONTAINS',cid,ev); self.types[s.repo,name].append(cid)
        records=[]
        for m in METHOD.finditer(masked):
            end=matching(masked,m.end()-1,'(',')')
            if end is None: continue
            brace=re.match(r'\s*\{',masked[end+1:])
            if not brace: continue
            start=end+brace.end(); stop=matching(masked,start,'{','}')
            if stop is None: continue
            # Distinguish overloads with normalized parameter text, not a line number.
            signature=' '.join(masked[m.end():end].split()); mid=g.id('java_method',s.repo,s.path,qualified,m[1],signature); ev=g.ev(s,line(text,m.start()),line(text,stop),'java_method')
            if mid in g.nodes: g.issue('java_duplicate_signature',s,m[1],ev); continue
            g.node(mid,'JavaMethod',m[1],ev,owner=qualified,signature=signature); g.edge(cid,'CONTAINS',mid,ev); self.methods[cid,m[1]].append(mid); records.append((m[1],mid,m.start(),start,stop))
        return cid,qualified,records,masked
    def link(self,g,s,state):
        if not state:return
        cid,qualified,records,masked=state; text=s.text; fields={}
        for m in re.finditer(r'\b(?:private|protected|public)\s+(?:final\s+)?(\w+)\s+([\w,\s]+);',masked):
            candidates=self.types[s.repo,m[1]]
            if len(candidates)==1:
                for field in m[2].split(','): fields[field.strip()]=candidates[0]
            elif len(candidates)>1: g.issue('ambiguous_java_type',s,m[1])
        for field,target in fields.items(): g.edge(cid,'USES',target,g.ev(s,method='java_field'),'INFERRED')
        constants={m[1]:(m[2],m.start(2)) for m in re.finditer(r'\bString\s+(\w+)\s*=\s*"((?:\\.|[^"\\])*)"',text) if SQL.search(m[2]) and not masked[m.start():m.start()+6].isspace()}
        base=re.search(r'@RequestMapping\("([^"]*)"\)',text); base=base[1] if base else ''
        for name,mid,decl,start,stop in records:
            body=text[start:stop+1]; code=masked[start:stop+1]
            for call in re.finditer(r'\b(\w+)\s*\.\s*(\w+)\s*\(',code):
                target=fields.get(call[1]); candidates=self.methods[target,call[2]] if target else []
                if len(candidates)==1:g.edge(mid,'CALLS',candidates[0],g.ev(s,line(text,start+call.start()),method='java_field_call'),'INFERRED')
                elif len(candidates)>1:g.issue('ambiguous_java_call',s,call[2])
            for call in re.finditer(r'(?<![.\w])([A-Za-z_]\w*)\s*\(',code):
                candidates=self.methods[cid,call[1]]
                if len(candidates)==1 and candidates[0]!=mid:g.edge(mid,'CALLS',candidates[0],g.ev(s,line(text,start+call.start()),method='java_local_call'),'INFERRED')
            # Only methods with a supported JDBC call are inspected for SQL literals/constants.
            receivers=set(re.findall(r'\b(\w+)\s*\.\s*(?:query\w*|update|execute|batchUpdate)\s*\(',code))
            if receivers:
                bindings={g.cfg.binding(s,r) for r in receivers}; db=next(iter(bindings)) if len(bindings)==1 else None
                found=False
                for const,(sql,pos) in constants.items():
                    if re.search(r'\b'+re.escape(const)+r'\b',code): ref_sql(g,s,mid,db,sql,line(text,pos),'java_sql_constant'); found=True
                for literal in JAVA_MASK.finditer(body):
                    token=literal.group()
                    if token.startswith('"') and SQL.search(token): ref_sql(g,s,mid,db,token[1:-1],line(text,start+literal.start()),'java_sql_literal'); found=True
                if not found: g.issue('dynamic_or_unrecognized_java_sql',s,name,g.ev(s,line(text,decl),method='java_review'))
            prefix=text[max(0,decl-400):decl]; hit=re.search(r'@(Get|Post|Put|Delete|Patch)Mapping(?:\(\s*"([^"]*)"\s*\)|\(\s*\))?\s*$',prefix)
            if hit:
                verb=hit[1].upper(); route=base+(hit[2] or ''); ev=g.ev(s,line(text,decl),method='spring_mapping'); api=g.node(g.id('api',s.repo,verb,route,s.path,qualified,name,g.nodes[mid]['properties']['signature']),'API',verb+' '+route,ev,http_method=verb,route=route,repository=s.repo); g.edge(cid,'EXPOSES',api,ev); g.edge(api,'CALLS',mid,ev)
        if 'getMetaData(' in text:g.issue('dynamic_catalog_access',s,ev=g.ev(s,method='java_review'))

class PythonAdapter(Adapter):
    def __init__(self):self.modules=defaultdict(list)
    def supports(self,s):return s.path.lower().endswith(('.py','.ipynb'))
    def declare(self,g,s):
        fid=g.file(s); notebook=s.path.endswith('.ipynb'); cells=[]
        if notebook:
            d=json.loads(s.text); owner=g.node(g.id('notebook',s.repo,s.path),'Notebook',PurePosixPath(s.path).stem,g.ev(s,method='notebook_document')); g.edge(fid,'CONTAINS',owner,g.ev(s)); cells=[(i,''.join(c['source'])) for i,c in enumerate(d.get('cells',[])) if c.get('cell_type')=='code']
            mod=None
        else:
            parts=list(PurePosixPath(s.path).with_suffix('').parts)
            if parts[0]=='src':parts=parts[1:]
            if parts[-1]=='__init__':parts=parts[:-1]
            mod='.'.join(parts) or '__init__'; owner=g.node(g.id('python',s.repo,s.path),'PythonModule',mod,g.ev(s,1,len(s.text.splitlines()) or 1,'python_ast'),module=mod); g.edge(fid,'CONTAINS',owner,g.ev(s)); self.modules[s.repo,mod].append(owner); cells=[(None,s.text)]
        records=[]
        for cell,code in cells:
            try:tree=ast.parse(code)
            except SyntaxError:g.issue('python_syntax' if cell is None else 'notebook_syntax',s,ev=g.ev(s,method='python_ast',cell=cell));continue
            owners={}; occurrences=defaultdict(int)
            def visit(n,parent=owner,scope=()):
                if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                    scope=scope+(n.name,); kind='PythonClass' if isinstance(n,ast.ClassDef) else 'PythonFunction'; ev=g.ev(s,n.lineno,n.end_lineno,'python_ast',cell); occurrences[scope]+=1; node=g.node(g.id(kind.lower(),s.repo,s.path,str(cell),'.'.join(scope),occurrences[scope]),kind,n.name,ev,module=mod or s.path); g.edge(parent,'CONTAINS',node,ev); parent=node
                owners[n]=parent
                for child in ast.iter_child_nodes(n):visit(child,parent,scope)
            visit(tree); records.append((cell,tree,owners))
        return owner,mod,records
    def link(self,g,s,state):
        if not state:return
        owner,mod,records=state
        for cell,tree,owners in records:
            for n in ast.walk(tree):
                if isinstance(n,ast.Import): names=[a.name for a in n.names]
                elif isinstance(n,ast.ImportFrom):
                    if n.level and mod:
                        package=mod.split('.') if s.path.endswith('/__init__.py') else mod.split('.')[:-1]; prefix=package[:max(0,len(package)-n.level+1)]; names=['.'.join(prefix+([n.module] if n.module else []))]
                        if not n.module:names+=['.'.join(prefix+[a.name]) for a in n.names]
                    else:names=[n.module or '']
                else:names=[]
                for name in names:
                    hits=self.modules[s.repo,name] or [x for (repo,m),ids in self.modules.items() if m==name for x in ids]
                    if len(hits)==1 and hits[0]!=owner:g.edge(owner,'USES',hits[0],g.ev(s,n.lineno,n.end_lineno,'python_import',cell),'INFERRED')
                    elif len(hits)>1:g.issue('ambiguous_python_import',s,name,g.ev(s,n.lineno,method='python_import',cell=cell))
                if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in ('execute','executemany','read_sql','read_sql_query') and n.args:
                    arg=n.args[0]; receiver=n.func.value.id if isinstance(n.func.value,ast.Name) else None
                    if isinstance(arg,ast.Call) and isinstance(arg.func,ast.Name) and arg.func.id=='text' and arg.args:arg=arg.args[0]
                    if isinstance(arg,ast.Constant) and isinstance(arg.value,str) and SQL.search(arg.value):
                        ref_sql(g,s,owners[n],g.cfg.binding(s,receiver),arg.value,n.lineno,'python_sql_literal',cell)
                    elif not isinstance(arg,ast.Constant):g.issue('dynamic_python_sql',s,ev=g.ev(s,n.lineno,method='python_review',cell=cell))

DEFAULT_ADAPTERS=(SQLAdapter,ADFAdapter,JavaAdapter,PythonAdapter)
