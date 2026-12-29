import { tr, LanguageMenu, statusText } from "./locale"
import { useEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { FileUp, FolderPlus, LockKeyhole, X } from "lucide-react"
import { Failure, message, type Session, type Corpus } from "./api"

import { Files, type Result, type Action } from "./Files"

type Props = {
  disabled: boolean
  onOpen: () => void
  session: Session
  current?: Corpus
  items: Corpus[]
  expire: () => void
  refresh: (id?: string) => void
}
const encoder = new TextEncoder()

async function command(
  session: Session,
  key: CryptoKey,
  data: Action & { corpus?: string },
  active: AbortSignal,
): Promise<Result> {
  const body = JSON.stringify({ nonce: crypto.randomUUID(), issued: Date.now(), ...data })
  const signature = await crypto.subtle.sign(
    "HMAC",
    key,
    encoder.encode(session.challenge + "." + body),
  )
  const proof = Array.from(new Uint8Array(signature), (n) => n.toString(16).padStart(2, "0")).join(
    "",
  )
  const response = await fetch("/api/v1/workspace", {
    method: "POST",
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    headers: {
      Authorization: "Bearer " + session.token,
      "Content-Type": "application/json",
      "X-EKS-Proof": proof,
    },
    body,
    signal: AbortSignal.any([active, AbortSignal.timeout(650000)]),
  })
  if (!response.ok) throw new Failure(response.status)
  const result = await response.json()
  if (result.status === "stopped") throw new Error("stopped")
  return result
}
function Panel({
  session,
  current,
  items,
  expire,
  close,
}: Props & { close: (id?: string) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [key, setKey] = useState<CryptoKey>()
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const [name, setName] = useState("")
  const [bases, setBases] = useState(
    items.filter((item) => item.kind === "knowledge_base").map(({ name, id }) => ({ name, id })),
  )
  const [id, setId] = useState(current?.kind === "knowledge_base" ? current.id : "")
  const [created, setCreated] = useState(false)
  const active = useRef(new AbortController())
  const pending = useRef(false)
  useEffect(() => {
    dialog.current?.showModal()
    const controller = active.current
    return () => controller.abort()
  }, [])
  async function run(label: string, action: () => Promise<void>) {
    if (pending.current || active.current.signal.aborted) return
    pending.current = true
    setBusy(label)
    setError("")
    try {
      await action()
    } catch (e) {
      if (e instanceof Failure && e.status === 401) expire()
      else if (e instanceof Failure && e.status === 403) {
        setKey(undefined)
        setError(
          key
            ? tr("Access or version changed. Close and refresh the library.")
            : tr("Check your operator key."),
        )
      } else if (e instanceof Failure && e.status === 422)
        setError(tr("The file list changed. Refresh files to start over."))
      else if (e instanceof Error && e.message === "stopped")
        setError(tr("Resource reserve reached. Resume from the local operator console."))
      else setError(message(e) + " " + tr("Check the library before retrying."))
    } finally {
      pending.current = false
      setBusy("")
    }
  }
  return (
    <dialog
      ref={dialog}
      className="manage"
      aria-labelledby="tools-heading"
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) close(id)
      }}
    >
      <div className="row">
        <span className="label">
          <LockKeyhole />
          {tr("Local operator")}
        </span>
        <LanguageMenu />
        <button aria-label={tr("Close tools")} disabled={!!busy} onClick={() => close(id)}>
          <X />
        </button>
      </div>
      <h2 id="tools-heading">{tr("Manage knowledge bases")}</h2>
      {!key ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const input = e.currentTarget.elements.namedItem("operator") as HTMLInputElement
            const raw = encoder.encode(input.value.trim())
            input.value = ""
            void run(tr("Verifying"), async () => {
              const next = await crypto.subtle.importKey(
                "raw",
                raw,
                { name: "HMAC", hash: "SHA-256" },
                false,
                ["sign"],
              )
              raw.fill(0)
              const result = await command(
                session,
                next,
                { action: "unlock" },
                active.current.signal,
              )
              if (result.status !== "unlocked") throw new Failure(403)
              setKey(next)
            })
          }}
        >
          <p>
            {tr(
              "Use your separate operator key to sign changes. Closing this panel locks the tools.",
            )}
          </p>
          <label>
            {tr("Operator key")}
            <input name="operator" type="password" autoComplete="off" maxLength={64} required />
          </label>
          <button className="primary" disabled={!!busy}>
            {tr("Unlock tools")}
          </button>
        </form>
      ) : (
        <>
          <fieldset disabled={!!busy}>
            <label>
              {tr("Destination")}
              <select
                value={id}
                onChange={(e) => {
                  setError("")
                  setName("")
                  setCreated(false)
                  setId(e.target.value)
                }}
              >
                <option value="">{tr("Create a knowledge base")}</option>
                {bases.map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            {!id ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  void run(tr("Creating"), async () => {
                    const next = await command(
                      session,
                      key,
                      { action: "create", name: name.trim() },
                      active.current.signal,
                    )
                    if (!next.corpus) throw new Failure(500)
                    setBases([...bases, { id: next.corpus, name: name.trim() }])
                    setId(next.corpus)
                    setName("")
                    setCreated(true)
                  })
                }}
              >
                <label>
                  {tr("Knowledge base name")}
                  <input
                    required
                    maxLength={120}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
                <button className="primary" disabled={!name.trim()}>
                  <FolderPlus />
                  {tr("Create knowledge base")}
                </button>
              </form>
            ) : null}
          </fieldset>
          {created && <p className="good">{tr("Knowledge base created.")}</p>}
          {id && (
            <Files
              key={id}
              id={id}
              session={session}
              busy={busy}
              run={run}
              close={() => close(id)}
              send={(action) =>
                command(session, key, { ...action, corpus: id }, active.current.signal)
              }
            />
          )}
        </>
      )}
      {busy && (!key || !id) && <p role="status">{statusText(busy)}…</p>}
      {error && <p role="alert">{statusText(error)}</p>}
    </dialog>
  )
}

export function Manage(props: Props) {
  const [open, setOpen] = useState(false)
  const restore = useRef(false)
  const toggle = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open && !props.disabled && restore.current) {
      toggle.current?.focus()
      restore.current = false
    }
  }, [open, props.disabled])
  return (
    <>
      <button
        className="manage-button"
        ref={toggle}
        disabled={props.disabled}
        aria-label={tr("Manage files")}
        title={tr("Manage files")}
        onClick={() => {
          props.onOpen()
          setOpen(true)
        }}
      >
        <FileUp />
        {tr("Manage files")}
      </button>
      {open &&
        createPortal(
          <Panel
            {...props}
            close={(id) => {
              restore.current = true
              setOpen(false)
              props.refresh(id || props.current?.id)
            }}
          />,
          document.body,
        )}
    </>
  )
}
