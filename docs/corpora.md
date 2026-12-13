# Local corpus management

Run from the project root on the [verified Windows stack](development.md). Keep the development profile, migrate forward and use the existing benchmark readers. No import or reinitialization is required.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.corpora list
& $python -m tools.corpora show <corpus-uuid>
& $python -m tools.corpora create "Personal notes"
& $python -m tools.corpora rename <workspace-corpus-uuid> "Research notes"
```

Replace angle-bracket arguments with the UUID printed locally. The server profile maps opaque corpus IDs to previously assigned reader capabilities. Selecting an entry conveys no grant. Each summary rechecks current authorization on the primary, including inside the restricted SQL function. Denied scopes disappear. An unavailable authority can yield an empty catalog. Counts include live memberships only. Coverage requires a posting for the current revision. An unbuilt, empty or completely obsolete generation has no searchable documents. A stale generation may still have eligible hits.

Only the trusted local operator can create a private knowledge base and rename it. Each gets a separate workspace tenant, a random binding under ignored `.eks-bindings` and a read-only assignment. Restart an existing server to load a new binding. Restrict the directory with workstation ACLs. A failed transaction may leave an unrecognized binding file with no database access. Preserve it for manual review. This CLI cannot rename benchmarks or upload files.

## Identity

A logical source namespace is an immutable key for reproducing identity across installations. A tenant-scoped source instance binds that namespace to a concrete connector. Multiple files or shards can represent a release of one source. Preserve the exact external ID within that instance. New sources require a unique explicit namespace. Legacy benchmark names serve as frozen v1 keys. Their stored names cannot change. Physical ZIP names remain part of the historical bootstrap UUID derivation only. Never derive new identity from a display rename or a new shard. Future folders and GitHub repositories need durable namespaces independent of file location.

## Task 001E verification

Windows upgraded both databases to `0005_library`. `python -m pytest -q` passed 148 tests and 7 subtests. Synthetic PostgreSQL tests exercised creation, rename, namespace changes, altered versions, switching and revoked access. The development list showed 189 of 189 Confluence and 5,183 of 5,183 SciFact documents covered, both ready at epoch 1. No new development corpus was needed.
