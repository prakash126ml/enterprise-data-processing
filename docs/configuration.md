# Onboarding another team's repositories

1. Obtain authorization and local checkouts. Input paths are ordinary folders; Git is optional. Never run untrusted build scripts. Ingest reads source and optionally invokes `git rev-parse` for provenance only.
2. Copy `configs/banking.json` to `configs/team.local.json` (ignored by Git). Give each project and repository a stable unique ID. The same repository ID can survive a physical directory rename; changing the ID changes the entity namespace. Do not give overlapping roots.
3. Register database identities and connection IDs. A database identity is not a password or URL. If two systems have identical names/schema/table, assign distinct connection IDs. SQL files without an unambiguous mapping produce review items instead of fabricated database names.
4. Set path glob bindings. Python `fnmatchcase` is used on relative POSIX paths, so `*.sql` matches nested SQL paths as well. For Java or Python literal SQL, a `receiver` rule can override a default per-file mapping. For ADF, unique matching literal engine/database names may be resolved automatically; explicit `adf_links` mappings are available for parameterized names. Ambiguous matches are unresolved. Only choose a shared database ID when the physical identity is actually shared.
5. Run ingestion in a dedicated output directory and inspect the graph, unresolved issues and coverage. Verify representative positive and negative paths. Use custom evaluation cases based on domain expert ground truth, not auto-generated guesses.

Example (paths relative to the config file):

```json
{
  "project_id": "orders-team",
  "repositories": [
    {"id": "orders-api", "path": "../../orders-api"},
    {"id": "orders-db", "path": "../../orders-db"}
  ],
  "databases": [
    {"id": "primary", "engine": "postgresql", "database": "orders_db", "schema": "public"}
  ],
  "bindings": [
    {"repo": "orders-db", "glob": "*.sql", "database": "primary"},
    {"repo": "orders-api", "glob": "*.java", "database": "primary", "receiver": "jdbc"}
  ],
  "adf_links": [],
  "exclude": ["examples/*", "generated/*"],
  "max_file_bytes": 512000,
  "max_files": 10000
}
```

Run `python -m enterprise_knowledge --output runtime/orders-team ingest --config configs/team.local.json`.

IDs are stable strings of letters, digits, dots, underscores, hyphens (max 80 chars). Database and schema identifiers use a conservative ASCII identifier subset. Unquoted PostgreSQL names are folded to lowercase; MySQL/SQL Server names preserve spelling (collation and case-sensitive quoting are not modeled). Database bindings identify one catalog and default schema; arbitrary three-part names and cross-server SQL are not resolved. ADF explicit mapping example: `{"repo":"orders-api","name":"LS_DB","database":"primary"}`. A configured mapping is an operator assertion; verify it before using it as evidence.

Discovery recursively scans `.sql`, `.java`, `.py`, `.ipynb`, `.json`; JSON is inspected for ADF shape, not indexed as general data. Hidden paths, common build/cache/test directories, secret-looking filenames and symlinks are skipped. `exclude` adds patterns, it cannot disable built-in exclusions. Some JSON files are counted as candidates even if not ADF. Other extensions are not parsed. Run on a stable working tree. Limits bound candidate count and individual file bytes, not total runtime/memory. This is a trusted-local-source prototype, not a sandbox for arbitrary hostile repos.

## Extension API

An adapter implements `supports(Source)`, `declare(Graph, Source)` and `link(Graph, Source, state)`; `ingest(config, adapter_types=(...))` instantiates these adapters. The declaration pass builds entities, then the linking pass resolves references. ADF datasets link before pipeline activities. Register only one adapter for each file. `Graph.node`, `.edge`, `.ev`, `.issue` are the normalized interfaces. Built-in discovery filters extensions; to support a new extension, extend discovery too. An adapter is trusted Python code, not a plugin downloaded or executed from the input repositories.
