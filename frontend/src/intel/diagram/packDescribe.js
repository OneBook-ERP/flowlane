import { nodeLabel } from './nodeLabel.js'
// One-line, plain-language description of a snapshot row, for the diff view.
export const SECTION_LABELS = {
  steps: 'Steps',
  connections: 'Connections',
  rules: 'Rules',
  roles: 'Role matrix',
  gaps: 'Gaps',
  scope: 'Scope',
}

export function describeRow(section, row) {
  if (section === 'steps') return `${row.name} (${row.lane})`
  if (section === 'connections') return `${nodeLabel(row.from)} → ${nodeLabel(row.to)}${row.variant ? ` [${row.variant}]` : ''}`
  if (section === 'rules') return row.plain_text || row.rule_type || 'rule'
  if (section === 'roles') return `${row.lane}: ${row.action} ${row.doctype_name}`
  if (section === 'gaps') return `${row.title} (${row.gap_type})`
  return `${row.kind}: ${row.text}`
}

// [{ section, label, added:[], removed:[], changed:[{text}] }] for sections with any change.
export function diffSections(diff) {
  if (!diff) return []
  return Object.keys(SECTION_LABELS)
    .map((section) => ({
      section,
      label: SECTION_LABELS[section],
      added: (diff.added?.[section] || []).map((r) => describeRow(section, r)),
      removed: (diff.removed?.[section] || []).map((r) => describeRow(section, r)),
      changed: (diff.changed?.[section] || []).map((c) => ({ from: describeRow(section, c.old), to: describeRow(section, c.new) })),
    }))
    .filter((s) => s.added.length + s.removed.length + s.changed.length)
}

// step ids by change kind, to colour map nodes
export function changedSteps(diff) {
  const ids = { added: new Set(), changed: new Set() }
  for (const r of diff?.added?.steps || []) ids.added.add(r.step_id)
  for (const r of diff?.added?.gaps || []) if (r.step_id) ids.changed.add(r.step_id)
  for (const c of diff?.changed?.steps || []) ids.changed.add(c.new.step_id)
  for (const c of diff?.changed?.gaps || []) if (c.new.step_id) ids.changed.add(c.new.step_id)
  return ids
}
