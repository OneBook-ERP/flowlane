// Look of a mined edge on the governance page. Actual: what ran, thickness by volume. Compare: against the signed
// design (blue = designed and used, orange = not designed, grey dashed = designed but unused).
const SLATE = '#475569'
const BLUE = '#2457a6'
const ORANGE = '#c2410c'
const GREY = '#a3a3a3'
const MIN_WIDTH = 1.5
const MAX_WIDTH = 9

export const COMPARE_KEY = [
  { color: BLUE, label: 'Designed and used' },
  { color: ORANGE, label: 'Not designed' },
  { color: GREY, label: 'Designed, never used', dashed: true },
]

export function maxCount(edges) {
  return Math.max(1, ...edges.map((e) => e.count || 0))
}

export function edgeWidth(count, max) {
  return Math.round((MIN_WIDTH + (MAX_WIDTH - MIN_WIDTH) * (count / max)) * 10) / 10
}

export function medianDays(hours) {
  return hours == null ? null : Math.round((hours / 24) * 10) / 10
}

export function usageLabel(edge) {
  const days = medianDays(edge.median_hours)
  return days == null ? `${edge.count}` : `${edge.count} · ${days}d`
}

const isStart = (edge) => edge.from === '__new__'

export function governEdgeStyle(edge, mode, max) {
  const used = (edge.count || 0) > 0
  if (!used) {
    if (isStart(edge)) return { stroke: '#cbd5e1', width: 1, dash: null, opacity: 1, visible: true }
    if (mode === 'compare') return { stroke: GREY, width: MIN_WIDTH, dash: '6 5', opacity: 1, visible: true }
    return { visible: false }
  }
  const stroke = mode === 'actual' ? SLATE : edge.usage === 'deviation' ? ORANGE : BLUE
  return { stroke, width: edgeWidth(edge.count, max), dash: null, opacity: 1, visible: true, label: usageLabel(edge) }
}

export function governNodeStyle(node, mode) {
  if (mode === 'compare' && node.lane === 'Not in design') return { fill: '#ffedd5', stroke: ORANGE, width: 2, opacity: 1 }
  return {}
}

export function periodRange(preset, today = new Date()) {
  if (preset === 'all') return { from: null, to: null }
  const days = Number(preset)
  const from = new Date(today)
  from.setUTCDate(from.getUTCDate() - days)
  const iso = (d) => d.toISOString().slice(0, 10)
  return { from: iso(from), to: iso(today) }
}
