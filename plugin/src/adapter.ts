/** Provider "dock": one model call is one A2A message to one agent. */

import { LlmAdapter, LlmError, resolveRetryPolicy } from '@deepseek-ai/dsh-llm'
import type {
  GenerateOptions, LlmModelInfo, LlmProviderInfo, LlmResolvedModelInfo, ResolvedRetryPolicy, StreamChunk, TokenUsage,
} from '@deepseek-ai/dsh-llm'
import type { Catalog } from './catalog.ts'
import type { DockClient, GivenFile, Sending, Step } from './client.ts'
import type { AgentPage } from './inside.ts'
import { outgoing, titleFrom, type Picture } from './messages.ts'

export const PROVIDER = 'dock'
export const MODEL_PREFIX = 'dock/'
/** Large enough that DSH never compacts: the agent keeps its own history. */
const CONTEXT_WINDOW = 100_000_000

/** What the host has beside messages. */
export interface Host {
  /** Its store of pictures (service `attachments`), when there is one. */
  pictures(): Pictures | undefined
  /** The service's page, for files that cannot be shown in the chat. */
  page?: AgentPage
}

export interface Pictures {
  readImage(ref: Picture, signal?: AbortSignal): Promise<{ data: Uint8Array }>
  saveImage(input: { data: Uint8Array; mediaType: Picture['mediaType']; name?: string }): Promise<Picture>
}

const SHOWN = new Set<string>(['image/png', 'image/jpeg', 'image/webp', 'image/gif'])
const MOST_FILES = 10
const MAX_PICTURE = 10 * 1024 * 1024

/** `dock/<id>` or `dock/<id>@<model>`. */
export function parseModel(model: string): { agent: string; model?: string } {
  const match = /^dock\/([a-z0-9][a-z0-9-]*)(?:@(.+))?$/.exec(model)
  if (!match) throw new LlmError(`"${model}" is not an agent dock model`, 'UNKNOWN_MODEL')
  return { agent: match[1]!, ...(match[2] === undefined ? {} : { model: match[2] }) }
}

/** The service counts cached input inside input; DSH wants the counts disjoint. */
export function tokenUsage(value: unknown): TokenUsage | undefined {
  const count = (n: unknown): number => typeof n === 'number' && Number.isSafeInteger(n) && n > 0 ? n : 0
  if (value === null || typeof value !== 'object') return undefined
  const row = value as Record<string, unknown>
  const input = count(row['input_tokens'])
  const output = count(row['output_tokens'])
  const cached = Math.min(count(row['cached_tokens']), input)
  return {
    inputTokens: input - cached,
    outputTokens: output,
    totalTokens: input + output,
    ...(cached === 0 ? {} : { cacheReadTokens: cached }),
  }
}

export class DockAdapter extends LlmAdapter {
  constructor(private readonly client: DockClient, private readonly catalog: Pick<Catalog, 'list' | 'agents'> & Partial<Pick<Catalog, 'offline'>>, private readonly host: Host = { pictures: () => undefined }) {
    super()
  }

  override providerInfo(provider: string): LlmProviderInfo {
    return { id: provider, name: 'Your agents' }
  }

  /** The plugin never lets DSH send a message twice: the agent may already have acted on it. */
  override providerRetryPolicy(): ResolvedRetryPolicy {
    return resolveRetryPolicy({ mode: 'normal', maxRetries: 0 }, 'agent-dock.retryPolicy')
  }

  /** A model that cannot answer now carries the reason as a warning badge, which Agentry shows. */
  override async listModels(provider: string): Promise<readonly LlmModelInfo[]> {
    const models = new Map<string, LlmModelInfo>()
    for (const agent of await this.catalog.list()) {
      const problem = this.catalog.offline || agent.problem
      const row = (id: string, name: string): void => {
        models.set(id, { provider, id, name, ...(agent.description === '' ? {} : { description: agent.description }), inputModalities: this.takes(agent), ...(problem ? { badge: { text: problem, tone: 'warning' } } : {}) })
      }
      row(`${MODEL_PREFIX}${agent.id}`, agent.name)
      for (const model of agent.models) row(`${MODEL_PREFIX}${agent.id}@${model}`, `${agent.name} (${agent.names?.[model] ?? model})`)
    }
    return [...models.values()]
  }

  private takes(agent: { pictures: boolean } | undefined): Array<'text' | 'image'> {
    return agent?.pictures && this.host.pictures() ? ['text', 'image'] : ['text']
  }

  /** The pictures of the caller, as they were sent. */
  private async sending(pictures: readonly Picture[], signal: AbortSignal): Promise<Sending[]> {
    const store = this.host.pictures()
    if (store === undefined || pictures.length === 0) return []
    if (pictures.length > MOST_FILES) throw new LlmError(`A message can have at most ${MOST_FILES} pictures`, 'INVALID_REQUEST')
    return Promise.all(pictures.map(async (ref) => {
      const { data } = await store.readImage(ref, signal)
      return { raw: Buffer.from(data).toString('base64'), filename: ref.name ?? 'picture', mediaType: ref.mediaType }
    }))
  }

  /** A picture of the agent, in the host's store; undefined when it is something else or cannot be kept. */
  private async kept(agent: string, file: GivenFile, signal: AbortSignal): Promise<Picture | undefined> {
    const store = this.host.pictures()
    if (store === undefined || !SHOWN.has(file.type)) return undefined
    const data = await this.client.file(agent, file.url, MAX_PICTURE, signal)
    if (data === undefined) return undefined
    return store.saveImage({ data, mediaType: file.type as Picture['mediaType'], name: file.name }).catch(() => undefined)
  }

  override resolveModel(provider: string, model: string): Promise<LlmResolvedModelInfo> {
    const id = model.startsWith(MODEL_PREFIX) ? model.slice(MODEL_PREFIX.length).split('@')[0]! : model
    const agent = this.catalog.agents.find(one => one.id === id)
    return Promise.resolve({ provider, id: model, name: agent?.name ?? model, inputModalities: this.takes(agent), context: { contextWindow: CONTEXT_WINDOW } })
  }

  /** The name of a file that is not shown here, leading to its run on the service's page. */
  private link(agent: string, file: GivenFile): string {
    const name = file.name.replace(/[\\[\]()<>`*_]/g, '\\$&')
    const run = /\/attachments\/([\w-]+)\//.exec(file.url)?.[1]
    return this.host.page && run ? `[${name}](${this.host.page.url}#/a/${encodeURIComponent(agent)}/runs/${run})` : name
  }

  async *stream(options: GenerateOptions): AsyncGenerator<StreamChunk> {
    const purpose = options.purpose as string | undefined
    if (purpose === 'session-title') {
      const title = titleFrom(options.messages)
      yield { type: 'block-start', index: 0, blockType: 'text' }
      yield { type: 'text-delta', index: 0, text: title }
      yield { type: 'block-end', index: 0, block: { type: 'text', text: title } }
      yield { type: 'finish', reason: { kind: 'stop' } }
      return
    }
    if (purpose === 'compaction') throw new LlmError('This agent keeps its own history, so there is nothing to compact', 'UNSUPPORTED_OPTION')
    if (purpose !== undefined || options.sessionId === undefined) {
      throw new LlmError('This agent answers chat messages only', 'UNSUPPORTED_OPTION')
    }

    const { agent, model } = parseModel(options.model)
    const signal = options.signal ?? new AbortController().signal
    const contextId = `dsh-${options.sessionId}`
    const { messages, pictures, history } = outgoing(options.messages, options.provider)
    const last = messages.at(-1)
    if (last === undefined) throw new LlmError('There is no new message for the agent', 'INVALID_REQUEST')
    const earlier = history !== '' && !await this.client.knows(agent, contextId, signal)
    const files = await this.sending(pictures, signal)
    if (signal.aborted) throw new LlmError('Stopped', 'ABORTED')

    const run = this.client.run({
      agent,
      contextId,
      messageId: last.id,
      text: last.text,
      files,
      metadata: { messages, ...(earlier ? { history } : {}), ...(model === undefined ? {} : { model }) },
    })
    const reply = new Reply()
    const given: GivenFile[] = []
    for await (const event of run.events(signal)) {
      if (event.kind === 'step') {
        yield* reply.step(event.step)
      } else if (event.kind === 'thought') {
        yield* reply.think(event.text)
      } else if (event.kind === 'text') {
        yield* event.append ? reply.append(event.text) : reply.replace(event.text)
      } else if (event.kind === 'file') {
        given.push(event.file)
      } else {
        if (event.state === 'question') yield* reply.ask(event.question)
        const shown: Picture[] = []
        const others: string[] = []
        for (const file of given) {
          const picture = await this.kept(agent, file, signal)
          if (picture) shown.push(picture)
          else others.push(this.link(agent, file))
        }
        if (others.length > 0) yield* reply.ask(`Files: ${others.join(', ')}`)
        yield* reply.close()
        yield* reply.pictures(shown)
        const usage = tokenUsage(event.usage)
        if (usage) yield { type: 'usage', usage }
        // Saved on a finished reply only, which is how a stopped turn's partial text is told apart.
        yield { type: 'finish', reason: { kind: 'stop' }, replayState: { response: { dock: 1 } } }
      }
    }
  }
}

const THOUGHT = 'thought'
/** Before each step, so that Agentry can tell steps from thoughts and say which one runs now. */
const STEP = '▸ '

/** The blocks of a reply: the steps as reasoning, then the answer, then its pictures. */
class Reply {
  private steps = ''
  /** The steps that began, by id, with how each is written. */
  private readonly labels = new Map<string, string>()
  /** The step whose line is the last one, so that its time can follow. */
  private at: string | undefined
  private sent = ''
  /** The answer as it should be kept. It differs from `sent` after the agent replaced streamed text. */
  private text = ''
  private started = false;

  private *told(text: string): Generator<StreamChunk> {
    if (this.steps === '') yield { type: 'block-start', index: 0, blockType: 'reasoning' }
    this.steps += text
    yield { type: 'reasoning-delta', index: 0, text }
  }

  private lineEnd(): string {
    return this.steps === '' || this.steps.endsWith('\n') ? '' : '\n'
  }

  /** "planner · 5s", and "executor › tools · 6s" for a part of a step. What is written cannot change, so the time comes after it. */
  *step({ id, name, parent, isOver, seconds }: Step): Generator<StreamChunk> {
    const known = id === undefined ? undefined : this.labels.get(id)
    if (isOver) {
      const time = seconds !== undefined && seconds >= 1 ? ` · ${Math.round(seconds)}s` : ''
      if (known === undefined || time === '') return
      if (this.at === id) yield* this.told(time)
      else yield* this.told(`${this.lineEnd()}${STEP}${known} done${time}`)
      this.at = undefined
      return
    }
    if (name === undefined || known !== undefined) return
    const above = parent === undefined ? undefined : this.labels.get(parent)
    const label = above === undefined ? name : `${above} › ${name}`
    if (id !== undefined) this.labels.set(id, label)
    this.at = id
    yield* this.told(`${this.lineEnd()}${STEP}${label}`)
  }

  /** What the agent thinks, as it comes. */
  *think(text: string): Generator<StreamChunk> {
    const goesOn = this.at === THOUGHT
    this.at = THOUGHT
    yield* this.told(goesOn ? text : `${this.lineEnd()}${text}`)
  }

  private *delta(text: string): Generator<StreamChunk> {
    if (text === '') return
    if (!this.started) yield { type: 'block-start', index: 1, blockType: 'text' }
    this.started = true
    this.sent += text
    yield { type: 'text-delta', index: 1, text }
  }

  *append(text: string): Generator<StreamChunk> {
    this.text += text
    yield* this.delta(text)
  }

  /**
   * The agent's final text. Deltas cannot be taken back: when it continues what streamed, send the rest. Otherwise
   * the live stream gets the new text after a blank line, and the saved block (`block-end` wins) holds the new text alone.
   */
  *replace(text: string): Generator<StreamChunk> {
    const before = this.text
    this.text = text
    if (text.startsWith(before)) yield* this.delta(text.slice(before.length))
    else if (!before.startsWith(text)) yield* this.delta(this.sent === '' ? text : `\n\n${text}`)
  }

  *ask(question: string): Generator<StreamChunk> {
    yield* this.append(this.text === '' ? question : `\n\n${question}`)
  }

  *pictures(shown: readonly Picture[]): Generator<StreamChunk> {
    for (const [at, attachment] of shown.entries()) {
      yield { type: 'block-start', index: 2 + at, blockType: 'image' }
      yield { type: 'block-end', index: 2 + at, block: { type: 'image', attachment } }
    }
  }

  *close(): Generator<StreamChunk> {
    if (this.steps !== '') yield { type: 'block-end', index: 0, block: { type: 'reasoning', text: this.steps } }
    if (this.started) yield { type: 'block-end', index: 1, block: { type: 'text', text: this.text } }
  }
}
