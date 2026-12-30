"""Generic local knowledge CLI. No database connection or LLM required."""
import argparse,json,sys
from pathlib import Path
from collections import Counter
from .engine import ingest,snapshot_delta
from .core import write_json
from .retrieval import documents,BM25,impact,evaluate

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',type=Path,required=True,help='Dedicated output directory for one project'); sub=p.add_subparsers(dest='cmd',required=True)
    i=sub.add_parser('ingest');i.add_argument('--config',required=True,type=Path)
    s=sub.add_parser('search');s.add_argument('question');s.add_argument('--top-k',type=int,default=5)
    t=sub.add_parser('impact');t.add_argument('entity_id');t.add_argument('--direction',choices=['upstream','downstream'],default='downstream');t.add_argument('--depth',type=int,default=12)
    e=sub.add_parser('evaluate');e.add_argument('--cases',type=Path,required=True);e.add_argument('--paths',type=Path)
    f=sub.add_parser('entities');f.add_argument('--kind');sub.add_parser('summary')
    a=p.parse_args(argv); out=a.output; path=out/'metadata.json'
    try:
        if a.cmd=='ingest':
            g=ingest(a.config); delta=snapshot_delta(json.loads(path.read_text()),g) if path.exists() else {'added':sorted(g['source_manifest']),'removed':[],'changed':[]}
            write_json(path,g);write_json(out/'retrieval-documents.json',documents(g));write_json(out/'snapshot-delta.json',delta)
            print(json.dumps({'project':g['project_id'],'nodes':len(g['nodes']),'relationships':len(g['relationships']),'review_items':len(g['unresolved']),'documents':len(documents(g)),'coverage':g['coverage']},indent=2));return 0
        g=json.loads(path.read_text())
        if g['schema_version']!='2.0':raise ValueError('Expected v2 metadata')
        if a.cmd=='search':
            if not 1<=a.top_k<=20:raise ValueError('top-k out of bounds')
            print(json.dumps(BM25(documents(g)).search(a.question,a.top_k),indent=2))
        elif a.cmd=='entities':
            for n in g['nodes']:
                if not a.kind or n['kind']==a.kind:print(n['id'])
        elif a.cmd=='impact':
            rows=impact(g,a.entity_id,a.depth,a.direction);write_json(out/'impact.json',rows)
            for r in rows:print(r['hops'],r['entity_id'])
        elif a.cmd=='summary': print(json.dumps({'project':g['project_id'],'kinds':dict(Counter(n['kind'] for n in g['nodes'])),'coverage':g['coverage']},indent=2))
        elif a.cmd=='evaluate':
            cases=json.loads(a.cases.read_text());report=evaluate(g,cases)
            if a.paths:
                checks=json.loads(a.paths.read_text());ids={n['id'] for n in g['nodes']};report['path_checks']=[{**c,'passed':c['start'] in ids and c['target'] in ids and ((c['target'] in {x['entity_id'] for x in impact(g,c['start'],c.get('depth',12),c.get('direction','downstream'))})==c['reachable'])} for c in checks]
            write_json(out/'evaluation.json',report); print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2));return int(any(not c['passed'] for c in report.get('path_checks',[])))
        return 0
    except (OSError,ValueError,KeyError,TypeError) as e:
        print(f'ERROR: {type(e).__name__}. Check configuration, output project and input paths; raw values suppressed.',file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
