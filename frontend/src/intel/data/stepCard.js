// Step card view model (roadmap §4.8.5): sections, low-noise filtering and source text.
// Pure functions over the card JSON from flowlane.intel.api.stepcard.get_step_card or a frozen card in a pack snapshot.

export const CHIP = {
  Standard: 'bg-gray-100 text-gray-600',
  Configured: 'bg-blue-100 text-blue-800',
  Custom: 'bg-violet-100 text-violet-800',
}

const changed = (item) => (item.changes || []).some((c) => c.origin !== 'Standard')

// Default view: Configured / Custom items, mandatory fields and items with a non-standard change.
// A sub-type node hides items that only apply to a sibling sub-type.
export function isVisible(item, { showStandard = false } = {}) {
  if (showStandard) return true
  if (item.scope === 'other') return false
  return item.origin !== 'Standard' || !!item.mandatory || changed(item) || !!item.default_format
}

export function sourceText(source) {
  if (!source) return ''
  if (source.file) return source.line ? `${source.file}:${source.line}` : source.file
  if (source.doctype) {
    const parts = [`${source.doctype} ${source.name}`]
    if (source.line) parts[0] += `:${source.line}`
    if (source.modified) parts.push(`modified ${source.modified.slice(0, 10)}`)
    return parts.join(' · ')
  }
  return source.note || ''
}

function group(title, items, opts) {
  const all = (items || []).filter(Boolean)
  const visible = all.filter((i) => isVisible(i, opts))
  return { title, items: visible, hidden: all.length - visible.length, total: all.length }
}

function fieldGroups(card, opts) {
  const fields = card.fields || []
  const tables = [...new Set(fields.filter((f) => f.table).map((f) => f.table))]
  const groups = [group('Header', fields.filter((f) => !f.table), opts)]
  for (const t of tables) {
    const rows = fields.filter((f) => f.table === t)
    groups.push(group(`${t} (${rows[0].table_field || 'rows'})`, rows, opts))
  }
  groups.push(group('Field rules from scripts', card.dynamic, opts))
  groups.push(group('Restricted by User Permissions', card.user_permissions, opts))
  groups.push(group('Accounting dimensions', card.dimensions, opts))
  const naming = card.naming || {}
  groups.push(group('Naming rules', naming.rules, opts))
  return groups
}

// Non-standard items in one list; a frozen pack card has no precomputed list, so derive it.
export function customisationsOf(card) {
  if (card.customisations) return card.customisations
  const out = []
  const add = (kind, item, label) => item && item.origin && item.origin !== 'Standard' && out.push({ key: `${kind}|${label}`, kind, label, origin: item.origin, source: item.source })
  for (const f of card.fields || []) {
    add('Custom Field', f, f.table ? `${f.table}.${f.fieldname}` : f.fieldname)
    for (const c of f.changes || []) add('Property Setter', c, `${f.fieldname}: ${c.property} ${c.from || '∅'} → ${c.to || '∅'}`)
  }
  for (const r of card.rules || []) add(`Rule (${r.kind})`, r, r.message)
  for (const b of card.buttons || []) add('Button', b, b.label)
  for (const d of card.dynamic || []) add('Field rule (JS)', d, `${d.action} ${(d.fields || []).join(', ')}`)
  for (const [kind, key, attr] of [
    ['Notification', 'notifications', 'name'],
    ['Assignment Rule', 'assignments', 'name'],
    ['Webhook', 'webhooks', 'name'],
    ['Print Format', 'print_formats', 'name'],
    ['User Permission', 'user_permissions', 'fieldname'],
    ['Accounting Dimension', 'dimensions', 'name'],
    ['Hook', 'hooks', 'handler'],
    ['Created by code', 'created', 'to_doctype'],
  ])
    for (const i of card[key] || []) add(kind, i, i[attr])
  if (card.workflow) out.push({ key: 'workflow', kind: 'Workflow', label: card.workflow, origin: 'Configured' })
  return out
}

export function buildSections(card, opts = {}) {
  if (!card) return []
  const printFormats = (card.print_formats || []).map((p) => ({ ...p, default_format: p.default }))
  const rules = card.rules || []
  const sections = [
    { id: 'fields', title: 'Fields to fill', groups: fieldGroups(card, opts) },
    {
      id: 'rules',
      title: 'Rules that block',
      groups: [
        group('Server Scripts', rules.filter((r) => r.kind === 'Server Script'), opts),
        group('Client Scripts and form JS', rules.filter((r) => r.kind === 'Client Script' || r.kind === 'Form JS'), opts),
        group('Python code', rules.filter((r) => r.kind === 'Python'), opts),
      ],
    },
    {
      id: 'buttons',
      title: 'Buttons to next step',
      groups: [group('Buttons', card.buttons, opts), group('Created automatically', card.created, opts)],
    },
    {
      id: 'notify',
      title: 'Notifications & assignments',
      groups: [
        group('Notifications', card.notifications, opts),
        group('Assignment rules', card.assignments, opts),
        group('Webhooks', card.webhooks, opts),
        group('Auto repeat', card.auto_repeat ? [{ key: 'auto_repeat', ...card.auto_repeat }] : [], opts),
      ],
    },
    { id: 'print', title: 'Print', groups: [group('Print formats', printFormats, opts)] },
    { id: 'custom', title: 'Customisations', groups: [group('Not standard', customisationsOf(card), { showStandard: true })] },
  ]
  for (const s of sections) {
    s.groups = s.groups.filter((g) => g.total)
    s.hidden = s.groups.reduce((n, g) => n + g.hidden, 0)
    s.count = s.groups.reduce((n, g) => n + g.items.length, 0)
  }
  return sections
}

// Short flags for a field row: what the user must / may do with it.
export function fieldFlags(f) {
  const flags = []
  if (f.reqd) flags.push('mandatory')
  if (f.mandatory_depends_on) flags.push(`mandatory if ${f.mandatory_depends_on}`)
  if (f.depends_on) flags.push(`shown if ${f.depends_on}`)
  if (f.default) flags.push(`default ${f.default}`)
  if (f.fetch_from) flags.push(`fetched from ${f.fetch_from}`)
  if (f.read_only) flags.push('read-only')
  if (f.hidden) flags.push('hidden')
  if (f.permlevel) flags.push(`permlevel ${f.permlevel}`)
  if (f.restricted) flags.push('user permission')
  if (f.via) flags.push(f.via)
  return flags
}

// "Purchase Receipt (Mapper)" for a button's linked transitions.
export function buttonTargets(b) {
  const links = b.transitions || []
  if (links.length)
    return links.map((t) => (t.direction === 'in' ? `← from ${t.from}` : `→ ${t.to}`) + (t.kind ? ` (${t.kind})` : ''))
  return (b.targets || []).map((t) => t.method || t.doctype).filter(Boolean)
}
