/** Provider "dock": one model call is one A2A message to one agent. */

import { LlmAdapter, LlmError, resolveRetryPolicy } from '@deepseek-ai/dsh-llm'
import type {
  GenerateOptions, LlmModelInfo, LlmProviderInfo, LlmResolvedModelInfo, ResolvedRetryPolicy, StreamChunk, TokenUsage,
} from '@deepseek-ai/dsh-llm'
import type { Catalog } from './catalog.ts'
import type { DockClient } from './client.ts'
import { outgoing, titleFrom } from './messages.ts'

export const PROVIDER = 'dock'
export const MODEL_PREFIX = 'dock/'
/** Large enough that DSH never compacts: the agent keeps its own history. */
const CONTEXT_WINDOW = 100_000_000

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
  constructor(private readonly client: DockClient, private readonly catalog: Pick<Catalog, 'list' | 'agents'> & Partial<Pick<Catalog, 'offline'>>) {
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
        models.set(id, { provider, id, name, ...(agent.description === '' ? {} : { description: agent.description }), inputModalities: ['text'], ...(problem ? { badge: { text: problem, tone: 'warning' } } : {}) })
      }
      row(`${MODEL_PREFIX}${agent.id}`, agent.name)
      for (const model of agent.models) row(`${MODEL_PREFIX}${agent.id}@${model}`, `${agent.name} (${model})`)
    }
    return [...models.values()]
  }

  override resolveModel(provider: string, model: string): Promise<LlmResolvedModelInfo> {
    const id = model.startsWith(MODEL_PREFIX) ? model.slice(MODEL_PREFIX.length).split('@')[0]! : model
    const name = this.catalog.agents.find(agent => agent.id === id)?.name ?? model
    return Promise.resolve({ provider, id: model, name, inputModalities: ['text'], context: { contextWindow: CONTEXT_WINDOW } })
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
    const { messages, history } = outgoing(options.messages, options.provider)
    const last = messages.at(-1)
    if (last === undefined) throw new LlmError('There is no new message for the agent', 'INVALID_REQUEST')
    const earlier = history !== '' && !await this.client.knows(agent, contextId, signal)
    if (signal.aborted) throw new LlmError('Stopped', 'ABORTED')

    const run = this.client.run({
      agent,
      contextId,
      messageId: last.id,
      text: last.text,
      metadata: { messages, ...(earlier ? { history } : {}), ...(model === undefined ? {} : { model }) },
    })
    const reply = new Reply()
    for await (const event of run.events(signal)) {
      if (event.kind === 'step') {
        yield* reply.step(event.name)
      } else if (event.kind === 'text') {
        yield* event.append ? reply.append(event.text) : reply.replace(event.text)
      } else {
        if (event.state === 'question') yield* reply.ask(event.question)
        yield* reply.close()
        const usage = tokenUsage(event.usage)
        if (usage) yield { type: 'usage', usage }
        // Saved on a finished reply only, which is how a stopped turn's partial text is told apart.
        yield { type: 'finish', reason: { kind: 'stop' }, replayState: { response: { dock: 1 } } }
      }
    }
  }
}

/** The two blocks of a reply: the steps as reasoning, then the answer. */
class Reply {
  private steps = ''
  private sent = ''
  /** The answer as it should be kept. It differs from `sent` after the agent replaced streamed text. */
  private text = ''
  private started = false;

  *step(name: string): Generator<StreamChunk> {
    if (this.steps === '') yield { type: 'block-start', index: 0, blockType: 'reasoning' }
    const line = `${name}\n`
    this.steps += line
    yield { type: 'reasoning-delta', index: 0, text: line }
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

  *close(): Generator<StreamChunk> {
    if (this.steps !== '') yield { type: 'block-end', index: 0, block: { type: 'reasoning', text: this.steps } }
    if (this.started) yield { type: 'block-end', index: 1, block: { type: 'text', text: this.text } }
  }
}
