"""Full deterministic snapshot rebuild. Adapters are injectable; no execution of input code."""
from collections import Counter
from .core import Config, Graph, discover
from .adapters import DEFAULT_ADAPTERS, ADFAdapter
from .retrieval import documents, BM25, impact, evaluate

def ingest(config, adapter_types=DEFAULT_ADAPTERS):
    cfg=config if isinstance(config,Config) else Config(config); g=Graph(cfg); adapters=[t() for t in adapter_types]; pending=[]; counts=Counter()
    for s in discover(cfg,g):
        matches=[a for a in adapters if a.supports(s)]
        if not matches: continue
        if len(matches)!=1: g.issue('ambiguous_adapter',s); continue
        a=matches[0]; g.manifest[f'{s.repo}/{s.path}']=s.checksum
        try:
            state=a.declare(g,s); pending.append((a,s,state)); counts[type(a).__name__]+=1
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,RecursionError) as e:g.issue('adapter_declaration_error',s,type(e).__name__)
    # All declarations exist. ADF datasets must resolve before pipeline Copy activities.
    pending.sort(key=lambda x: 0 if isinstance(x[0],ADFAdapter) and x[2] and x[2][0]=='Dataset' else 1)
    for a,s,state in pending:
        try:a.link(g,s,state)
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,RecursionError) as e:g.issue('adapter_link_error',s,type(e).__name__)
    g.stats={'files_by_adapter':dict(counts),'issue_counts':dict(Counter(x['code'] for x in g.issues)), 'snapshot':'full_rebuild'}
    return g.export()

def snapshot_delta(previous,current):
    if previous['project_id']!=current['project_id']:raise ValueError('Project mismatch')
    a,b=previous['source_manifest'],current['source_manifest']; return {'added':sorted(b.keys()-a.keys()),'removed':sorted(a.keys()-b.keys()),'changed':sorted(k for k in a.keys()&b.keys() if a[k]!=b[k])}
