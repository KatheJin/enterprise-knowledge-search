import { useEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { CheckCircle2, CircleAlert, FileUp, FolderPlus, Layers, LockKeyhole, X } from "lucide-react"
import { Failure, message, type Session, type Corpus } from "./api"

type Props = {
  session: Session
  current?: Corpus
  items: Corpus[]
  expire: () => void
  refresh: (id?: string) => void
}
type Result = {
  status: string
  corpus?: string
  revision?: number
  error?: string
  documents?: number
}
const encoder = new TextEncoder()

async function command(session: Session, key: CryptoKey, data: object): Promise<Result> {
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
    signal: AbortSignal.timeout(650000),
  })
  if (!response.ok) throw new Failure(response.status)
  const result = await response.json()
  if (result.status === "stopped") throw new Error("stopped")
  return result
}
async function encode(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let raw = ""
  for (let at = 0; at < bytes.length; at += 8192)
    raw += String.fromCharCode(...bytes.subarray(at, at + 8192))
  return btoa(raw)
}
function describe(result: Result) {
  if (result.status === "failed") {
    if (result.error === "ocr_unavailable") return "No text · OCR unavailable"
    return (result.error ?? "Failed").replaceAll("_", " ")
  }
  return (result.status === "unchanged" ? "Unchanged" : "Saved") + " · v" + result.revision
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
  const [selected, setSelected] = useState<File[]>([])
  const [results, setResults] = useState<Result[]>([])
  const [published, setPublished] = useState<Result>()
  const [created, setCreated] = useState(false)
  const count = results.filter((r) => r.status === "failed").length
  useEffect(() => {
    dialog.current?.showModal()
  }, [])
  function reset() {
    setError("")
    setSelected([])
    setResults([])
    setPublished(undefined)
    setCreated(false)
  }
  async function run(label: string, action: () => Promise<void>) {
    setBusy(label)
    setError("")
    try {
      await action()
    } catch (e) {
      if (e instanceof Failure && e.status === 401) expire()
      else if (e instanceof Failure && e.status === 403)
        setError(
          key
            ? "Access denied. Check the workspace and its permissions."
            : "Check your operator key.",
        )
      else if (e instanceof Error && e.message === "stopped")
        setError("Resource reserve reached. Resume from the local operator console.")
      else setError(message(e) + " Check the library before retrying.")
    } finally {
      setBusy("")
    }
  }
  function choose(files: File[]) {
    setError("")
    setSelected([])
    setResults([])
    if (
      files.length > 32 ||
      files.reduce((n, f) => n + f.size, 0) > 32 * 1024 ** 2 ||
      files.some((f) => !f.size || f.size > 4 * 1024 ** 2)
    ) {
      setError("Choose up to 32 nonempty files, 4 MiB each and 32 MiB total.")
      return
    }
    if (new Set(files.map((f) => f.name.normalize("NFC").toUpperCase())).size !== files.length) {
      setError("Choose files with distinct names.")
      return
    }
    setSelected(files)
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
          Local operator
        </span>
        <button aria-label="Close tools" disabled={!!busy} onClick={() => close(id)}>
          <X />
        </button>
      </div>
      <h2 id="tools-heading">Manage knowledge bases</h2>
      {!key ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const input = e.currentTarget.elements.namedItem("operator") as HTMLInputElement
            const raw = encoder.encode(input.value.trim())
            input.value = ""
            void run("Verifying", async () => {
              const next = await crypto.subtle.importKey(
                "raw",
                raw,
                { name: "HMAC", hash: "SHA-256" },
                false,
                ["sign"],
              )
              raw.fill(0)
              await command(session, next, { action: "unlock" })
              setKey(next)
            })
          }}
        >
          <p>Use your separate operator key to sign changes. Closing this panel locks the tools.</p>
          <label>
            Operator key
            <input name="operator" type="password" autoComplete="off" maxLength={64} required />
          </label>
          <button className="primary" disabled={!!busy}>
            Unlock tools
          </button>
        </form>
      ) : (
        <fieldset disabled={!!busy}>
          <label>
            Destination
            <select
              value={id}
              onChange={(e) => {
                reset()
                setId(e.target.value)
              }}
            >
              <option value="">Create a knowledge base</option>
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
                void run("Creating", async () => {
                  const next = await command(session, key, { action: "create", name: name.trim() })
                  if (!next.corpus) throw new Failure(500)
                  setBases([...bases, { id: next.corpus, name: name.trim() }])
                  setId(next.corpus)
                  setName("")
                  setCreated(true)
                })
              }}
            >
              <label>
                Knowledge base name
                <input
                  required
                  maxLength={120}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              <button className="primary" disabled={!name.trim()}>
                <FolderPlus />
                Create knowledge base
              </button>
            </form>
          ) : (
            <>
              {created && !selected.length && (
                <p className="good">Knowledge base created. Choose files to begin.</p>
              )}
              <div className="picker">
                <input
                  type="file"
                  multiple
                  aria-label="Choose files"
                  accept=".txt,.md,.markdown,.html,.htm,.docx,.pdf,.csv,.xlsx"
                  onChange={(e) => {
                    choose(Array.from(e.target.files ?? []))
                    e.target.value = ""
                  }}
                />
                <FileUp />
                <b>Choose files</b>
                <small>PDF, DOCX, Markdown, HTML, TXT, CSV or XLSX</small>
                <small>Up to 32 files · 4 MiB each · 32 MiB total</small>
              </div>
              <p>Matching filenames update the same document. Review changes before publishing.</p>
              {selected.length > 0 && (
                <ul>
                  {selected
                    .map((file, i) => ({ file, i, result: results[i] }))
                    .sort(
                      (a, b) =>
                        Number(b.result?.status === "failed") -
                        Number(a.result?.status === "failed"),
                    )
                    .map(({ file, i, result }) => {
                      return (
                        <li key={i}>
                          <span>{file.name}</span>
                          {result ? (
                            <b className={result.status === "failed" ? "bad" : "good"}>
                              {result.status === "failed" ? <CircleAlert /> : <CheckCircle2 />}
                              {describe(result)}
                            </b>
                          ) : (
                            <small>Queued</small>
                          )}
                        </li>
                      )
                    })}
                </ul>
              )}
              {results.length === selected.length && results.length > 0 && (
                <p role="status">
                  {results.length - count} accepted · {count} failed
                </p>
              )}
              {published && (
                <p role="status" className="good">
                  Published · {published.documents} indexed
                </p>
              )}
              <div className="actions">
                {selected.length > 0 && results.length !== selected.length && (
                  <button
                    className="primary"
                    onClick={() =>
                      run("Importing", async () => {
                        setPublished(undefined)
                        setResults([])
                        for (const file of selected) {
                          const result = await command(session, key, {
                            action: "upload",
                            corpus: id,
                            name: file.name,
                            data: await encode(file),
                          })
                          setResults((prev) => [...prev, result])
                        }
                      })
                    }
                  >
                    <FileUp />
                    Import {selected.length} {selected.length === 1 ? "file" : "files"}
                  </button>
                )}
                {!published && selected.length === results.length && (
                  <button
                    className="primary"
                    disabled={
                      (!!created && !results.length) || (!!count && count === results.length)
                    }
                    onClick={() =>
                      run("Publishing", async () => {
                        setPublished(await command(session, key, { action: "publish", corpus: id }))
                      })
                    }
                  >
                    <Layers />
                    Build and publish
                  </button>
                )}
                <button onClick={() => close(id)}>
                  {published ? "Search knowledge base" : "Back to library"}
                </button>
              </div>
            </>
          )}
        </fieldset>
      )}
      {busy && <p role="status">{busy}…</p>}
      {error && <p role="alert">{error}</p>}
    </dialog>
  )
}

export function Manage(props: Props) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        className="manage-button"
        aria-label="Manage files"
        title="Manage files"
        onClick={() => setOpen(true)}
      >
        <FileUp />
        Manage files
      </button>
      {open &&
        createPortal(
          <Panel
            {...props}
            close={(id) => {
              setOpen(false)
              props.refresh(id || props.current?.id)
            }}
          />,
          document.body,
        )}
    </>
  )
}
