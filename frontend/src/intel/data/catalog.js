// OneBook catalog and the §5 / §9–11 inventories (Plan 13): flowlane.intel.api.register over frappe-ui, plus the pure
// helpers the inventory pages share (tested in catalog.test.js).
import { createResource } from 'frappe-ui'

const API = 'flowlane.intel.api.register'
export const settingsResource = (map) => createResource({ url: `${API}.get_settings`, params: { map }, auto: true })
export const outputsResource = (map) => createResource({ url: `${API}.get_outputs`, params: { map }, auto: true })
export const integrationsResource = (map) => createResource({ url: `${API}.list_integrations`, params: { map }, auto: true })
export const migrationResource = (map) => createResource({ url: `${API}.list_migration`, params: { map }, auto: true })
export const templateCsvUrl = (map, doctype) =>
  `/api/method/${API}.download_migration_template?map=${encodeURIComponent(map)}&doctype=${encodeURIComponent(doctype)}`

export const OUTPUT_TYPES = ['Report', 'Print Format', 'Notification', 'Dashboard', 'Email Template']
export const OUTPUT_USES = ['Use', 'Not used', 'New', 'Change']
export const DIRECTIONS = ['Inbound', 'Outbound', 'Both']
export const INTEGRATION_STATUSES = ['Proposed', 'Agreed', 'Dropped']
export const METHODS = { D1: 'Import as is', D2: 'Transform first' }
export const ORIGIN_TONES = { Standard: 'bg-gray-100 text-gray-700', Configured: 'bg-sky-100 text-sky-800', Custom: 'bg-violet-100 text-violet-800', New: 'bg-amber-100 text-amber-900' }
const CHECKS = ['Check']
const NUMBERS = ['Int', 'Float', 'Percent', 'Currency']

// A value as the server compares it (settings.normalise): checks as 0/1, numbers without trailing zeros, text trimmed.
export function normalise(fieldtype, value) {
  if (value == null) return ''
  const v = String(value).trim()
  if (CHECKS.includes(fieldtype)) return ['1', 'true', 'yes'].includes(v.toLowerCase()) ? '1' : '0'
  if (NUMBERS.includes(fieldtype) && v !== '' && !Number.isNaN(Number(v))) return String(Number(v))
  return v
}

export const deviates = (row, form) => normalise(row.fieldtype, form.chosen_value) !== normalise(row.fieldtype, row.recommended_value)

// What the consultant must fill before saving a choice; mirrors the server's checks.
export function settingProblems(row, form) {
  if (!CHECKS.includes(row.fieldtype) && (form.chosen_value == null || String(form.chosen_value).trim() === '')) return ['Choose a value']
  if (deviates(row, form) && !(form.reason || '').trim()) return ['A choice that differs from the OneBook recommendation needs a reason']
  return []
}

// Outputs grouped by type (catalog order), names sorted, with a count per origin.
export function groupOutputs(rows) {
  const groups = []
  for (const type of OUTPUT_TYPES) {
    const items = (rows || []).filter((r) => r.output_type === type).sort((a, b) => a.ref_name.localeCompare(b.ref_name))
    if (!items.length) continue
    const counts = {}
    for (const i of items) counts[i.origin || 'New'] = (counts[i.origin || 'New'] || 0) + 1
    groups.push({ type, items, counts })
  }
  return groups
}

// Import columns: mandatory, then links, then the rest (stable within each group), as the server builds them.
export function orderTemplateColumns(columns) {
  const rank = (c) => (c.reqd ? 0 : ['Link', 'Dynamic Link'].includes(c.fieldtype) ? 1 : 2)
  return (columns || []).map((c, i) => ({ c, i })).sort((a, b) => rank(a.c) - rank(b.c) || a.i - b.i).map((x) => x.c)
}

// The chip a cycle card shows: the catalog version for curated cycles, "not curated" for the others.
export function catalogChip(catalog, cycle) {
  if (!catalog || !catalog.version) return null
  if (!(catalog.cycles || []).includes(cycle)) return { label: 'not curated', tone: 'gray', curated: false }
  if (catalog.match === false) return { label: 'no catalog for this ERPNext', tone: 'amber', curated: false } // as the server's `curated`
  return { label: `OneBook catalog ${catalog.version}`, tone: 'green', curated: true }
}

export const displayValue = (row, value) => (CHECKS.includes(row.fieldtype) ? (normalise('Check', value) === '1' ? 'Yes' : 'No') : value ?? '')

// A requirement started from the inventories (RequirementRegister): the story frame and the gap element the need
// usually becomes (C6 print, C7 report, I1 / I2 integration, D2 migration transform).
export const INVENTORY_PRESETS = {
  output: { label: 'New output', story: 'As a … I want a new report / print / notification … so that …', disposition: 'Gap', solution_note: 'Needs a C6 print format or a C7 report (§9 outputs)' },
  integration: { label: 'New integration', story: 'As a … I want … exchanged with … so that …', disposition: 'Gap', solution_note: 'Needs an I1 (standard connector) or I2 (custom) integration (§10)' },
  migration: { label: 'New migration need', story: 'As a … I want … cleaned or transformed on load so that …', disposition: 'Gap', solution_note: 'Needs a D2 scripted migration transform (§11)' },
}

// After one row is saved only that row's form is dropped (it reloads from the server); other rows keep unsaved edits.
export function afterSave(forms, key) {
  const { [key]: _saved, ...rest } = forms || {}
  return rest
}

// Before "Keep this for every cycle": the other designs whose own choice is replaced, and the signed A each will leave.
export function resolveWarning(label, rows, keep) {
  const others = (rows || []).filter((r) => r.choice !== keep.choice)
  const lines = others.map((r) => `- ${r.cycle || r.process_map}: ${r.chosen_value}${r.signed_a ? ` (signed stage A v${r.signed_a} will need signing again)` : ''}`)
  return `${label}: keep ${keep.cycle} ${keep.chosen_value} for every cycle?\nThis replaces:\n${lines.join('\n')}`
}
