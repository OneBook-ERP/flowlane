import { describe, it, expect } from 'vitest'
import graph from './fixtures/p2pGraph.json'
import { layoutCycle } from './layoutCycle.js'

describe('layoutCycle', () => {
  it('keeps box positions when core Code edges are added', async () => {
    const base = await layoutCycle(graph)
    const ids = graph.nodes.map((n) => n.id).filter((id) => id !== '__new__')
    const core = { id: 'code1', from: ids.at(-1), to: ids[0], kind: 'Code', is_custom_app: false, in_variant: false }
    const out = await layoutCycle({ ...graph, edges: [...graph.edges, core] })
    expect(out.nodes.map((n) => [n.id, n.x, n.y])).toEqual(base.nodes.map((n) => [n.id, n.x, n.y]))
    expect(out.edges.some((e) => e.ids.includes('code1'))).toBe(true) // still drawable when the filter is on
  })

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

  it('keeps self loops out of edges and returns them as node badges', async () => {
    const out = await layoutCycle(graph)
    const loops = graph.edges.filter((e) => e.from === e.to)
    expect(loops.length).toBeGreaterThan(0)
    expect(out.edges.some((e) => loops.some((l) => l.id === e.id))).toBe(false)
    for (const l of loops) {
      const node = out.nodes.find((n) => n.id === l.from)
      const badge = node.badges.find((b) => b.loop === (l.loop || 'rework'))
      expect(badge.edgeIds).toContain(l.id)
    }
  })

  it('emits bezier edges with a path and distinct parallel curves', async () => {
    const out = await layoutCycle(graph)
    for (const e of out.edges) {
      expect(e.points).toHaveLength(4)
      expect(e.path).toMatch(/^M .* C /)
    }
  })

  it('merges edges with the same from/to into one visual edge', async () => {
    const out = await layoutCycle(graph)
    const pairs = graph.edges.filter((e) => e.from !== e.to).map((e) => `${e.from}>${e.to}`)
    expect(out.edges).toHaveLength(new Set(pairs).size)
    const two = {
      ...graph,
      edges: [
        { id: 'b', from: 'Purchase Order', to: 'Purchase Receipt', kind: 'x', in_variant: false },
        { id: 'a', from: 'Purchase Order', to: 'Purchase Receipt', kind: 'y', in_variant: true },
      ],
    }
    const merged = (await layoutCycle(two)).edges
    expect(merged).toHaveLength(1)
    expect(merged[0]).toMatchObject({ id: 'a', ids: ['a', 'b'], count: 2, kind: 'y', in_variant: true })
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

  it('places a node whose lane is not in graph.lanes inside a band', async () => {
    const g = {
      ...graph,
      nodes: [...graph.nodes, { id: 'Ghost', label: 'Ghost', lane: 'Unlisted' }],
    }
    const out = await layoutCycle(g)
    const n = out.nodes.find((x) => x.id === 'Ghost')
    const band = out.lanes.find((l) => l.name === 'Unlisted')
    expect(n.y).toBeGreaterThanOrEqual(band.y)
    expect(n.y + n.h).toBeLessThanOrEqual(band.y + band.height)
  })

  it('keeps lane min height 120 and a layer gap of at least 120 (x distance 280)', async () => {
    const out = await layoutCycle(graph)
    for (const l of out.lanes) expect(l.height).toBeGreaterThanOrEqual(120)
    const boxes = out.nodes.filter((n) => n.shape === 'box').sort((a, b) => a.x - b.x)
    for (let i = 1; i < boxes.length; i++) {
      const dx = boxes[i].x - boxes[i - 1].x
      if (dx > 1) expect(dx).toBeGreaterThanOrEqual(280)
    }
  })

  it('puts the edge label at bezier t=0.5', async () => {
    const out = await layoutCycle(graph)
    for (const e of out.edges) {
      const [a, b, c, d] = e.points
      expect(e.labelX).toBeCloseTo((a.x + 3 * b.x + 3 * c.x + d.x) / 8, 5)
      expect(e.labelY).toBeCloseTo((a.y + 3 * b.y + 3 * c.y + d.y) / 8, 5)
    }
  })

  it('gives backward out and in ports on one node distinct bottom x', async () => {
    const mk = (id) => ({ id, label: id, lane: 'L' })
    const edge = (id, from, to) => ({ id, from, to, kind: 'k', in_variant: true })
    const g = {
      lanes: ['L'],
      nodes: [mk('A'), mk('B'), mk('C')],
      edges: [edge('e1', 'A', 'B'), edge('e2', 'B', 'C'), edge('e3', 'B', 'A'), edge('e4', 'C', 'B')],
    }
    const out = await layoutCycle(g)
    const outEdge = out.edges.find((e) => e.id === 'e3')
    const inEdge = out.edges.find((e) => e.id === 'e4')
    expect(outEdge.points[0].x).not.toBeCloseTo(inEdge.points[3].x, 1)
  })
})
