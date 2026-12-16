# Embedding foundation

Task 020B-1 is a local CPU experiment on generated text. It adds no retrieval endpoint, database client, index, ingestion path or application dependency. Read the [Windows measurements](../reports/embedding-cpu.md) and [offline reproduction guide](../development.md#isolated-embedding-experiment) separately.

## Implemented contracts

| Component | Responsibility |
| --- | --- |
| [EmbeddingProfile and EmbeddingProvider](../../eks/embedding.py) | Identify the full encoding recipe. Expose one query and a bounded sequence of documents. Each result carries its vector, original and retained token counts, and truncation state. |
| [Artifact manifest](../../eks/bge_assets.py) | Pin repository, immutable revision, declared license, file sizes and SHA-256 for all seven runtime inputs. Verify before loading native code. |
| [CPU adapter](../../eks/bge_cpu.py) | Check package pins and the graph signature. Own tokenization, query and passage rules, padding, CLS selection and validation. |
| [NumPy reference](../../eks/embedding.py) | Compute small, exact cosine comparisons on synthetic arrays in float64, independently of the native model or any database. |
| [Windows driver](../../tools/embedding_check.py) | Admit one offline worker, enforce resource checks between calls, exercise real inputs and emit aggregate measurements only. |
| [Local record checker](../../tools/embedding_record.py) | Optionally record a clean revision and trial aggregates. Validate the ordered protocol and recalculate the tables without loading a model. |

The profile is specific to an adapter. A future multilingual encoder can supply its own tokenizer, prefix pair, pooling function, precision, limits and dimensions. A change to any encoding rule, artifact, tokenizer or runtime requires a distinct recipe and a new validation record. Never mix representations across recipes or use an embedding as document identity. Keep the canonical Unicode string and unknown language metadata unchanged.

### CPU recipe v1

Use the [BAAI release](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) under its declared MIT license. The pinned tokenizer JSON includes its vocabulary, normalizer and special token processing. Load it through the local Tokenizers API. The runtime does not resolve a repository, execute remote code, fetch missing files or retry on a different model. Use a trusted, private directory. No writer should replace files during verification and loading.

1. Reject empty or blank input, invalid UTF-8 and more than 65,536 UTF-8 bytes per string. The [model card](https://huggingface.co/BAAI/bge-small-en-v1.5) recommends a retrieval instruction for short queries. The exact English prefix in the profile ends with one ASCII space. Documents get no prefix. Instructions belong to encoding and never change stored text.
2. Count all tokens after special token processing, including the instruction, CLS and SEP. Keep at most 512 tokens, preserving the terminal SEP on right truncation. Right pad to the longest row. Reject batches exceeding 2,048 padded positions even if they fit the row limit. Default to four rows, allow 1–16. For example, only four 512-token rows fit.
3. Supply int64 input IDs, attention masks and zero token type IDs. Read FP32 `last_hidden_state` at token zero, dimension 384. Reject shape, type, zero magnitude or nonfinite vector errors. Scale by maximum magnitude before the L2 norm in float64 to avoid overflow. Return unit FP32 vectors. Invalid input fails the entire call. The encoder does not persist results.
4. One caller owns one CPU session. Follow [ONNX Runtime thread controls](https://onnxruntime.ai/docs/performance/tune-performance/threading.html) with sequential execution, at most two intra-op threads, one inter-op thread, no intra-op spinning and no CPU memory arena. The driver disables tokenizer parallelism and limits BLAS, OpenMP and Rayon to one thread. It disables ORT telemetry and blocks Python socket connection, lookup and send events. This checks local operation without an OS firewall guarantee.

### Input admission and resource checks after review

The `retained-body-v1` input policy requires at least one user token after tokenization and truncation. The pinned tokenizer can remove control characters, zero-width characters and combining marks even when Python considers the string nonblank. Encode the space-terminated instruction once per provider without special tokens. For every query, keep the original combined encoding, verify its instruction prefix after CLS and check the remaining positions before SEP. Ignore CLS, SEP and padding as content. Documents have no instruction. The instruction uses eight positions, leaving 502 user tokens in a query and 510 in a document. Accepted inputs retain the v1 encoding recipe. The policy affects admission only and never rewrites stored Unicode.

The Windows worker requires 2,048 MiB available plus the full 448 MiB cushion independently before provider import and again before model loading. Both admission readings come from successful checks. A reduced cushion can recover during the bounded wait. A sampled reserve breach or a sampler exception permanently stops that worker at the next safe boundary, even if memory subsequently recovers. The driver checks the latch again after reporting admission and joins the sampler before completion. Sampling cannot reserve memory atomically, detect every transient or interrupt a native operation already in flight. Keep the [existing resource limits](../reports/embedding-cpu.md#protocol).

### Mathematical reference

Normalize query and candidate rows independently. Clip dot products to [−1, 1] before subtracting from one. Sort ascending by cosine distance, then by a unique stable string in Unicode code point order. Return up to K results, including a deterministic choice at a tied boundary. Reject zero vectors, nonfinite values, inconsistent shapes, duplicate keys and nonpositive K. This in-memory oracle intentionally serves only small generated matrices. Any future database check needs an equivalent binary tie order, a predeclared FP32 tolerance and separate reporting of near ties.

## Proposed isolation for 020B-2 and 020B-3

The following requires a new review before installation or data movement.

* Start with a separately provisioned experiment cluster, image, network, volume, local port, role set and credentials. Verify the target identity, version and resource limits independently. Deny arbitrary connection strings. No extension or schema change on the authoritative cluster. Start with generated fixtures in a dedicated experiment scope. No access to existing benchmark tables, local libraries, evaluator labels, sealed queries, reader bindings or management secrets.
* A later approved projection would contain tenant-scoped opaque references, corpus and snapshot, immutable version, optional chunk offsets, profile digest, generation and derived vector. Treat vectors as confidential. Transfer only a reviewed projection through a trusted bounded process. Never copy database credentials or establish a direct cross-database trust path. Source text, grants, membership, tombstones, document versions and publication decisions stay authoritative.
* Require tenant isolation and a restricted runtime in the experiment. Candidate IDs, scores and counts stay private until the authoritative service verifies the current principal, live scope, membership, exact version and active generation. Fail closed on mismatch or unavailability. A revocation committed before a new request must take effect. Do not promise a distributed transaction for in-flight reads. Recheck at disclosure and test stale, revoked, detached and cross-tenant candidates. Filtering a global Top-K after retrieval can miss authorized results. Qualify exact authorized ranking and coverage before exposing a serving path.
* Stage immutable candidate generations. Validate dimensions, digest, snapshot freshness, coverage and deterministic parity before an atomic authoritative pointer switch. Retain the old generation, invalidate cursors and revalidate on rollback. A failed build must leave the active version untouched. Compare only under an approved document-level protocol with explicit chunk aggregation, provenance and truncation accounting. No permission to move benchmark data or open Test is implied.
