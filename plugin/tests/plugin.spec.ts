/** The adapter against a real `dock serve` with plain-function agents. */

import { spawn, type ChildProcess } from 'node:child_process'
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { BlockAssembler, type GenerateOptions, type StreamChunk } from '@deepseek-ai/dsh-llm'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { DockAdapter, type Host } from '../src/adapter.ts'
import { Catalog } from '../src/catalog.ts'
import { DockClient } from '../src/client.ts'
import { InsideAgents, pageBase } from '../src/inside.ts'
import { outgoing } from '../src/messages.ts'
// @ts-expect-error plain module
import { proxy } from './proxy.mjs'

const here = fileURLToPath(new URL('.', import.meta.url))
const TOKEN = 't'.repeat(40)
const timing = { refusedMs: 300, refusedStepMs: 100, pollMs: 100 }

let root: string
let server: ChildProcess
let port: number

beforeAll(async () => {
  root = mkdtempSync(join(tmpdir(), 'agent-dock-'))
  cpSync(join(here, 'agents'), join(root, 'agents'), { recursive: true })
  port = await new Promise<number>((resolve) => {
    const probe = createServer().listen(0, '127.0.0.1', () => {
      const free = (probe.address() as { port: number }).port
      probe.close(() => resolve(free))
    })
  })
  const python = process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
  server = spawn(join(here, '../../.venv', python), ['-m', 'dock', 'serve', '--until-input-ends'], {
    env: {
      ...process.env, DOCK_TOKEN: TOKEN, DOCK_PORT: String(port),
      DOCK_AGENTS_DIR: join(root, 'agents'), DOCK_STATE_DIR: join(root, 'state'),
    },
    stdio: ['pipe', 'ignore', 'ignore'],
  })
  for (let i = 0; i < 1200; i++) {
    if (await fetch(`http://127.0.0.1:${port}/healthz`).then(r => r.ok, () => false)) return
    await new Promise(resolve => setTimeout(resolve, 50))
  }
  throw new Error('dock serve did not start')
}, 90_000) // Windows can take long for the first start

afterAll(async () => {
  const ended = new Promise(resolve => server.once('exit', resolve))
  server.stdin?.end() // a signal would not let it finish on Windows
  await ended
  rmSync(root, { recursive: true, force: true, maxRetries: 10 })
})

function adapter(at = port, token = TOKEN, host: Partial<Host> = {}): DockAdapter {
  const client = new DockClient(`http://127.0.0.1:${at}`, token, timing)
  return new DockAdapter(client, { agents: [], list: () => Promise.resolve([]) }, { pictures: () => undefined, ...host })
}

const user = (id: string, text: string, kind = 'user') => ({ id, role: 'user', source: { kind }, content: [{ type: 'text', text }] })
const reply = (text: string, finished: boolean) => ({
  id: `a-${text}`, role: 'assistant', content: [{ type: 'text', text }],
  source: { kind: 'model', provider: 'dock', model: 'dock/echo', ...(finished ? { replayState: { response: { dock: 1 } } } : {}) },
})

function request(agent: string, session: string, messages: unknown[], signal?: AbortSignal): GenerateOptions {
  return { provider: 'dock', model: `dock/${agent}`, sessionId: session, messages, ...(signal ? { signal } : {}) } as unknown as GenerateOptions
}

async function call(llm: DockAdapter, options: GenerateOptions) {
  const assembler = new BlockAssembler()
  const chunks: StreamChunk[] = []
  for await (const chunk of llm.stream(options)) {
    chunks.push(chunk)
    assembler.push(chunk)
  }
  const of = (type: string) => assembler.blocks().flatMap(b => b.type === type ? [(b as { text: string }).text] : []).join('')
  return { chunks, text: of('text'), steps: of('reasoning') }
}

const lines = (file: string): string[] => existsSync(join(root, 'agents', file)) ? readFileSync(join(root, 'agents', file), 'utf8').trim().split('\n') : []

describe('what is sent', () => {
  it('takes the caller words since the last finished reply, not a stopped one, a note or harness context', () => {
    const noted = { ...user('u3', 'three'), content: [{ type: 'text', text: 'note', agentryNote: true }, { type: 'text', text: 'three' }] }
    const sent = outgoing([
      user('u1', 'one'), reply('first', true),
      user('u2', 'two'), user('c', 'the time is now', 'runtime-context'), reply('half a', false), noted,
    ] as never, 'dock')
    expect(sent.messages).toEqual([{ id: 'u2', text: 'two' }, { id: 'u3', text: 'three' }])
    expect(sent.history).toBe('User: one\n\nAssistant: first')
  })
})

describe('against a real service', () => {
  it('streams steps and text, and keeps one conversation per session', async () => {
    const first = await call(adapter(), request('echo', 's1', [user('u1', 'hello there')]))
    expect(first.steps).toBe('▸ think\n▸ answer')
    expect(first.text).toBe('Message 1: hello there')
    expect(first.chunks.filter(c => c.type === 'text-delta').length).toBeGreaterThan(1)
    const fork = await call(adapter(), request('echo', 's2', [user('u1', 'hello there'), reply('x', true), user('u9', 'again')]))
    expect(fork.text).toMatch(/^Message 1: Earlier in this conversation:\nUser: hello there/)
  }, 30_000)

  it('tells the parts of a step, and how long each took', async () => {
    const { steps } = await call(adapter(), request('nested', 'n1', [user('u1', 'go')]))
    // a slow computer may need a second more
    expect(steps).toMatch(/^▸ plan\n▸ research\n▸ research › search · [12]s\n▸ research › read\n▸ research done · [1-3]s$/)
  }, 30_000)

  it('cancels a stop made before the task id is known, then answers the next message', async () => {
    await call(adapter(), request('slow', 'warm', [user('w', 'warm up 0')])) // the agent process is up
    const stop = new AbortController()
    const stopped = call(adapter(), request('slow', 's3', [user('u1', 'take 2')], stop.signal))
    setTimeout(() => stop.abort(), 1)
    await expect(stopped).rejects.toThrow('Stopped')
    await new Promise(resolve => setTimeout(resolve, 2500))
    expect(lines('slow/log.txt')).not.toContain("end 'take 2'")
    const next = await call(adapter(), request('slow', 's3', [user('u1', 'take 2'), user('u2', 'take 0')]))
    expect(next.text).toMatch(/^Done: /)
  }, 30_000)

  it('finds the result of a run whose stream dropped, without running it twice', async () => {
    const through = await proxy(port)
    setTimeout(() => through.cut(), 1500)
    const done = await call(adapter(through.port), request('writer', 's4', [user('u1', 'one line')]))
    through.close()
    expect(done.text).toBe('Written: one line')
    expect(lines('writer/written.txt')).toEqual(['one line'])
    expect(done.chunks.find(c => c.type === 'usage')).toMatchObject({ usage: { inputTokens: 20, outputTokens: 5 } })
  }, 30_000)

  it('says why a run failed, and when the service refuses or is away', async () => {
    await expect(call(adapter(), request('failing', 's5', [user('u1', 'fail')]))).rejects.toThrow(/^The invoice could not be read$/)
    await expect(call(adapter(port, 'x'.repeat(40)), request('echo', 's6', [user('u1', 'hi')]))).rejects.toThrow('Agent dock refused the token')
    await expect(call(adapter(1), request('echo', 's7', [user('u1', 'hi')]))).rejects.toThrow('Agent dock is not reachable')
    await expect(call(adapter(), { ...request('echo', 's8', []), purpose: 'compaction' } as never)).rejects.toThrow('nothing to compact')
  }, 30_000)

  it('keeps the agent list while the service is away, and says why nothing answers', async () => {
    const file = join(root, 'cache.json')
    const events = { changed: () => {}, warn: () => {} }
    await new Catalog(new DockClient(`http://127.0.0.1:${port}`, TOKEN, timing), file, events).list()
    const client = new DockClient('http://127.0.0.1:1', TOKEN, timing)
    const away = new Catalog(client, file, events)
    const offline = await away.list()
    expect(offline.map(a => a.id)).toEqual(['echo', 'failing', 'nested', 'painter', 'slow', 'writer'])
    await away.refresh()
    expect((await new DockAdapter(client, away).listModels('dock'))[0]).toMatchObject({ id: 'dock/echo', badge: { text: 'Agent dock is not reachable', tone: 'warning' } })
  }, 30_000)

  it('shows what an agent is made of, with the address of its page, and says why it cannot', async () => {
    const signal = AbortSignal.timeout(20_000)
    const client = new DockClient(`http://127.0.0.1:${port}`, TOKEN, timing)
    const catalog = new Catalog(client, join(root, 'inside.json'), { changed: () => {}, warn: () => {} })
    const agents = new InsideAgents(client, catalog, pageBase(`http://127.0.0.1:${port}`, undefined))
    expect(await agents.list()).toContainEqual({ id: 'echo', framework: 'langgraph', model: '' })
    const echo = await agents.describe('echo', { signal }) as { view: any; page: unknown }
    expect(echo.view.graph.nodes.map((n: any) => n.id)).toEqual(expect.arrayContaining(['think', 'answer']))
    expect(echo.page).toEqual({ url: `http://127.0.0.1:${port}/#/a/echo`, local: true })
    expect(await agents.describe('gone', { signal })).toEqual({ error: 'Agent dock no longer has this agent', gone: true })
    const away = new InsideAgents(new DockClient('http://127.0.0.1:1', TOKEN, timing), catalog)
    expect(await away.describe('echo', { signal })).toEqual({ error: 'Agent dock is not reachable' })
    expect(await agents.describe('echo', { signal: AbortSignal.abort() })).toEqual({ error: expect.stringContaining('Try again') })
  }, 30_000)

  it('gives a page address only when a browser could open it', () => {
    expect(pageBase('http://10.0.0.5:8790', undefined)).toBeUndefined()
    expect(pageBase('http://10.0.0.5:8790', 'https://user:secret@dock.example.com/page/')).toEqual({ url: 'https://dock.example.com/page/', local: false })
    expect(pageBase('http://127.0.0.1:8790', 'javascript:alert(1)')).toBeUndefined()
  })
})

describe('pictures and files', () => {
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64')
  const attachment = { attachmentId: 'sha256:1', mediaType: 'image/png', bytes: PNG.length, width: 1, height: 1, name: 'mine.png' }
  const saved: unknown[] = []
  const pictures = {
    readImage: () => Promise.resolve({ ref: attachment, data: PNG }),
    saveImage: (input: { mediaType: string; name?: string; data: Uint8Array }) => {
      saved.push(input)
      return Promise.resolve({ ...attachment, name: input.name })
    },
  }
  const seen = { id: 'u1', role: 'user', source: { kind: 'user' }, content: [{ type: 'image', attachment }, { type: 'image', attachment, offloaded: true }] }

  it('takes pictures of the caller to the agent, and brings back what it gives', async () => {
    const llm = adapter(port, TOKEN, { pictures: () => pictures, page: { url: 'http://dock.test/', local: true } } as never)
    const done = await call(llm, request('painter', 'p1', [seen, user('u2', 'look')]))
    const link = /\[table\.csv\]\(http:\/\/dock\.test\/#\/a\/painter\/runs\/[\w-]+\)/
    expect(done.text).toMatch(/^look: mine\.png image\/png/)
    expect(done.text).toMatch(link)
    expect(done.text).not.toContain('dot.png')
    expect(saved).toEqual([{ data: new Uint8Array(PNG), mediaType: 'image/png', name: 'dot.png' }])
    expect(done.chunks.filter(c => c.type === 'block-end').map(c => (c as any).block)).toContainEqual({ type: 'image', attachment: { ...attachment, name: 'dot.png' } })
    expect(done.chunks.at(-1)?.type).toBe('finish')
  }, 30_000)

  it('names what it cannot show, and offers pictures only for agents that take them', async () => {
    const done = await call(adapter(), request('painter', 'p2', [user('u1', 'look')]))
    expect(done.text).toMatch(/dot\.png[\s\S]*table\.csv/)
    const client = new DockClient(`http://127.0.0.1:${port}`, TOKEN, timing)
    const catalog = new Catalog(client, join(root, 'pictures.json'), { changed: () => {}, warn: () => {} })
    const models = await new DockAdapter(client, catalog, { pictures: () => pictures } as never).listModels('dock')
    expect(models.find(m => m.id === 'dock/painter')?.inputModalities).toEqual(['text', 'image'])
    expect(models.find(m => m.id === 'dock/echo')?.inputModalities).toEqual(['text'])
    expect((await new DockAdapter(client, catalog, { pictures: () => undefined }).listModels('dock')).find(m => m.id === 'dock/painter')?.inputModalities).toEqual(['text'])
  }, 30_000)

  it('asks only the service for a file, whatever its address says', async () => {
    const asked: string[] = []
    const fake = createServer((req, res) => { asked.push(req.url!); res.writeHead(404).end() })
    await new Promise<void>(resolve => fake.listen(0, '127.0.0.1', resolve))
    const client = new DockClient(`http://127.0.0.1:${(fake.address() as { port: number }).port}`, TOKEN, timing)
    const file = (url: string) => client.file('painter', url, 1000, AbortSignal.timeout(1000))
    expect(await file('http://elsewhere.test/agents/painter/attachments/r1/f1')).toBeUndefined()
    expect(await file('http://127.0.0.1/agents/painter/files/agent.yaml')).toBeUndefined()
    fake.close()
    expect(asked).toEqual(['/agents/painter/attachments/r1/f1'])
  })
})

describe('a connection lost before the task id', () => {
  it('sends the same message again, and waits while the service says busy', async () => {
    const bodies: string[] = []
    const fake = createServer((req, res) => {
      let body = ''
      req.on('data', (d) => { body += d }).on('end', () => {
        bodies.push(JSON.stringify(JSON.parse(body).params.message.metadata))
        if (bodies.length === 1) return void req.socket.destroy()
        const state = bodies.length === 2 ? 'TASK_STATE_REJECTED' : 'TASK_STATE_COMPLETED'
        const message = bodies.length === 2 ? { parts: [{ text: 'This conversation is busy with an earlier message' }] } : undefined
        res.writeHead(200, { 'content-type': 'text/event-stream' })
        res.end(`data: ${JSON.stringify({ result: { statusUpdate: { status: { state, message } } } })}\n\n`)
      })
    })
    await new Promise<void>(resolve => fake.listen(0, '127.0.0.1', resolve))
    await call(adapter((fake.address() as { port: number }).port), request('echo', 's10', [user('u1', 'hi')]))
    fake.close()
    expect(bodies).toHaveLength(3)
    expect(new Set(bodies).size).toBe(1)
  })
})

describe('a replaced reply', () => {
  it('keeps the final text when it does not continue what streamed', async () => {
    const event = (result: unknown) => `data: ${JSON.stringify({ jsonrpc: '2.0', id: 1, result })}\n\n`
    const artifact = (text: string, append: boolean) => event({ artifactUpdate: { artifact: { parts: [{ text }] }, append } })
    const fake = createServer((_req, res) => {
      res.writeHead(200, { 'content-type': 'text/event-stream' })
      res.end(event({ task: { id: 't' } }) + artifact('draft', false) + artifact('final answer', false)
        + event({ statusUpdate: { status: { state: 'TASK_STATE_COMPLETED' }, metadata: { usage: { input_tokens: 10, output_tokens: 3, cached_tokens: 4 } } } }))
    })
    await new Promise<void>(resolve => fake.listen(0, '127.0.0.1', resolve))
    const done = await call(adapter((fake.address() as { port: number }).port), request('echo', 's9', [user('u1', 'hi')]))
    fake.close()
    expect(done.text).toBe('final answer')
    expect(done.chunks.flatMap(c => c.type === 'text-delta' ? [c.text] : []).join('')).toBe('draft\n\nfinal answer')
    expect(done.chunks.find(c => c.type === 'usage')).toMatchObject({ usage: { inputTokens: 6, cacheReadTokens: 4, outputTokens: 3, totalTokens: 13 } })
  })
})
