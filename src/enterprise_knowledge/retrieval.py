"""Offline retrieval baseline and directional evidence paths (no LLM, no embeddings)."""
from collections import Counter, defaultdict, deque
import math
import re

STOP=set('a an the of to for by and is are which what how show me in from does do on can all this with'.split())
def tokens(text):
    text=re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',text)
    words=re.findall(r'[a-z0-9]+',text.lower()); result=[]
    for w in words:
        if w in STOP: continue
        if w.endswith('ies') and len(w)>4: w=w[:-3]+'y'
        elif w.endswith('s') and len(w)>4 and not w.endswith('ss'): w=w[:-1]
        result.append(w)
    return result

def documents(graph):
    """One evidence card per domain entity, with bounded adjacent facts; no source rows or raw code."""
    nodes={n['id']:n for n in graph['nodes']}; adjacency=defaultdict(list)
    for e in graph['relationships']:
        if e['relation']=='CONTAINS': continue
        adjacency[e['source']].append(e); adjacency[e['target']].append(e)
    docs=[]
    for id,n in nodes.items():
        if n['kind'] in ('SourceFile','Column','PythonFunction','PythonClass','Schema','Repository'): continue
        adjacent=sorted(adjacency[id],key=lambda e:(e['relation'],e['id']))[:24]
        lines=[n['name'],n['kind'],id]
        # Do not include free-text descriptions from source config; identifiers only.
        if n['kind']=='JavaMethod': lines.append(n['properties'].get('owner',''))
        for e in adjacent:
            lines.append(f"{nodes[e['source']]['name']} {e['relation']} {nodes[e['target']]['name']}")
        docs.append({'id':'doc:'+id,'entity_id':id,'kind':n['kind'],'title':n['name'],'text':'\n'.join(lines),'evidence':n['evidence'],'relationship_ids':[e['id'] for e in adjacent]})
    return docs

class BM25:
    def __init__(self,docs):
        self.docs=docs; self.counts=[Counter(tokens(d['text'])) for d in docs]; self.lengths=[sum(c.values()) for c in self.counts]; self.avg=sum(self.lengths)/max(1,len(docs)); self.df=Counter(w for c in self.counts for w in c)
    def search(self,query,k=5):
        q=set(tokens(query)); scores=[]; N=len(self.docs)
        for d,c,length in zip(self.docs,self.counts,self.lengths):
            score=0.0
            for w in q:
                if not c[w]: continue
                idf=math.log(1+(N-self.df[w]+0.5)/(self.df[w]+0.5)); tf=c[w]
                score+=idf*tf*2.2/(tf+1.2*(0.25+0.75*length/max(1,self.avg)))
            # Small deterministic title bonus; no learned reranker.
            score+=0.35*len(q.intersection(tokens(d['title'])))
            if score>0: scores.append((score,d))
        return [{'score':round(s,5),**d} for s,d in sorted(scores,key=lambda x:(-x[0],x[1]['id']))[:k]]

FLOW={'READS_FROM':False,'WRITES_TO':True,'CALLS':False}
def impact(graph,start,depth=12,direction='downstream'):
    """Potential data impact; control, ownership and FK edges are deliberately excluded."""
    if not 0<=depth<=20: raise ValueError('depth must be 0..20')
    if direction not in ('downstream','upstream'): raise ValueError('invalid direction')
    nodes={n['id']:n for n in graph['nodes']}; adj=defaultdict(list)
    if start not in nodes: raise ValueError('Unknown entity ID')
    for e in graph['relationships']:
        if e['relation'] not in FLOW: continue
        a,b=e['source'],e['target']
        if not FLOW[e['relation']]: a,b=b,a
        # Only physical assets and executable components in the flow; not datasets as duplicate aliases.
        if nodes[a]['kind']=='Dataset' or nodes[b]['kind']=='Dataset': continue
        if direction=='upstream': a,b=b,a
        adj[a].append((b,e))
    seen={start:[]}; todo=deque([start]);
    while todo:
        a=todo.popleft()
        if len(seen[a])>=depth: continue
        for b,e in sorted(adj[a],key=lambda x:(x[0],x[1]['id'])):
            if b not in seen:
                seen[b]=seen[a]+[{'from':a,'to':b,'relationship_id':e['id'],'relation':e['relation'],'confidence':e['confidence'],'evidence':e['evidence']}]; todo.append(b)
    return [{'entity_id':id,'name':nodes[id]['name'],'kind':nodes[id]['kind'],'hops':len(path),'path':path} for id,path in seen.items() if id!=start]

def evaluate(graph,cases,k=5):
    search=BM25(documents(graph)); rows=[]
    for case in cases:
        expected=set(case['expected']); hits=search.search(case['question'],k); ids=[h['entity_id'] for h in hits]; matches=expected.intersection(ids); rank=next((i+1 for i,v in enumerate(ids) if v in expected),None)
        rows.append({'id':case['id'],'question':case['question'],'expected':sorted(expected),'retrieved':ids,'hit':bool(matches),'recall':len(matches)/len(expected),'reciprocal_rank':1/rank if rank else 0.0})
    n=len(rows)
    return {'k':k,'cases':n,'hit_rate':sum(r['hit'] for r in rows)/n,'mean_recall':sum(r['recall'] for r in rows)/n,'mrr':sum(r['reciprocal_rank'] for r in rows)/n,'results':rows,'scope':'Offline lexical evidence retrieval, not answer correctness or LLM evaluation'}
