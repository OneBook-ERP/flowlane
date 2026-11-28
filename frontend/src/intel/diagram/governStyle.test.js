import { describe, it, expect } from 'vitest'
import { edgeWidth, governEdgeStyle, maxCount, medianDays, periodRange, usageLabel } from './governStyle.js'

const used = { count: 40, median_hours: 36, usage: 'used', from: 'a', to: 'b' }

describe('governStyle', () => {
  it('scales width with count', () => {
    expect(edgeWidth(0, 40)).toBe(1.5)
    expect(edgeWidth(40, 40)).toBe(9)
    expect(edgeWidth(20, 40)).toBeGreaterThan(edgeWidth(10, 40))
  })
  it('labels count and median days', () => {
    expect(usageLabel(used)).toBe('40 · 1.5d')
    expect(usageLabel({ count: 3, median_hours: null })).toBe('3')
    expect(medianDays(12)).toBe(0.5)
  })
  it('finds the busiest edge', () => {
    expect(maxCount([{ count: 3 }, { count: 9 }])).toBe(9)
    expect(maxCount([])).toBe(1)
  })
  it('colours Compare by design and hides unused edges in Actual', () => {
    expect(governEdgeStyle(used, 'compare', 40).stroke).toBe('#2457a6')
    expect(governEdgeStyle({ ...used, usage: 'deviation' }, 'compare', 40).stroke).toBe('#c2410c')
    expect(governEdgeStyle({ ...used, usage: 'deviation' }, 'actual', 40).stroke).toBe('#475569')
    const unused = { count: 0, usage: 'unused', from: 'a', to: 'b' }
    expect(governEdgeStyle(unused, 'actual', 40).visible).toBe(false)
    expect(governEdgeStyle(unused, 'compare', 40)).toMatchObject({ stroke: '#a3a3a3', dash: '6 5', visible: true })
  })
  it('builds period presets', () => {
    expect(periodRange('all')).toEqual({ from: null, to: null })
    expect(periodRange('30', new Date('2026-11-30T00:00:00Z'))).toEqual({ from: '2026-10-31', to: '2026-11-30' })
  })
})
