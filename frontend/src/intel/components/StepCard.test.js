import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import StepCard from './StepCard.vue'

const CARD = {
  doctype: 'Purchase Order',
  who: {
    lane: 'Purchase',
    lane_source: 'submit',
    perms: { custom: false, rows: [{ role: 'Purchase User', rights: ['read', 'create', 'submit'], origin: 'Standard' }] },
    workflow: { name: 'PO Approval', transitions: [{ state: 'Draft', next_state: 'Approved', action: 'Approve', allowed: 'Purchase Manager' }], origin: 'Configured' },
  },
  fields: [
    { key: 'f1', fieldname: 'supplier', label: 'Supplier', fieldtype: 'Link', reqd: 1, mandatory: true, origin: 'Standard', source: { file: 'erpnext/po.json', line: 40 } },
    { key: 'f2', fieldname: 'base_net_total', label: 'Net Total (Company Currency)', fieldtype: 'Currency', origin: 'Standard' },
    { key: 'f3', fieldname: 'custom_capex', label: 'Capital expenditure', fieldtype: 'Check', origin: 'Configured', source: { doctype: 'Custom Field', name: 'Purchase Order-custom_capex' } },
  ],
  rules: [{ key: 'r1', kind: 'Server Script', message: 'Capex orders need a budget code', condition: 'doc.custom_capex and not doc.custom_budget_code', origin: 'Configured', events: ['Before Submit'] }],
  buttons: [{ key: 'b1', label: 'GRN', group: 'Create', origin: 'Configured', transitions: [{ to: 'Purchase Receipt', kind: 'Mapper', direction: 'out' }] }],
  created: [],
  notifications: [{ key: 'n1', name: 'Capex PO submitted', event: 'Submit', recipients: ['role Purchase Manager'], origin: 'Configured' }],
  assignments: [],
  print_formats: [{ key: 'p1', name: 'Purchase Order Classic', type: 'Jinja', default: true, origin: 'Standard' }],
  customisations: [{ key: 'c1', kind: 'Custom Field', label: 'custom_capex', origin: 'Configured' }],
  notes: [],
}

async function render(props) {
  return renderToString(createSSRApp({ render: () => h(StepCard, props) }))
}

describe('StepCard', () => {
  it('renders seven sections', async () => {
    const html = await render({ card: CARD })
    for (const title of ['Who', 'Fields to fill', 'Rules that block', 'Buttons to next step', 'Notifications &amp; assignments', 'Print', 'Customisations'])
      expect(html).toContain(title)
  })

  it('chips by origin and hides standard noise by default', async () => {
    const html = await render({ card: CARD })
    expect(html).toContain('Capital expenditure')
    expect(html).toContain('Supplier') // mandatory standard field stays
    expect(html).not.toContain('Net Total (Company Currency)')
    expect(html).toContain('1 standard hidden')
    expect(html).toContain('bg-blue-100 text-blue-800')
    expect(html).toContain('→ Purchase Receipt (Mapper)')
    expect(html).toContain('if doc.custom_capex and not doc.custom_budget_code')
    expect(html).toContain('Workflow: PO Approval')
  })

  it('shows standard items when asked', async () => {
    const html = await render({ card: CARD, initialShowStandard: true })
    expect(html).toContain('Net Total (Company Currency)')
    expect(html).not.toContain('standard hidden')
  })

  it('renders a frozen pack card', async () => {
    const frozen = { doctype: 'Purchase Order', workflow: 'PO Approval', fields: [CARD.fields[2]], rules: [], buttons: [], print_formats: [] }
    const html = await render({ card: frozen, frozen: true })
    expect(html).toContain('Workflow: PO Approval')
    expect(html).toContain('custom_capex')
  })

  it('says when a card is redacted', async () => {
    const html = await render({ card: { ...CARD, redacted: true } })
    expect(html).toContain('data-testid="redacted"')
    expect(await render({ card: CARD })).not.toContain('data-testid="redacted"')
  })
})
