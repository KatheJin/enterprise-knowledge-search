# Local knowledge bases

Run the [development setup](development.md) including `python -m alembic upgrade head` first. Use a trusted local account with a private checkout. Keep the existing bindings and volume. This Windows development tool verifies the local Docker context, project identity and resource reserves. Select only a dedicated folder of documents that you are authorized to process. Never choose a profile, repository, system, credentials or shared writable directory.

## Browser workflow

Start with the [generated seven-format demo](reports/vector-workbench.md). See the [current signed workbench](reports/retrieval-workbench.md) for the comparison view and index preview. This release requires `0011_saved` and a matching browser build. Do not upgrade a retained installation without separate approval.

Install the current Python lock, migrate and build the [React client](web-client.md). Ensure the configured port is free. A personal library can start without any benchmark credentials or datasets. On a new checkout pair once with `python -m tools.pair` and `python -m tools.workbench pair`. These commands reuse existing valid keys and reject malformed ones.

```powershell
.\.venv\Scripts\python.exe -m tools.workbench serve
```

1. Open the exact loopback URL of your own process, normally `http://127.0.0.1:8001/`. Sign in with the reader key in `.eks-bindings/web_login`.
2. Choose **Manage files** and unlock with the separate `.eks-bindings/web_operator` key. Keep these local secrets out of shell history, URLs, logs and screenshots. Closing the panel releases the in-memory signing key. Sign out when finished.
3. Select an existing private destination or choose **Create a knowledge base** and enter a name. The picker excludes benchmarks. All workspaces here belong to one trusted workstation profile. Anyone with its reader key can see every authorized workspace.
4. Choose files. Review the visible predecessor revisions, then select **Import**. Use distinct basenames. Selecting a root file again updates the same logical file. Identical input replays without another revision. Use the CLI for relative subfolders. A conflicting version requires a fresh review.
5. Check each result. **Cancel queue** stops subsequent sends. A sent item can still commit. **Retry** sends just that failed file using the original selection. Select a corrected file again after editing it. For unknown outcomes refresh the file list before deciding what to do. The server retains committed versions. The browser loses the selection, key and queue on reload.
6. Use **Publish FTS** for default search or **Publish FTS then BM25** for both. The second request has a new signature and requires a confirmed FTS publication and refreshed snapshot. **Publish BM25** alone uses a current published FTS snapshot. The two cards distinguish live coverage from the last action. A failed BM25 operation leaves FTS available for covered documents. Missing or stale BM25 cannot silently run as FTS.
7. Use **Current files** to filter names, page through current versions and inspect coverage before or after publication. **Remove** and **Confirm removal** unlink one reviewed root file. Subfolder basenames may be ambiguous, so their removal controls stay disabled. No batch implies deletion. After removing the last file the empty library has no new publication. Reimporting a removed file explicitly restores membership.
8. Return to search and choose a method. Literal matches can show nearby text or a physical PDF page. The reader verifies the current version before navigating. **Find next** and **Previous match** locate literal text within extracted pages. **Download original** requests fresh authorization and saves the exact bytes as `original.download`.
9. Stop your foreground service with Ctrl+C. For a read-only session use `python -m eks --library`. It has no operator endpoint. Refresh after a grant change. Restart a read-only server to discover newly created workspace bindings.

For a reproducible generated example see the [workbench checks](web-client.md#workbench-acceptance). The previous [qualification](reports/local-knowledge.md) documents the earlier interface.

For a private workspace, switch to [Vector & answers](architecture/vector-answers.md). Try **Find passages** or **Extract quotes** with `irrigation` in the generated examples. Select a citation to read its highlighted source on page two. The optional **Ask AI** action requires a trusted local generator. No additional database migration is needed beyond the workbench revision.

Keep the complete checkout, local credentials, browser and machine account private. Do not expose this service to a network or install untrusted extensions. If a response is lost, check the library and index status before creating another workspace or publishing again. Use the [API boundary](local-api.md) for details.

## Operator commands

Run from the repository root. Supply an absolute local folder. In this example replace the path and file names with your own. Choose one import form per batch.

```powershell
$python = '.\.venv\Scripts\python.exe'
$kb = (& $python -m tools.knowledge create 'Orchard lab' | ConvertFrom-Json).corpus
if ($LASTEXITCODE -ne 0) { throw 'Inspect provisioning before continuing' }
$root = 'C:\Example\SelectedFiles'
& $python -m tools.knowledge import $kb --root $root --files 'Guide.pdf'
& $python -m tools.knowledge import $kb --root $root --files 'Notes.txt' 'Spring/Plan.docx'
& $python -m tools.knowledge import $kb --root $root --folder
& $python -m tools.knowledge publish $kb
& $python -m tools.indexes $kb status
& $python -m eks --library
```

For a private workspace made with `tools.corpora create`, use `tools.knowledge enable $kb` once. If provisioning stopped after printing a corpus ID, inspect that workspace and retry enable with the same ID. Never replace a binding. The existing benchmark corpora have no private receipts and cannot be selected by these commands.

`--folder` explicitly includes subfolders, with at most 128 entries, 32 files and 32 MiB of eligible input. Use smaller batches if necessary. The [parser limits and naming policy](architecture/file-processing.md) apply equally to individual files. The CLI rejects network roots, unsafe names, reparse points, links, aliases within a batch and changes detected on opening a file. The Windows handle must resolve to the selected path. Supply a stable, trusted local tree. There is no directory watcher. A different folder with the same relative keys in the same workspace updates those keys. Use a separate workspace for another logical root.

CLI reports use one-based input order or sorted relative names for folder mode. Exit 0 indicates completion, 2 partial or failed files and 1 a stopped operation. A failed file does not undo earlier commits. Correct the cause and repeat the selection. A resource or permission stop may precede the final summary. Never infer deletion. Review failures before publishing. Publish captures a snapshot, builds it, rechecks access and activates it with an epoch comparison. Use [index recovery procedures](architecture/index-lifecycle.md) for an interrupted build. Publishing preserves older generations.

## Storage and access

The operator verifies the private reader receipt, provisions a separate import-only principal and records a stable tenant-local namespace and source instance. The release digest identifies the local input contract. Each observation carries its own payload digest. Runtime writes use the common authorization and canonical services. Advisory serialization chooses the event key from the file identity, bytes, parser and predecessor revision. Retrying an unchanged head replays that event. Restoring earlier bytes after a change creates a new version.

[Revision 0007](../migrations/sql/0007_originals.sql) adds a separate forced-RLS PostgreSQL bytea table. Each original belongs to one tenant, corpus, document, version and observation. The version and original commit together. A deferred constraint refuses a file observation without the matching original. There is no staging directory or static route. Storage, WAL and backup costs increase with each version. Include these tables and the private credentials in a protected recovery plan. No automatic retention or cleanup runs.

An authenticated `GET /api/v1/documents/{id}/original?corpus={id}&version={id}` uses the existing reader assignment. A live statement checks the grant, link, nondeleted current document, exact version and SHA-256 against the observation and version. Stale, unavailable and corrupt originals fail closed. Replaying identical bytes can restore a missing current original. Corrupt bytes require operator investigation and verified backup recovery. Downloads use a fixed inert filename, attachment disposition, no sniffing and no caching. Inspect the source format before renaming a download. Active files can still be dangerous if opened externally. Revocation applies to new requests after commit. A response already in flight or a copy already downloaded cannot be recalled.
