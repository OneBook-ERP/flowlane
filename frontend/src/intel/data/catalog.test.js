import { describe, it, expect, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ createResource: vi.fn(), call: vi.fn() }))
const { settingProblems, groupOutputs, orderTemplateColumns, catalogChip, deviates, afterSave, resolveWarning } = await import('./catalog.js')

describe('catalog helpers', () => {
  it('flags deviation without reason', () => {
    const row = { fieldtype: 'Check', recommended_value: '1' }
    expect(deviates(row, { chosen_value: '0' })).toBe(true)
    expect(settingProblems(row, { chosen_value: '0', reason: '' })).toEqual(['A choice that differs from the OneBook recommendation needs a reason'])
    expect(settingProblems(row, { chosen_value: '0', reason: '  counter sales ' })).toEqual([])
    expect(settingProblems(row, { chosen_value: '1', reason: '' })).toEqual([])
    expect(deviates({ fieldtype: 'Percent', recommended_value: '0' }, { chosen_value: '0.0' })).toBe(false)
    expect(settingProblems({ fieldtype: 'Select', recommended_value: 'Yes' }, { chosen_value: '', reason: '' })).toEqual(['Choose a value'])
  })

  it('groups outputs by type', () => {
    const rows = [
      { output_type: 'Print Format', ref_name: 'PO Capex', origin: 'Configured' },
      { output_type: 'Report', ref_name: 'Purchase Register', origin: 'Standard' },
      { output_type: 'Notification', ref_name: 'PO submitted', origin: 'Configured' },
      { output_type: 'Report', ref_name: 'Accounts Payable', origin: 'Standard' },
    ]
    const groups = groupOutputs(rows)
    expect(groups.map((g) => g.type)).toEqual(['Report', 'Print Format', 'Notification'])
    expect(groups[0].items.map((i) => i.ref_name)).toEqual(['Accounts Payable', 'Purchase Register'])
    expect(groups[0].counts).toEqual({ Standard: 2 })
  })

  it('orders template columns mandatory first', () => {
    const cols = [
      { label: 'Website', fieldtype: 'Data', reqd: false },
      { label: 'Supplier Group', fieldtype: 'Link', reqd: false },
      { label: 'Supplier Name', fieldtype: 'Data', reqd: true },
      { label: 'Country', fieldtype: 'Link', reqd: false },
      { label: 'Series', fieldtype: 'Select', reqd: true },
    ]
    expect(orderTemplateColumns(cols).map((c) => c.label)).toEqual(['Supplier Name', 'Series', 'Supplier Group', 'Country', 'Website'])
  })

  it('shows not curated chip for other cycles', () => {
    const catalog = { version: '16.1', cycles: ['P2P', 'O2C'], match: true }
    expect(catalogChip(catalog, 'P2P')).toEqual({ label: 'OneBook catalog 16.1', tone: 'green', curated: true })
    expect(catalogChip(catalog, 'MFG')).toEqual({ label: 'not curated', tone: 'gray', curated: false })
    expect(catalogChip({ ...catalog, match: false, note: 'Catalog 16.1 is for ERPNext 16; this site runs 17' }, 'P2P')).toEqual({ label: 'no catalog for this ERPNext', tone: 'amber', curated: false })
    expect(catalogChip(null, 'P2P')).toBe(null)
  })
})

describe('row forms', () => {
  it('keeps unsaved edits of other rows after a save', () => {
    const forms = { a: { reason: 'saved' }, b: { reason: 'typing' } }
    expect(afterSave(forms, 'a')).toEqual({ b: { reason: 'typing' } })
    expect(afterSave(forms, 'zzz')).toEqual(forms)
  })
})

describe('resolveWarning', () => {
  it('names the other designs and their signed A', () => {
    const rows = [{ choice: 'a', cycle: 'P2P', chosen_value: '5' }, { choice: 'b', cycle: 'O2C', chosen_value: '0', signed_a: '1.2' }]
    const text = resolveWarning('Over-delivery allowance', rows, rows[0])
    expect(text).toContain('keep P2P 5')
    expect(text).toContain('O2C: 0 (signed stage A v1.2 will need signing again)')
    expect(text).not.toContain('P2P: 5')
  })
})
