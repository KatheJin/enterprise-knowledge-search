import { tr } from "./locale"
export type Corpus = {
  id: string
  name: string
  kind: "benchmark" | "knowledge_base"
  documents: number
  covered: number
  epoch: number
  state: string
  searchable: boolean
  fresh: boolean
  bm_state: "unbuilt" | "ready" | "stale"
  bm_epoch: number
  can_build_bm25: boolean
}
export type Hit = {
  document_id: string
  version_id: string
  title: string | null
  source_locator: string | null
  score: number
  excerpt: string
  literal?: { start: number; end: number; offset: number; page: number | null }
  title_literal?: boolean
}
export type Profile = "fts-en-or-v1" | "bm25-en-v1"
export type Page = { hits: Hit[]; cursor: string | null; profile: Profile }
export type Detail = Omit<Hit, "score" | "excerpt"> & {
  body: string
  language: string | null
  file?: {
    format: string
    positions: {
      unit: string
      number: number
      start: number
      end: number
      sheet?: string
    }[]
  }
}
export type Session = { token: string; expires_in: number; challenge?: string }

export async function download(doc: Detail, corpus: string, token: string, active: AbortSignal) {
  const result = await fetch(
    "/api/v1/documents/" +
      doc.document_id +
      "/original?corpus=" +
      corpus +
      "&version=" +
      doc.version_id,
    {
      headers: { Authorization: "Bearer " + token },
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.any([active, AbortSignal.timeout(15000)]),
    },
  )
  if (!result.ok) throw new Failure(result.status)
  const blob = await result.blob()
  active.throwIfAborted()
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = "original.download"
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

export class Failure extends Error {
  constructor(
    public status: number,
    public reason = "",
  ) {
    super(
      (
        {
          401: tr("Sign in again with your local access key."),
          403: tr("Access is unavailable. Refresh your library to check permissions."),
          422: tr("The request or page is no longer valid. Start a new search."),
          429: tr("The service is busy. Wait a moment and try again."),
        } as Record<number, string>
      )[status] ?? tr("The local service is unavailable. Try again."),
    )
  }
}

export async function request<T>(
  path: string,
  token?: string,
  data?: object,
  method?: string,
  signal?: AbortSignal,
  timeoutMs = 15000,
): Promise<T> {
  const timeout = AbortSignal.timeout(timeoutMs)
  const response = await fetch("/api/v1/" + path, {
    method: method ?? (data ? "POST" : "GET"),
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(data ? { "Content-Type": "application/json" } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) {
    const detail = response.status === 503 ? (await response.json().catch(() => null))?.detail : ""
    throw new Failure(response.status, typeof detail === "string" ? detail : "")
  }
  return response.json()
}

export const message = (error: unknown) =>
  (error instanceof Failure ? error : new Failure(0)).message
