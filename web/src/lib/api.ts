// Requests to the service. The page and the service share one address, and the token stays in this tab.
const KEY = "agent-dock-token"

export const token = {
  get() {
    try {
      return sessionStorage.getItem(KEY)
    } catch {
      return null
    }
  },
  set(value: string | null) {
    try {
      if (value) sessionStorage.setItem(KEY, value)
      else sessionStorage.removeItem(KEY)
    } catch {
      // A browser without storage asks for the token again.
    }
  },
}

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

// `epoch` grows at sign-out: answers to earlier requests are then dropped.
export const session = { epoch: 0, refused: () => {} }

export async function request(
  path: string,
  { method = "GET", body }: { method?: string; body?: unknown } = {}
) {
  const at = session.epoch
  let response: Response
  try {
    response = await fetch(path, {
      method,
      body: body === undefined ? undefined : JSON.stringify(body),
      headers: {
        authorization: `Bearer ${token.get()}`,
        "a2a-version": "1.0",
        ...(body === undefined ? {} : { "content-type": "application/json" }),
      },
    })
  } catch {
    throw new ApiError("The service does not answer", 0)
  }
  if (at !== session.epoch) throw new ApiError("Signed out", 401)
  if (response.status === 401) {
    session.refused()
    throw new ApiError("Signed out", 401)
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new ApiError(
      data.error || `The service answered ${response.status}`,
      response.status
    )
  }
  return response
}

export const get = async <T>(path: string): Promise<T> =>
  (await request(path)).json()
export const of = (id: string, rest = "") =>
  `/agents/${encodeURIComponent(id)}${rest}`
export const rpc = (id: string, method: string, params: unknown) =>
  request(of(id, "/a2a"), {
    method: "POST",
    body: { jsonrpc: "2.0", id: 1, method, params },
  })

export const newId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0")
  ).join("")

export const messageOf = (error: unknown) =>
  error instanceof Error ? error.message : String(error)
