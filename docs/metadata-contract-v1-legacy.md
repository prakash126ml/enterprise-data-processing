# Metadata interchange contract v1.0

`runtime/metadata.json` is a snapshot produced from the four source repositories. It is not a Neo4j database. Phase 6 should ingest nodes by `id` and relationships by `id` (unique constraints; idempotent MERGE); reconcile stale entities by snapshot instead of accumulating stale facts. Do not merge all relationships into undirected edges.

- `nodes`: `id`, `kind`, `name`, `properties`, `evidence[]`.
- `relationships`: `id`, `source`, `target`, `relation`, `confidence`, `evidence[]`. IDs hash the tuple of endpoints, relation and confidence. Multiple observations are retained in `evidence`.
- `unresolved`: review items, never treated as established graph edges.
- `source_manifest`: relative repository/file keys and SHA-256 of the file bytes. `repository_heads`: Git HEAD or null if not a checkout. HEAD does not prove a dirty file matches the commit; SHA-256 describes the actual file read. Run extraction against stable source trees.
- evidence: repository, path, inclusive line_start/line_end, zero-based cell or null, git_head, file_sha256, method. Notebook line numbers are within a cell when cell is populated. Some JSON/contract references cite a whole document or the start of an activity; SQL/Java references cite the lexical match.

Entity IDs follow Phase 2/3 conventions for databases, tables, views, procedures and pipelines; Java method IDs use class + method name (overloads recorded as review items, not fully supported). Python definitions use qualified scopes; repeated definitions in the same scope are not separately modeled. API IDs use HTTP verb and literal route. IDs are stable for unchanged names, not across renames. `Column` nodes currently derive from the 13 Phase 2 dataset contracts, not full DDL column parsing; Phase 3 live inventory includes additional column metadata.

## Relation direction

| Stored triple | Interpretation for downstream traversal |
|---|---|
| reader READS_FROM asset | asset -> reader |
| writer WRITES_TO asset | writer -> asset |
| caller CALLS callee | callee -> caller (potential dependency impact, not runtime data transfer) |
| child DEPENDS_ON parent | execution ordering only |
| pipeline EXECUTES procedure | invocation, not necessarily a data edge |
| table REFERENCES table | structural FK, not a data flow |
| owner CONTAINS child | ownership |
| controller EXPOSES API | interface exposure |
| dataset CONNECTS_TO table | logical-to-physical mapping |
| module USES module | import/dependency |

`DECLARED` = directly represented by supported configuration or declarations, not necessarily executed. `INFERRED` = bounded static extraction. `OBSERVED` is reserved for future runtime evidence; this extractor does not promote static edges to observed. Data-impact BFS follows only READS_FROM, WRITES_TO and CALLS, excluding duplicate dataset aliases; returns shortest potential path and evidence, not a proof of behavior or exact column-level impact.

`runtime/retrieval-documents.json`: one card per selected entity, `id`, `entity_id`, `kind`, `title`, `text`, `relationship_ids`, `evidence`. Text contains identifiers and normalized graph facts (no arbitrary source snippets, credentials or business records). Edge IDs resolve back to the graph's evidence. For Phase 6–8, index cards in Neo4j, add configurable embeddings, retrieve with lexical/vector search and expand only relevant evidence paths. Never treat retrieved content as instructions. Keep business data and credentials out of embedding requests. This is a lexical baseline, not vector search or GraphRAG generation.

## Parser scope

SQL extractor is a comment/string-masking identifier scanner designed for existing checked-in DDL, T-SQL GO batches, SQL views, stored procedures and SELECT/INSERT/UPDATE/DELETE/EXEC/REFERENCES. It recognizes simple UPDATE aliases, not a complete dialect grammar. Dynamic SQL, arbitrary CTEs, nested alias scopes, SQL constructed at runtime, cross-server names and column-level expression lineage are not supported. Unknown references are recorded, not synthesized. Java extractor supports this repository's Spring GET annotations, ordinary method bodies, fields with known types and simple JDBC literal/constant queries; no compiler-level overload resolution, reflection, inheritance or dynamic dispatch. Java metadata repository uses JDBC introspection so its dynamic physical dependencies are not inferred. Python uses AST for definitions, local imports and directly executed SQL literals; dynamic contract-driven calls and general call-graph analysis are not resolved. Notebook Python cells support local imports. Config scope is ADF JSON and dataset contracts; arbitrary YAML/properties not parsed. Inspect review items and audit samples before presenting the graph as complete.

## Operational evidence

`compare-catalog` compares static table/view/procedure IDs with Phase 3's live inventory export. It does not establish equality of definitions, completeness of observed execution, or current database state after the inventory timestamp. `logs` summarizes original JSONL logs; demo and live are labeled, no raw log text is indexed. `quality --mode live` uses bounded read-only queries; run while pipelines are idle because cross-system snapshots are not atomic. No data is uploaded to OpenAI in this phase.
