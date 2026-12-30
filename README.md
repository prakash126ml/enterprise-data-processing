# Enterprise Data Processing — Phase 5 v0.2

Repository-agnostic Enterprise Metadata Extraction and AI Knowledge Preparation Framework. Local static ingestion, no Azure subscription, Neo4j or OpenAI key needed. The original insurance ETL remains in `insurance_processing`; new generic knowledge code lives in `enterprise_knowledge` (this is a package inside repository 4, not a sixth repository).

## Mac quick start

Use the same `~/Developer/enterprise-data-lineage` workspace. For an existing v0.1 checkout, back up or commit your changes first and update files from this archive; do not delete `.venv`, `.git`, local changes or runtime data. New v2 output directories are separate from legacy runtime files.

```sh
python3.13 -m venv .venv  # only if not already present
source .venv/bin/activate
python -m pip install -e '.[test,notebook,live]'
python -m pytest -q
python -m enterprise_knowledge --output runtime/insurance ingest --config configs/insurance.json
python -m enterprise_knowledge --output runtime/insurance summary
python -m enterprise_knowledge --output runtime/insurance evaluate --cases evaluation/v2_insurance_retrieval.json --paths evaluation/v2_insurance_path.json
python -m enterprise_knowledge --output runtime/insurance search 'Which pipeline ingests MySQL customers?'
python -m enterprise_knowledge --output runtime/insurance impact 'project:insurance:table:source:insurance_source:customer_source' --depth 12
```

The supplied insurance configuration expects the existing three upstream repositories and this repository at sibling paths. Edit config paths if yours differ. No fixed number or name is required by the engine. The `--output` argument precedes the subcommand. `entities --kind API` or `entities --kind Table` lists canonical IDs.

## Prove reuse without insurance repositories

```sh
python -m enterprise_knowledge --output runtime/banking ingest --config configs/banking.json
python -m enterprise_knowledge --output runtime/banking evaluate --cases evaluation/v2_banking_retrieval.json --paths evaluation/v2_banking_path.json
python -m enterprise_knowledge --output runtime/banking impact 'project:banking:table:ledger-db:public:accounts'
python -m enterprise_knowledge --output runtime/retail ingest --config configs/retail.json
python -m enterprise_knowledge --output runtime/retail evaluate --cases evaluation/v2_retail_retrieval.json --paths evaluation/v2_retail_path.json
python -m enterprise_knowledge --output runtime/retail impact 'project:retail:table:catalog:retail_catalog:products'
```

Banking and retail examples are tiny bundled source fixtures, not new GitHub repos or running apps. No databases needed. Try another project by copying a configuration to `configs/team.local.json`, changing project ID, repo IDs/paths and database mappings, then using a separate output folder. Paths are relative to config file (absolute paths also accepted). See `docs/configuration.md`.

## Output and refresh

Each project gets `metadata.json` (canonical v2 snapshot), `retrieval-documents.json` (BM25 evidence cards), `snapshot-delta.json` (added/changed/removed source paths), optionally `impact.json` and `evaluation.json`. Review `unresolved` and `coverage` in metadata. Re-ingest after edits. This is full snapshot replacement, not incremental parsing; rename appears as remove/add. A different project cannot reuse an existing output metadata directory. Keep outputs local. Delete/regenerate derived reports after source changes; reports from a previous run can be stale. Do not concurrently write the same output folder.

## Insurance-specific analysis remains supported

```sh
python -m insurance_processing quality
python -m insurance_processing quality --mode live
python -m insurance_processing logs
```

For live insurance analysis, use the existing Phase 2 `.env` and running containers. No new passwords. The old `insurance_processing extract`, `evaluate`, `search`, `impact`, `compare-catalog` remain legacy v1 commands for insurance only, output `runtime/metadata.json` (not v2). To compare live inventory using the legacy commands, run `python -m insurance_processing extract`, then `(cd ../enterprise-database-platform && .venv/bin/python -m insurance_db inventory)` and `python -m insurance_processing compare-catalog`. Do not mix v1 IDs with v2 metadata. See `docs/legacy-insurance.md`.

## Notebooks

```sh
python -m ipykernel install --user --name enterprise-processing --display-name 'Enterprise Processing'
python -m jupyterlab notebooks
```

Run notebooks 01–05 for insurance business-data processing, 06–07 for new generic extraction and lineage/evaluation on insurance, and 08 for cross-domain onboarding. The first seven depend on original sibling repositories. Notebook 08 runs independently with bundled fixtures.

## Scope and evidence

Supports bounded SQL (MySQL/PostgreSQL/T-SQL), ADF artifact JSON, Spring Java/JDBC source patterns, Python AST and Python notebook cells. Recursive discovery is path independent within supported extensions. Database binding is configuration-driven; ambiguous/missing mappings are review items, not guessed. This is not a universal parser or production security boundary. No arbitrary language support, dynamic SQL resolution, compiler-level call graph, full column lineage, live generic inventory connector, semantic vectors or LLM answer generation yet. No input code is executed; no raw source excerpts, business rows or credentials intentionally exported. Identifiers and filenames can themselves contain sensitive data: scan only authorized repositories and review evidence before publishing or sending to a model. Git HEAD and checksum are distinct; dirty working trees can differ from commits.

See `docs/metadata-contract.md`, `docs/configuration.md`, `docs/test-results.txt`. CI runs standalone tests and skips original insurance integration checks if siblings absent. GitHub is public only for synthetic, reviewed source code; ignore `.env`, local configurations and runtime artifacts. No cloud deployment.
