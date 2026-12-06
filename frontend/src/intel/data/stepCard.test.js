import { describe, expect, it } from 'vitest'
import { buildSections, buttonTargets, customisationsOf, isVisible, originLabel, sourceText } from './stepCard.js'

const CARD = {
  doctype: 'Purchase Order',
  fields: [
    { key: 'f1', fieldname: 'supplier', label: 'Supplier', fieldtype: 'Link', reqd: 1, mandatory: true, origin: 'Standard' },
    { key: 'f2', fieldname: 'base_net_total', label: 'Net Total', fieldtype: 'Currency', read_only: 1, origin: 'Standard' },
    { key: 'f3', fieldname: 'custom_capex', label: 'Capex', fieldtype: 'Check', origin: 'Configured' },
    {
      key: 'f4', fieldname: 'schedule_date', label: 'Required By', fieldtype: 'Date', origin: 'Standard',
      changes: [{ property: 'reqd', from: '0', to: '1', origin: 'Configured', source: { doctype: 'Property Setter', name: 'PO-schedule_date-reqd' } }],
    },
    { key: 'f5', fieldname: 'item_code', label: 'Item', fieldtype: 'Link', mandatory: true, origin: 'Standard', table: 'Purchase Order Item', table_field: 'items' },
    { key: 'f6', fieldname: 'project', label: 'Project', fieldtype: 'Link', origin: 'Standard', scope: 'other', mandatory: true },
  ],
  rules: [
    { key: 'r1', kind: 'Python', message: 'Std rule', origin: 'Standard' },
    { key: 'r2', kind: 'Server Script', message: 'Capex needs a budget code', origin: 'Configured', events: ['Before Submit'] },
  ],
  buttons: [
    { key: 'b1', label: 'Purchase Receipt', group: 'Create', origin: 'Standard', transitions: [{ to: 'Purchase Receipt', kind: 'Mapper', direction: 'out' }] },
    { key: 'b2', label: 'GRN', group: 'Create', origin: 'Configured', targets: [{ method: 'x.make_purchase_receipt' }] },
  ],
  print_formats: [
    { key: 'p1', name: 'PO Classic', origin: 'Standard', default: true },
    { key: 'p2', name: 'PO Modern', origin: 'Standard' },
  ],
  notifications: [{ key: 'n1', name: 'Capex PO', origin: 'Configured', recipients: ['role Purchase Manager'] }],
}

describe('step card view model', () => {
  it('hides standard items unless mandatory', () => {
    expect(isVisible(CARD.fields[0])).toBe(true) // standard but mandatory
    expect(isVisible(CARD.fields[1])).toBe(false) // standard, optional
    expect(isVisible(CARD.fields[2])).toBe(true) // configured
    expect(isVisible(CARD.fields[3])).toBe(true) // standard field with a configured change
    expect(isVisible(CARD.fields[1], { showStandard: true })).toBe(true)
  })

  it('hides other-subtype items', () => {
    expect(isVisible(CARD.fields[5])).toBe(false)
    expect(isVisible(CARD.fields[5], { showStandard: true })).toBe(true)
  })

  it('counts hidden standard items per section', () => {
    const sections = buildSections(CARD)
    const by = Object.fromEntries(sections.map((s) => [s.id, s]))
    expect(by.fields.hidden).toBe(1) // base_net_total; project is counted apart, as another sub-type's (M10)
    expect(by.fields.hiddenOther).toBe(1)
    expect(by.fields.groups.map((g) => g.title)).toEqual(['Header', 'Purchase Order Item (items)'])
    expect(by.rules.hidden).toBe(1)
    expect(by.rules.groups.find((g) => g.title === 'Server Scripts').items[0].message).toBe('Capex needs a budget code')
    expect(by.print.groups[0].items.map((p) => p.name)).toEqual(['PO Classic']) // the default format stays visible
    expect(by.buttons.groups[0].items.map((b) => b.label)).toEqual(['GRN'])
    const all = Object.fromEntries(buildSections(CARD, { showStandard: true }).map((s) => [s.id, s]))
    expect(all.fields.hidden).toBe(0)
    expect(all.fields.hiddenOther).toBe(0)
    expect(all.buttons.count).toBe(2)
  })

  it('derives customisations for a frozen card', () => {
    const list = customisationsOf({ ...CARD, workflow: 'PO Approval' })
    expect(list.map((c) => c.kind)).toEqual(['Custom Field', 'Property Setter', 'Rule (Server Script)', 'Button', 'Notification', 'Workflow'])
    expect(list[1].label).toBe('schedule_date: reqd 0 → 1')
    expect(customisationsOf({ customisations: [{ key: 'x' }] })).toEqual([{ key: 'x' }])
    const scripts = customisationsOf({ scripts: { client: [{ name: 'PO - Capex', origin: 'Configured' }], server: [{ name: 'Check', event: 'Before Submit', disabled: 1, origin: 'Configured' }] } })
    expect(scripts.map((c) => c.label)).toEqual(['PO - Capex', 'Check (Before Submit) — disabled'])
  })

  it('labels unattributed origins and overridden buttons', () => {
    expect(originLabel({ origin: 'Configured', unattributed: true })).toBe('Configured (unattributed)')
    expect(originLabel({ origin: 'Custom', via: 'acme' })).toBe('Custom')
    expect(originLabel({})).toBe('Standard')
    const b = { label: 'Purchase Receipt', transitions: [{ to: 'Purchase Receipt', kind: 'Mapper', direction: 'out' }], overridden_by: { app: 'intel_custom_demo' } }
    expect(buttonTargets(b)).toEqual(['→ Purchase Receipt (Mapper)', 'overridden by intel_custom_demo'])
  })

  it('formats sources and button targets', () => {
    expect(sourceText({ file: 'erpnext/erpnext/x.py', line: 12 })).toBe('erpnext/erpnext/x.py:12')
    expect(sourceText({ doctype: 'Custom Field', name: 'PO-x', modified: '2026-12-06 10:00:00' })).toBe('Custom Field PO-x · modified 2026-12-06')
    expect(sourceText({ doctype: 'Server Script', name: 'S', line: 3 })).toBe('Server Script S:3')
    expect(sourceText(null)).toBe('')
    expect(buttonTargets(CARD.buttons[0])).toEqual(['→ Purchase Receipt (Mapper)'])
    expect(buttonTargets({ transitions: [{ from: 'Material Request', kind: 'Mapper', direction: 'in' }] })).toEqual(['← from Material Request (Mapper)'])
    expect(buttonTargets(CARD.buttons[1])).toEqual(['x.make_purchase_receipt'])
  })
})
