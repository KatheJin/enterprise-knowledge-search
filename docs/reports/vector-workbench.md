# Generated workbench integration

Review Task 023 changes relative to `bf89578`. This branch also contains the Task 021 workbench at `95b5e29` and Task 022 (`0db6263`, `bf89578`). The synthetic release and prototype are independent of benchmark evaluation. No private corpus or historical experiment is an input.

## Demonstration

Use an isolated, authorized application installation at `0010_review` with a built client. Follow [reader and operator pairing](../knowledge-base.md). Never upgrade retained storage just to try this release.

1. Run `python -B -m experiments.workbench.orchard`. Each invocation creates a new ignored directory with 18 generated files across seven formats. The files contain English, Japanese and Chinese text. The demo intentionally includes untrusted instructions.
2. Start the foreground workbench and sign in at its exact loopback origin. Unlock the separate operator, create an empty library, select the generated files and import. Check individual receipts. Choose **Publish FTS then BM25**.
3. In **Keyword search** compare full text with BM25 for `irrigation`. Open the matching PDF text and check page two. In **Vector & answers** use **Find passages** with **Local TF-IDF**. Enable **Include BM25** to compare fusion. Scores only have meaning within a method.
4. Try **Extract quotes** for `map irrigation`. Follow the citations to both physical pages. The reader highlights text in the extracted page. For Chinese and Japanese try `水泵编号` and `開門時刻`. Check an absent term such as `ZXQ719`. A matching excerpt can still be insufficient to answer a question.
5. **Semantic** and **Ask AI** require separately admitted models. Leave them disabled on unverified machines. The model-free path never calls a generator. With an admitted generator, check each claim against the marked text and review qualifiers. Cancel stops waiting. An in-flight request can finish at the service.
6. Change or unlink a generated file and issue a fresh search. The old version should disappear immediately. Refresh and publish again for complete lexical coverage. A dropped reply requires checking current files. The automated browser test also withdraws the reader grant between extraction and opening the citation on a disposable runner.

## What changed

Seven regression checks failed before the repair. The old wire format accepted three operations without current review fields, selected just one PDF passage, accepted a duplicate quote, omitted an exact pre-transfer check and continued an embedding batch after a digest change.

- A signed file command binds the reviewed policy guard, plus the predecessor version for edits and removal. Detach increments the policy revision. A restored association can reuse bytes and a version but cannot reuse the old approval. Reader locks precede the final guard check. Importer checks still apply. An unrelated policy change can require fresh selection.
- A signed BM25 operation binds both epochs. Capture compares them with the same snapshot, the final switch locks the FTS slot and compares its epoch, and the BM25 pointer update checks its own epoch. Failure keeps the successful FTS publication.
- A cache hit needs fresh authorized bodies, scope, version and model checks. Embedding calls verify the outgoing spans, generation checks the selected evidence and delivery checks it again. No database transaction spans inference. There is no atomic transaction across the daemon and database. Already disclosed input cannot be revoked.
- Ordinary search deduplicates documents. Answers can use several pages. The server rejects malformed, ambiguous or repeated citations and can abstain on unsupported phrasing. Phrase matching and injection patterns are conservative heuristics. They cannot prove entailment or detect every hostile instruction. Tools remain disabled. The browser independently checks current identity, page and exact Unicode span.

## Reproduction and evidence

Use the existing project interpreter from this worktree. Keep the grouped [judgments](../../experiments/workbench/orchard_labels.py) outside the [generated release](../../experiments/workbench/orchard.py). No classification label or expected phrase is given to retrieval. The disposable server test supersedes an older label before publication.

```powershell
python -B -m pip check
python -B -m ruff check .
python -B -m ruff format --check .
python -B -m unittest discover -s tests -q
python -B -m pytest -q -m "not postgres" tests/application --tb=short
python -B -m experiments.workbench.quality
python -B -m experiments.workbench.pulse
npm.cmd --prefix web run build
node --check web/workbench-check.mjs
git diff --check
git diff --cached --check
git status --short --branch
```

Windows, application Python 3.12.2, generated in-memory adapter, one sequential run with Python allocation tracing enabled. All 36 questions completed. Of 29 positive cases, Recall@5 was 28/29 and MRR@10 was 0.96552. One expected document per positive, zero reciprocal rank for absence. Exact source match was 38/38 returned quotes. Required literals and page sets appeared for 28/29 positives. One positive was refused. Only 4/7 negatives returned insufficient evidence. The remaining three retrieved literal excerpts for embedded instructions or an absent attribute. Quotes carry no generated answer quality claim. The first search took 2.946 ms, the next 35 had a median of 0.434 ms, and extraction median was 0.975 ms. Peak traced Python allocations during evaluation were 179 KiB. This excludes initial parsing, native allocations, server memory and browser costs.

The original Application workflow runs the complete suite on clean PostgreSQL. Inspect its actual output for **Generated comparison**, **Persistent synthetic PostgreSQL**, **Live workbench browser** and **Simulated workbench browser**. A browser skip leaves the browser gate open. The four server groups are FTS, BM25, TF-IDF and TF-IDF fused with BM25 on the same authorized snapshot. For extraction count every claim against the immutable source, positions and document version. Count a supported set only when all required literals occur in both the displayed answer and its cited text on the intended pages. This mechanical check can penalize paraphrases and cannot determine semantic correctness. Human review remains pending. Dense, dense fusion, generation metrics and actual model resource use are unmeasured.

## Bounded persistence experiment

[Prototype](../../experiments/workbench/persistent.py) is disabled outside the disposable test suite. It uses a random schema, forced RLS and a trusted test owner with live reader and writer checks. Runtime receives no table privileges. This dual-authority qualification harness is unsuitable for reader requests. Product rollout would require an independently reviewed reader-only query boundary, a protected worker role, retention rules and fresh database acceptance.

A single worker admits eight plain documents per batch with at most 2,048 characters per document and no waiting batches. It uses a deterministic 32-dimensional stand-in, an identity-only manifest, a versioned recipe and independent model digest. Only changed vectors need encoding. It commits the batch and checkpoint together after verifying ownership, lease, scope and snapshot. Interrupted work can resume with a higher fence. Publication checks the full sequence, checksums, live set and expected epoch. A failed candidate preserves the serving pointer. Even rollback queries intersect the current authorized document versions. Old vectors are sensitive and remain inside the ephemeral test database until runner disposal.

Windows generated ranking checks passed at 100, 1,000 and 5,000 documents. The first compared the bounded scorer with the full in-memory reference. The larger tiers used an independent streaming top-five calculation. None of these timings establishes database capacity. The database gate exercises 100 documents, interrupted commits, lease takeover, changes, corruption, cancellation, publication, denial and rollback. The 512-document in-process product limit still fails closed. Larger database runs require measured storage, WAL, memory and swap headroom on a dedicated instance.

## Independent sampling

The new [synthetic workload](../../experiments/workbench/pulse.py) compares a thread sampler in a child with a separate parent observer and a third signal for actual work. The parent retains the first failure, checks a two-second limit, refuses incomplete results and confirms exit. Windows maximum gaps in milliseconds include child startup.

| Generated case | Parent | Thread | Work | Outcome |
| --- | ---: | ---: | ---: | --- |
| Normal | 63 | 453 | 140 | Accepted |
| Paused work | 78 | 437 | 2031 | No progress |
| Slow sampler | 78 | 2047 | 125 | Sampler gap |
| Sampler exit | 78 | 454 | 141 | Refused |
| Cancellation | 62 | N/A | N/A | Refused before child samples |

All five child exits were confirmed. Minimum observed free memory was 5,999 MiB. Boundary, timeout and shared observation gaps use simulated readings. A parent gap indicates missing coverage. It cannot distinguish machine suspension from a delayed observer. An independent process is worth retaining for further review alongside a separate work-progress deadline. These tests do not diagnose the historical 8,954 ms interval or measure real model load duration. Original experiments remain paused.

## Optional local model gate

The Windows check found no Ollama command, default installation, process, custom model root or default manifest directory. There is no actual model identity to report. No model or daemon was acquired. The [Windows installation guide](https://docs.ollama.com/windows), [BGE-M3 listing](https://ollama.com/library/bge-m3:latest) and [Qwen listing](https://ollama.com/library/qwen2.5:1.5b) are planning sources. Listed model sizes are about 1.2 GB and 986 MB. Allow approximately 2.2 GB for weights plus runtime and staging. Budget at least twice the weight size plus the measured installer footprint beyond the 30 GiB disk reserve. Recheck versions, rights and package sizes before any separate acquisition.

Only after installation approval and external verification of forced offline isolation for the entire service and its children, verify the local service owner, tags, full digests and hardware reserves. Use a dedicated foreground `ollama serve` bound to loopback with cloud functions disabled. Avoid conflicts with an existing service. Stop only that foreground instance with Ctrl+C. Loopback and application flags alone cannot enforce isolation. Preserve at least 4,352 MiB available before model operations, 2,048 MiB at runtime, 1 GiB spare GPU memory and all [other reserves](../resource-budget.md). An external operator must monitor the daemon and GPU.

In the isolated process environment set the [approved model tags](../architecture/vector-answers.md) plus `EKS_EMBED_SHA256` and `EKS_CHAT_SHA256` to the independently approved digests. The optional `python -B -m experiments.workbench.quality --approved-isolated-models` check uses generated data only, validates identity during the run, and prints aggregate results. The flag cannot establish isolation. Absent evidence, use the default offline command. Do not use the benchmark environment or any historical load authorization.
