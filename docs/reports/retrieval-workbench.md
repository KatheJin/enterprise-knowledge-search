# Comparing retrieval and checking saved passages

The review build uses Python 3.12, the application lock, a matching built web client and PostgreSQL 16 at `0011_saved`. See the [development prerequisites](../development.md), [pairing guide](../knowledge-base.md), [signed protocol](../local-api.md) and [storage contract](../architecture/saved-passages.md). This is a generated-data qualification. Deployment, retained storage upgrades and real model use need separate approval.

## A three-minute tour

1. On a clean checkout, `python -B -m experiments.workbench.replay` creates a new, self-contained `artifacts/Delivery-024-025/Start-here.html` and refuses to overwrite it. Select a case, choose a citation, inspect the highlighted Unicode range and return. The six cases use product TF-IDF and extraction on generated inputs including a two-page PDF. This static file accepts no uploads and performs no live searches.
2. In an independently prepared test workbench, import the [generated sample](vector-workbench.md), publish FTS then BM25, and choose **Compare**. Submit once with Ctrl+Enter. Inspect shared vs one-sided results and rank changes. At narrow widths use the method buttons. The two windows use the same session, reader scope, input and limit. Times are elapsed server times for sequential methods. Scores across methods have different meanings.
3. In **Vector & answers**, try **Find passages** and **Extract quotes**. Open a citation, move between pages and return. Search keeps one hit per document. Answers may reference several pages. Missing evidence, absent attribute terms, clipped spans, incomplete support, invalid citations and unavailable components have distinct handling. A missing term describes selected passages only. It proves nothing about other files. Cancelling stops the browser waiting. Native or service work already admitted can finish.
4. Only in a separately approved, paired operator environment, the process-local `EKS_SAVED_INDEX=1` enables the preview in both the companion and API. It is off by default. Under **Manage files** choose **Create saved index**, **Build one batch** on more than eight files, **Pause build**, close and reopen, then **Resume build**. Confirm publication of the displayed candidate. **Search saved index** uses exact cosine on stored hashed counts, independent of the vector selector. Open the best current span. Change a file, refresh and review partial coverage. Rebuild and publish, then confirm **Roll back index**. The superseded version must remain invisible. Refresh after a lost response. Never resubmit a command on a timer.

The workbench runs a bounded sequence of separately signed requests while open. No background polling or independent scheduler continues after leaving it. One batch can still commit after disconnection. A pending lease can be reclaimed on expiry after refreshing. The normal nonce window and resource limits remain in force. After a reserve stop, operator recovery requires an independently safe session. Preserve the old index during recovery.

## Generated quality checks

Use `python -B -m experiments.workbench.matrix` with no arguments. The original `experiments.workbench.quality` and `experiments.workbench.review_quality` remain separate reproductions. The matrix checks release hashes before and after processing. It measures retrieval and evidence separately, preserving both original denominators. A missing case, changed digest, cancellation, timeout or adapter failure invalidates the run. Only complete aggregate reports count.

| Fixed suite / extraction | Hits at 5 | MRR at 10 | Complete fact sets | Exact claims | Correct abstentions | False refusals | Wrong answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TF-IDF, Orchard | 28/29 | 0.965517 | 27/29 | 28/28 | 7/7 | 2 | 0 |
| TF-IDF, Field | 48/48 | 1.000000 | 47/48 | 50/50 | 24/24 | 1 | 0 |
| TF-IDF, pooled | 76/77 | 0.987013 | 74/77 | 78/78 | 31/31 | 3 | 0 |
| Synthetic dense, pooled | 76/77 | 0.950216 | 58/77 | 60/60 | 31/31 | 19 | 0 |

These are Windows offline results. The deterministic dense substitute hashes terms into 256 buckets. It provides no evidence about neural semantic quality. Counts and reciprocal ranks are summed over their own denominators. The independent first-sentence generator with TF-IDF went from 45 to 44 complete fact sets after stricter subject and sentence checks. Correct refusals remained 31/31. The verbatim proposal fixture reached 74 and the always-abstaining control reached zero. Every returned claim needs a valid source and exact span. The extra-statement counter flags claims without a labeled witness. A statement containing a labeled fact plus an unlabelled assertion can escape that counter. It cannot establish unrestricted factual accuracy.

The separate 12 cases cover seven intent groups. Both methods retrieved 8/8, covered 6/8 fact sets and correctly refused 4/4. MRR was 1.0 for TF-IDF and 0.9375 for synthetic dense. Both missed one synonym and one mixed-language answer. Translations are grouped, with no generalization claim. See the matrix output for language, intent, mode, timeout and cancellation counts. The isolated PostgreSQL test separately compares FTS, BM25, sparse and fused results on the 36 Orchard questions.

## Future service gate

Keep all model settings absent during offline review. Only an independently approved launcher may provide an attestation. First verify trusted ownership of the loopback-only Ollama service, its exact binary version and hashes, local model manifests and usage rights, support for the required local API capabilities, disabled cloud fallback and logging, and enforced denial of external traffic for client, server and descendants. The service version and hardware envelope remain unqualified. If proof is unavailable, stop before making a request. Settings alone cannot establish isolation.

The reviewed launcher supplies both [allowlisted model names](../architecture/vector-answers.md), `EKS_EMBED_SHA256`, `EKS_CHAT_SHA256`, a short-lived external approval (`EKS_RUN_APPROVAL`, `EKS_APPROVAL_EXPIRES`) and its verified isolation declaration (`EKS_VERIFIED_ISOLATION`). In that session only, the explicit `--approved-isolated-models` option on the matrix command measures both generated suites with pinned identities. No service discovery, model installation, private corpus or benchmark is necessary. Inspect exit status and COMPLETE together. Do not infer approval from an environment variable copied from another process.

Keep one worker. Enforce at least 4,352 MiB free physical memory at model checks, 31 GiB free disk before admission and the existing runtime reserves. The foreground checks are samples. They do not observe native progress or reserve memory. Independently monitor the service, including its memory and any GPU use. A live parent process cannot attest to a healthy model call. Abort further requests on loss of permission, identity, monitoring, isolation or reserves. Remove ephemeral settings by leaving the authorized foreground session. Release only resources started for that session.

## Recovery and capacity evidence

Run `python -B -m pytest -q tests/application/test_saved.py -m postgres` only in the existing disposable runner job after initialization. The product test interrupts before commit, expires a database lease, rejects a late worker, loses an acknowledgment and checks the published ranks against a separate full-width reference. It committed eight documents (16 passages) and resumed three (six passages), with zero recomputation of the committed prefix. Changing one document reused 20 passages and encoded one. Epochs 1, 2 and 3 covered publish, replace and rollback. The earlier isolated 100-document prototype still checks 8 + 92 separately.

Windows file-pipeline medians in milliseconds, three trials each. Run `python -B -m experiments.workbench.saved_capacity 100` under host reserve monitoring. Advance to 1000 and 5000 only after correctness and headroom checks. Add `--two-readers` at those two sizes. Each fixed generated document fits one passage. The single worker closes and rechecks an eight-document checkpoint, appends the remainder, changes 1% of documents and compares identical serialized output and top ten. Temporary files leave scope after each trial.

| Files | Original build | Optimized | Resume | Incremental | Changed full rebuild | First / repeated search | Two readers together | Peak process MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 10.344 | 8.800 | 7.628 | 2.748 | 8.998 | 1.269 / 1.032 | — | 61.30 |
| 1,000 | 95.795 | 86.820 | 81.856 | 12.593 | 76.920 | 9.126 / 8.734 | 19.516 | 60.82 |
| 5,000 | 503.995 | 406.748 | 438.052 | 59.227 | 398.462 | 42.453 / 40.732 | 105.118 | 61.66 |

First query means first application read after building. OS caches were not cleared. These times exclude transactions, server authorization, browser requests, durability barriers and model inference. There were zero failed capacity trials. The extra reader verified consistency without improving throughput. No tail estimate is justified. Five files used 71,444, 742,597 and 3,732,321 bytes. Projecting linearly with 30% reserve gave about 0.89 and 4.61 MiB for the next tiers. The host guard observed at least 5,594 MiB available and 253 GiB free. The peak column is the maximum OS process working-set high-water mark across trials.

The profiler attributed 154 of 178 ms in 1,000 projections to vector construction, including 37,000 hashes. Counting terms before hashing avoids repeated digests and still sums collisions. All three median build times improved. Full prefix proofs, live membership locks and exact SQL scoring still cost work proportional to corpus size. PostgreSQL timeouts, retention costs, larger loads and independent hardware measurements remain deployment gates.
