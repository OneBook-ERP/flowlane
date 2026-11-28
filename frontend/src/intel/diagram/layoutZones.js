// Landscape layout: modules as zones on a grid, hand-off pairs placed next to each other where possible,
// key DocTypes as cards inside each zone, bezier arrows between zone edges. Pure and deterministic.

const MAX_CARDS = 6
const HEADER_H = 64
const PAD = 16
const CARD_GAP = 10
const CARD_H = 44

export function layoutZones(landscape, { columns = 5, zoneW = 440, zoneH = 300, gap = 120, masters = true } = {}) {
  const modules = [...(landscape.modules || [])].sort((a, b) => a.name.localeCompare(b.name))
  const names = new Set(modules.map((m) => m.name))
  const handoffs = (landscape.handoffs || []).filter((h) => names.has(h.from_module) && names.has(h.to_module))
  const cols = Math.max(1, Math.min(columns, modules.length || 1))
  const cells = placeModules(modules, handoffs, cols)
  const zones = modules.map((m) => buildZone(m, cells.get(m.name), { zoneW, zoneH, gap, masters }))
  const byName = Object.fromEntries(zones.map((z) => [z.module, z]))
  const pairs = new Set(handoffs.map((h) => `${h.from_module}>${h.to_module}`))
  const arrows = handoffs.map((h) => buildArrow(h, byName[h.from_module], byName[h.to_module], pairs.has(`${h.to_module}>${h.from_module}`)))
  const rows = zones.length ? Math.max(...zones.map((z) => z.row)) + 1 : 0
  return {
    width: cols * zoneW + Math.max(cols - 1, 0) * gap,
    height: rows * zoneH + Math.max(rows - 1, 0) * gap,
    zones,
    arrows,
  }
}

function placeModules(modules, handoffs, cols) {
  const links = new Map(modules.map((m) => [m.name, new Map()]))
  for (const h of handoffs) {
    for (const [a, b] of [[h.from_module, h.to_module], [h.to_module, h.from_module]]) {
      links.get(a).set(b, (links.get(a).get(b) || 0) + 1)
    }
  }
  const degree = (n) => [...links.get(n).values()].reduce((s, v) => s + v, 0)
  const rowsNeeded = Math.ceil(modules.length / cols)
  const centre = { c: (cols - 1) / 2, r: (rowsNeeded - 1) / 2 }
  const placed = new Map()
  const taken = new Set()
  const free = () => {
    const out = []
    for (let r = 0; r < rowsNeeded; r++) for (let c = 0; c < cols; c++) if (!taken.has(`${c},${r}`)) out.push({ c, r })
    return out
  }
  const pull = (n) => [...links.get(n)].reduce((s, [o, w]) => s + (placed.has(o) ? w : 0), 0)
  const remaining = new Set(modules.map((m) => m.name))
  while (remaining.size) {
    const next = [...remaining].sort((a, b) => pull(b) - pull(a) || degree(b) - degree(a) || a.localeCompare(b))[0]
    const cost = (cell) => {
      let s = 0
      for (const [o, w] of links.get(next)) {
        const p = placed.get(o)
        if (p) s += w * (Math.abs(p.c - cell.c) + Math.abs(p.r - cell.r))
      }
      return s * 10 + Math.abs(cell.c - centre.c) + Math.abs(cell.r - centre.r) + (cell.r * cols + cell.c) / 1000
    }
    const best = free().sort((a, b) => cost(a) - cost(b))[0]
    placed.set(next, best)
    taken.add(`${best.c},${best.r}`)
    remaining.delete(next)
  }
  return placed
}

function buildZone(m, cell, { zoneW, zoneH, gap, masters }) {
  const x = cell.c * (zoneW + gap)
  const y = cell.r * (zoneH + gap)
  const pool = m.doctypes.filter((d) => masters || d.is_transaction)
  const ordered = [...pool].sort((a, b) => Number(b.is_transaction) - Number(a.is_transaction))
  const shown = ordered.slice(0, MAX_CARDS)
  const cardW = (zoneW - PAD * 2 - CARD_GAP) / 2
  const cards = shown.map((d, i) => ({
    doctype: d.name,
    is_transaction: d.is_transaction,
    doc_count: d.doc_count,
    used: d.used,
    x: x + PAD + (i % 2) * (cardW + CARD_GAP),
    y: y + HEADER_H + Math.floor(i / 2) * (CARD_H + CARD_GAP),
    w: cardW,
    h: CARD_H,
  }))
  return {
    module: m.name,
    app: m.app,
    used: m.used,
    doc_count: m.doc_count,
    more: Math.max(pool.length - shown.length, 0) + (m.more_doctypes || 0),
    col: cell.c,
    row: cell.r,
    x,
    y,
    w: zoneW,
    h: zoneH,
    cards,
  }
}

const mid = (z) => ({ x: z.x + z.w / 2, y: z.y + z.h / 2 })

// Point where the ray from z's centre toward `to` leaves z's rectangle.
function edgePoint(z, to) {
  const c = mid(z)
  const dx = to.x - c.x
  const dy = to.y - c.y
  const t = Math.min(dx ? z.w / 2 / Math.abs(dx) : Infinity, dy ? z.h / 2 / Math.abs(dy) : Infinity)
  return { x: c.x + dx * t, y: c.y + dy * t }
}

// Opposite hand-offs between one pair run side by side instead of on top of each other.
function buildArrow(h, a, b, hasReverse) {
  let start = edgePoint(a, mid(b))
  let end = edgePoint(b, mid(a))
  if (hasReverse) {
    const side = h.from_module < h.to_module ? 1 : -1
    const len = Math.hypot(end.x - start.x, end.y - start.y) || 1
    const nx = (-(end.y - start.y) / len) * 14 * side
    const ny = ((end.x - start.x) / len) * 14 * side
    start = { x: start.x + nx, y: start.y + ny }
    end = { x: end.x + nx, y: end.y + ny }
  }
  const horizontal = Math.abs(end.x - start.x) >= Math.abs(end.y - start.y)
  const k = 0.45
  const c1 = horizontal ? { x: start.x + (end.x - start.x) * k, y: start.y } : { x: start.x, y: start.y + (end.y - start.y) * k }
  const c2 = horizontal ? { x: end.x - (end.x - start.x) * k, y: end.y } : { x: end.x, y: end.y - (end.y - start.y) * k }
  const path = `M ${r(start.x)} ${r(start.y)} C ${r(c1.x)} ${r(c1.y)}, ${r(c2.x)} ${r(c2.y)}, ${r(end.x)} ${r(end.y)}`
  return {
    from_module: h.from_module,
    to_module: h.to_module,
    points: [start, end],
    path,
    fullLabel: h.label || '',
    label: (h.label || '').split(', ')[0],
    adjacent: Math.abs(a.col - b.col) + Math.abs(a.row - b.row) === 1,
    vertical: a.col === b.col,
    labelAt: { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 },
    used: h.used,
  }
}

const r = (n) => Math.round(n * 10) / 10
