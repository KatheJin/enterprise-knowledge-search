# Saved passage index preview

This opt-in workbench path builds a local hashed term-frequency index. No neural weights, external service or background daemon are needed. The default remains FTS. The independent in-memory TF-IDF and model methods keep their own scores and configuration. The new exact cosine path uses 256 deterministic buckets and original 480-code-point passages with 64-code-point overlap. Hash collisions are possible. Its model identifier describes the algorithm, not a learned embedding.

## Authority and isolation

| Actor | Operations |
| --- | --- |
| Unauthenticated or out-of-scope reader | None |
| Assigned private reader | Guarded status, current eligible exact search and existing live evidence checks |
| Signed operator with current reader and import authority | Create, advance one batch, pause, resume, cancel, publish, roll back |
| Deployment operator | Forward migration only with independent database approval |

Revision `0011_saved` adds a separate schema with forced tenant and corpus row policies. No direct table grants to runtime. Security-definer read functions pin the search path, require live read access and expose status or ranked current spans. The existing operator process alone uses the trusted index session. It locks the scoped slot before mutation, pins both principals' grants in stable order, and checks authorization after waiting. The database lock timeout is two seconds and the statement timeout is five seconds. No table-wide publication lock. Slot revision protects every command, serving epoch protects pointer changes and a fresh reader stamp covers every reviewed request. The database clock fences an in-flight batch. Expiry permits reclaim but never allows the earlier worker to commit.

## Storage and recovery

The slot records the reviewed candidate, active and previous builds. Ordered document/version membership and scope are captured at creation. Reusable blocks bind the recipe, model digest, dimension, document, version and ordered page/span vectors. They contain no raw text, question or answer. Treat blocks as sensitive derived data. Each checkpoint records a complete document prefix and exact chunk counts. A transaction records each successful transition. Keep historical rows for explicit review. There is no automatic deletion, vacuum command or retention cleanup in this feature.

Queued and building jobs can pause between batches. Paused or recoverable failed builds resume from a verified prefix. Working means a fenced lease is outstanding. Cancellation is terminal. Ready means fully built and awaiting explicit publication. Publication and rollback require the reviewed target, epoch and intact membership and blocks. A failed transaction leaves the old pointer intact. A historical switch cannot restore removed versions or privileges. Searches score only current eligible versions, expose partial coverage explicitly and never substitute a different method.

Use one worker. A batch has at most eight documents, 32,768 code points each. Limit each build to 5,000 documents and two million code points. The worker fetches one bounded batch and computes outside database transactions. Generation changes or new model recipes require a new build. Keep the path closed outside disposable testing until operational and deployment review.

After the slot and grants, the operator locks the scoped corpus key against new foreign-key links, then shares existing document and membership rows in document order, the tenant revision and both lexical slots. It reads the current stamp again after waiting and before exit. The assigned reader remains bound for every shelf operation. A timeout or deadlock aborts the transaction. Ordinary read queries do not take these publication locks.

A claim increments the fence and sets a 30-second database lease. Before writing, the worker checks the current command serial, lease, candidate, checkpoint and seal. It checks the deadline again after recording the batch. A database commit itself can finish later while the slot remains locked. A stopped or disconnected worker can leave an expiring claim. Reclaiming the job requires another reviewed advance. A concurrent pause, cancellation or claim invalidates the old receipt. Integrity digests detect inconsistent state and accidental damage. They cannot defend against a malicious database owner able to rewrite the proofs as well.

The read path rechecks the active proof even when only some old members remain authorized. Eligible positive cosine matches sort by decreasing similarity, then document UUID, with passage order breaking ties within a file. A final live verification checks exact spans, epoch, stamp and session. Operators must review disk growth before repeated builds. Old blocks can be shared across generations. Corrupt shared data can invalidate several generations and requires separate incident recovery.

## Refresh across windows

Revision `0012_coverage` adds a stable, read-only overview. One authorized statement reads the serving epoch, live matching members, live file count, published size and the separate candidate total. A refreshed panel derives both coverage and creation eligibility from that statement, independently of the file list. Failed reads clear the view. The operator still verifies every signed target and refuses empty or changed sources. Run `node web/saved-check.mjs` for the six component transitions. The disposable database browser suite also changes membership and publishes from a separate window.

## Task center

Open file management to see the selected library, current and candidate sizes, verified progress and next action. Each step keeps the existing operator signature, database lease, fencing counter and snapshot checks. A failed or lost reply requires a fresh read. Pausing fences an in-flight completion. Uncommitted computation may repeat, committed files do not. Publication is a separate explicit decision.

For handoff, pause and resume the same candidate in another authenticated operator window. Closing the browser cannot authorize more work. The isolated `experiments.workbench.takeover` protocol exercises a short-lived single-task driver with no keys or database access. It never calls the production operator. No durable delegable grant exists, so closed-page operation remains pending independent review. Run `python -m pytest -q tests/application/test_takeover.py`.

## Bounded file experiment

`eks.stream_index` requires explicit enablement in a trusted single-writer directory.
There is no web route or default provider. Learned and generated vectors have
distinct recipe identities. Neither can open the shelf's 256-bucket projection.
A trusted adapter must supply the ordered membership snapshot, check live reads,
hold its commit fence through the atomic link, and enforce resource and deadline
checks. A lost receipt can replay the committed prefix without re-encoding it.
A provider call without a durable batch has unknown outcome. This protocol
does not promise exactly-once external calls, malicious filesystem resistance
or durability of directory entries after sudden power loss.

Only the next 1, 2, 4 or 8 positions enter an encoding batch. Each sealed block
links its predecessor, version, offsets, page, text digest and FP32 payload to
the recipe. Partial stores are ineligible for queries. Reuse checks the whole
old chain, then compares positions in lockstep. Insertions may reduce reuse.
Exact cosine scans authorized rows with one best passage per document and a
bounded top K, then rechecks access. The verifier enumerates batch filenames.
No full vector matrix is required outside the independent generated reference.

Run `python -m experiments.workbench.stream_capacity 100 1` from a working
tree with an ignored artifacts directory. Advance to 1000 and 5000 only after
a successful smaller comparison and a fresh resource check. Trial identifiers
are 1 through 3. The generated provider has 32 dimensions at batch size eight.
The high-water measurement includes Python and imports, through the five
repeated queries and before materializing the reference. Disk bytes cover
one edited generation. These results describe local file costs only.
