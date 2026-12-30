"""Stable, typed graph interchange. Relations point from subject to object."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

REPOS = ('enterprise-data-factory','enterprise-database-platform','enterprise-java-backend','enterprise-data-processing')
DBS = {'mysql': ('insurance_source','insurance_source'), 'postgresql': ('insurance_partner','public'), 'sqlserver': ('insurance_core','dbo')}

def asset_id(engine, name, kind='table'):
    db, schema = DBS[engine]
    parts = name.lower().replace('[','').replace(']','').replace('`','').split('.')
    if len(parts)==2: schema,name=parts
    elif len(parts)==1: name=parts[0]
    else: raise ValueError('Unsupported SQL identifier')
    if not all(re.fullmatch(r'[a-z_][a-z0-9_]*', x) for x in (schema,name)):
        raise ValueError('Unsupported SQL identifier')
    return f'{kind}:{engine}:{db}:{schema}:{name}'

def digest(value):
    return hashlib.sha256(value if isinstance(value,bytes) else value.encode()).hexdigest()

class Graph:
    def __init__(self, workspace):
        self.workspace=Path(workspace).resolve(); self.nodes={}; self.edges={}; self.issues=[]; self.files={}; self.commits={}
    def evidence(self, path, start=1, end=None, method='source', cell=None):
        path=Path(path).resolve(); rel=path.relative_to(self.workspace); repo=rel.parts[0]
        if repo not in REPOS: raise ValueError('Unknown repository')
        if repo not in self.commits:
            try:
                result=subprocess.run(['git','-C',str(self.workspace/repo),'rev-parse','HEAD'],capture_output=True,text=True,timeout=3)
                self.commits[repo]=result.stdout.strip() if result.returncode==0 else None
            except (OSError,subprocess.TimeoutExpired): self.commits[repo]=None
        file=str(Path(*rel.parts[1:])); key=f'{repo}/{file}'
        if key not in self.files: self.files[key]=digest(path.read_bytes())
        return {'repository':repo,'path':file,'line_start':int(start),'line_end':int(end or start),'cell':cell,'git_head':self.commits[repo],'file_sha256':self.files[key],'method':method}
    def node(self,id,kind,name,evidence=None,**props):
        n=self.nodes.setdefault(id,{'id':id,'kind':kind,'name':name,'properties':{},'evidence':[]})
        if n['kind']!=kind: raise ValueError('Entity kind conflict')
        n['properties'].update(props)
        if evidence and evidence not in n['evidence']: n['evidence'].append(evidence)
        return id
    def edge(self,source,relation,target,evidence,confidence='DECLARED'):
        if source not in self.nodes or target not in self.nodes: raise ValueError('Dangling edge')
        if confidence not in ('DECLARED','INFERRED','OBSERVED'): raise ValueError('Unsupported confidence')
        key=(source,relation,target,confidence)
        e=self.edges.setdefault(key,{'id':'edge:'+digest('|'.join(key))[:24],'source':source,'relation':relation,'target':target,'confidence':confidence,'evidence':[]})
        if evidence not in e['evidence']: e['evidence'].append(evidence)
        return e['id']
    def issue(self,code,evidence,detail):
        item={'code':code,'evidence':evidence,'detail':detail}
        if item not in self.issues: self.issues.append(item)
    def file(self,path):
        ev=self.evidence(path,1,1,'file'); repo=ev['repository']; rid=self.node('repo:'+repo,'Repository',repo)
        fid=self.node(f'file:{repo}:{ev["path"]}','SourceFile',ev['path'],ev)
        self.edge(rid,'CONTAINS',fid,ev); return fid
    def export(self):
        return {'schema_version':'1.0','nodes':sorted(self.nodes.values(),key=lambda n:n['id']), 'relationships':sorted(self.edges.values(),key=lambda e:e['id']), 'unresolved':self.issues,'source_manifest':dict(sorted(self.files.items())), 'repository_heads':self.commits}

def write_json(path,data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp'); temp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n'); temp.replace(path)
