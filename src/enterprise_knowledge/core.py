"""Project-scoped graph, validated configuration and safe source discovery."""
import fnmatch
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

SKIP = {'.git','.venv','venv','node_modules','target','build','dist','runtime','__pycache__','.pytest_cache','.ipynb_checkpoints','vendor','tests','test'}
EXT = {'.py','.java','.sql','.json','.ipynb'}

def sha(data): return hashlib.sha256(data).hexdigest()
def part(s): return quote(str(s),safe='-_.~/{}#')
def ident(s): return isinstance(s,str) and bool(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',s))
def slug(s): return isinstance(s,str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',s))
@dataclass(frozen=True)
class Source:
    repo: str
    path: str
    text: str
    checksum: str
    head: str | None

class Config:
    def __init__(self,path):
        self.path=Path(path).resolve(); d=json.loads(self.path.read_text()); self.project=d['project_id']
        if not slug(self.project): raise ValueError('Invalid project_id')
        self.repos={}; self.dbs={}; self.rules=[]
        self.exclude=d.get('exclude',[])
        if not isinstance(self.exclude,list) or not all(isinstance(x,str) for x in self.exclude): raise ValueError('exclude must be strings')
        self.max_bytes=d.get('max_file_bytes',512000); self.max_files=d.get('max_files',10000)
        if not isinstance(self.max_bytes,int) or not 1<=self.max_bytes<=5000000 or not isinstance(self.max_files,int) or not 1<=self.max_files<=100000: raise ValueError('Invalid discovery limits')
        for r in d['repositories']:
            name=r['id']; root=(self.path.parent/r['path']).resolve()
            if not slug(name) or name in self.repos or not root.is_dir(): raise ValueError('Invalid, duplicate or missing repository')
            if any(root==v or root.is_relative_to(v) or v.is_relative_to(root) for v in self.repos.values()): raise ValueError('Overlapping repository roots')
            self.repos[name]=root
        if not self.repos: raise ValueError('At least one repository required')
        for db in d.get('databases',[]):
            k=db['id']; engine=db['engine']; name=db['database']; schema=db['schema']
            if not slug(k) or k in self.dbs or engine not in ('mysql','postgresql','sqlserver') or not ident(name) or not ident(schema): raise ValueError('Invalid database binding')
            self.dbs[k]={'engine':engine,'database':name,'schema':schema}
        for r in d.get('bindings',[]):
            if r['repo'] not in self.repos or r['database'] not in self.dbs or not isinstance(r['glob'],str): raise ValueError('Invalid binding')
            self.rules.append(r)
        self.links={}
        for r in d.get('adf_links',[]):
            k=(r['repo'],r['name'])
            if k in self.links or k[0] not in self.repos or r['database'] not in self.dbs: raise ValueError('Invalid ADF binding')
            self.links[k]=r['database']
    def binding(self,s,receiver=None):
        rules=[r for r in self.rules if r['repo']==s.repo and fnmatch.fnmatchcase(s.path,r['glob'])]
        exact={r['database'] for r in rules if receiver is not None and r.get('receiver')==receiver}
        defaults={r['database'] for r in rules if not r.get('receiver')}
        choices=exact or defaults
        return next(iter(choices)) if len(choices)==1 else None
    def adf_binding(self,s,name,engine,database):
        if (s.repo,name) in self.links: return self.links[s.repo,name]
        matches=[k for k,v in self.dbs.items() if v['engine']==engine and v['database']==database]
        return matches[0] if len(matches)==1 else None

class Graph:
    def __init__(self,cfg): self.cfg=cfg; self.nodes={}; self.edges={}; self.issues=[]; self.manifest={}; self.heads={}; self.stats={}
    def id(self,kind,*parts): return ':'.join(['project',part(self.cfg.project),kind,*map(part,parts)])
    def ev(self,s,start=1,end=None,method='source',cell=None):
        return {'repository':s.repo,'path':s.path,'line_start':start,'line_end':end or start,'cell':cell,'git_head':s.head,'file_sha256':s.checksum,'method':method}
    def node(self,id,kind,name,ev=None,**props):
        n=self.nodes.setdefault(id,{'id':id,'kind':kind,'name':name,'properties':{},'evidence':[]})
        if n['kind']!=kind: raise ValueError('Node kind collision')
        n['properties'].update(props)
        if ev and ev not in n['evidence']: n['evidence'].append(ev)
        return id
    def edge(self,a,r,b,ev,confidence='DECLARED'):
        if a not in self.nodes or b not in self.nodes: raise ValueError('Dangling relationship')
        key=(a,r,b,confidence); eid='edge:'+sha(json.dumps(key).encode())
        e=self.edges.setdefault(key,{'id':eid,'source':a,'relation':r,'target':b,'confidence':confidence,'evidence':[]})
        if ev not in e['evidence']: e['evidence'].append(ev)
    def issue(self,code,s=None,detail='',ev=None):
        item={'code':code,'detail':detail,'evidence':ev or (self.ev(s) if s else None)}
        if item not in self.issues: self.issues.append(item)
    def file(self,s):
        rid=self.id('repo',s.repo); fid=self.node(self.id('file',s.repo,s.path),'SourceFile',s.path,self.ev(s)); self.edge(rid,'CONTAINS',fid,self.ev(s)); return fid
    def asset(self,db,name,kind='Table',ev=None,create=False):
        if not db: return None
        b=self.cfg.dbs[db]; parts=name.replace('[','').replace(']','').replace('`','').split('.')
        if len(parts)==1: parts=[b['schema'],parts[0]]
        if len(parts)!=2 or not all(ident(x) for x in parts): return None
        # PostgreSQL unquoted identifiers fold; SQL Server/MySQL case sensitivity varies.
        # Preserve case for these two engines; config must match actual spelling.
        schema,n=parts
        if b['engine']=='postgresql': schema,n=schema.lower(),n.lower()
        id=self.id({'Table':'table','View':'view','StoredProcedure':'procedure'}[kind],db,schema,n)
        if create:
            self.node(id,kind,n,ev,connection_id=db,engine=b['engine'],database=b['database'],schema=schema)
            did=self.node(self.id('database',db),'Database',b['database'],ev,connection_id=db,engine=b['engine'])
            sid=self.node(self.id('schema',db,schema),'Schema',schema,ev,connection_id=db)
            self.edge(did,'CONTAINS',sid,ev); self.edge(sid,'CONTAINS',id,ev)
        return id if id in self.nodes else None
    def resolve(self,db,name,proc=False):
        candidates=[x for k in (['StoredProcedure'] if proc else ['Table','View']) if (x:=self.asset(db,name,k))]
        return candidates[0] if len(candidates)==1 else None
    def export(self):
        return {'schema_version':'2.0','project_id':self.cfg.project,'nodes':sorted(self.nodes.values(),key=lambda n:n['id']),'relationships':sorted(self.edges.values(),key=lambda e:e['id']),'unresolved':self.issues,'source_manifest':dict(sorted(self.manifest.items())),'repository_heads':self.heads,'coverage':self.stats}

def discover(cfg,g):
    seen=0
    for repo,root in sorted(cfg.repos.items()):
        g.node(g.id('repo',repo),'Repository',repo)
        try:
            r=subprocess.run(['git','-C',str(root),'rev-parse','--show-toplevel','HEAD'],capture_output=True,text=True,timeout=3)
            lines=r.stdout.splitlines(); head=lines[1] if r.returncode==0 and len(lines)==2 and Path(lines[0]).resolve()==root else None
        except (OSError,subprocess.TimeoutExpired): head=None
        g.heads[repo]=head
        for base,dirs,files in os.walk(root,followlinks=False):
            dirs[:]=sorted(d for d in dirs if d not in SKIP and not d.startswith('.') and not (Path(base)/d).is_symlink() and not any(fnmatch.fnmatchcase((Path(base)/d).relative_to(root).as_posix(),p) for p in cfg.exclude))
            for name in sorted(files):
                p=Path(base)/name; rel=p.relative_to(root).as_posix()
                if name.startswith('.') or p.is_symlink() or p.suffix.lower() not in EXT or any(fnmatch.fnmatchcase(rel,x) for x in cfg.exclude) or re.search(r'(secret|credential|password|token|private.?key)',name,re.I): continue
                seen+=1
                if seen>cfg.max_files: raise ValueError('Source file limit exceeded; narrow input scope')
                try:
                    with p.open('rb') as f: raw=f.read(cfg.max_bytes+1)
                    if len(raw)>cfg.max_bytes: g.issue('file_too_large',detail=f'{repo}/{rel}'); continue
                    text=raw.decode('utf-8-sig')
                except (OSError,UnicodeError): g.issue('file_unreadable',detail=f'{repo}/{rel}'); continue
                yield Source(repo,rel,text,sha(raw),head)


def write_json(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp');temp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n');temp.replace(path)
