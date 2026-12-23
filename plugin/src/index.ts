/** DSH plugin: every agent of an agent-dock service is a model of provider "dock". */

import { homedir } from 'node:os'
import { join } from 'node:path'
import type { Context } from '@deepseek-ai/cordis'
import type { StreamChunk } from '@deepseek-ai/dsh-llm'
import { DockAdapter, MODEL_PREFIX, PROVIDER, type Pictures } from './adapter.ts'
import { Catalog } from './catalog.ts'
import { DockClient, UNREACHABLE } from './client.ts'
import { InsideAgents, pageBase, SERVICE } from './inside.ts'

export const name = 'agent-dock'
export const inject = ['llm']

const REFRESH_MS = 30_000

export interface Config {
  url?: string
  token?: string
  /** The address of the service's page as a browser reaches it. */
  pageUrl?: string
}

export function apply(ctx: Context, config: Config = {}): void {
  const url = (config.url ?? process.env['AGENT_DOCK_URL'])?.replace(/\/+$/, '')
  const token = config.token ?? process.env['AGENT_DOCK_TOKEN']
  if (!url || !token) return

  const home = process.env['DSH_HOME'] || join(homedir(), '.dsh')
  const client = new DockClient(url, token)
  const catalog = new Catalog(client, join(home, 'agent-dock-agents.json'), {
    changed: () => { ctx.emit('llm/models-updated', PROVIDER) },
    warn: (message) => { ctx.get('logger')?.warn(`agent-dock: ${message}`) },
  })
  const page = pageBase(url, config.pageUrl ?? process.env['AGENT_DOCK_PAGE_URL'])
  // Asked each time, as the store may start after this plugin. Without one, everything stays text.
  const pictures = (): Pictures | undefined => (ctx as unknown as { get(name: string): unknown }).get('attachments') as Pictures | undefined
  ctx.llm.registerAdapter([PROVIDER], new DockAdapter(client, catalog, { pictures, ...(page ? { page } : {}) }))
  ctx.provide(SERVICE, new InsideAgents(client, catalog, page))

  // A dock model never runs elsewhere: a caller that fell back to another provider (the agent is not listed) gets the failure.
  ctx.on('llm/stream', (options, next) => {
    if (options.provider === PROVIDER || !options.model.startsWith(MODEL_PREFIX)) return next()
    return (async function* (): AsyncGenerator<StreamChunk> {
      yield { type: 'finish', reason: { kind: 'error', failure: { message: UNREACHABLE, code: 'NO_ADAPTER' } } }
    })()
  }, { global: true })

  ctx.effect(() => {
    void catalog.refresh()
    const timer = setInterval(() => void catalog.refresh(), REFRESH_MS)
    timer.unref()
    return () => clearInterval(timer)
  }, 'agent-dock.refresh')
}
