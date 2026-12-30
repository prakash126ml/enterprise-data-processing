# Enterprise Data Processing — Phase 5

AI-oriented preparation of data and source evidence for the upcoming Neo4j Knowledge Graph, LangGraph agent and GraphRAG. Local-only; Python 3.13 recommended (3.11+ supported by package metadata). No Azure, OpenAI key or Neo4j required here. Public-repository-safe synthetic fixture workflow; never publish runtime artifacts or credentials.

## Setup on Mac

Place this repository alongside the three previous repositories, at `~/Developer/enterprise-data-lineage/enterprise-data-processing`. Keep sibling names unchanged. From this repository:

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test,notebook,live]'
python -m pytest -q
python -m insurance_processing quality
python -m insurance_processing extract
python -m insurance_processing evaluate
python -m insurance_processing search 'Which pipeline ingests MySQL customers?'
python -m insurance_processing impact 'table:mysql:insurance_source:insurance_source:customer_source' --depth 12
python -m insurance_processing logs
```

`quality` defaults to the actual Phase 2 synthetic seed JSON. It cleans a copy, validates, and calculates the summary without mutating any database. `extract` reads actual source files from all four repositories, writes metadata and normalized evidence cards. `evaluate` measures offline lexical Hit@5, Recall@5, MRR@5 and directional path checks against 25 retrieval cases and eight path cases. `search` returns ranked evidence, not an LLM answer. `impact` outputs potential dependency paths with evidence. `logs` summarizes existing Phase 2 run files; zero logs is possible, not an invented success. Default workspace is the parent of this repo and output is `runtime/`; override with `--workspace` and `--output` before the subcommand.

## Live data and catalog checks (optional for offline demo, required for live verification)

Start existing MySQL/PostgreSQL/Azure SQL containers; do not create replacements. Stop running pipelines while analyzing data. Reuse Phase 2 `.env`, never copy it into this repo. All database operations in this repository are SELECT / metadata inspection. No new credentials or database schema changes.

```sh
python -m insurance_processing quality --mode live
(cd ../enterprise-database-platform && .venv/bin/python -m insurance_db inventory)
python -m insurance_processing compare-catalog
```

Live analysis compares source and staging rows, checks staging rows against core, and recomputes the reporting summary from core. Retained core rows (Phase 2 upsert semantics) are reported separately; this is not automatic deletion detection. Per-table row cap defaults to 100,000; only aggregate counts/summary are saved locally. `quality --mode live` returns nonzero on quality/reconciliation failure; `compare-catalog` reports differences for review. `evaluate` reports metrics even when a retrieval case misses. Stop and investigate errors rather than deleting containers.

## Notebooks

```sh
python -m ipykernel install --user --name enterprise-processing --display-name 'Enterprise Processing'
python -m jupyterlab notebooks
```

Select the Enterprise Processing kernel (or the active venv Python kernel). Open notebooks 01 through 07, then Run All. Each notebook calls reusable Python modules; fixture mode is default and does not need databases. Notebook 05 reads actual logs if available. Run extraction before notebook 06/07 or run their cells that extract in memory. No API keys required.

## Structure

- `src/insurance_processing/quality.py`, `live.py`: local analysis, validation, data transformation, reconciliation.
- `model.py`: stable IDs and source provenance.
- `sql_extract.py`, `extract.py`: SQL subset scanner, ADF parser, Java method/route extraction, Python AST and notebook extraction.
- `retrieval.py`: BM25 lexical search and directional evidence paths; evaluation.
- `catalog_compare.py`: static vs observed Phase 3 inventory.
- `__main__.py`: CLI.
- `evaluation/`: curated retrieval and path questions (development benchmark, not held-out).
- `notebooks/`: seven learning and demonstration notebooks.
- `tests/`: offline unit checks and sibling-source integration tests; CI skips sibling-only tests when repos are absent.
- `docs/metadata-contract.md`: Phase 6 handoff and parser scope.

## Security and limits

Only checked-in source categories are scanned; `.env`, runtime DB files, build outputs, logs and notebook outputs are excluded from retrieval. Do not put secrets in identifiers or source files. Generated outputs are ignored by Git and should remain local. Live database credentials reuse existing local accounts; this code issues read queries only, not enforced DB-level least privilege. See metadata contract for parser scope. No embedding, LLM generation, LangGraph orchestration, Neo4j ingestion or cloud deployment in Phase 5. The development benchmark measures evidence retrieval and path presence, not production correctness or hallucination rate. Exact library versions are bounded ranges; see docs/test-results.txt for actual tested environment.

## Publish

```sh
git init -b main
git add .
git diff --cached --stat
git status
git commit -m "Implement evidence extraction and AI retrieval evaluation"
gh repo create enterprise-data-processing --public --source=. --remote=origin --push
```

Use existing remote if already created. Review staged files for secrets before committing. CI only tests; no deployment.
