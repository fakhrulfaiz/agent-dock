/**
 * The agent-dock wire: A2A 1.0 over JSON-RPC and server-sent events. A `Run` is one message to one agent. It
 * reads on its own, so a stop can wait for the task id and cancel even when the caller has gone.
 */

import { randomUUID } from 'node:crypto'
import { LlmError } from '@deepseek-ai/dsh-llm'

export const UNREACHABLE = 'Agent dock is not reachable'
const BUSY = 'This conversation is busy with an earlier message'

export interface Timing {
  /** How long a refused connection is tried again. */
  refusedMs: number
  refusedStepMs: number
  /** Pause between looks at a run whose stream dropped. */
  pollMs: number
  /** How long the service may stay away, or stay busy, after a dropped stream. */
  recoverMs: number
  /** How long a stop waits for the cancel to be sent. */
  cancelMs: number
}

const TIMING: Timing = { refusedMs: 5000, refusedStepMs: 500, pollMs: 1000, recoverMs: 60_000, cancelMs: 3000 }

/** A piece of work of an agent: when it begins, and again when it is over. */
export interface Step {
  /** Told only by a service that says what runs inside; without it there is a name alone. */
  id?: string
  name?: string
  /** The step it is a part of. */
  parent?: string
  isOver: boolean
  seconds?: number
}

/** `node` has all of a step; `name` is what every service tells when one begins. */
function stepOf(node: any, name: unknown): Step | undefined {
  if (typeof node?.id !== 'string') return typeof name === 'string' ? { name, isOver: false } : undefined
  const text = node.name ?? name
  return {
    id: node.id,
    ...(typeof text === 'string' ? { name: text } : {}),
    ...(typeof node.parent === 'string' ? { parent: node.parent } : {}),
    isOver: node.state !== 'running',
    ...(typeof node.seconds === 'number' ? { seconds: node.seconds } : {}),
  }
}

export type RunEvent =
  | { kind: 'step'; step: Step }
  | { kind: 'thought'; text: string }
  | { kind: 'text'; text: string; append: boolean }
  | { kind: 'file'; file: GivenFile }
  | { kind: 'end'; state: 'completed' | 'question'; question: string; usage?: unknown }

/** A file the agent gave. `url` is where the service has it. */
export interface GivenFile {
  name: string
  type: string
  url: string
}

/** A file for the agent, in base64. */
export interface Sending {
  raw: string
  filename: string
  mediaType: string
}

export interface Outgoing {
  agent: string
  contextId: string
  messageId: string
  text: string
  metadata: Record<string, unknown>
  files?: readonly Sending[]
}

/** Errors that prove the request never left this computer. */
const NEVER_SENT = new Set(['ECONNREFUSED', 'ENOTFOUND', 'EAI_AGAIN', 'EHOSTUNREACH', 'ENETUNREACH', 'UND_ERR_CONNECT_TIMEOUT'])

class Dropped extends Error {}

function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const done = (): void => { clearTimeout(timer); signal?.removeEventListener('abort', done); resolve() }
    const timer = setTimeout(done, ms)
    signal?.addEventListener('abort', done)
    if (signal?.aborted) done()
  })
}

export class DockClient {
  readonly timing: Timing

  constructor(private readonly url: string, private readonly token: string, timing: Partial<Timing> = {}) {
    this.timing = { ...TIMING, ...timing }
  }

  /** Text from the service without the token. */
  clean(text: string): string {
    return text.split(this.token).join('[token]')
  }

  /** A sentence from the service, never carrying the token. */
  sentence(value: unknown, fallback: string): string {
    const text = typeof value === 'string' ? this.clean(value).trim() : ''
    return text === '' ? fallback : text.slice(0, 500)
  }

  /**
   * One request. A refused connection is tried again for a few seconds. Throws `LlmError` when the request
   * never left or was refused, and `Dropped` when it may have arrived. A status in `expected` is returned.
   */
  async fetch(path: string, signal: AbortSignal, body?: unknown, retryRefused = true, expected: readonly number[] = []): Promise<Response> {
    const deadline = Date.now() + this.timing.refusedMs
    for (;;) {
      let response: Response
      try {
        response = await fetch(`${this.url}${path}`, {
          method: body === undefined ? 'GET' : 'POST',
          headers: {
            authorization: `Bearer ${this.token}`,
            'a2a-version': '1.0',
            ...(body === undefined ? {} : { 'content-type': 'application/json' }),
          },
          ...(body === undefined ? {} : { body: JSON.stringify(body) }),
          signal,
        })
      } catch (error) {
        const code = (error as { cause?: { code?: string } }).cause?.code
        if (code === 'ECONNREFUSED' && retryRefused && Date.now() < deadline && !signal.aborted) {
          await pause(this.timing.refusedStepMs, signal)
          continue
        }
        // No code at all: fetch refused to send (a blocked port, a bad address).
        if (!signal.aborted && (code === undefined || NEVER_SENT.has(code))) throw new LlmError(UNREACHABLE, 'TRANSPORT')
        throw new Dropped(UNREACHABLE)
      }
      if (expected.includes(response.status)) return response
      if (response.status === 401 || response.status === 403) throw new LlmError('Agent dock refused the token', 'AUTH')
      if (response.status === 404) throw new LlmError('Agent dock no longer has this agent', 'SERVER')
      if (!response.ok) throw new LlmError(`Agent dock answered with an error (HTTP ${response.status})`, 'SERVER')
      return response
    }
  }

  private async json(path: string, signal: AbortSignal, body?: unknown, retryRefused?: boolean): Promise<any> {
    const response = await this.fetch(path, signal, body, retryRefused)
    try {
      return await response.json()
    } catch {
      throw new Dropped(UNREACHABLE)
    }
  }

  async agents(): Promise<unknown> {
    return (await this.json('/agents', AbortSignal.timeout(5000), undefined, false)).agents
  }

  async knows(agent: string, contextId: string, signal: AbortSignal): Promise<boolean> {
    try {
      return (await this.json(`/agents/${encodeURIComponent(agent)}/contexts/${encodeURIComponent(contextId)}`, signal)).known === true
    } catch (error) {
      if (error instanceof Dropped) throw new LlmError(UNREACHABLE, 'TRANSPORT')
      throw error
    }
  }

  async call(agent: string, method: string, params: unknown, signal: AbortSignal): Promise<any> {
    const reply = await this.json(`/agents/${encodeURIComponent(agent)}/a2a`, signal, { jsonrpc: '2.0', id: 1, method, params }, false)
    if (reply.error) throw new LlmError(this.sentence(reply.error.message, 'Agent dock refused the request'), 'SERVER')
    return reply.result
  }

  /** What is in a file that an agent gave, or undefined when it cannot be had. The token goes only to the service, so of the address only the path counts. */
  async file(agent: string, address: string, most: number, signal: AbortSignal): Promise<Uint8Array<ArrayBuffer> | undefined> {
    try {
      const { pathname } = new URL(address, this.url)
      const place = /\/agents\/([^/]+)\/attachments\/[\w-]+\/[\w-]+$/.exec(pathname)
      if (place === null || decodeURIComponent(place[1]!) !== agent) return undefined
      const response = await this.fetch(place[0], signal, undefined, false)
      const parts: Uint8Array[] = []
      let size = 0
      for await (const part of response.body as AsyncIterable<Uint8Array>) {
        size += part.length
        if (size > most) return undefined
        parts.push(part)
      }
      return new Uint8Array(Buffer.concat(parts))
    } catch {
      return undefined
    }
  }

  run(message: Outgoing): Run {
    return new Run(this, message)
  }
}

export class Run {
  private readonly queue: Array<RunEvent | { kind: 'error'; error: unknown }> = []
  private wake: (() => void) | undefined
  private readonly own = new AbortController()
  private taskId: string | undefined
  private stopped = false
  private readonly known: Promise<string | undefined>
  private tell!: (id: string | undefined) => void
  /** Set when the service ended the task, so a stop has nothing to cancel. */
  private ended = false
  /** Files that were told of already, by the id of their artifact. */
  private readonly given = new Set<string>()

  constructor(private readonly client: DockClient, private readonly message: Outgoing) {
    this.known = new Promise((resolve) => { this.tell = resolve })
  }

  /** The events of this run; returns after `end`, throws what went wrong. Ends at once when `signal` aborts. */
  async *events(signal: AbortSignal): AsyncGenerator<RunEvent> {
    const onAbort = (): void => { this.wake?.() }
    signal.addEventListener('abort', onAbort)
    void this.drive()
      .catch((error: unknown) => { this.push({ kind: 'error', error }) })
      .finally(() => { this.tell(this.taskId) })
    try {
      for (;;) {
        if (signal.aborted) throw new LlmError('Stopped', 'ABORTED')
        const event = this.queue.shift()
        if (event === undefined) {
          await new Promise<void>((resolve) => { this.wake = resolve })
          continue
        }
        if (event.kind === 'error') throw event.error
        yield event
        if (event.kind === 'end') return
      }
    } finally {
      signal.removeEventListener('abort', onAbort)
      if (signal.aborted) await this.stop()
    }
  }

  /** Cancel the task: at once, or as soon as its id arrives. Waits only briefly. */
  private async stop(): Promise<void> {
    if (this.stopped) return
    this.stopped = true
    const limit = setTimeout(() => this.own.abort(), 60_000)
    limit.unref()
    const cancel = this.known.then(async (id) => {
      if (id !== undefined && !this.ended) {
        await this.client.call(this.message.agent, 'CancelTask', { id }, AbortSignal.timeout(this.client.timing.cancelMs))
      }
    }).catch(() => { /* the service is gone or the task just ended */ }).finally(() => {
      clearTimeout(limit)
      this.own.abort()
    })
    await Promise.race([cancel, pause(this.client.timing.cancelMs)])
  }

  private push(event: RunEvent | { kind: 'error'; error: unknown }): void {
    this.queue.push(event)
    this.wake?.()
  }

  private saw(id: unknown): void {
    if (typeof id !== 'string' || id === '') return
    this.taskId = id
    this.tell(id)
  }

  /** Send, and after a dropped stream find out what became of the run. */
  private async drive(): Promise<void> {
    const deadline = (): number => Date.now() + this.client.timing.recoverMs
    let until: number | undefined
    for (;;) {
      try {
        if (await this.send(until !== undefined)) return
      } catch (error) {
        if (!(error instanceof Dropped)) throw error
      }
      if (this.taskId !== undefined) return await this.follow(this.taskId)
      // No task id: the service ignores messages it already accepted, so sending the same ones again is safe.
      if (this.stopped) return
      until ??= deadline()
      if (Date.now() > until) throw new LlmError('The connection to agent dock was lost before the agent answered', 'TRANSPORT')
      await pause(this.client.timing.pollMs, this.own.signal)
      if (this.stopped) return
    }
  }

  /** One streaming send. True when the task ended; false when it is worth another try. */
  private async send(again: boolean): Promise<boolean> {
    const { agent, contextId, messageId, text, metadata, files = [] } = this.message
    const response = await this.client.fetch(`/agents/${encodeURIComponent(agent)}/a2a`, this.own.signal, {
      jsonrpc: '2.0',
      id: randomUUID(),
      method: 'SendStreamingMessage',
      params: { message: { messageId, contextId, role: 'ROLE_USER', parts: [{ text }, ...files], metadata } },
    }, true)
    if (!response.headers.get('content-type')?.includes('text/event-stream')) {
      const reply = await response.json().catch(() => { throw new Dropped() }) as any
      throw new LlmError(this.client.sentence(reply?.error?.message, 'Agent dock refused the request'), 'SERVER')
    }
    const decoder = new TextDecoder()
    let buffer = ''
    // The id of a resend that is refused as busy is not the run's: take it only once the task is under way.
    let id: string | undefined
    try {
      for await (const chunk of response.body as AsyncIterable<Uint8Array>) {
        buffer += decoder.decode(chunk, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop()!
        for (const line of lines) {
          if (!line.startsWith('data:')) continue
          const data = JSON.parse(line.slice(5))
          if (data.error) throw new LlmError(this.client.sentence(data.error.message, 'Agent dock refused the request'), 'SERVER')
          const { task, statusUpdate, artifactUpdate } = data.result ?? {}
          if (task) {
            id = task.id
            if (!again) this.saw(id)
          } else if (artifactUpdate) {
            this.saw(id)
            if (isReply(artifactUpdate.artifact)) {
              this.push({ kind: 'text', text: textOf(artifactUpdate.artifact), append: artifactUpdate.append === true })
            } else this.gave(artifactUpdate.artifact)
          } else if (statusUpdate) {
            const state = statusUpdate.status?.state
            if (again && state === 'TASK_STATE_REJECTED' && textOf(statusUpdate.status.message) === BUSY) return false
            this.saw(id)
            if (state === 'TASK_STATE_WORKING') {
              const { step, node, thought } = statusUpdate.metadata ?? {}
              const told = stepOf(node, step)
              if (told) this.push({ kind: 'step', step: told })
              if (typeof thought === 'string' && thought !== '') this.push({ kind: 'thought', text: thought })
            } else if (this.finish(statusUpdate.status, statusUpdate.metadata?.usage)) {
              return true
            }
          }
        }
      }
    } catch (error) {
      if (error instanceof LlmError) throw error
      throw new Dropped()
    }
    throw new Dropped()
  }

  /** The stream dropped but the run goes on: ask for the task until it ends. */
  private async follow(id: string): Promise<void> {
    let lost: number | undefined
    while (!this.stopped) {
      await pause(this.client.timing.pollMs, this.own.signal)
      if (this.stopped) return
      let task: any
      try {
        task = await this.client.call(this.message.agent, 'GetTask', { id }, AbortSignal.any([this.own.signal, AbortSignal.timeout(10_000)]))
        lost = undefined
      } catch (error) {
        if (error instanceof LlmError && error.code !== 'TRANSPORT') throw error
        lost ??= Date.now() + this.client.timing.recoverMs
        if (Date.now() > lost) {
          throw new LlmError('The connection to agent dock was lost; the agent may still be working', 'TRANSPORT')
        }
        continue
      }
      const state = task?.status?.state
      if (state === 'TASK_STATE_SUBMITTED' || state === 'TASK_STATE_WORKING') continue
      // The stored task has the whole artifact: it replaces whatever had streamed.
      const reply = task?.artifacts?.findLast(isReply)
      if (state === 'TASK_STATE_COMPLETED' && reply) {
        this.push({ kind: 'text', text: textOf(reply), append: false })
      }
      for (const artifact of task?.artifacts ?? []) this.gave(artifact)
      if (!this.finish(task?.status, task?.metadata?.usage)) throw new LlmError("The agent's run did not finish", 'SERVER')
      return
    }
  }

  /** Tells of a file of the agent, once. */
  private gave(artifact: any): void {
    const part = artifact?.parts?.find((one: any) => typeof one?.url === 'string')
    if (part === undefined || this.given.has(String(artifact.artifactId))) return
    this.given.add(String(artifact.artifactId))
    const name = this.client.sentence(part.filename ?? artifact.name, 'file')
    this.push({ kind: 'file', file: { name, type: String(part.mediaType ?? ''), url: part.url } })
  }

  /** Publishes a final state. False when `status` is not one. */
  private finish(status: any, usage: unknown): boolean {
    const text = textOf(status?.message)
    switch (status?.state) {
      case 'TASK_STATE_COMPLETED':
        this.ended = true
        this.push({ kind: 'end', state: 'completed', question: '', usage })
        return true
      case 'TASK_STATE_INPUT_REQUIRED':
        this.ended = true
        this.push({ kind: 'end', state: 'question', question: text, usage })
        return true
      case 'TASK_STATE_FAILED':
      case 'TASK_STATE_REJECTED':
      case 'TASK_STATE_CANCELED':
        this.ended = true
        throw new LlmError(this.client.sentence(text, status.state === 'TASK_STATE_CANCELED' ? "The agent's run was stopped" : "The agent's run failed"), 'SERVER')
      default:
        return false
    }
  }
}

/** Files that the agent gives are artifacts of their own, which are named after the file. */
function isReply(artifact: any): boolean {
  return !artifact?.parts?.some((part: any) => part?.url !== undefined || part?.raw !== undefined)
}

/** The text parts of a message or artifact. */
function textOf(holder: any): string {
  return (holder?.parts ?? []).map((part: any) => typeof part?.text === 'string' ? part.text : '').join('')
}
