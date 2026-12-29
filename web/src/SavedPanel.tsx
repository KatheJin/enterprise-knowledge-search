import { tr, statusText } from "./locale"
import { useEffect, useRef, useState } from "react"
import { Database, RefreshCw } from "lucide-react"
import { Failure, request } from "./api"
import type { FileProps } from "./Files"

type Operation = "create" | "advance" | "pause" | "cancel" | "publish" | "rollback"
export type IndexCommand = {
  action: "saved"
  operation: Operation
  epoch: number
  serial: number
  stamp: string
  target: string | null
  confirm?: string
}
type Index = {
  enabled: boolean
  state: string
  expired: boolean
  outdated: boolean
  active: string | null
  previous: string | null
  candidate: string | null
  stale: boolean
  coverage: number
  current_count: number
  published: number
  total: number
  processed: number
  chunks: number
  reused: number
  serial: number
  stamp: string
  epoch: number
  last: string | null
  touched: string | null
}
const short = (id: string | null) => id?.slice(0, 8) ?? tr("none")

export function SavedPanel({
  id,
  library,
  session,
  busy,
  run,
  send,
  revision,
}: Omit<FileProps, "close"> & { library: string; revision?: string }) {
  const [data, setData] = useState<Index>()
  const [review, setReview] = useState<IndexCommand>()
  const [warning, setWarning] = useState("")
  const [building, setBuilding] = useState(false)
  const [stopping, setStopping] = useState(false)
  const stop = useRef(false)
  const pending = useRef(false)
  const active = useRef(new AbortController())
  const seq = useRef(0)
  async function read() {
    const ticket = ++seq.current
    const signal = active.current.signal
    const result = await request<Index>(
      "corpora/" + id + "/saved",
      session.token,
      undefined,
      undefined,
      signal,
    )
    if (signal.aborted || ticket !== seq.current) throw new Error("Closed")
    if (
      result.enabled &&
      (!Number.isSafeInteger(result.current_count) ||
        !Number.isSafeInteger(result.coverage) ||
        result.coverage < 0 ||
        result.coverage > result.current_count)
    )
      throw new Error("Invalid coverage")
    setData(result)
    setReview(undefined)
    return result
  }
  useEffect(() => {
    const controller = new AbortController()
    active.current = controller
    setData(undefined)
    setReview(undefined)
    setWarning("")
    const ticket = seq.current + 1
    void read().catch(() => {
      if (!controller.signal.aborted && ticket === seq.current) {
        setData(undefined)
        setWarning(tr("Saved index status unavailable."))
      }
    })
    return () => controller.abort()
  }, [id, session.token, revision])

  function execute(first?: IndexCommand, continuous = false) {
    if (busy || pending.current || active.current.signal.aborted) return
    pending.current = true
    setReview(undefined)
    setWarning("")
    stop.current = false
    setStopping(false)
    setBuilding(continuous)
    const controller = active.current
    void run(first ? tr("Updating saved passages") : tr("Checking saved passages"), async () => {
      try {
        let next = first
        if (!next) {
          await read()
          return
        }
        let previous = data?.processed ?? 0
        while (next && !controller.signal.aborted) {
          const reply = await send(next)
          if (controller.signal.aborted) return
          const refreshed = await read()
          if (reply.status !== "recorded") {
            setWarning(
              tr("Request rejected. Check the current version and limits before continuing."),
            )
            return
          }
          if (!continuous || refreshed.state !== "building") return
          // Never auto-follow a replacement job or another window's work.
          if (
            refreshed.serial !== next.serial + 2 ||
            refreshed.epoch !== next.epoch ||
            refreshed.stamp !== next.stamp ||
            refreshed.candidate !== next.target ||
            refreshed.outdated ||
            refreshed.total > 5000 ||
            refreshed.processed <= previous ||
            refreshed.processed > refreshed.total
          ) {
            setWarning(tr("Index changed. Review progress before continuing."))
            return
          }
          previous = refreshed.processed
          next = {
            ...next,
            serial: refreshed.serial,
            operation: stop.current ? "pause" : "advance",
          }
        }
      } catch (e) {
        if (controller.signal.aborted) return
        setData(undefined)
        if (!(e instanceof Failure && [401, 403].includes(e.status)))
          setWarning(tr("Outcome unknown. Refresh index before retrying."))
        throw e
      }
    }).finally(() => {
      pending.current = false
      setBuilding(false)
      setStopping(false)
    })
  }
  if (!data?.enabled && !warning) return null
  const job = data?.candidate
  const canAdvance =
    data &&
    !data.outdated &&
    (data.expired || ["queued", "building", "failed", "paused"].includes(data.state))
  function perform(operation: Operation, continuous = false) {
    if (!data) return
    const target = operation === "rollback" ? data.previous : data.candidate
    const command: IndexCommand = {
      action: "saved",
      operation,
      target,
      stamp: data.stamp,
      epoch: data.epoch,
      serial: data.serial,
    }
    if (target && ["publish", "rollback", "cancel"].includes(operation))
      setReview({ ...command, confirm: target })
    else execute(command, continuous)
  }
  return (
    <section className="saved-panel" aria-label={tr("Saved passages")}>
      <div className="row">
        <strong>
          <Database size={16} /> {tr("Saved passages")}
        </strong>
        <button disabled={!!busy} onClick={() => execute()}>
          <RefreshCw />
          {tr("Refresh index")}
        </button>
      </div>
      {data?.enabled && (
        <>
          <div className="task-view" aria-label={tr("Task center")} role="region">
            <h3>
              {tr("Index task ·")} {library}
            </h3>
            <p>
              {tr(
                "Browser control · signed batches of up to 8 files. Close to stop requesting work.",
              )}
            </p>
            <details>
              <summary>{tr("Operator handoff")}</summary>
              <p>
                {tr(
                  "Pause after a batch. Open this library with operator access and refresh the index to resume the same build. Unattended delegation is off.",
                )}
              </p>
            </details>
            <p role="status">
              {data.outdated
                ? tr("Cancel the outdated build before starting another.")
                : !job
                  ? data.current_count
                    ? tr("Create a candidate to index current versions.")
                    : tr("Import files to start.")
                  : data.state === "ready"
                    ? tr("Ready for review. Publication requires confirmation.")
                    : data.state === "working" && !data.expired
                      ? tr("Wait for the current batch, then refresh.")
                      : tr("Resume from the committed prefix or build one batch.")}
            </p>
          </div>
          <p>
            {tr("Epoch")} {data.epoch} ·{" "}
            {data.active ? tr("Serving") + " " + short(data.active) : tr("Unpublished")} ·{" "}
            {data.coverage} {tr("of")} {data.current_count} {tr("files covered")}
          </p>
          <small>
            {data.published} {tr("files in the published snapshot")}
          </small>
          {data.stale && (
            <p className="coverage">
              {tr("Index stale. Search includes only current, covered files.")}
            </p>
          )}
          {job && (
            <div aria-live="polite">
              <b>
                {tr("Build")} {short(job)} ·{" "}
                {data.expired ? tr("lease expired") : statusText(data.state)}
              </b>
              <progress
                max={data.total}
                value={data.processed}
                aria-label={tr("Committed files")}
              />
              <small>
                {data.processed} {tr("of")} {data.total} {tr("complete ·")}{" "}
                {data.total - data.processed} {tr("remaining ·")} {data.chunks} {tr("passages ·")}{" "}
                {data.reused} {tr("reused")}
              </small>
              {data.state === "paused" && (
                <p>{tr("Paused by operator. The committed batch is safe.")}</p>
              )}
              {data.state === "failed" && (
                <p>{tr("Batch failed. Review input limits before resuming.")}</p>
              )}
              {data.expired && (
                <p>{tr("Worker interrupted. Resume from the verified checkpoint.")}</p>
              )}
              {data.outdated && (
                <p>{tr("Source changed. Cancel this build and create a fresh index.")}</p>
              )}
            </div>
          )}
          <div className="saved-actions">
            {!job && (
              <button disabled={!!busy || !data.current_count} onClick={() => perform("create")}>
                {tr("Create saved index")}
              </button>
            )}
            {job && canAdvance && (
              <>
                <button disabled={!!busy} onClick={() => perform("advance")}>
                  {tr("Build one batch")}
                </button>
                <button
                  className="primary"
                  disabled={!!busy}
                  onClick={() => perform("advance", true)}
                >
                  {tr("Resume build")}
                </button>
              </>
            )}
            {building ? (
              <button
                disabled={stopping}
                onClick={() => {
                  stop.current = true
                  setStopping(true)
                }}
              >
                {stopping ? tr("Pausing…") : tr("Pause after batch")}
              </button>
            ) : (
              job &&
              !data.outdated &&
              ["queued", "building", "working"].includes(data.state) && (
                <button disabled={!!busy} onClick={() => perform("pause")}>
                  {tr("Pause build")}
                </button>
              )
            )}
            {job && data.state === "ready" && !data.outdated && (
              <button className="primary" disabled={!!busy} onClick={() => perform("publish")}>
                {tr("Publish saved index")}
              </button>
            )}
            {job && (
              <button disabled={!!busy} onClick={() => perform("cancel")}>
                {tr("Cancel build")}
              </button>
            )}
            {!job && data.previous && (
              <button disabled={!!busy} onClick={() => perform("rollback")}>
                {tr("Roll back index")}
              </button>
            )}
          </div>
          {review && (
            <div className="saved-review">
              <p>
                {review.operation === "cancel"
                  ? tr("Stop this build and keep the current index?")
                  : tr("Switch the serving version? Only current files will be visible.")}
              </p>
              <small>
                {tr("Target")} {review.target} {tr("· expected epoch")} {review.epoch}
              </small>
              <div className="saved-actions">
                <button disabled={!!busy} onClick={() => setReview(undefined)}>
                  {tr("Keep current state")}
                </button>
                <button disabled={!!busy} onClick={() => execute(review)}>
                  {tr("Confirm")} {statusText(review.operation)}
                </button>
              </div>
            </div>
          )}
          {data.last && (
            <small>
              {tr("Last operation ·")} {statusText(data.last)}{" "}
              {data.touched &&
                new Date(data.touched).toLocaleTimeString(document.documentElement.lang)}
            </small>
          )}
        </>
      )}
      {warning && <p role="alert">{statusText(warning)}</p>}
    </section>
  )
}
