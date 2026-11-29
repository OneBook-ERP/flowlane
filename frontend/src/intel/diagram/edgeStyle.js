const SLATE = '#475569'
const AMBER = '#b45309'
const GREY = '#a3a3a3'
const PURPLE = '#6b46c1'
const VIOLET = '#8b5cf6'
const DIM = 0.25

// `code`: Code (inferred) edges from the standard apps (ERPNext builds many documents by hand); custom-app ones always show.
export const DEFAULT_FILTERS = { gates: true, loops: true, custom: true, blocked: false, other: false, code: false }

const appOf = (path) => (path || '').split('.')[0]

// One drawn edge can stand for several transitions of the same pair (Mapper + a custom app's hook):
// fold the Code ones into `code` so the drawn edge knows what is inferred.
export function mergeSources(sources) {
  const plain = sources.filter((s) => s.kind !== 'Code')
  const code = sources.filter((s) => s.kind === 'Code')
  const merged = { ...(plain[0] || code[0] || {}) }
  if (code.length) {
    const custom = code.filter((s) => s.is_custom_app)
    merged.code = { custom: custom.length > 0, apps: [...new Set(custom.map((s) => s.app).filter(Boolean))] }
  }
  merged.overridden_by = plain.find((s) => s.overridden_by)?.overridden_by || null
  merged.observed = Math.max(0, ...sources.map((s) => s.observed || 0))
  return merged
}

function codeInfo(edge) {
  if (edge.code) return edge.code
  if (edge.kind !== 'Code') return null
  return { custom: !!edge.is_custom_app, apps: edge.is_custom_app && edge.app ? [edge.app] : [] }
}

function inVariant(edge, variant) {
  const ids = new Set(variant.edge_ids)
  return (edge.ids || [edge.id]).some((id) => ids.has(id))
}

function baseLook(edge, filters) {
  if (edge.loop) return { stroke: PURPLE, dash: '4 4', opacity: 1 }
  if (edge.blocked) return { stroke: GREY, dash: null, opacity: 0.5 }
  if (filters.gates && edge.gate?.effect === 'Opens') return { stroke: AMBER, dash: '6 4', opacity: 1 }
  if (edge.kind === 'Manual' || edge.from === '__new__') return { stroke: SLATE, dash: '6 6', opacity: 1 }
  return { stroke: SLATE, dash: null, opacity: 1 }
}

function plainVisible(edge, filters) {
  if (edge.kind === 'Code') return false
  if (edge.blocked && !filters.blocked) return false
  if (edge.loop && !filters.loops) return false
  return edge.in_variant !== false || !!filters.other
}

function codeVisible(edge, filters) {
  const code = codeInfo(edge)
  return !!code && (code.custom || !!filters.code)
}

function codeLabel(edge) {
  const parts = ['inferred', ...codeInfo(edge).apps]
  if (edge.observed > 0) parts.push(`seen ${edge.observed}×`)
  return parts.join(' · ')
}

function label(edge, drawnAsCode, filters) {
  const parts = []
  if (codeVisible(edge, filters) && (drawnAsCode || codeInfo(edge).custom)) parts.push(codeLabel(edge))
  if (edge.overridden_by) parts.push(`overridden by ${appOf(edge.overridden_by)}`)
  return parts.length ? parts.join(' · ') : null
}

function look(edge, filters) {
  const plain = plainVisible(edge, filters)
  const code = codeVisible(edge, filters)
  const drawnAsCode = code && !plain
  const base = drawnAsCode ? { stroke: VIOLET, dash: '3 3', opacity: 1 } : baseLook(edge, filters)
  const style = { ...base, width: 1.5, visible: plain || code }
  const text = style.visible ? label(edge, drawnAsCode, filters) : null
  return text ? { ...style, label: text } : style
}

// Start edges and gate edges are long and numerous: keep them thin and quiet
// unless a variant uses them or the Start node is hovered.
function quietLook(edge, style, activeStart) {
  if (edge.from === '__new__' && !activeStart) return { ...style, stroke: '#cbd5e1', width: 1 }
  if (edge.gate?.effect === 'Opens' && !edge.blocked) return { ...style, width: 1 }
  return style
}

export function edgeStyle(edge, { highlightedVariant = null, filters = DEFAULT_FILTERS, activeStart = false } = {}) {
  const style = look(edge, filters)
  if (!highlightedVariant) return quietLook(edge, style, activeStart)
  if (inVariant(edge, highlightedVariant)) return { ...style, width: 3, opacity: 1 }
  return { ...quietLook(edge, style, activeStart), opacity: DIM }
}
