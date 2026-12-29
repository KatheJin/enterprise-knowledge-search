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
