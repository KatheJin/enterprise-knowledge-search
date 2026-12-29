import { useEffect, useMemo, useRef, useState } from "react"
import { ArrowLeft, ArrowRight, Download, FileText, X } from "lucide-react"
import { download, request, Failure, type Detail } from "./api"

type Range = { start: number; end: number }
export function Highlight({ text, range }: { text: string; range?: Range }) {
  if (!range) return <>{text}</>
  const chars = Array.from(text)
  if (range.start < 0 || range.end > chars.length || range.start >= range.end) return <>{text}</>
  return (
    <>
      {chars.slice(0, range.start).join("")}
      <mark>{chars.slice(range.start, range.end).join("")}</mark>
      {chars.slice(range.end).join("")}
    </>
  )
}

type Props = {
  doc: Detail
  corpus: string
  token: string
  close: () => void
  failed: (e: unknown) => void
  navigation?: { index:number; count:number; move:(i:number)=>void; pending:boolean }
}
export function Reader({ doc, corpus, token, close, failed, navigation }: Props) {
  const modal = useRef<HTMLDialogElement>(null)
  const controller = useRef(new AbortController())
  const pages = doc.file?.format === "pdf" ? doc.file.positions : undefined
  const chars = useMemo(() => Array.from(doc.body), [doc.body])
  const initial = doc.literal
  const index =
    initial && pages
      ? pages.findIndex(
          (p) => p.number === initial.page && p.start <= initial.start && initial.end <= p.end,
        )
      : -1
  const [page, setPage] = useState(Math.max(index, 0))
  const [match, setMatch] = useState<Range | undefined>(pages && index < 0 ? undefined : initial)
  const [term, setTerm] = useState("")
  const [busy, setBusy] = useState(false)
  const [empty, setEmpty] = useState(false)
  const span = pages?.[page]
  const offset = span?.start ?? 0
  const content = span ? chars.slice(offset, span.end).join("") : doc.body
  const range = match && { start: match.start - offset, end: match.end - offset }
  useEffect(() => {
    const active = controller.current
    const target = document.activeElement
    modal.current?.showModal()
    return () => {
      active.abort()
      if (target instanceof HTMLElement) target.focus()
    }
  }, [])
  useEffect(() => {
    const article = modal.current?.querySelector("article")
    const mark = article?.querySelector("mark")
    if (mark) mark.scrollIntoView({ block: "center" })
    else if (article) article.scrollTop = 0
  }, [page, match])
  async function verified(fn: () => void) {
    if (busy) return
    setBusy(true)
    try {
      const reply = await request<{ current: boolean }>(
        "documents/" + doc.document_id + "/check",
        token,
        { corpus, version: doc.version_id },
      )
      if (!reply.current) throw new Failure(403)
      if (!controller.current.signal.aborted) fn()
    } catch (e) {
      if (!controller.current.signal.aborted) failed(e)
    } finally {
      setBusy(false)
    }
  }
  function go(i: number) {
    void verified(() => {
      setPage(i)
      setMatch(undefined)
      setEmpty(false)
    })
  }
  function find(back = false) {
    if (!term.trim()) return
    void verified(() => {
      // Only literal text, with offsets converted back to Unicode code points.
      const expression = new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "giu")
      const regions = pages ?? [{ start: 0, end: chars.length }]
      for (let n = 0; n <= regions.length; n++) {
        const i = (page + regions.length + (back ? -n : n)) % regions.length
        const region = regions[i]
        const from = n === 0 && !back && match ? match.end : region.start
        const to = n === 0 && back && match ? match.start : region.end
        const value = chars.slice(from, to).join("")
        expression.lastIndex = 0
        let found = expression.exec(value)
        if (back && found) {
          for (let f = expression.exec(value); f; f = expression.exec(value)) found = f
        }
        if (found) {
          const start = from + Array.from(value.slice(0, found.index)).length
          setPage(i)
          setMatch({ start, end: start + Array.from(found[0]).length })
          setEmpty(false)
          return
        }
      }
      setMatch(undefined)
      setEmpty(true)
    })
  }
  return (
    <dialog ref={modal} className="reader" aria-labelledby="doc-heading" onCancel={close}>
      <div className="row">
        <button onClick={close}>
          <ArrowLeft />
          Back to results
        </button>
        <button aria-label="Close document" onClick={close}>
          <X />
        </button>
      </div>
      <h2 id="doc-heading">{doc.title?.trim() || "Untitled document"}</h2>
      {navigation && <div className="row">
        <button disabled={busy||navigation.pending||navigation.index===0} onClick={()=>navigation.move(navigation.index-1)}>Previous citation</button>
        <small>{navigation.index+1} / {navigation.count}</small>
        <button disabled={busy||navigation.pending||navigation.index===navigation.count-1} onClick={()=>navigation.move(navigation.index+1)}>Next citation</button>
      </div>}
      <small>
        <FileText />
        {doc.source_locator || "Unavailable"} · {doc.language || "Unknown language"}
      </small>
      {doc.file && (
        <div className="file-bar">
          <span>
            {doc.file.format.toUpperCase()} · {doc.file.positions.length} source{" "}
            {doc.file.positions.length === 1 ? "position" : "positions"}
          </span>
          <button
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              try {
                await download(doc, corpus, token, controller.current.signal)
              } catch (e) {
                if (!controller.current.signal.aborted) failed(e)
              } finally {
                setBusy(false)
              }
            }}
          >
            <Download /> Download original
          </button>
        </div>
      )}
      <form
        className="filter find"
        onSubmit={(e) => {
          e.preventDefault()
          find()
        }}
      >
        <input
          aria-label="Find literal text"
          placeholder="Find literal text…"
          value={term}
          maxLength={200}
          disabled={busy}
          onChange={(e) => {
            setTerm(e.target.value)
            setEmpty(false)
            setMatch(undefined)
          }}
        />
        <button
          type="button"
          aria-label="Previous match"
          disabled={busy || !term.trim()}
          onClick={() => find(true)}
        >
          <ArrowLeft />
        </button>
        <button disabled={busy || !term.trim()}>
          Find next <ArrowRight />
        </button>
      </form>
      {empty && <p role="status">No literal match in this document.</p>}
      {pages && span && (
        <div className="pagination">
          <button
            aria-label="Previous PDF page"
            disabled={busy || !page}
            onClick={() => go(page - 1)}
          >
            <ArrowLeft />
          </button>
          <label>
            Page{" "}
            <select
              aria-label="PDF page"
              value={page}
              disabled={busy}
              onChange={(e) => go(Number(e.target.value))}
            >
              {pages.map((p, i) => (
                <option key={i} value={i}>
                  {p.number}
                </option>
              ))}
            </select>{" "}
            of {pages.length}
          </label>
          <button
            aria-label="Next PDF page"
            disabled={busy || page === pages.length - 1}
            onClick={() => go(page + 1)}
          >
            <ArrowRight />
          </button>
        </div>
      )}
      <article tabIndex={0} key={page}>
        <Highlight text={content || "No text on this page."} range={range} />
      </article>
    </dialog>
  )
}
