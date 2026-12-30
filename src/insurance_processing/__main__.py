"""Phase 5 CLI. Run from repository root; no Azure or OpenAI key required."""
import argparse
import json
from pathlib import Path
import sys
from .model import write_json
from .extract import extract
from .retrieval import documents,BM25,impact,evaluate
from .quality import fixture,clean,quality,summary,log_summary

ROOT=Path(__file__).resolve().parents[2]
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--workspace',type=Path,default=ROOT.parent); p.add_argument('--output',type=Path,default=ROOT/'runtime'); sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('extract'); sub.add_parser('evaluate'); sub.add_parser('logs'); sub.add_parser('compare-catalog')
    q=sub.add_parser('quality'); q.add_argument('--mode',choices=['fixture','live'],default='fixture')
    s=sub.add_parser('search'); s.add_argument('question'); s.add_argument('--top-k',type=int,default=5)
    t=sub.add_parser('impact'); t.add_argument('entity_id'); t.add_argument('--depth',type=int,default=12); t.add_argument('--direction',choices=['upstream','downstream'],default='downstream')
    a=p.parse_args(argv); out=a.output; workspace=a.workspace.resolve()
    try:
        if a.cmd=='quality':
            if a.mode=='live':
                from .live import live_report
                data=live_report(workspace)
            else:
                tables=clean(fixture(workspace)); data={'mode':'fixture',**quality(tables)}; data['summary']=summary(tables) if data['passed'] else None
            write_json(out/f'quality-{a.mode}.json',data); print(json.dumps(data,indent=2)); return 0 if data['passed'] else 1
        if a.cmd=='logs':
            data=log_summary(workspace/'enterprise-data-factory/runtime/logs'); write_json(out/'pipeline-analysis.json',data); print(f'{len(data)} pipeline logs analyzed (demo and live kept distinct)'); return 0
        if a.cmd=='extract':
            g=extract(workspace); docs=documents(g); write_json(out/'metadata.json',g); write_json(out/'retrieval-documents.json',docs); print(f"EXTRACTED: {len(g['nodes'])} nodes, {len(g['relationships'])} relationships, {len(g['unresolved'])} review items, {len(docs)} retrieval documents"); return 0
        g=json.loads((out/'metadata.json').read_text())
        if a.cmd=='compare-catalog':
            from .catalog_compare import compare
            report=compare(g,workspace/'enterprise-database-platform/runtime/schema-inventory.json'); write_json(out/'catalog-comparison.json',report); print(json.dumps(report,indent=2)); return 0
        if a.cmd=='search':
            if not 1<=a.top_k<=20: raise ValueError('top-k must be 1..20')
            hits=BM25(documents(g)).search(a.question,a.top_k); print(json.dumps(hits,indent=2)); return 0
        if a.cmd=='impact':
            result=impact(g,a.entity_id,a.depth,a.direction); write_json(out/'impact.json',result)
            for row in result: print(f"{row['hops']:2}  {row['entity_id']}")
            print(f'{len(result)} potential dependencies; source evidence in impact.json'); return 0
        if a.cmd=='evaluate':
            cases=json.loads((ROOT/'evaluation/retrieval_cases.json').read_text()); report=evaluate(g,cases); checks=json.loads((ROOT/'evaluation/path_cases.json').read_text()); paths=[]
            for c in checks:
                hits={x['entity_id'] for x in impact(g,c['start'],c.get('depth',12))}; passed=(c['target'] in hits)==c['reachable']; paths.append({**c,'passed':passed})
            report['path_checks']=paths; report['path_accuracy']=sum(c['passed'] for c in paths)/len(paths); write_json(out/'evaluation.json',report); print(f"Cases: {report['cases']} | Hit@5: {report['hit_rate']:.1%} | Recall@5: {report['mean_recall']:.1%} | MRR@5: {report['mrr']:.3f} | Path checks: {sum(c['passed'] for c in paths)}/{len(paths)}"); return 0
    except Exception as exc:
        # Do not leak raw driver errors or configuration values.
        print(f'ERROR: {type(exc).__name__}. Check input paths, local database availability and previous extraction; no credentials printed.',file=sys.stderr); return 1

if __name__=='__main__': raise SystemExit(main())
