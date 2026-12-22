/**
 * What an agent is made of, for a host that wants to show it. Offered as the optional service
 * `outside-agents:dock`: a host looks it up by the provider's id and does without it when it is not there.
 */

import { LlmError } from '@deepseek-ai/dsh-llm'
import type { Catalog } from './catalog.ts'
import { UNREACHABLE, type DockClient } from './client.ts'

export const SERVICE = 'outside-agents:dock'

const MAX_BYTES = 8 * 1024 * 1024
const SLOW = 'The agent is still getting ready. Try again in a moment.'

/** Where a person changes the agent. `local`: only a browser on the service's own computer can open it. */
export interface AgentPage {
  url: string
  local: boolean
}

/** `view` is the service's own answer, unchecked. `error` is a sentence for a person. */
export type Inside = { view: unknown; page?: AgentPage } | { error: string; gone?: true }

const LOOPBACK = /^(localhost|127(\.\d+){3}|\[::1\])$/

/** The base address of the service's page: the one that was set, else the service's own when it is on this computer. */
export function pageBase(service: string, page: string | undefined): AgentPage | undefined {
  try {
    const url = new URL(page || service)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return undefined
    const local = !page
    if (local && !LOOPBACK.test(url.hostname)) return undefined
    return { url: `${url.origin}${url.pathname.replace(/\/*$/, '/')}`, local }
  } catch {
    return undefined
  }
}

export class InsideAgents {
  constructor(private readonly client: DockClient, private readonly catalog: Pick<Catalog, 'list' | 'refresh'>, private readonly page?: AgentPage) {}

  /** What the model list has no place for, by agent. */
  async list(): Promise<Array<{ id: string; framework: string; model: string }>> {
    return (await this.catalog.list()).map(({ id, framework, model }) => ({ id, framework, model }))
  }

  /** Never throws. `refresh` looks again although the agent's files are the same. */
  async describe(id: string, options: { signal: AbortSignal; refresh?: boolean }): Promise<Inside> {
    try {
      const response = await this.client.fetch(`/agents/${encodeURIComponent(id)}/inside${options.refresh ? '?fresh' : ''}`, options.signal, undefined, false, [404])
      if (response.status === 404) return { error: 'Agent dock no longer has this agent', gone: true }
      const view: unknown = JSON.parse(this.client.clean(await text(response)))
      if (options.refresh) await this.catalog.refresh() // the list may still say it was away
      return { view, ...(this.page ? { page: { ...this.page, url: `${this.page.url}#/a/${encodeURIComponent(id)}` } } : {}) }
    } catch (error) {
      if (options.signal.aborted) return { error: SLOW }
      if (error instanceof SyntaxError) return { error: 'Agent dock gave an answer that cannot be read' }
      return { error: error instanceof LlmError ? error.message : UNREACHABLE }
    }
  }
}

async function text(response: Response): Promise<string> {
  const decoder = new TextDecoder()
  let found = '', size = 0
  for await (const chunk of response.body as AsyncIterable<Uint8Array>) {
    size += chunk.length
    if (size > MAX_BYTES) throw new LlmError('This agent is too large to show', 'SERVER')
    found += decoder.decode(chunk, { stream: true })
  }
  return found + decoder.decode()
}
