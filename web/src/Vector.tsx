import { useEffect, useRef, useState } from "react"
import { ArrowUpRight, BookOpen, FileText, Quote, Search, Sparkles } from "lucide-react"
import { Failure, message, request, type Corpus, type Detail } from "./api"
import { Reader } from "./Reader"

type Props = { corpus: Corpus; token: string; expire: () => void }
type Source = {
  document_id: string
  version_id: string
  name: string
  page: number | null
  quote: string
  start: number
  end: number
  score: number
}
type Claim = { answer: string; source: number; quote: string; start: number; end: number }
type Result = {
  checked_embedding?: boolean
  checked_generator?: boolean
  epoch?: number
  stale?: boolean
  coverage?: number
  profile: string
  hybrid: boolean
  hits: Source[]
  claims: Claim[]
  passages: number
  status: "search" | "insufficient" | "answered" | "extracted"
  reason?: "clipped" | "incomplete" | "no_evidence" | "attribute_term_missing" | "ambiguous" | "qualifier" | "conflict" | "version_changed"
}
type Capability = { semantic: boolean; generate: boolean; saved?: boolean }
type Action = "vector/search" | "extract" | "ask" | "saved/search"
const SPARSE = "tfidf-passages-v1"
const DENSE = "local-dense-v1"

function explain(e: unknown) {
  if (e instanceof Error && e.name==="TimeoutError") return "Timed out waiting for a response. No automatic retry."
  if (e instanceof Failure) {
    if (e.reason === "model_capability") return "Model capability mismatch. Ask your operator to check the configured model."
    if (e.reason === "model_disabled") return "Model access is off. Use TF-IDF and Extract quotes or configure a trusted offline model."
    if (e.reason === "model_offline") return "Local model service offline. Check the offline service and try again."
    if (e.reason === "model_timeout") return "Local model timed out. No automatic retry."
    if (e.reason === "model_missing") return "The selected model is missing. Check the installed tag with your operator."
    if (e.reason === "model_memory") return "Not enough memory for the model. Free memory or choose TF-IDF with Extract quotes."
    if (e.reason === "citation_invalid") return "The citation could not be verified. Use Extract quotes to inspect the source."
    if (e.status === 409) return "The library or model changed. Refresh before trying again."
    if (e.status === 413)
      return "The input or processing time exceeded the limit. Try a smaller library or a shorter question."
    if (e.status === 503)
      return "The local model is unavailable or its answer could not be verified. Check the model and try again."
    if (e.status === 403) return "Access or index availability changed. Refresh your library."
  }
  return message(e)
}

export function PassageSearch({ corpus, token, expire }: Props) {
  const [query, setQuery] = useState("")
  const [profile, setProfile] = useState(SPARSE)
  const [hybrid, setHybrid] = useState(false)
  const [cap, setCap] = useState<Capability>()
  const [error, setError] = useState("")
  const [result, setResult] = useState<Result>()
  const [detail, setDetail] = useState<Detail>()
  const [citation, setCitation] = useState(-1)
  const [busy, setBusy] = useState("")
  const active = useRef(new AbortController())
  const pending = useRef<AbortController | undefined>(undefined)
  function cancel() {
    pending.current?.abort()
    reset()
    setBusy("")
    setError("Stopped waiting. A local model call already in progress may still finish.")
  }
  function reset() {
    setResult(undefined)
    setError("")
    setDetail(undefined)
  }
  function failed(e: unknown) {
    if (active.current.signal.aborted) return
    reset()
    if (e instanceof Failure && e.status === 401) {
      expire()
      return
    }
    setError(explain(e))
  }
  useEffect(() => {
    const controller = new AbortController()
    active.current = controller
    void request<Capability>(
      "corpora/" + corpus.id + "/passages",
      token,
      undefined,
      undefined,
      controller.signal,
    )
      .then((next) => {
        if (!controller.signal.aborted) setCap(next)
      })
      .catch((e) => {
        if (!controller.signal.aborted) failed(e)
      })
    return () => controller.abort()
  }, [corpus.id, token])

  const blocked = !!busy || !cap || !query.trim() || !corpus.documents
  async function run(action: Action) {
    if (blocked || pending.current && !pending.current.signal.aborted) return
    reset()
    const attempt = new AbortController()
    pending.current = attempt
    const signal = AbortSignal.any([active.current.signal, attempt.signal])
    const saved = action === "saved/search"
    setBusy(
      action === "ask"
        ? "Checking evidence and preparing an answer…"
        : "Finding relevant passages…",
    )
    try {
      const next = await request<Result>(
        action,
        token,
        saved ? {corpus:corpus.id,query:query.trim(),top_k:8} : {
          corpus: corpus.id,
          query: query.trim(),
          hybrid,
          profile,
          top_k: action === "vector/search" ? 8 : 4,
        },
        undefined,
        signal,
        125000,
      )
      if (
        next.profile !== (saved ? "saved-tf-v1" : profile) ||
        next.hybrid !== (saved ? false : hybrid) ||
        !Array.isArray(next.hits) ||
        next.claims.some((c) => !next.hits[c.source - 1])
      )
        throw new Failure(409)
      if (!signal.aborted) setResult(next)
    } catch (e) {
      if (!signal.aborted && saved && e instanceof Failure && e.status===409) {
        setError("Saved index unavailable or changed. Refresh or explicitly choose Find passages.")
        return
      }
      if (!signal.aborted) failed(e)
    } finally {
      if (!signal.aborted) {setBusy("");pending.current=undefined}
    }
  }
  async function open(source: Source, claim?: Claim) {
    if (busy || pending.current && !pending.current.signal.aborted) return
    setBusy("Checking the current version…")
    const attempt = new AbortController()
    pending.current = attempt
    const signal = AbortSignal.any([active.current.signal, attempt.signal])
    try {
      const doc = await request<Detail>(
        "documents/" + source.document_id + "?corpus=" + corpus.id,
        token,
        undefined,
        undefined,
        signal,
      )
      const { start, end, quote } = claim ?? source
      if (
        doc.document_id !== source.document_id ||
        doc.version_id !== source.version_id ||
        start < source.start ||
        end > source.end ||
        start >= end ||
        Array.from(doc.body).slice(start, end).join("") !== quote ||
        (source.page !== null &&
          !doc.file?.positions.some(
            (p) => p.unit === "page" && p.number === source.page && p.start <= start && p.end >= end,
          ))
      )
        throw new Failure(409)
      if (!signal.aborted) {
        setCitation(claim && result ? result.claims.indexOf(claim) : -1)
        setDetail({ ...doc, literal: { start, end, offset: 0, page: source.page } })
      }
    } catch (e) {
      if (!signal.aborted) failed(e)
    } finally {
      if (!signal.aborted) {setBusy("");pending.current=undefined}
    }
  }
  return (
    <section className="workspace vector" aria-busy={!!busy}>
      <div className="heading">
        <div>
          <span className="label">
            <BookOpen />
            Knowledge base
          </span>
          <h1>{corpus.name}</h1>
          <p>
            {corpus.documents.toLocaleString()} documents <span>·</span> Passage search and cited
            answers
          </p>
        </div>
      </div>
      <div className="capabilities" aria-label="Availability">
        <span>FTS · {corpus.state==="ready"&&!corpus.fresh?"stale":corpus.state}</span>
        <span>BM25 · {corpus.bm_state}</span><span>TF-IDF · available</span>
        {cap && <><span>Embedding · {result?.checked_embedding?"checked for this result":cap.semantic?"configured, unverified":"off"}</span>
        <span>Generator · {result?.checked_generator?"checked for this result":cap.generate?"configured, unverified":"off"}</span></>}
      </div>
      <form
        className="question-card"
        onSubmit={(e) => {
          e.preventDefault()
          void run("vector/search")
        }}
      >
        <textarea
          aria-label="Question or search terms"
          placeholder="Ask a question or describe the passage you need…"
          rows={3}
          maxLength={512}
          value={query}
          disabled={!!busy || !corpus.documents}
          onChange={(e) => {
            setQuery(e.target.value)
            reset()
          }}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
              e.preventDefault()
              void run("vector/search")
            }
          }}
        />
        <div className="vector-tools">
          <div className="options">
            <label>
              Vectors
              <select
                aria-label="Vectors"
                value={profile}
                disabled={!!busy || !cap}
                onChange={(e) => {
                  reset()
                  setProfile(e.target.value)
                }}
              >
                <option value={SPARSE}>Local TF-IDF</option>
                <option value={DENSE} disabled={!cap?.semantic}>
                  Semantic{cap?.semantic ? "" : " · not configured"}
                </option>
              </select>
            </label>
            <label>
              <input
                type="checkbox"
                checked={hybrid}
                disabled={!!busy || corpus.bm_state !== "ready"}
                onChange={(e) => {
                  reset()
                  setHybrid(e.target.checked)
                }}
              />
              Include BM25{corpus.bm_state !== "ready" ? " · unavailable" : ""}
            </label>
          </div>
          <small>{query.length}/512</small>
        </div>
        <div className="vector-actions">
          <button disabled={blocked}>
            <Search />
            Find passages
          </button>
          {cap?.saved && <button type="button" disabled={blocked}
            onClick={()=>run("saved/search")}>Search saved index</button>}
          <button
            type="button"
            className={cap?.generate ? "" : "primary"}
            disabled={blocked}
            onClick={() => run("extract")}
          >
            <Quote />
            Extract quotes
          </button>
          <button
            type="button"
            className={cap?.generate ? "primary" : ""}
            disabled={blocked || !cap?.generate}
            onClick={() => run("ask")}
          >
            <Sparkles />
            Ask AI
          </button>
        </div>
      </form>
      {!corpus.documents ? (
        <p className="rag-help">Import files to start searching.</p>
      ) : (
        <p className="rag-help">
          {profile === SPARSE
            ? "TF-IDF matches shared terms without a model."
            : "Semantic search sends the query and current passages to your configured local model."}{" "}
          {cap?.saved && "Search saved index uses only stored term counts, independently of these settings. "}
          {cap?.generate
            ? "Ask AI sends your question and up to four passages to the local generator."
            : "Ask AI requires a configured local generator."}
        </p>
      )}
      {busy && <div className="row"><p role="status">{busy}</p><button onClick={cancel}>Cancel request</button></div>}
      {error && <p role="alert">{error}</p>}
      {result && (
        <div aria-live="polite" className="passage-results">
          {result.profile==="saved-tf-v1" && <p className="coverage">
            Saved index · hashed terms only · epoch {result.epoch} · {result.coverage} current files
            {result.stale && ". Index stale. Uncovered files are excluded. Rebuild or use Find passages."}
          </p>}
          {result.status === "insufficient" && (
            <p className="coverage">
              Not enough supporting evidence. {result.reason==="clipped"?"A complete condition or sentence could not be verified.":
              result.reason==="conflict"?"Selected statements disagree. Compare their dates and conditions.":
              result.reason==="ambiguous"?"Specify the exact subject and property.":
              result.reason==="qualifier"?"Check the unit, condition or period of validity.":
              result.reason==="version_changed"?"Version changed. Refresh before trying again.":
              result.reason==="attribute_term_missing"?"A requested attribute term was missing from the selected passages.":
              result.reason==="incomplete"?"The proposed evidence did not establish all requested details.":"Try a more specific question."}
              {" "}Review the visible passages below or narrow the question.
            </p>
          )}
          {result.claims.length > 0 && (
            <section className="answer-card">
              <h2>
                {result.status === "extracted" ? (
                  <>
                    <Quote />
                    Quotes from your files
                  </>
                ) : (
                  <>
                    <Sparkles />
                    Generated answer
                  </>
                )}
              </h2>
              {result.claims.map((c, i) => {
                const src = result.hits[c.source - 1]
                return (
                  <div className="claim" key={i}>
                    <p>{c.answer}</p>
                    {result.status === "answered" && <blockquote>{c.quote}</blockquote>}
                    <button
                      disabled={!!busy}
                      aria-label={"Open citation " + (i + 1)}
                      onClick={() => open(src, c)}
                    >
                      <span>
                        [{i+1}] {src.name} · Version {src.version_id.slice(0,8)}
                        {src.page ? " · Page " + src.page : ""}
                      </span>
                      <ArrowUpRight />
                    </button>
                  </div>
                )
              })}
              {result.status === "answered" && (
                <small>
                  Generated text can be inaccurate. Check the highlighted source for each claim.
                </small>
              )}
            </section>
          )}
          <div className="row">
            <h2>
              <FileText />
              Retrieved passages
            </h2>
            <small>{result.passages} passages searched</small>
          </div>
          {!result.hits.length && result.status === "search" && (
            <p className="rag-help">No matching passage. Try different terms.</p>
          )}
          {result.hits.map((s, i) => (
            <button className="hit" key={s.document_id + "/" + s.start} disabled={!!busy} onClick={() => open(s)}>
              <span className="rank">[{i + 1}]</span>
              <span className="hitText">
                <strong>{s.name}</strong>
                <span>{s.quote}</span>
                <small>
                  {s.page ? "Page " + s.page + " · " : ""}
                  {result.hybrid ? "Fusion" : "Cosine"} {s.score.toFixed(4)}
                </small>
              </span>
              <ArrowUpRight />
            </button>
          ))}
        </div>
      )}
      {detail && (
        <Reader
          key={citation}
          navigation={citation>=0 && result && result.claims.length>1 ? {index:citation,count:result.claims.length,pending:!!busy,
            move:i=>{const c=result.claims[i];void open(result.hits[c.source-1],c)}}:undefined}
          doc={detail}
          corpus={corpus.id}
          token={token}
          failed={failed}
          close={() => setDetail(undefined)}
        />
      )}
    </section>
  )
}
