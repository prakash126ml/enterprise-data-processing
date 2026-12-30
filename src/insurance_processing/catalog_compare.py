"""Compare static declarations with Phase 3's independently exported live inventory."""
import json
from pathlib import Path
from .model import digest

def compare(graph,inventory_path):
    path=Path(inventory_path); data=json.loads(path.read_text())
    if data.get('evidence_kind')!='live_database_catalog': raise ValueError('Expected Phase 3 catalog export')
    kinds={'Table','View','StoredProcedure'}
    static={n['id'] for n in graph['nodes'] if n['kind'] in kinds}
    observed={a['id'] for a in data['assets'] if a.get('kind') in kinds}
    return {'observed_at':data.get('observed_at'),'inventory_sha256':digest(path.read_bytes()),'matched':sorted(static&observed),'declared_not_observed':sorted(static-observed),'observed_not_declared':sorted(observed-static),'scope':'Identity comparison only; not a proof of SQL definition equality or execution'}
