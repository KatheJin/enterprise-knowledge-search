import { tr, LanguageMenu, useLanguage, language, statusText } from "./locale"
import { createRoot } from "react-dom/client"
import { useState, useEffect, useRef, type FormEvent } from "react"
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Database,
  FileText,
  FlaskConical,
  Folder,
  KeyRound,
  Layers,
  LibraryBig,
  LockKeyhole,
  LogOut,
  RefreshCw,
  Search,
  SlidersHorizontal,
} from "lucide-react"
import {
  request,
  Failure,
  message,
  type Corpus,
  type Detail,
  type Session,
  type Page,
  type Profile,
  type Hit,
} from "./api"
import { Highlight, Reader } from "./Reader"
import { Manage } from "./Manage"
import { PassageSearch } from "./Vector"
import { Compare } from "./Compare"
import "./style.css"

const number = (n: number) => n.toLocaleString(language())
const title = (h: Pick<Hit, "title">) => h.title?.trim() || tr("Untitled document")

function Brand() {
  return (
    <div className="brand">
      <span>
        <Layers size={23} />
      </span>
      {tr("Knowledge Search")}
    </div>
  )
}

function Art() {
  return (
    <svg className="art" aria-hidden="true" viewBox="0 0 260 160" fill="none">
      <defs>
        <pattern id="dots" width="12" height="12" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1" fill="#b3bdff" />
        </pattern>
        <linearGradient id="ink" x2="1" y2="1">
          <stop stopColor="#909dff" />
          <stop offset="1" stopColor="#444adb" />
        </linearGradient>
      </defs>
      <rect x="4" y="20" width="250" height="130" fill="url(#dots)" opacity=".65" />
      <path d="M15 95 110 43 236 106M24 64l93 49 108-59" stroke="#929fee" strokeDasharray="4 4" />
      {[32, 16, 0].map((dy, i) => (
        <g key={dy} transform={"translate(0 " + dy + ")"} stroke="#5963e0" strokeWidth="1.6">
          <path
            d="M54 61 132 22 208 61 208 68 132 107 54 68Z"
            fill="#c8ceff"
            strokeLinejoin="round"
          />
          <path
            d="M54 61 132 22 208 61 132 100Z"
            fill={i === 2 ? "url(#ink)" : "#f2f4ff"}
            strokeLinejoin="round"
          />
          <path d="m132 100v7" />
        </g>
      ))}
      <g stroke="white" strokeWidth="3.2" strokeLinecap="round">
        <path d="m102 54 42 21m-31-27 43 21m-32-27 26 13" />
      </g>
      <circle cx="193" cy="89" r="25" fill="#f7fbff" stroke="#363c9d" strokeWidth="5" />
      <path d="m211 108 19 19" stroke="#363c9d" strokeWidth="8" strokeLinecap="round" />
      <path d="M181 89a12 12 0 0 1 12-12" stroke="#74cfc6" strokeWidth="4" strokeLinecap="round" />
      <path d="M47 17v20M37 27h20m152-17v14m-7-7h14" stroke="#5864d4" strokeWidth="2.5" />
      <circle cx="28" cy="122" r="5" fill="#21ad99" />
    </svg>
  )
}

function Login({ enter }: { enter: (s: Session) => void }) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState("")
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input = event.currentTarget.elements.namedItem("key") as HTMLInputElement
    const password = input.value.trim()
    input.value = ""
    setPending(true)
    try {
      enter(await request<Session>("session", undefined, { password }))
    } catch (e) {
      setError(message(e))
      setPending(false)
    }
  }
  return (
    <main className="welcome">
      <section>
        <Brand />
        <LanguageMenu />
        <Art />
        <h1>{tr("Open your library")}</h1>
        <p>{tr("Sign in to search documents on this computer.")}</p>
        <form onSubmit={signIn}>
          <label htmlFor="key">{tr("Local access key")}</label>
          <div className="key">
            <KeyRound />
            <input
              type="password"
              id="key"
              name="key"
              placeholder={tr("Enter your access key")}
              autoComplete="off"
              required
              maxLength={128}
            />
          </div>
          {error && <p role="alert">{statusText(error)}</p>}
          <button className="primary" disabled={pending}>
            {pending ? tr("Signing in…") : tr("Sign in")}
            <ArrowRight />
          </button>
        </form>
        <small>
          <LockKeyhole />
          {tr("Local access only")}
        </small>
      </section>
    </main>
  )
}

type SearchProps = { corpus: Corpus; token: string; expire: () => void }
const FTS = "fts-en-or-v1"
const BM25 = "bm25-en-v1"

function SearchDesk(props: SearchProps) {
  const [vectors, setVectors] = useState(false)
  const [compare, setCompare] = useState(false)
  if (props.corpus.kind !== "knowledge_base") return <Workspace {...props} />
  return (
    <div className="desk-search">
      <div className="search-modes" role="group" aria-label={tr("Search mode")}>
        <button
          aria-pressed={!vectors && !compare}
          onClick={() => {
            setCompare(false)
            setVectors(false)
          }}
        >
          <Search />
          {tr("Keyword search")}
        </button>
        <button
          aria-pressed={vectors && !compare}
          onClick={() => {
            setCompare(false)
            setVectors(true)
          }}
        >
          <Layers />
          {tr("Vector & answers")}
        </button>
        <button aria-pressed={compare} onClick={() => setCompare(true)}>
          {tr("Compare")}
        </button>
      </div>
      {compare ? (
        <Compare {...props} />
      ) : vectors ? (
        <PassageSearch {...props} />
      ) : (
        <Workspace {...props} />
      )}
    </div>
  )
}

function Workspace({ corpus, token, expire }: SearchProps) {
  const box = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState("")
  const [profile, setProfile] = useState<Profile>(FTS)
  const [bm25Ready, setBm25Ready] = useState<boolean>()
  useEffect(() => {
    let active = true
    void request<Profile[]>("corpora/" + corpus.id + "/profiles", token)
      .then((profiles) => {
        if (active) setBm25Ready(profiles.includes(BM25))
      })
      .catch((e) => {
        if (!active) return
        setBm25Ready(false)
        failed(e)
      })
    return () => {
      active = false
    }
  }, [corpus.id, token])
  const [limit, setLimit] = useState(10)
  const [language, setLanguage] = useState("")
  const [page, setPage] = useState<Page>()
  const [history, setHistory] = useState<(string | null)[]>([null])
  const [details, setDetails] = useState<Detail>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const examples =
    corpus.name === "BEIR SciFact"
      ? ["Protein", "Cancer", "Metabolism"]
      : ["Project", "Documentation", "Database"]
  const reset = () => {
    setPage(undefined)
    setDetails(undefined)
    setError("")
    setHistory([null])
  }
  function failed(e: unknown) {
    if (e instanceof Failure && e.status === 401) expire()
    if (e instanceof Failure && e.status === 403) setBm25Ready(false)
    reset()
    setError(message(e))
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.key === "/" &&
        !details &&
        !document.querySelector("dialog[open]") &&
        e.target !== box.current
      ) {
        e.preventDefault()
        box.current?.focus()
      }
    }
    window.addEventListener("keydown", key)
    return () => window.removeEventListener("keydown", key)
  }, [details])
  async function run(text = query, cursors: (string | null)[] = [null]) {
    if (!text.trim() || busy || !corpus.searchable || (profile === BM25 && !bm25Ready)) return
    setQuery(text)
    setBusy(true)
    setError("")
    setPage(undefined)
    const start = performance.now()
    try {
      const results = await request<Page>("search", token, {
        corpus: corpus.id,
        profile,
        query: text,
        top_k: limit,
        language: language || null,
        cursor: cursors.at(-1),
      })
      if (results.profile !== profile) throw new Failure(422)
      setPage(results)
      setHistory(cursors)
      setElapsed(Math.round(performance.now() - start))
      window.scrollTo(0, 0)
    } catch (e) {
      failed(e)
    } finally {
      setBusy(false)
    }
  }
  async function open(hit: Hit) {
    setBusy(true)
    try {
      const doc = await request<Detail>(
        "documents/" + hit.document_id + "?corpus=" + corpus.id,
        token,
      )
      if (doc.document_id !== hit.document_id || doc.version_id !== hit.version_id)
        throw new Failure(422)
      setDetails({ ...doc, literal: hit.literal })
    } catch (e) {
      failed(e)
    } finally {
      setBusy(false)
    }
  }
  const offset = (history.length - 1) * limit
  return (
    <section className={"workspace" + (page ? " compact" : "")} aria-busy={busy}>
      <div className="heading">
        <div>
          <span className="label">
            <Database />
            {corpus.kind === "benchmark" ? tr("Benchmark corpus") : tr("Knowledge base")}
          </span>
          <h1>{corpus.name}</h1>
          <p>
            {number(corpus.documents)} {tr("documents")} <span>·</span>{" "}
            {profile === FTS ? tr("PostgreSQL full-text search") : tr("BM25 keyword ranking")}
          </p>
        </div>
        {!page && <Art />}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void run()
        }}
      >
        <div className="query">
          <Search />
          <input
            ref={box}
            type="search"
            placeholder={tr("Search this corpus…")}
            aria-label={tr("Search this corpus")}
            value={query}
            maxLength={2048}
            disabled={busy || !corpus.searchable}
            onChange={(e) => {
              setQuery(e.target.value)
              reset()
            }}
          />
          <kbd>/</kbd>
          <button
            className="primary"
            disabled={
              busy || !corpus.searchable || !query.trim() || (profile === BM25 && !bm25Ready)
            }
          >
            {tr("Search")}
            <ArrowRight />
          </button>
        </div>
        <div className="options">
          <SlidersHorizontal />
          <label>
            {tr("Method")}
            <select
              aria-label={tr("Method")}
              value={profile}
              disabled={busy || !corpus.searchable}
              onChange={(e) => {
                setProfile(e.target.value === BM25 ? BM25 : FTS)
                reset()
              }}
            >
              <option value={FTS}>{tr("Full text")}</option>
              <option value={BM25} disabled={!bm25Ready}>
                {bm25Ready
                  ? "BM25"
                  : bm25Ready === undefined
                    ? tr("BM25 · checking")
                    : tr("BM25 · unavailable")}
              </option>
            </select>
          </label>
          <label>
            {tr("Language")}
            <select
              value={language}
              onChange={(e) => {
                setLanguage(e.target.value)
                reset()
              }}
              disabled={busy}
            >
              <option value="">{tr("All languages")}</option>
              <option value="en">{tr("English (en)")}</option>
            </select>
          </label>
          <label>
            {tr("Per page")}
            <select
              value={limit}
              onChange={(e) => {
                setLimit(+e.target.value)
                reset()
              }}
              disabled={busy}
            >
              {[5, 10, 20, 50].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
        </div>
      </form>
      {error && (
        <p role="alert">
          <CircleAlert />
          {statusText(error)}
        </p>
      )}
      {busy && <p role="status">{tr("Loading…")}</p>}
      {!page && !busy && (
        <>
          {corpus.kind === "benchmark" && corpus.searchable && (
            <div className="examples">
              <span>{tr("Try a search")}</span>
              {examples.map((q) => (
                <button key={q} onClick={() => run(q)}>
                  {q}
                  <ArrowUpRight />
                </button>
              ))}
            </div>
          )}
          <section className="coverage">
            <div className="row">
              <h2>
                <Layers />
                {profile === FTS ? tr("Full-text index") : tr("BM25 index")}
              </h2>
              <span
                className={
                  (profile === FTS ? corpus.state : corpus.bm_state) === "ready" ? "ready" : "label"
                }
              >
                {(profile === FTS ? corpus.state : corpus.bm_state) === "ready" ? (
                  <CheckCircle2 />
                ) : (
                  <CircleAlert />
                )}
                {statusText(
                  profile === FTS
                    ? corpus.state
                    : bm25Ready
                      ? corpus.bm_state
                      : tr("Refresh needed"),
                )}
              </span>
            </div>
            <div className="stats">
              <div>
                {tr("Indexed documents")}
                <b>
                  {number(profile === FTS ? corpus.covered : corpus.documents)}{" "}
                  <small>
                    {tr("of")} {number(corpus.documents)}
                  </small>
                </b>
              </div>
              <div>
                {tr("Coverage")}
                <b>
                  {corpus.documents
                    ? (
                        (100 * (profile === FTS ? corpus.covered : corpus.documents)) /
                        corpus.documents
                      ).toLocaleString(document.documentElement.lang, {
                        maximumFractionDigits: 2,
                      }) + "%"
                    : "—"}
                </b>
              </div>
              <div>
                {profile === FTS ? (
                  <>
                    {tr("Index epoch")}
                    <b>{corpus.epoch}</b>
                  </>
                ) : (
                  <>
                    {tr("Index epoch")}
                    <b>{corpus.bm_epoch}</b>
                  </>
                )}
              </div>
            </div>
            {corpus.kind === "knowledge_base" && (
              <p className="method-summary">
                FTS · {statusText(corpus.state)} &nbsp; BM25 · {statusText(corpus.bm_state)}
              </p>
            )}
            {!corpus.searchable && (
              <p>
                {!corpus.documents
                  ? tr("Empty knowledge base. Import files to begin.")
                  : tr("Publish FTS to search current files.")}
              </p>
            )}
            {corpus.searchable && !corpus.fresh && (
              <p>{tr("Publish a fresh FTS snapshot before building BM25.")}</p>
            )}
          </section>
        </>
      )}
      {page && (
        <section className="results" aria-live="polite">
          <div className="row">
            <h2>
              {page.profile === FTS ? tr("Full-text") : "BM25"} {tr("results")}
            </h2>
            <small>
              {tr("Page")} {history.length} · {elapsed} {tr("ms")}
            </small>
          </div>
          {!page.hits.length && (
            <div className="empty">
              <Search />
              <h2>{tr("No matches")}</h2>
              <p>{tr("Try different terms or include all languages.")}</p>
            </div>
          )}
          {page.hits.map((h, i) => (
            <button className="hit" key={h.document_id} disabled={busy} onClick={() => open(h)}>
              <span className="rank">{String(offset + i + 1).padStart(2, "0")}</span>
              <span className="hitText">
                <strong>{title(h)}</strong>
                <span>
                  <Highlight
                    text={h.excerpt}
                    range={
                      h.literal && {
                        start: h.literal.offset,
                        end: h.literal.offset + h.literal.end - h.literal.start,
                      }
                    }
                  />
                </span>
                <small>
                  <FileText />
                  {h.source_locator || tr("Source unavailable")}
                  {h.literal?.page
                    ? " · Page " + h.literal.page
                    : h.title_literal
                      ? " " + tr("· Literal in title")
                      : h.literal
                        ? " " + tr("· Literal in text")
                        : ""}
                </small>
              </span>
              <span
                className="score"
                title={tr("Compare scores only within this search and method.")}
              >
                {tr("Score")} {h.score.toPrecision(4)}
              </span>
            </button>
          ))}
          {!!page.hits.length && (
            <div className="row pages">
              <button
                disabled={history.length === 1 || busy}
                onClick={() => run(query, history.slice(0, -1))}
              >
                <ArrowLeft />
                {tr("Previous")}
              </button>
              {tr("Page")} {history.length}
              <button
                disabled={!page.cursor || busy}
                onClick={() => run(query, [...history, page.cursor])}
              >
                {tr("Next")}
                <ArrowRight />
              </button>
            </div>
          )}
        </section>
      )}
      {details && (
        <Reader
          doc={details}
          token={token}
          failed={failed}
          corpus={corpus.id}
          close={() => setDetails(undefined)}
        />
      )}
    </section>
  )
}

function Library({ session, expire }: { session: Session; expire: () => void }) {
  const [items, setItems] = useState<Corpus[]>([])
  const [managing, setManaging] = useState(false)
  const sequence = useRef(0)
  const [current, setCurrent] = useState<Corpus>()
  const [error, setError] = useState("")
  const [loading, setLoading] = useState(false)
  const token = session.token
  async function load(selected?: string) {
    const ticket = ++sequence.current
    setManaging(false)
    setLoading(true)
    setError("")
    setCurrent(undefined)
    setItems([])
    try {
      const next = await request<Corpus[]>("corpora", token)
      if (ticket !== sequence.current) return
      setItems(next)
      const active = selected ? next.find((c) => c.id === selected) : next[0]
      if (active) setCurrent(active)
      else
        setError(
          session.challenge
            ? tr("No readable corpus. Use Manage files to create a knowledge base or check access.")
            : tr("No readable corpus available. Check access and refresh."),
        )
    } catch (e) {
      if (ticket !== sequence.current) return
      if (e instanceof Failure && e.status === 401) expire()
      setError(message(e))
    } finally {
      if (ticket === sequence.current) setLoading(false)
    }
  }
  useEffect(() => {
    void load()
  }, [])
  async function signOut() {
    expire()
    await request("session", token, undefined, "DELETE").catch(() => {})
  }
  return (
    <div className="shell">
      <aside>
        <Brand />
        <LanguageMenu />
        <nav aria-label={tr("Corpora")}>
          <h2>{tr("Corpora")}</h2>
          {items.map((c) => (
            <button key={c.id} aria-pressed={current?.id === c.id} onClick={() => load(c.id)}>
              <span className="icon">
                {c.kind === "knowledge_base" ? (
                  <Folder />
                ) : c.name === "BEIR SciFact" ? (
                  <FlaskConical />
                ) : (
                  <BookOpen />
                )}
              </span>
              <span>
                {c.name}
                <small>
                  {number(c.documents)} {tr("documents")}
                </small>
              </span>
            </button>
          ))}
        </nav>
        <footer>
          <span className="icon">
            <LockKeyhole />
          </span>
          <span>
            {tr("Local reader")}
            <small>{tr("Private session")}</small>
          </span>
          <button aria-label={tr("Sign out")} title={tr("Sign out")} onClick={signOut}>
            <LogOut />
          </button>
        </footer>
      </aside>
      <main>
        <header>
          <div>
            <LibraryBig />
            {tr("Library")}
            <ChevronRight /> <b>{tr("Search")}</b>
          </div>
          {session.challenge && (
            <Manage
              disabled={loading}
              onOpen={() => setManaging(true)}
              session={session}
              items={items}
              current={current}
              expire={expire}
              refresh={load}
            />
          )}
          <button
            title={tr("Refresh library")}
            disabled={loading}
            onClick={() => load(current?.id)}
          >
            <RefreshCw />
            {tr("Refresh")}
          </button>
        </header>
        {current && !managing && (
          <SearchDesk key={current.id} corpus={current} token={token} expire={expire} />
        )}
        {loading && (
          <p className="notice" role="status">
            {tr("Loading library…")}
          </p>
        )}
        {error && (
          <p className="notice" role="alert">
            {statusText(error)}
          </p>
        )}
      </main>
    </div>
  )
}

function App() {
  const locale = useLanguage()
  useEffect(() => {
    document.documentElement.lang = locale
  }, [locale])
  const [session, setSession] = useState<Session>()
  useEffect(() => {
    if (!session) return
    const timer = window.setTimeout(() => setSession(undefined), session.expires_in * 1000)
    return () => window.clearTimeout(timer)
  }, [session])
  return session ? (
    <Library session={session} expire={() => setSession(undefined)} />
  ) : (
    <Login enter={setSession} />
  )
}

createRoot(document.getElementById("root")!).render(<App />)
