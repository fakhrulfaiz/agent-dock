import { describe, expect, it } from 'vitest'
import { agentRows } from '../src/catalog.ts'

const offers = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `m${i}`, name: `Model ${i}` }))

describe('the models of a coding agent', () => {
  it('are those its program tells, unless it names some or tells hundreds', () => {
    expect(agentRows([{ id: 'a', models: [], offers: offers(2) }])[0]).toMatchObject({ models: ['m0', 'm1'], names: { m0: 'Model 0' } })
    expect(agentRows([{ id: 'a', models: ['m1'], offers: offers(2) }])[0]!.models).toEqual(['m1'])
    expect(agentRows([{ id: 'a', models: [], offers: offers(359) }])[0]!.models).toEqual([])
    const kept = agentRows([{ id: 'a', models: [], offers: offers(1) }])
    expect(agentRows(JSON.parse(JSON.stringify(kept)))).toEqual(kept)
  })
})
