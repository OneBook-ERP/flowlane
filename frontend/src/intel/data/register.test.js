import { describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ createResource: vi.fn(), call: vi.fn() }))
const { allowedSizes, allowedTiers, elementFormState, elementLine, filterRegister, mustEffortShare, sectionPlaceholder, visibleSections, warningsOf } = await import('./register.js')

const FIX_TYPES = [
  { code: 'C3', tiers: ['T1'], sizes: ['XS', 'S'] },
  { code: 'C7', tiers: ['T1', 'T2'], sizes: ['S', 'M'] },
  { code: 'X3', tiers: ['T3'], sizes: ['M', 'L', 'XL'] },
]
const ROWS = [
  { req_id: 'A-P2P-R001', step_code: 'P2P.04.01', moscow: 'Must', disposition: 'Gap', quality_warnings: [], elements: [{ gap_id: 'A-P2P-R001-G1', size: 'L', status: 'Open', approval_status: 'Approved' }] },
  { req_id: 'A-P2P-R002', step_code: 'P2P.04.01', moscow: 'Should', disposition: 'Config', quality_warnings: ['No so that'], elements: [{ size: 'S', status: 'Open', approval_status: 'Proposed' }, { size: 'XL', status: 'Withdrawn' }] },
  { req_id: 'A-P2P-R003', step_code: 'P2P.06.01', moscow: 'Could', disposition: 'Config', elements: [{ size: 'XS', status: 'Built', approval_status: 'Approved' }] },
  { req_id: 'A-P2P-R004', step_code: 'P2P.06.01', moscow: 'Must', disposition: 'Rejected', elements: [{ size: 'XL', status: 'Open' }] },
]

describe('register helpers', () => {
  it('computes must effort share', () => {
    const share = mustEffortShare(ROWS)
    expect(share.total_hours).toBe(58)
    expect(share.must_pct).toBe(89.7)
    expect(share.could_pct).toBe(1.7)
    expect(share.warning).toBe(true)
    expect(mustEffortShare([ROWS[1], ROWS[2]]).warning).toBe(false)
    expect(mustEffortShare([]).must_pct).toBe(0)
  })

  it('limits tiers and sizes to the fix type', () => {
    expect(allowedTiers(FIX_TYPES, 'C7')).toEqual(['T1', 'T2'])
    expect(allowedTiers(FIX_TYPES, 'X3')).toEqual(['T3'])
    expect(allowedTiers(FIX_TYPES, '')).toEqual([])
    const sizes = allowedSizes(FIX_TYPES, 'C3')
    expect(sizes.band).toEqual(['XS', 'S'])
    expect(sizes.warn('S')).toBe(false)
    expect(sizes.warn('M')).toBe(true)
    expect(allowedSizes(FIX_TYPES, 'X3').warn('XL')).toBe(true)
  })

  it('client view hides builder sections', () => {
    const sections = Array.from({ length: 16 }, (_, no) => ({ no, built: true, content: {} }))
    expect(visibleSections('client', sections).map((s) => s.no)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13])
    expect(visibleSections('builder', sections)).toHaveLength(16)
  })

  it('renders placeholder for unbuilt section', () => {
    expect(sectionPlaceholder({ no: 9, built: false, content: { built: false, note: 'Not in scope of this version' } })).toBe('Not in scope of this version')
    expect(sectionPlaceholder({ no: 10, built: false, content: {} })).toBe('Not in scope of this version')
    expect(sectionPlaceholder({ no: 7, built: true, content: { rows: [] } })).toBeNull()
  })

  it('filters register by step code', () => {
    expect(filterRegister(ROWS, { step: 'P2P.06.01' }).map((r) => r.req_id)).toEqual(['A-P2P-R003', 'A-P2P-R004'])
    expect(filterRegister(ROWS, { step: 'P2P.04.01', moscow: 'Must' }).map((r) => r.req_id)).toEqual(['A-P2P-R001'])
    expect(filterRegister(ROWS, { approval: 'Proposed' }).map((r) => r.req_id)).toEqual(['A-P2P-R002'])
    expect(filterRegister(ROWS, { warnings: true }).map((r) => r.req_id)).toEqual(['A-P2P-R002'])
    expect(filterRegister(ROWS, {})).toHaveLength(4)
    expect(warningsOf(ROWS[1])).toEqual(['No so that'])
    expect(elementLine({ gap_id: 'A-P2P-R001-G1', title: 'Budget code', fix_type: 'C3', tier: 'T1', size: 'XS' })).toBe('G1 · Budget code — C3 · T1 · XS')
  })

  it('element form state follows the element it edits', () => {
    const g1 = { name: 'g1', title: 'Budget check', fix_type: 'X2', tier: 'T2', size: 'S', needs: '["validation"]' }
    const g2 = { name: 'g2', title: 'Notify owner', fix_type: 'C5', needs: ['alert'] }
    expect(elementFormState(g1).form).toMatchObject({ title: 'Budget check', fix_type: 'X2', tier: 'T2', size: 'S' })
    expect(elementFormState(g1).needs).toEqual(['validation'])
    expect(elementFormState(g2).form).toMatchObject({ title: 'Notify owner', fix_type: 'C5', tier: '', size: '' })
    expect(elementFormState(g2).needs).toEqual(['alert'])
    expect(elementFormState(null)).toEqual({ form: { title: '', fix_type: '', tier: '', size: '', business_reason: '', solution_note: '', design_notes: '' }, needs: [] })
  })
})
