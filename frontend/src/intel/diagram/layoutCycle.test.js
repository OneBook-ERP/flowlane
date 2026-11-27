import { describe, it, expect } from 'vitest'
import graph from './fixtures/p2pGraph.json'
import { layoutCycle } from './layoutCycle.js'

describe('layoutCycle', () => {
  it('puts nodes fully inside their lane band', async () => {
    const out = await layoutCycle(graph)
    for (const n of out.nodes) {
      const band = out.lanes.find((l) => l.name === n.lane)
      expect(n.y).toBeGreaterThanOrEqual(band.y)
      expect(n.y + n.h).toBeLessThanOrEqual(band.y + band.height)
    }
  })

  it('renders Start first then follows graph.lanes order', async () => {
    const out = await layoutCycle(graph)
    expect(out.lanes.map((l) => l.name)).toEqual(['Start', 'Stock', 'Purchase', 'Accounts', 'Sales'])
    const ys = out.lanes.map((l) => l.y)
    expect([...ys].sort((a, b) => a - b)).toEqual(ys)
  })

  it('draws self loops above the node without sending them to ELK', async () => {
    const out = await layoutCycle(graph)
    const loops = graph.edges.filter((e) => e.from === e.to)
    expect(loops.length).toBeGreaterThan(0)
    for (const e of loops) {
      const node = out.nodes.find((n) => n.id === e.from)
      const edge = out.edges.find((x) => x.id === e.id)
      expect(edge.points.every((p) => p.y < node.y)).toBe(true)
    }
  })

  it('lets manual positions win', async () => {
    const out = await layoutCycle(graph, { manual: { 'Purchase Order': { x: 5, y: 7 } } })
    const n = out.nodes.find((x) => x.id === 'Purchase Order')
    expect([n.x, n.y]).toEqual([5, 7])
  })

  it('is deterministic', async () => {
    expect(await layoutCycle(graph)).toEqual(await layoutCycle(graph))
  })

  it('renders __new__ as a start shape', async () => {
    const out = await layoutCycle(graph)
    expect(out.nodes.find((n) => n.id === '__new__').shape).toBe('start')
  })
})
