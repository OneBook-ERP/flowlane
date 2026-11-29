import { describe, it, expect } from 'vitest'
import graph from './fixtures/p2pGraph.json'
import { layoutCycle } from './layoutCycle.js'

const STATUSES = [
  ['Qualification', 1, 'Open'],
  ['Demo/Making', 2, 'Ongoing'],
  ['Proposal/Quotation', 3, 'Ongoing'],
  ['Won', 6, 'Won'],
  ['Lost', 7, 'Lost'],
]

function dealGraph() {
  const status = STATUSES.map(([s, position, type]) => ({ id: `CRM Deal·${s}`, label: `CRM Deal · ${s}`, lane: 'Sales', status: { position, type } }))
  const nodes = [{ id: '__new__', label: 'New', lane: 'Start' }, { id: 'CRM Lead', label: 'CRM Lead', lane: 'Sales' }, ...status.reverse(), { id: 'Quotation', label: 'Quotation', lane: 'Sales' }]
  const e = (from, to) => ({ id: `${from}>${to}`, from, to, kind: 'Status Change', in_variant: true })
  const d = (s) => `CRM Deal·${s}`
  return {
    lanes: ['Start', 'Sales'],
    nodes,
    edges: [
      e('__new__', d('Qualification')),
      e('CRM Lead', d('Qualification')),
      e(d('Qualification'), d('Demo/Making')),
      e(d('Demo/Making'), d('Proposal/Quotation')),
      e(d('Proposal/Quotation'), d('Won')),
      e(d('Qualification'), d('Lost')),
      e(d('Lost'), d('Qualification')),
      e(d('Won'), 'Quotation'),
    ],
  }
}

describe('state-machine layout', () => {
  it('lays status nodes in position order', async () => {
    const out = await layoutCycle(dealGraph())
    const x = (s) => out.nodes.find((n) => n.id === `CRM Deal·${s}`).x
    expect(x('Qualification')).toBeLessThan(x('Demo/Making'))
    expect(x('Demo/Making')).toBeLessThan(x('Proposal/Quotation'))
    expect(x('Proposal/Quotation')).toBeLessThan(x('Won'))
    const lead = out.nodes.find((n) => n.id === 'CRM Lead')
    const quote = out.nodes.find((n) => n.id === 'Quotation')
    expect(lead.x).toBeLessThan(x('Qualification'))
    expect(quote.x).toBeGreaterThan(x('Won'))
  })

  it('stacks terminal statuses in one column', async () => {
    const out = await layoutCycle(dealGraph())
    const won = out.nodes.find((n) => n.id === 'CRM Deal·Won')
    const lost = out.nodes.find((n) => n.id === 'CRM Deal·Lost')
    expect(Math.abs(won.x - lost.x)).toBeLessThan(1)
    expect(won.y).toBeLessThan(lost.y)
    for (const a of out.nodes) for (const b of out.nodes) {
      if (a === b || a.lane !== b.lane) continue
      const overlap = a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
      expect(overlap).toBe(false)
    }
    const back = out.edges.find((e) => e.id === 'CRM Deal·Lost>CRM Deal·Qualification')
    expect(back.points[1].y).toBeGreaterThan(lost.y + lost.h) // back-move routed below
  })

  it('leaves graphs without status nodes unchanged', async () => {
    const out = await layoutCycle(graph)
    const again = await layoutCycle(JSON.parse(JSON.stringify(graph)))
    expect(out).toEqual(again)
    expect(out.nodes.every((n) => n.w !== 190)).toBe(true)
  })
})
