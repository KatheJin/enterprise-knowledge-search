import { tr, statusText } from "./locale"
import { useEffect, useRef, useState } from "react"
import { Failure, request } from "./api"
import type { FileProps } from "./Files"

type Version = {
  version: string
  revision: number
  permit: string
  guard: string
  restore: boolean
  date: string
}
type Piece = {
  text: string
  length: number
  start: number
  pages: number[] | null
  revision: number
}
type Edits = { left: number[]; right: number[] }
type Timeline = {
  versions: Version[]
  left?: Piece
  right?: Piece
  added: number
  removed: number
  changes: Edits[]
}
export type Restoration = {
  action: "restore"
  document: string
  expected: string
  target: string
  confirm: string
  permit: string
  guard: string
}
type Item = { document_id: string; version_id: string; name: string }
type Props = Omit<FileProps, "close"> & {
  item: Item
  close: () => void
  updated: (saved: boolean) => Promise<void>
}

function Slice({
  piece,
  changes,
  side,
}: {
  piece: Piece
  changes: Edits[]
  side: "left" | "right"
}) {
  const text = Array.from(piece.text)
  const ranges = changes.map((c) => c[side]).filter(([i, j]) => i !== j)
  let pos = 0
  const segments = ranges.map(([i, j]) => {
    const start = pos
    pos = j
    return (
      <span key={i}>
        {text.slice(start, i).join("")}
        <mark>{text.slice(i, j).join("")}</mark>
      </span>
    )
  })
  return (
    <section>
      <b>
        v{piece.revision} · {piece.length} {tr("characters")}
      </b>
      {piece.pages?.length && (
        <small>
          {tr("Pages")} {piece.pages.join(", ")}
        </small>
      )}
      <pre>
        {segments}
        {text.slice(pos).join("")}
      </pre>
    </section>
  )
}

export function History({ id, session, item, busy, send, run, close, updated }: Props) {
  const [record, setRecord] = useState<Timeline>()
  const [pair, setPair] = useState(["", ""])
  const [warning, setWarning] = useState("")
  const [review, setReview] = useState<Restoration>()
  const action = useRef(new AbortController())
  const heading = useRef<HTMLHeadingElement>(null)
  const endpoint = "corpora/" + id + "/history"
  const base = { document: item.document_id, expected: item.version_id }
  async function read(start?: number) {
    setReview(undefined)
    setWarning("")
    const compare = start !== undefined
    const body = compare
      ? { ...base, start, left: pair[0], right: pair[1], permit: record?.versions[0].permit }
      : base
    setRecord(undefined)
    const signal = action.current.signal
    try {
      const r = await request<Timeline>(endpoint, session.token, body, undefined, signal)
      if (signal.aborted) return
      setRecord(r)
      if (!compare) setPair([r.versions[1]?.version ?? "", r.versions[0].version])
    } catch (e) {
      if (signal.aborted) return
      setWarning(tr("History unavailable. Check separate access and the current version."))
      if (e instanceof Failure && e.status === 401) throw e
    }
  }
  useEffect(() => {
    const controller = new AbortController()
    action.current = controller
    heading.current?.focus()
    void run(tr("Checking history"), () => read())
    return () => controller.abort()
  }, [])
  const target = record?.versions.find((v) => v.version === pair[0])
  const offset = record?.left?.start ?? 0
  return (
    <section className="history" aria-label={tr("File history")}>
      <div className="row">
        <h3 tabIndex={-1} ref={heading}>
          {tr("Version history ·")} {item.name}
        </h3>
        <button disabled={!!busy} onClick={close}>
          {tr("Close history")}
        </button>
      </div>
      {warning && <p role="alert">{statusText(warning)}</p>}
      {record && (
        <>
          <p>{tr("Up to 20 approved versions. Select the restore source on the left.")}</p>
          <div className="version-pair">
            {[tr("Source version"), tr("Compare with")].map((name, i) => (
              <label key={name}>
                {name}
                <select
                  disabled={!!busy}
                  value={pair[i]}
                  onChange={(e) => {
                    const next = pair.slice()
                    next[i] = e.target.value
                    setPair(next)
                    setReview(undefined)
                    setRecord({ ...record, left: undefined, right: undefined })
                  }}
                >
                  {!pair[i] && <option value="">{tr("Choose version")}</option>}
                  {record.versions.map((v) => (
                    <option value={v.version} key={v.version}>
                      v{v.revision} ·{" "}
                      {new Date(v.date).toLocaleDateString(document.documentElement.lang)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          <button
            disabled={!!busy || !pair[0] || pair[0] === pair[1]}
            onClick={() => run(tr("Comparing versions"), () => read(0))}
          >
            {tr("Compare versions")}
          </button>
          {record.left && record.right && (
            <>
              <p>
                {tr("Window")} {offset + 1}–
                {Math.min(offset + 1200, Math.max(record.left.length, record.right.length))} · +
                {record.added} / −{record.removed}
              </p>
              <div className="version-pair">
                <Slice piece={record.left} changes={record.changes} side="left" />
                <Slice piece={record.right} changes={record.changes} side="right" />
              </div>
              <div className="saved-actions">
                <button
                  disabled={!!busy || offset === 0}
                  onClick={() => run(tr("Comparing versions"), () => read(offset - 1200))}
                >
                  {tr("Previous segment")}
                </button>
                <button
                  disabled={
                    !!busy || offset + 1200 >= Math.max(record.left.length, record.right.length)
                  }
                  onClick={() => run(tr("Comparing versions"), () => read(offset + 1200))}
                >
                  {tr("Next segment")}
                </button>
                {target?.restore && pair[1] === item.version_id && (
                  <button
                    disabled={!!busy}
                    onClick={() =>
                      setReview({
                        action: "restore",
                        ...base,
                        guard: target.guard,
                        target: target.version,
                        confirm: target.version,
                        permit: target.permit,
                      })
                    }
                  >
                    {tr("Restore source")}
                  </button>
                )}
              </div>
              {review && (
                <div className="saved-review">
                  <p>
                    {tr("Restore v")}
                    {record.left.revision} {tr("over v")}
                    {record.right.revision}{" "}
                    {tr("as a new file version? This does not roll back an index.")}
                  </p>
                  <button disabled={!!busy} onClick={() => setReview(undefined)}>
                    {tr("Keep file version")}
                  </button>
                  <button
                    disabled={!!busy}
                    onClick={() =>
                      run(tr("Restoring version"), async () => {
                        setReview(undefined)
                        setRecord(undefined)
                        try {
                          const reply = await send(review)
                          await updated(reply.status === "saved" || reply.status === "unchanged")
                        } catch (e) {
                          setWarning(tr("Outcome unknown. Refresh files before retrying."))
                          throw e
                        }
                      })
                    }
                  >
                    {tr("Confirm restore")}
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}
