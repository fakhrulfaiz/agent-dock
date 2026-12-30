import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

const root = mkdtempSync(join(tmpdir(), 'dock workspace '))
process.env.HOME = process.env.USERPROFILE = root
const w = await import('../workspace.mjs')
const agent = (folder, id) => { mkdirSync(join(folder, id, '.venv'), { recursive: true }); writeFileSync(join(folder, id, 'agent.yaml'), `name: ${id}`); writeFileSync(join(folder, id, '.venv', 'x'), '') }
const fresh = (name) => { const one = join(root, name); mkdirSync(one, { recursive: true }); return one }

test('a folder with other things gets one of ours, and its own places are refused', () => {
  const data = fresh('data'), program = fresh('program'), docs = fresh('docs'), empty = fresh('empty')
  writeFileSync(join(docs, 'letter.txt'), '')
  assert.equal(w.placeIn(docs), join(docs, 'agent-dock'))
  assert.equal(w.placeIn(empty), empty)
  assert.equal(w.hindrance(join(docs, 'agent-dock'), { data, program }), null)
  assert.equal(existsSync(join(docs, 'agent-dock')), false) // only a look
  assert.match(w.hindrance(join(data, 'x'), { data, program }), /itself/)
  assert.match(w.hindrance('\\\\wsl.localhost\\Ubuntu\\x', { data, program }), /Choose/)
  assert.match(w.hindrance(process.platform === 'win32' ? 'Q:\\x' : '/proc/x', { data, program }), /no such drive|may not write/)
  assert.match(w.hindrance(join(docs, 'letter.txt'), { data, program }), /not a folder/)
})

test('each folder keeps its own conversations, and moving takes them along', () => {
  const data = fresh('data2'), one = fresh('one'), two = join(root, 'two')
  agent(one, 'shop')
  assert.equal(w.current(data), null)
  w.use(data, one)
  const { state } = w.current(data)
  w.use(data, fresh('other'))
  assert.notEqual(w.current(data).state, state)
  w.use(data, one)
  assert.equal(w.current(data).state, state)
  assert.throws(() => w.move(data, one, join(one, 'deeper')), /inside/)
  assert.deepEqual(w.move(data, one, two), [])
  assert.deepEqual(w.current(data), { folder: two, state, missing: false })
  assert.equal(readFileSync(join(two, 'shop', 'agent.yaml'), 'utf8'), 'name: shop')
  assert.equal(existsSync(join(two, 'shop', '.venv')) || existsSync(join(one, 'shop')), false)
  const full = fresh('full')
  writeFileSync(join(full, 'mine.txt'), '')
  assert.throws(() => w.move(data, two, full), /not empty/)
  assert.equal(w.current(data).folder, two)
})

test('the first version goes on as it was', () => {
  const data = fresh('data3')
  mkdirSync(join(data, 'state'))
  agent(w.USUAL, 'mine')
  writeFileSync(join(data, 'settings.json'), '{"port":8800}')
  assert.deepEqual(w.current(data), { folder: w.USUAL, state: join(data, 'state'), missing: false })
  assert.equal(w.readSettings(data).port, 8800)
})
