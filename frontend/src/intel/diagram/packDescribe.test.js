import { describe, it, expect } from 'vitest'
import { diffSections, changedSteps } from './packDescribe.js'

const diff = {
  added: { gaps: [{ step_id: 'Purchase Order', title: 'Supplier rating report', gap_type: 'Report' }], steps: [] },
  removed: {},
  changed: { rules: [{ old: { plain_text: 'A' }, new: { plain_text: 'B' } }] },
}

describe('diff helpers', () => {
  it('lists only sections with changes', () => {
    const s = diffSections(diff)
    expect(s.map((x) => x.section)).toEqual(['rules', 'gaps'])
    expect(s[1].added).toEqual(['Supplier rating report (Report)'])
    expect(s[0].changed).toEqual([{ from: 'A', to: 'B' }])
  })
  it('flags steps touched by a gap', () => {
    expect(changedSteps(diff).changed.has('Purchase Order')).toBe(true)
  })
  it('handles no diff', () => expect(diffSections(null)).toEqual([]))
})
