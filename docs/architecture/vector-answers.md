# Private passage search and cited answers

This workbench preview covers a single question over one authorized private knowledge base. FTS remains the initial method. The signed workbench requires `0011_saved`. See the [comparison, replay and qualification guide](../reports/retrieval-workbench.md). See [the integration review](../reports/vector-workbench.md). The projection lives in one API process. It requires no pgvector extension or background worker.

## Try the generated example

Follow the [private workspace guide](../knowledge-base.md) with the [generated samples](../web-client.md#workbench-acceptance). Select that knowledge base and open **Vector & answers**. Use **Local TF-IDF** and type `irrigation`.

1. **Find passages** ranks current text even before the first FTS publication. Each document contributes its best passage. Use Ctrl+Enter or Command+Enter to start a search.
2. **Extract quotes** selects complete original sentences that cover the request. Open the citation to see the actual sentence on the second physical page of the generated PDF.
3. With a current BM25 publication, select **Include BM25** to combine both rankings. A stale publication rejects a hybrid request. Refresh the library and publish again or explicitly turn off fusion.
4. **Semantic** uses dense embeddings when configured. **Ask AI** retrieves with the selected method and then asks a configured generator to answer from up to four passages. Each accepted claim shows a verbatim quote. Open its citation to verify the interpretation. Unsupported questions can return no answer.

## Optional local models

Without configuration, model-dependent controls are disabled. TF-IDF and quote extraction with TF-IDF make no inference requests. In development, use a trusted local Ollama installation with models already installed. Confirm its provenance, logging, offline settings, network isolation and local data policy before enabling it. Use generated inputs first. If strict isolation is required and cannot be verified, leave both options disabled.

Set the desired variables in the foreground server's PowerShell session only. Omit either variable to leave that capability off. Use a configured development checkout with a built client and the usual pairing and database prerequisites. Do not add the model settings to the project database environment file.

```powershell
$env:EKS_LOCAL_EMBED_MODEL = 'bge-m3:latest'
$env:EKS_LOCAL_CHAT_MODEL = 'qwen2.5:1.5b'
.\.venv\Scripts\python.exe -m tools.workbench serve
```

Stop that server and restart in a fresh shell without these variables to disable the adapters. Reader-only startup through `python -m eks --library` supports the same configuration. No native model library is imported into the application. Test configuration ignores both variables.

| Capability | Accepted local tags |
| --- | --- |
| Embeddings | `bge-m3:latest`, `embeddinggemma:latest`, `all-minilm:latest` |
| Generation | `qwen2.5:0.5b`, `qwen2.5:1.5b`, `qwen2.5:3b`, `llama3.2:1b`, `llama3.2:3b` |

The [adapter](../../eks/local_models.py) connects only to `127.0.0.1:11434`. It uses [installed models](https://docs.ollama.com/api/tags), model metadata, [batch embeddings](https://docs.ollama.com/api/embed) and [chat](https://docs.ollama.com/api/chat) with a [structured response](https://docs.ollama.com/capabilities/structured-outputs). It checks the local tag and digest before and after use, rejects explicit remote metadata, limits JSON responses to 2 MiB and never requests tools, pulls, redirects or model installation. The service checks the tag digest before every embedding batch, verifies the batch spans and checks the session before transfer. A digest change invalidates the cached projection. An unexpected tag, model outage, truncated generation or unverifiable citation fails the request.

The daemon is a separate trust boundary. Whoever controls its port can receive model inputs. Loopback and tag checks alone cannot prove offline execution, prevent telemetry or authenticate the daemon. Dense indexing sends all visible passage text in batches and sends the query separately. Generation sends only the question and selected numbered text. The client omits filenames, document identifiers and application credentials from both model payloads. Text itself may contain private information. Already sent inputs cannot be recalled by revoking access. No conversation history, document text, prompts, answers or vector files are written by this feature. In-memory vectors remain sensitive.

Model identity verification requires an exact tag, a SHA-256 digest, a nonempty metadata object and an explicit list of capabilities including `embedding` or `completion` for the requested operation. Older services that omit this list fail closed. The configuration indicators alone do not establish compatibility.

## Retrieval and access

- [PrivateSource](../../eks/grounded.py) resolves a server-held private reader and uses the existing runtime role and forced row-level security. It reads only live versions. One statement obtains the corpus stamp and bounded input. A changed policy, membership, version or serving epoch invalidates results when it changes that stamp.
- There is no database transaction held during inference. The service rechecks the signed-in session and live scope for every embedding batch. Before generation and before delivering a result, it checks current versions and exact passage substrings in a fresh authorized statement. On opening a citation, the client reads the document again and compares the version, Unicode span and PDF page. A new query, failed verification or library change clears old answers. Revocation cannot retract already displayed text.
- The single cached projection holds feature weights or dense vectors plus scope, profile, model identity and version boundaries. It is replaced on a cache miss and discarded on failure. A cache hit still requires a fresh read and authorization. Only one vector request runs at a time. Empty libraries return no evidence.
- [Splitting and scoring](../../eks/passages.py) preserve original Unicode code point offsets. Passages span at most 480 characters with 64 characters of source overlap where possible. PDF passages stay within one physical page. Invalid page metadata rejects the projection.
- TF-IDF uses NFC, case folding, English stop words, adjacent CJK pairs, log term frequency and smoothed inverse passage frequency. Both profiles rank by exact cosine over normalized vectors. Search keeps positive matches with stable document ID ties. Hybrid retrieval fuses the top 50 from each list using reciprocal rank with constant 60. Lexical-only search candidates need a matching body term. They cannot circumvent the answer evidence threshold.
- Answers require at least 35% distinct query-term coverage in sparse mode or cosine at least 0.40 in dense mode. These are provisional filters, not calibrated confidence estimates. Extraction additionally requires a literal term match in the selected sentence. For extraction and generation, eligible documents can contribute several distinct passages, up to four in total. Within a document, weight each passage by its cosine relative to the best passage and multiply by the document rank score. Skip identical text and overlaps covering at least half of the shorter passage. The generator can abstain. Each of up to three claims must reference a valid passage and quote an unambiguous exact substring. Duplicate and ambiguous quotes fail verification. A conservative phrase and qualifier check can reject unsupported answers, including valid paraphrases. The server binds the citation, and React renders plain text. Quote verification does not establish factual entailment. Review the original before relying on an answer.

## Evidence sufficiency

Search can return a passage naming an object even when it omits the requested property. Extraction selects original sentences. Generation considers only the sentences containing the proposed citations. Both answer modes can abstain while returning search evidence for inspection.

The [evidence checks](../../eks/evidence_text.py) preserve decimal points and version components, reject clipped passage edges, and use original Unicode offsets. A detected quantity, condition or negation requires the whole sentence in both answer and quote, allowing omission of the final period. Neither model instructions nor normalized matching text can supply a citation offset.

The checks look for content words together, recognize common question forms and screen for missing values and embedded instructions in English, Chinese and Japanese. Each requested group needs evidence. A short topic query can combine different pages of one PDF. Dense generation permits a single bare English topic to rely on the existing semantic threshold for synonyms. Property questions still require textual support. Unrelated proposals cannot fill a gap. A failed fact check invalidates the response. When validated proposals cover the request, the server returns the contributing claims.

Single line breaks can continue a measurement or condition. Paragraphs, pages and explicit terminators bound quotations. A multiline fact needs the whole sentence, including the original line endings. Common abbreviations stay inside their sentence. Coordinated properties inherit a subject when one is omitted. Explicit subject phrases keep their own scope. A dense topic absent from a passage's wording needs a separate similarity check of the cited sentence against the question after a fresh disclosure check. When the topic occurs elsewhere in the passage, that match cannot support an unrelated sentence.

These rules can miss an instruction or a qualifier and can refuse correct paraphrases. Unusual abbreviations, implicit subjects and word boundaries in unsegmented languages remain ambiguous. The [review comparison](../reports/workbench-remediation.md) records the earlier baseline. Run `python -B -m pytest -q tests/application/test_review_boundaries.py` for the separate boundary suite and `python -B -m experiments.workbench.review_quality` for the unchanged paired releases.

## Limits and API

Each authenticated POST accepts `corpus` and `query`. Optional fields are `profile` (`tfidf-passages-v1` by default or `local-dense-v1`), `hybrid` (boolean, default false) and `top_k` (1 to 10, default 5). Answers and extractions cap the selection at four. The browser cannot supply a path, model name, endpoint, principal, context or tool. See [the API contract](../local-api.md).

| Endpoint under `/api/v1` | Response |
| --- | --- |
| GET `/corpora/{id}/passages` | `semantic` and `generate` indicate configuration. They do not probe the daemon. |
| POST `/vector/search` | `search` with ranked hits, scores and source spans |
| POST `/extract` | `extracted` with direct quotes, or `insufficient` |
| POST `/ask` | `answered` with checked citations, or `insufficient` |

The response includes `profile`, `hybrid`, the count of `passages`, `hits`, `claims` and `status`. Claim source numbers start at one. Offsets start at zero and exclude the end. Scores refer to cosine or fusion within this request only.

A complete projection is limited to 512 documents, 524,288 body characters, 1,536 passages and 160,000 sparse term entries, with dense batches of eight and at most 4,096 dimensions. The service checks a 110-second request budget between operations. The local HTTP socket timeout is at most 60 seconds. On Windows, model requests require at least 4,352 MiB of available physical memory at each headroom check. These checks cannot reserve memory, continuously monitor the daemon or cancel ongoing native work. Browser cancellation stops the client waiting. A long model call may still finish.

A changed library or model returns 409. Insufficient model memory and invalid citations have separate sanitized 503 reasons. A processing limit returns 413, a concurrent request returns 429 and unavailable or invalid model output returns 503. Sign-in and scope failures use 401 and 403. No partial index or automatic fallback is served.

## Reproduction and open checks

Use locked local dependencies. The first commands require generated data only.

```powershell
python -B -m pytest -q -m "not postgres" tests/application
python -B -m unittest discover -s tests -q
python -B -m pip check
python -B -m ruff check .
python -B -m ruff format --check .
npm.cmd --prefix web run build
node --check web/workbench-check.mjs
```

With a prepared disposable `eks_test` cluster, run `python -B -m pytest -q tests/application/test_grounded_postgres.py`. The [browser test](../../web/workbench-check.mjs) includes synthetic model responses in simulated mode and checks the default model-free path in the disposable CI fixture. Keep genuine model qualification, offline assurance, database acceptance, performance and real retrieval quality separate from substitute tests. This preview does not run the frozen SciFact or pgvector workloads.

## Fault recovery with a generated transport

`python -m experiments.workbench.service_faults` uses a spawned worker and a
separate observer. It replaces local transport in the child before exercising
the configured capability and identity parser. The generated service has
an instance counter to distinguish restart from digest drift. There is no
equivalent guarantee about same-digest restarts in a live service. The
two-second sample and progress limits still apply independently of request
deadlines. The first fault remains latched through cleanup. Accepted control
work and verified service delivery are separate fields.

The browser discards late responses, clears prior claims, and offers a manual
switch to local TF-IDF without submitting the question again. Cancelling the
wait cannot guarantee interruption inside a separate model runtime. No model,
network isolation, hardware or unattended production supervisor was qualified.
