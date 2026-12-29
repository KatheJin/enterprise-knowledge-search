import { tr, statusText } from "./locale"
import { useEffect, useRef, useState } from "react"
import { CheckCircle2, FileUp, Layers, RefreshCw, Trash2 } from "lucide-react"
import { Failure, request, type Corpus, type Session } from "./api"
import { SavedPanel, type IndexCommand } from "./SavedPanel"
import { History, type Restoration } from "./History"

type Version = { version_id: string; revision: number }
type Item = Version & {
  guard: string
  document_id: string
  name: string
  fts: boolean
  bm25: boolean
  at_root: boolean
}
type List = { items: Item[]; cursor: string | null }
type Row = { file: File; before: Version | null; guard: string; result?: Result }
export type Result = {
  status: string
  corpus?: string
  revision?: number
  error?: string
  documents?: number
  epoch?: number
}
export type Action =
  | IndexCommand
  | Restoration
  | { action: "create"; name: string }
  | { action: "unlock" }
  | { action: "upload"; name: string; data: string; expected: string | null; guard: string }
  | { action: "remove"; document: string; expected: string; confirm: "unlink"; guard: string }
  | { action: "publish" }
  | { action: "publish_bm25"; fts_epoch: number; bm_epoch: number }
export type FileProps = {
  id: string
  session: Session
  busy: string
  run: (label: string, action: () => Promise<void>) => Promise<void>
  send: (action: Action) => Promise<Result>
  close: () => void
}
const endpoint = (id: string) => "corpora/" + id
async function encode(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let raw = ""
  for (let at = 0; at < bytes.length; at += 8192)
    raw += String.fromCharCode(...bytes.subarray(at, at + 8192))
  return btoa(raw)
}
function outcome(row: Row) {
  const r = row.result
  if (!r) return row.before ? tr("Update v") + row.before.revision : tr("Queued")
  if (r.status === "failed")
    return r.error === "stale_version"
      ? tr("Version changed · reselect")
      : r.error === "ocr_unavailable"
        ? tr("No text · OCR unavailable")
        : tr("Failed")
  if (r.status === "unknown") return tr("Unknown · check files")
  const kind =
    r.status === "restored"
      ? tr("Reattached")
      : r.status === "unchanged"
        ? tr("Unchanged")
        : row.before
          ? tr("Updated")
          : tr("Imported")
  return kind + " · v" + r.revision
}

type Operation = "FTS" | "BM25"
export function Files({ id, session, busy, run, send, close }: FileProps) {
  const [info, setInfo] = useState<Corpus>()
  const [last, setLast] = useState<Partial<Record<Operation, string>>>({})
  const [phase, setPhase] = useState("")
  const [rows, setRows] = useState<Row[]>([])
  const [notice, setNotice] = useState("")
  const [list, setList] = useState<List>()
  const [filter, setFilter] = useState("")
  const [pages, setPages] = useState<(string | null)[]>([null])
  const [confirm, setConfirm] = useState<Item>()
  const [history, setHistory] = useState<Item>()
  const historyTrigger = useRef<HTMLButtonElement>(null)
  const [warning, setWarning] = useState("")
  const cancelled = useRef(false)
  const alive = useRef(true)
  const statusPath = endpoint(id) + "/index-status"
  const check = () => {
    if (!alive.current) throw new Error("closed")
  }
  async function refresh(history: (string | null)[] = [null], name = filter) {
    setInfo(undefined)
    setHistory(undefined)
    setList(undefined)
    setConfirm(undefined)
    const status = await request<Corpus>(statusPath, session.token)
    check()
    if (status.id !== id || status.kind !== "knowledge_base") throw new Failure(403)
    setInfo(status)
    const page = await request<List>(endpoint(id) + "/files", session.token, {
      name,
      limit: 8,
      cursor: history.at(-1),
    })
    check()
    setPages(history)
    setList(page)
    return status
  }
  useEffect(() => {
    alive.current = true
    void run(tr("Checking files"), async () => {
      await refresh()
    })
    return () => {
      alive.current = false
      cancelled.current = true
    }
  }, [])
  async function choose(files: File[]) {
    setWarning("")
    setRows([])
    setNotice("")
    if (!files.length) return
    if (
      files.length > 32 ||
      files.reduce((n, f) => n + f.size, 0) > 32 * 1024 ** 2 ||
      files.some(
        (f) => !f.size || f.size > 4 * 1024 ** 2 || !f.name || Array.from(f.name).length > 160,
      )
    ) {
      setWarning(
        tr(
          "Choose up to 32 nonempty files, 4 MiB each and 32 MiB total. Names may contain up to 160 characters.",
        ),
      )
      return
    }
    try {
      const review = await request<{ guard: string; items: (Version | null)[] }>(
        endpoint(id) + "/review",
        session.token,
        {
          names: files.map((f) => f.name),
        },
      )
      check()
      if (!review.guard || review.items.length !== files.length) throw new Failure(500)
      setRows(files.map((file, i) => ({ file, before: review.items[i], guard: review.guard })))
    } catch (e) {
      if (e instanceof Failure && e.status === 422)
        setWarning(
          tr(
            "Choose distinct, valid filenames. Case and Unicode equivalents can refer to the same file.",
          ),
        )
      else throw e
    }
  }
  const pending = rows.filter((r) => !r.result)
  const bad = rows.filter((r) => r.result?.status === "failed")
  const unknown = rows.filter((r) => r.result?.status === "unknown")
  const accepted = rows.length - pending.length - bad.length - unknown.length
  async function upload(batch: Row[]) {
    cancelled.current = false
    setNotice("")
    setWarning("")
    let next = rows
    try {
      for (const row of batch) {
        if (cancelled.current) break
        check()
        setPhase(tr("Importing") + " " + row.file.name)
        const data = await encode(row.file)
        if (cancelled.current) break
        check()
        let result: Result = { status: "unknown" }
        try {
          const reply = await send({
            action: "upload",
            name: row.file.name,
            data,
            expected: row.before?.version_id ?? null,
            guard: row.guard,
          })
          if (
            reply.status !== "failed" &&
            (!["saved", "unchanged", "restored"].includes(reply.status) || !reply.revision)
          )
            throw new Failure(500)
          result = reply
        } finally {
          next = next.map((r) => (r === row ? { ...r, result } : r))
          setRows(next)
        }
      }
      if (cancelled.current)
        setNotice(
          tr(
            "Stopped the queue. Any file already sent may have committed. Review the results below.",
          ),
        )
    } finally {
      setPhase("")
      if (alive.current) await refresh()
    }
  }
  async function publish(method: Operation, reviewed = info) {
    check()
    setPhase(tr("Building and publishing") + " " + method)
    const record = (value: string) => setLast((prev) => ({ ...prev, [method]: value }))
    record(tr("In progress"))
    let result: Result
    let status: Corpus | undefined
    try {
      if (!reviewed || reviewed.id !== id) throw new Failure(409)
      result = await send(
        method === "FTS"
          ? { action: "publish" }
          : {
              action: "publish_bm25",
              fts_epoch: reviewed.epoch,
              bm_epoch: reviewed.bm_epoch,
            },
      )
      if (result.status === "failed") {
        record(tr("Build rejected"))
        return
      }
      if (result.status !== "published" || !result.epoch || !result.documents)
        throw new Failure(500)
      record("Published · " + result.documents + " indexed · epoch " + result.epoch)
    } catch (e) {
      record(tr("Outcome unknown · refresh before retrying"))
      throw e
    } finally {
      setPhase("")
      if (alive.current) status = await refresh()
    }
    if (method === "FTS" && status) {
      check()
      if (
        status.id === id &&
        status.epoch === result.epoch &&
        status.bm_epoch === reviewed?.bm_epoch &&
        status.can_build_bm25
      )
        return status
    }
  }
  async function both() {
    setLast({ BM25: tr("Waiting for FTS") })
    let ready: Corpus | undefined
    try {
      ready = await publish("FTS")
    } finally {
      if (!ready)
        setLast((prev) => ({ ...prev, BM25: tr("Skipped · verify the current FTS snapshot") }))
    }
    if (ready) await publish("BM25", ready)
  }
  async function remove(item: Item) {
    setNotice("")
    setConfirm(undefined)
    try {
      const result = await send({
        action: "remove",
        document: item.document_id,
        expected: item.version_id,
        guard: item.guard,
        confirm: "unlink",
      })
      if (result.status !== "removed") throw new Failure(500)
      setNotice(tr("Link removed. Originals and history were retained."))
      setRows([])
    } catch (e) {
      setNotice(tr("Removal not confirmed. Check the latest file list before trying again."))
      throw e
    } finally {
      if (alive.current) await refresh()
    }
  }
  const advice = !info
    ? tr("Refresh to check availability.")
    : !info.documents
      ? tr("Empty library. Import a file before publishing.")
      : !info.fresh
        ? tr("Publish FTS to capture all current versions before building BM25.")
        : !info.can_build_bm25
          ? tr("This snapshot exceeds the BM25 document budget.")
          : info.bm_state !== "ready"
            ? tr("FTS is ready. Publish BM25 to enable the second search method.")
            : tr("Both methods are available. Return to search to compare results.")
  const published = Object.values(last).some((s) => s.startsWith("Published"))
  return (
    <>
      <div className="desk-status">
        {(["FTS", "BM25"] as const).map((method) => {
          const full = method === "FTS"
          const state = !info
            ? tr("Refresh needed")
            : !info.documents
              ? tr("Empty")
              : full
                ? info.state
                : info.bm_state
          return (
            <section key={method}>
              <div>
                <b>{method}</b>
                <strong className={state === "ready" ? "good" : ""}>{statusText(state)}</strong>
              </div>
              <small>
                {!info
                  ? tr("Checking availability")
                  : full
                    ? info.covered +
                      " " +
                      tr("of") +
                      " " +
                      info.documents +
                      " " +
                      tr("searchable · epoch") +
                      " " +
                      info.epoch
                    : tr("Independent index · epoch") + " " + info.bm_epoch}
              </small>
              {last[method] && (
                <p>
                  {tr("Last action ·")}{" "}
                  {statusText(last[method]!)
                    .replace("Published ·", tr("Published ·"))
                    .replace("indexed · epoch", tr("indexed · epoch"))}
                </p>
              )}
              <button
                disabled={!!busy || !info?.documents || (!full && !info.can_build_bm25)}
                onClick={() =>
                  run(tr("Publishing"), async () => {
                    await publish(method)
                  })
                }
              >
                <Layers />
                {tr("Publish")} {method}
              </button>
            </section>
          )
        })}
      </div>
      <p>{advice}</p>
      <div className="desk-actions">
        <button
          className="primary"
          disabled={!!busy || !info?.documents}
          onClick={() => run(tr("Publishing"), both)}
        >
          {tr("Publish FTS then BM25")}
        </button>
        <button disabled={!!busy} onClick={close}>
          {published ? tr("Search knowledge base") : tr("Back to library")}
        </button>
      </div>
      {busy && (
        <p role="status" className="working">
          {phase || statusText(busy)}…
        </p>
      )}
      {notice && <p role="status">{statusText(notice)}</p>}
      {warning && <p role="alert">{statusText(warning)}</p>}
      {info && (
        <SavedPanel
          id={id}
          library={info.name}
          session={session}
          revision={info.epoch + "/" + info.bm_epoch}
          busy={busy}
          run={run}
          send={send}
        />
      )}
      <h3>{tr("Import files")}</h3>
      <div className="picker">
        <input
          type="file"
          multiple
          disabled={!!busy}
          aria-label={tr("Choose files")}
          accept=".txt,.md,.markdown,.html,.htm,.docx,.pdf,.csv,.xlsx"
          onChange={(e) => {
            const files = Array.from(e.target.files ?? [])
            e.target.value = ""
            void run(tr("Checking current versions"), () => choose(files))
          }}
        />
        <FileUp />
        <b>{tr("Choose files")}</b>
        <small>{tr("PDF, DOCX, Markdown, HTML, TXT, CSV or XLSX")}</small>
        <small>{tr("32 files · 4 MiB each · 32 MiB total")}</small>
      </div>
      <p>
        {tr("Matching names update root files. Files from subfolders keep their own identity.")}
      </p>
      {!!rows.length && (
        <>
          <div className="desk-actions">
            <b>
              {rows.length} {tr("selected ·")} {rows.length - pending.length} {tr("processed")}
            </b>
            {statusText(busy) === tr("Importing") ? (
              <button
                onClick={() => {
                  cancelled.current = true
                  setNotice(tr("Stopping after the current request…"))
                }}
              >
                {tr("Cancel queue")}
              </button>
            ) : (
              !!pending.length && (
                <button
                  className="primary"
                  disabled={!!busy}
                  onClick={() => run(tr("Importing"), () => upload(pending))}
                >
                  {tr("Import")} {pending.length} {pending.length === 1 ? tr("file") : tr("files")}
                </button>
              )
            )}
          </div>
          <ul aria-label={tr("Import results")}>
            {[...rows]
              .sort((a, b) => Number(bad.includes(b)) - Number(bad.includes(a)))
              .map((r) => (
                <li key={r.file.name}>
                  <span>{r.file.name}</span>
                  <b
                    className={
                      bad.includes(r) || unknown.includes(r) ? "bad" : r.result ? "good" : ""
                    }
                  >
                    {r.result && !bad.includes(r) && !unknown.includes(r) && <CheckCircle2 />}
                    {outcome(r)}
                  </b>
                  {bad.includes(r) && r.result?.error !== "stale_version" && (
                    <button
                      disabled={!!busy}
                      aria-label={tr("Retry {name}", { name: r.file.name })}
                      onClick={() => run(tr("Importing"), () => upload([r]))}
                    >
                      {tr("Retry")}
                    </button>
                  )}
                </li>
              ))}
          </ul>
          <p role="status">
            {accepted} {tr("accepted ·")} {bad.length} {tr("failed")}
            {unknown.length > 0 && " · " + unknown.length + " unknown"}
          </p>
          {!!bad.length && (
            <p>
              {tr(
                "Retry uses the selected bytes. Choose the corrected file again after editing it or if its version changed.",
              )}
            </p>
          )}
          {!!unknown.length && (
            <p>
              {tr("Check the file list before selecting these files again. No automatic retry.")}
            </p>
          )}
        </>
      )}
      <h3>
        {tr("Current files")}
        {info ? " · " + info.documents : ""}
      </h3>
      <form
        className="filter"
        onSubmit={(e) => {
          e.preventDefault()
          void run(tr("Refreshing"), async () => {
            await refresh()
          })
        }}
      >
        <input
          aria-label={tr("Filter by filename")}
          placeholder={tr("Filter by filename")}
          maxLength={160}
          value={filter}
          disabled={!!busy}
          onChange={(e) => {
            setFilter(e.target.value)
            setList(undefined)
            setConfirm(undefined)
          }}
        />
        <button disabled={!!busy}>
          <RefreshCw />
          {tr("Refresh files")}
        </button>
      </form>
      {list && !list.items.length && (
        <p>{filter ? tr("No matching files.") : tr("No current files.")}</p>
      )}
      {history && list && (
        <History
          key={history.document_id}
          item={history}
          id={id}
          session={session}
          run={run}
          busy={busy}
          send={send}
          close={() => {
            setHistory(undefined)
            historyTrigger.current?.focus()
          }}
          updated={async (saved) => {
            setNotice(
              saved
                ? tr("File restored. Review each index and publish separately.")
                : tr("Restore rejected. Refresh the current version."),
            )
            await refresh()
          }}
        />
      )}
      {list && (
        <div className="inventory">
          {list.items.map((item) => (
            <div className="file-entry" key={item.document_id}>
              <div>
                <b>{item.name}</b> · v{item.revision}
                {!item.at_root && tr(" · Subfolder")}
                <small>
                  {item.fts ? tr("FTS covered") : tr("FTS pending")} ·{" "}
                  {item.bm25 ? tr("BM25 covered") : tr("BM25 unavailable")}
                </small>
                <button
                  disabled={!!busy}
                  aria-label={tr("History {name}", { name: item.name })}
                  onClick={(event) => {
                    historyTrigger.current = event.currentTarget
                    setHistory(item)
                    setConfirm(undefined)
                  }}
                >
                  {tr("History")}
                </button>
              </div>
              {confirm === item ? (
                <div className="confirm">
                  <p>
                    {tr("Remove only this link from")} {info?.name}
                    {tr("? The original and history stay stored.")}
                  </p>
                  <button disabled={!!busy} onClick={() => setConfirm(undefined)}>
                    {tr("Keep file")}
                  </button>
                  <button
                    className="bad"
                    disabled={!!busy}
                    onClick={() => run(tr("Removing"), () => remove(item))}
                  >
                    {tr("Confirm removal")}
                  </button>
                </div>
              ) : (
                <button
                  disabled={!!busy || !item.at_root}
                  aria-label={tr("Remove {name}", { name: item.name })}
                  onClick={() => setConfirm(item)}
                >
                  <Trash2 />
                  {tr("Remove")}
                </button>
              )}
            </div>
          ))}
          {list.items.some((item) => !item.at_root) && (
            <p>
              {tr(
                "Subfolder names may be ambiguous. Manage them using their original relative keys.",
              )}
            </p>
          )}
          {(list.cursor || pages.length > 1) && (
            <div className="pagination">
              <button
                disabled={!!busy || pages.length < 2}
                onClick={() =>
                  run(tr("Loading files"), async () => {
                    await refresh(pages.slice(0, -1))
                  })
                }
              >
                {tr("Previous files")}
              </button>
              {tr("Page")} {pages.length}
              <button
                disabled={!!busy || !list.cursor}
                onClick={() =>
                  run(tr("Loading files"), async () => {
                    await refresh([...pages, list.cursor])
                  })
                }
              >
                {tr("Next files")}
              </button>
            </div>
          )}
        </div>
      )}
    </>
  )
}
