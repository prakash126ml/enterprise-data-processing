"""Conservative table-level SQL extractor for the checked-in dialect subset.
Not a full SQL grammar. Never executes SQL; masks comments and quoted values.
"""
import re
from .model import asset_id

IDENT=r'(?:\[[A-Za-z_][\w]*\]|`[A-Za-z_][\w]*`|[A-Za-z_][\w]*)'
NAME=IDENT+r'(?:\s*\.\s*'+IDENT+r')?'
MASK=re.compile(r"--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'",re.S)
DECL=re.compile(r'\bCREATE\s+(?:OR\s+(?:ALTER|REPLACE)\s+)?(TABLE|VIEW|PROCEDURE)\s+('+NAME+r')',re.I)
REF=re.compile(r'\b(FROM|JOIN|REFERENCES|INSERT\s+INTO|UPDATE|DELETE\s+FROM|EXEC(?:UTE)?)\s+('+NAME+r')',re.I)

def mask(text): return MASK.sub(lambda m: ''.join('\n' if c=='\n' else ' ' for c in m.group()),text)
def clean(name): return re.sub(r'\s+','',name).replace('[','').replace(']','').replace('`','').lower()
def line(text,pos): return text.count('\n',0,pos)+1

def references(sql):
    """Return verb, identifier, source offset. Resolve UPDATE aliases locally."""
    text=mask(sql); aliases={}
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+('+NAME+r')\s+(?:AS\s+)?('+IDENT+r')',text,re.I):
        alias=clean(m[2]); target=clean(m[1]);
        if alias not in {'where','join','left','right','inner','outer','on','group','order','set','having','union','with','end','offset','limit'}:
            aliases.setdefault(alias,set()).add(target)
    for m in REF.finditer(text):
        verb=' '.join(m[1].upper().split()); target=clean(m[2]);
        # DELETE FROM would otherwise be matched twice; read of UPDATE target is not asserted.
        if verb=='UPDATE' and target in aliases:
            if len(aliases[target])!=1: yield 'UNRESOLVED',target,m.start(); continue
            target=next(iter(aliases[target]))
        if verb=='FROM' and re.match(r'\s*\.',text[m.end():]):
            yield 'UNRESOLVED',target,m.start(); continue
        yield verb,target,m.start()

def resolve(graph,engine,name,procedure=False):
    kinds=('procedure',) if procedure else ('table','view')
    for kind in kinds:
        try: ident=asset_id(engine,name,kind)
        except ValueError: return None
        if ident in graph.nodes: return ident
    return None

def add_refs(graph,owner,engine,sql,path,base=1,method='sql_static',cell=None):
    for verb,name,pos in references(sql):
        ev=graph.evidence(path,base+line(sql,pos)-1,method=method,cell=cell)
        target=resolve(graph,engine,name,verb in ('EXEC','EXECUTE'))
        if verb=='UNRESOLVED' or not target:
            graph.issue('unresolved_sql_reference',ev,name); continue
        rel=('REFERENCES' if verb=='REFERENCES' else 'WRITES_TO' if verb in ('INSERT INTO','UPDATE','DELETE FROM') else 'EXECUTES' if verb in ('EXEC','EXECUTE') else 'READS_FROM')
        graph.edge(owner,rel,target,ev,'INFERRED')
    if re.search(r'\b(?:sp_executesql\b|EXEC(?:UTE)?\s*\(|MERGE\s+INTO\b|TRUNCATE\s+TABLE\b)',mask(sql),re.I):
        graph.issue('unsupported_sql_construct',graph.evidence(path,base,method=method,cell=cell),'Dynamic or unsupported SQL; manual review required')

def discover_sql(graph,files):
    blocks=[]
    for path,engine in files:
        text=path.read_text(); masked=mask(text); fid=graph.file(path); declarations=list(DECL.finditer(masked))
        for i,m in enumerate(declarations):
            kind={'TABLE':'Table','VIEW':'View','PROCEDURE':'StoredProcedure'}[m[1].upper()]; prefix={'Table':'table','View':'view','StoredProcedure':'procedure'}[kind]
            name=clean(m[2]); node=asset_id(engine,name,prefix); end=declarations[i+1].start() if i+1<len(declarations) else len(text)
            # SQL Server GO terminates the declaration body; source CREATE TABLE statements terminate at semicolon.
            chunk=text[m.start():end]; sep=re.search(r'^\s*GO[ \t]*$',mask(chunk),re.M|re.I) if engine=='sqlserver' else re.search(';',mask(chunk))
            if sep: chunk=chunk[:sep.start()]
            ev=graph.evidence(path,line(text,m.start()),line(text,m.start()+len(chunk)),method='sql_declaration')
            graph.node(node,kind,name,ev,engine=engine); graph.edge(fid,'CONTAINS',node,ev)
            blocks.append((node,engine,chunk,path,line(text,m.start()),kind))
    for node,engine,chunk,path,start,kind in blocks:
        if kind=='Table':
            for verb,name,pos in references(chunk):
                if verb!='REFERENCES': continue
                ev=graph.evidence(path,start+line(chunk,pos)-1,method='sql_foreign_key'); target=resolve(graph,engine,name)
                if target: graph.edge(node,'REFERENCES',target,ev,'DECLARED')
                else: graph.issue('unresolved_foreign_key',ev,name)
        else: add_refs(graph,node,engine,chunk,path,start)
