# Static data ingestion

Task 001C imports two immutable local benchmark inputs into the [canonical store](architecture/data-model.md). The CLI is a trusted Windows operator tool. Its adapters, transaction loop and integration tests also run on the Linux CI runner with synthetic inputs. It exposes no HTTP routes, retrieval engine or background worker.

## Run on the existing workstation

Follow the [development guide](development.md) for Python 3.12 and the existing isolated server. Use a verified local Docker Desktop context and healthy `eks-foundation-postgres-1` at the current Alembic head (the original ingestion qualification used `0003_reauthorize`). Keep the original credentials, subnet and volume. The default development database is `eks_dev` on loopback port 5433. The real CLI rejects test and production settings. Integration tests never use the local benchmark tenant.

Place the [three pinned inputs](dataset-manifest.json) together outside the checkout. Follow the [attribution and dataset restrictions](datasets.md). Keep both the original data and the derived database local. The exact SciFact ZIP has no verified release version or single confirmed license. Retain the published source and licensing references. This task permits no redistribution or training.

From the project root use PowerShell and stop on any nonzero result. The optional data directory defaults to the sibling directory shown below.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:EKS_ENVIRONMENT = 'development'
$inputs = '..\enterprise-knowledge-search-data'
function Invoke-BenchmarkStep([string]$action) {
    & $python -m tools.static_ingest $action --data-dir $inputs
    if ($LASTEXITCODE -ne 0) { throw 'Inspect the aggregate result before retrying' }
}
Invoke-BenchmarkStep init
Invoke-BenchmarkStep init
Invoke-BenchmarkStep status
Invoke-BenchmarkStep import
Invoke-BenchmarkStep status
Invoke-BenchmarkStep import
Invoke-BenchmarkStep status
Invoke-BenchmarkStep verify
```

A second initialization checks reuse. A second complete import checks event replay. On the qualified workstation all existing events should replay. An empty initial state is never a reason to reset an existing database. See the [actual measurements](reports/static-ingestion.md) for a run that was interrupted and resumed.

## Data flow

```mermaid
flowchart LR
    Files[Three pinned files] --> Audit[Read-only audit and ZIP checks]
    Audit --> Snap[Two verified archive snapshots]
    Snap --> A[Confluence TXT]
    Snap --> B[SciFact corpus JSONL]
    A --> Event[CanonicalInput]
    B --> Event
    Event --> W[CanonicalWriteService]
    W --> PG[(PostgreSQL)]
    PG --> R[DocumentService with scoped reader]
    R --> Check[Compare with source and provenance]
```

[Input validation](../eks/static_sources.py) first enforces file presence, sizes and caps. The existing Phase 0 audit checks SHA-256, applicable MD5, safe member names and types, limits, CRC, UTF-8, IDs and label references. It reads evaluation files for validation only. Reject any failure. Recheck the two knowledge ZIP snapshots against their pins and keep the compressed bytes in memory for both passes. Never extract files. The first pass requires the full record counts and valid canonical serialization before any write. The second streams records individually with a bounded ID set.

The interface is `records(source: Source, payload: bytes) -> Iterator[CanonicalInput]`. Each source binds the tenant, configured source, release, corpus, archive, parser revision and expected count. Connectors hold no database credentials. Each archive is at most 64 MiB, expanded total at most 64 MiB, at most 4,096 entries and 16 MiB per ZIP member with a maximum 100x expansion ratio. Individual TXT documents and physical JSONL records are capped at 1 MiB. Reject duplicate IDs, unsafe paths, ambiguous JSON keys, invalid text and unexpected record counts.

| Source and corpus | Canonical mapping | Exact raw digest input |
| --- | --- | --- |
| Enterprise Confluence Sample | `confluence-txt/v1` takes the exact dsid prefix before the double underscore in the allowed TXT path. Preserve the decoded body including line endings and the relative archive path. Leave title, language, author and source times unknown. | All uncompressed member bytes, including any final newline |
| BEIR SciFact | `beir-scifact/v1` reads only `scifact/corpus.jsonl`. Preserve the string `_id`, supplied `title`, `text` and metadata object. The locator includes a one-based physical line. Absent optional fields stay null. The pinned Phase 0 corpus also requires valid title fields. | Complete physical record bytes including LF or CRLF when present. A final record without a terminator uses its bytes unchanged. |

`questions.jsonl`, query records, judgments, answers and answer facts never go to a writer. Both releases bind the respective knowledge archive pin and the dataset's source, version and licensing metadata. The manifest digest is SHA-256 over the v1 serialized archive name, pin and dataset entry. Release UUIDs derive from that digest and the tenant. Review any new release or parser contract separately.

## Authorization and recovery

[Provisioning](../eks/benchmark.py) verifies server identity, schema, migration revision and roles. The explicit `init` transaction takes a tenant advisory lock and uses the scoped owner for catalog records only. The fixed Local Benchmark namespace gives stable tenant, source, corpus and principal IDs. Generate three independent random 256-bit bindings with exclusive creation under ignored `.eks-bindings`. Store only their digests in PostgreSQL. Protect this directory with workstation ACLs and keep it paired with the database. A partial or lost credential set requires operator investigation. Never regenerate it automatically. Reinitialization validates the expected topology, binding digests and grants. It refuses drift without restoring permissions.

The importer can import into both corpora and has no management or read grant. Each reader can read just one corpus. The [import command](../tools/static_ingest.py) opens a runtime engine only. Every [write](../eks/ingestion.py) uses `CanonicalWriteService.ingest` with fresh transaction-local authorization and commit. Compute the event key with SHA-256 over v1 UTF-8 JSON containing tenant, source, release, corpus, exact external ID and parser revision. Content stays outside the key so conflicting payloads under one key are rejected. The original observations remain intact.

On failure stop and retry the whole pinned input. Committed events replay, the failed event rolls back, and missing or invalid files never imply deletion. Local `artifacts/ingestion` JSONL files start with `started` and end with `complete`, `partial` or `failed`. A lone start means the process did not confirm completion. A partial result includes counts of successful calls, including replays. Reports omit raw inputs, identifiers, credentials and private paths.

`status` uses a trusted, scoped read-only catalog transaction. `verify` checks table totals, external IDs, event keys, source, release, association and raw digests in that scope. It obtains the actual content through `DocumentService` under each separate reader, comparing every Unicode field and both canonical hashes. It also checks wrong-corpus and wrong-tenant reads, importer reads and reader imports. The full negative tenant matrix uses independent synthetic tenants in `eks_test`.

## Resource limits

Keep the [workstation reserves](resource-budget.md). [The monitor](../tools/ingest_resources.py) checks host memory between records, Linux availability and storage periodically, and samples the database container cgroup. The host reserve is 2 GiB, the guest reserve 1 GiB and the free-disk gate 31 GiB. A host dip pauses between transactions with 30-second read-only checks for up to ten minutes. Unsafe Docker context, insufficient storage, unsafe guest readings or persistent shortage stop the command. Never stop neighboring services to recover. See the [report](reports/static-ingestion.md) for metric definitions and limitations.
