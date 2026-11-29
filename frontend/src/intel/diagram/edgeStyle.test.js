import { describe, it, expect } from 'vitest'
import { edgeStyle, mergeSources } from './edgeStyle.js'

const base = { id: 'e1', ids: ['e1'], from: 'A', to: 'B', kind: 'Mapper', in_variant: true, blocked: false, loop: null, gate: null }
const filters = { gates: true, loops: true, custom: true, blocked: false, other: false }
const style = (over = {}, opts = {}) => edgeStyle({ ...base, ...over }, { highlightedVariant: null, filters, ...opts })

describe('edgeStyle', () => {
  it('draws Mapper, Dashboard and Payment Reference as solid slate', () => {
    for (const kind of ['Mapper', 'Dashboard', 'Payment Reference']) {
      expect(style({ kind })).toMatchObject({ stroke: '#475569', dash: null, visible: true, opacity: 1 })
    }
  })
  it('draws Header Link and Link Field as solid slate when no gate is attached', () => {
    for (const kind of ['Header Link', 'Link Field']) {
      expect(style({ kind })).toMatchObject({ stroke: '#475569', dash: null, visible: true })
    }
  })
  it('dashes Manual edges from __new__', () => {
    expect(style({ kind: 'Manual', from: '__new__' })).toMatchObject({ dash: '6 6', visible: true })
  })
  it('keeps Start edges thin and light until the Start node is hovered', () => {
    expect(style({ kind: 'Manual', from: '__new__' })).toMatchObject({ width: 1, stroke: '#cbd5e1' })
    expect(style({ kind: 'Manual', from: '__new__' }, { activeStart: true })).toMatchObject({ width: 1.5, stroke: '#475569' })
  })
  it('colours edges whose gate Opens amber and dashed', () => {
    expect(style({ gate: { effect: 'Opens' } })).toMatchObject({ stroke: '#b45309', dash: '6 4' })
  })
  it('ignores the gate colour when the Gates filter is off', () => {
    expect(style({ gate: { effect: 'Opens' } }, { filters: { ...filters, gates: false } }).stroke).toBe('#475569')
  })
  it('hides blocked edges unless Blocked paths is on', () => {
    expect(style({ blocked: true }).visible).toBe(false)
    const on = style({ blocked: true }, { filters: { ...filters, blocked: true } })
    expect(on).toMatchObject({ visible: true, stroke: '#a3a3a3', opacity: 0.5 })
  })
  it('hides loop edges when Loops is off; otherwise purple dashed', () => {
    expect(style({ loop: 'rework' }, { filters: { ...filters, loops: false } }).visible).toBe(false)
    expect(style({ loop: 'rework' })).toMatchObject({ stroke: '#6b46c1', dash: '4 4', visible: true })
  })
  it('hides edges outside the variant unless Other code paths is on', () => {
    expect(style({ in_variant: false }).visible).toBe(false)
    expect(style({ in_variant: false }, { filters: { ...filters, other: true } }).visible).toBe(true)
  })
  it('thickens the highlighted variant and dims the rest to 0.25', () => {
    const variant = { edge_ids: ['x', 'e1'] }
    expect(style({}, { highlightedVariant: variant })).toMatchObject({ width: 3, opacity: 1 })
    expect(style({ id: 'e2', ids: ['e2', 'x'] }, { highlightedVariant: variant }).width).toBe(3)
    expect(style({ id: 'e9', ids: ['e9'] }, { highlightedVariant: variant })).toMatchObject({ width: 1.5, opacity: 0.25 })
  })
})

describe('edgeStyle: Code (inferred) edges', () => {
  const core = { ...base, kind: 'Code', in_variant: false, is_custom_app: false, app: 'erpnext' }
  const custom = { ...core, is_custom_app: true, app: 'intel_custom_demo', observed: 5 }

  it('hides core Code edges by default, even with Other code paths on', () => {
    expect(style(core).visible).toBe(false)
    expect(style(core, { filters: { ...filters, other: true } }).visible).toBe(false)
  })
  it('shows core Code edges dashed violet when Code (inferred) is on', () => {
    expect(style(core, { filters: { ...filters, code: true } })).toMatchObject({ visible: true, stroke: '#8b5cf6', dash: '3 3', label: 'inferred' })
  })
  it('always shows custom-app Code edges with the app and the mined count', () => {
    expect(style(custom)).toMatchObject({ visible: true, stroke: '#8b5cf6', dash: '3 3', label: 'inferred · intel_custom_demo · seen 5×' })
    expect(style({ ...custom, observed: 0 }).label).toBe('inferred · intel_custom_demo')
  })
  it('marks an overridden original edge with the replacing app', () => {
    expect(style({ overridden_by: 'intel_custom_demo.overrides.make_purchase_receipt' })).toMatchObject({
      stroke: '#475569',
      label: 'overridden by intel_custom_demo',
    })
  })
  it('has no label on hidden edges', () => {
    expect(style({ in_variant: false, overridden_by: 'x.y' }).label).toBeUndefined()
  })
})

describe('mergeSources', () => {
  const mapper = { ...base, in_variant: false }
  const code = { ...base, id: 'c1', kind: 'Code', in_variant: false, is_custom_app: true, app: 'demo', observed: 5 }

  it('keeps the plain transition as the drawn kind and folds Code ones into `code`', () => {
    const merged = mergeSources([code, mapper])
    expect(merged).toMatchObject({ kind: 'Mapper', code: { custom: true, apps: ['demo'] }, observed: 5 })
  })
  it('draws a hidden mapper pair as an inferred edge when a custom app builds it', () => {
    const merged = { ...mergeSources([mapper, code]), ids: ['e1', 'c1'] }
    expect(style(merged)).toMatchObject({ visible: true, stroke: '#8b5cf6', label: 'inferred · demo · seen 5×' })
  })
  it('keeps the plain look when the pair is in a variant, still labelling the custom app', () => {
    const merged = mergeSources([{ ...mapper, in_variant: true }, code])
    expect(style(merged)).toMatchObject({ visible: true, stroke: '#475569', label: 'inferred · demo · seen 5×' })
  })
  it('a pair built only by core code stays hidden by default', () => {
    expect(style(mergeSources([{ ...code, is_custom_app: false }])).visible).toBe(false)
  })
})
