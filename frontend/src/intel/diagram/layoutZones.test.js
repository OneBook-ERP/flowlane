import { describe, it, expect } from 'vitest'
import { layoutZones } from './layoutZones.js'

const dt = (name, tx = true, n = 1) => ({ name, is_transaction: tx, used: n > 0, doc_count: n })
const mod = (name, used = true, doctypes = [dt(`${name} Doc`)]) => ({ name, app: 'erpnext', used, doc_count: used ? 5 : 0, doctypes, more_doctypes: 0 })
const landscape = {
  modules: ['Selling', 'Stock', 'Accounts', 'Buying', 'Manufacturing', 'CRM', 'HR'].map((n) => mod(n)),
  handoffs: [
    { from_module: 'CRM', to_module: 'Selling', label: 'Lead → Quotation, x', used: true },
    { from_module: 'Selling', to_module: 'Stock', label: 'Sales Order → Delivery Note', used: true },
    { from_module: 'Stock', to_module: 'Accounts', label: 'a → b', used: true },
    { from_module: 'Buying', to_module: 'Stock', label: 'c → d', used: false },
  ],
  cycles: [],
  apps: ['erpnext'],
}
const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

describe('layoutZones', () => {
  it('has no zone overlap', () => {
    const { zones } = layoutZones(landscape, { columns: 3 })
    for (const a of zones) for (const b of zones) if (a !== b) expect(overlap(a, b)).toBe(false)
  })
  it('places hand-off pairs next to each other when possible', () => {
    const { zones } = layoutZones(landscape, { columns: 3 })
    const at = Object.fromEntries(zones.map((z) => [z.module, z]))
    for (const [a, b] of [['CRM', 'Selling'], ['Selling', 'Stock'], ['Stock', 'Accounts']]) {
      expect(Math.abs(at[a].col - at[b].col) + Math.abs(at[a].row - at[b].row)).toBe(1)
    }
  })
  it('is deterministic and independent of input order', () => {
    const a = layoutZones(landscape)
    const b = layoutZones({ ...landscape, modules: [...landscape.modules].reverse() })
    expect(JSON.stringify(b)).toBe(JSON.stringify(a))
  })
  it('keeps cards inside zones, transactions first, capped with a +more count', () => {
    const many = mod('Big', true, [dt('M1', false), ...Array.from({ length: 7 }, (_, i) => dt(`T${i}`))])
    const { zones } = layoutZones({ modules: [many], handoffs: [] })
    const z = zones[0]
    expect(z.cards).toHaveLength(6)
    expect(z.cards[0].is_transaction).toBe(true)
    expect(z.more).toBe(2)
    for (const c of z.cards) expect(c.y + c.h).toBeLessThanOrEqual(z.y + z.h)
    expect(layoutZones({ modules: [many], handoffs: [] }, { masters: false }).zones[0].cards.every((c) => c.is_transaction)).toBe(true)
  })
  it('draws arrows that start and end on zone edges, grey when unused', () => {
    const { arrows, zones } = layoutZones(landscape, { columns: 3 })
    expect(arrows).toHaveLength(4)
    expect(arrows[0].label).toBe('Lead → Quotation')
    expect(arrows[3].used).toBe(false)
    expect(arrows[0].path).toMatch(/^M .* C /)
    expect(zones.length).toBe(7)
  })
})
