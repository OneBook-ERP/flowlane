const SLATE = '#475569'
const AMBER = '#b45309'
const GREY = '#a3a3a3'
const PURPLE = '#6b46c1'
const DIM = 0.25

export const DEFAULT_FILTERS = { gates: true, loops: true, custom: true, blocked: false, other: false }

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

function isVisible(edge, filters) {
  if (edge.blocked && !filters.blocked) return false
  if (edge.loop && !filters.loops) return false
  return edge.in_variant !== false || !!filters.other
}

// Start edges and gate edges are long and numerous: keep them thin and quiet
// unless a variant uses them or the Start node is hovered.
function quietLook(edge, style, activeStart) {
  if (edge.from === '__new__' && !activeStart) return { ...style, stroke: '#cbd5e1', width: 1 }
  if (edge.gate?.effect === 'Opens' && !edge.blocked) return { ...style, width: 1 }
  return style
}

export function edgeStyle(edge, { highlightedVariant = null, filters = DEFAULT_FILTERS, activeStart = false } = {}) {
  const style = { ...baseLook(edge, filters), width: 1.5, visible: isVisible(edge, filters) }
  if (!highlightedVariant) return quietLook(edge, style, activeStart)
  if (inVariant(edge, highlightedVariant)) return { ...style, width: 3, opacity: 1 }
  return { ...quietLook(edge, style, activeStart), opacity: DIM }
}
