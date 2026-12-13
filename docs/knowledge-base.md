# Local knowledge bases

Run the [development setup](development.md) including `python -m alembic upgrade head` first. Use a trusted local account with a private checkout. Keep the existing bindings and volume. This Windows development tool verifies the local Docker context, project identity and resource reserves. Select only a dedicated folder of documents that you are authorized to process. Never choose a profile, repository, system, credentials or shared writable directory.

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
