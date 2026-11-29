import ELK from 'elkjs/lib/elk.bundled.js'
import { hasStatusNodes, stateMachineX } from './stateLayout.js'

const NODE_W = 160
const NODE_W_SUBTYPED = 260
const NODE_W_STATUS = 190
const NODE_H = 56
const START_SIZE = 40
const ROW_GAP = 24
const LANE_PAD_TOP = 40
const LANE_PAD_BOTTOM = 44
const LANE_MIN_HEIGHT = 120
const MARGIN = 30
const LOOP_RISE = 20
const START_LANE = 'Start'

const elk = new ELK()

function laneOrder(lanes) {
  return [...lanes.filter((l) => l === START_LANE), ...lanes.filter((l) => l !== START_LANE)]
}

function nodeSize(node) {
  return node.id === '__new__'
    ? { w: START_SIZE, h: START_SIZE, shape: 'start' }
    : { w: node.status ? NODE_W_STATUS : node.id.includes('·') ? NODE_W_SUBTYPED : NODE_W, h: NODE_H, shape: 'box' }
}

// ELK decides the left-to-right order (layers); lane bands decide y, because
// ELK's partitioning orders layers, it does not build horizontal swimlanes.
async function layerX(graph, direction) {
  const ids = new Set(graph.nodes.map((n) => n.id))
  const res = await elk.layout({
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': direction,
      'elk.spacing.nodeNode': '30',
      'elk.layered.spacing.nodeNodeBetweenLayers': '120',
    },
    children: graph.nodes.map((n) => {
      const { w, h } = nodeSize(n)
      return { id: n.id, width: w, height: h }
    }),
    // core Code (inferred) edges are hidden by default: they must not move the boxes
    edges: graph.edges
      .filter((e) => e.from !== e.to && ids.has(e.from) && ids.has(e.to) && !(e.kind === 'Code' && !e.is_custom_app))
      .map((e) => ({ id: e.id, sources: [e.from], targets: [e.to] })),
  })
  return Object.fromEntries(res.children.map((c) => [c.id, c.x]))
}

function placeNodes(graph, xs, lanes) {
  const rowsByLane = {}
  const slots = {}
  const placed = []
  for (const node of [...graph.nodes].sort((a, b) => xs[a.id] - xs[b.id] || a.id.localeCompare(b.id))) {
    const used = (slots[node.lane] ||= [])
    const { w, h, shape } = nodeSize(node)
    let row = 0
    while (used[row] !== undefined && used[row] > xs[node.id] - 20) row++
    used[row] = xs[node.id] + w
    rowsByLane[node.lane] = Math.max(rowsByLane[node.lane] || 0, row + 1)
    placed.push({ id: node.id, x: xs[node.id] + MARGIN, w, h, lane: node.lane, shape, row })
  }
  const bands = []
  let y = 0
  for (const name of lanes) {
    const rows = rowsByLane[name] || 1
    const height = Math.max(LANE_MIN_HEIGHT, LANE_PAD_TOP + rows * NODE_H + (rows - 1) * ROW_GAP + LANE_PAD_BOTTOM)
    bands.push({ name, y, height })
    y += height
  }
  for (const n of placed) {
    const band = bands.find((b) => b.name === n.lane)
    const base = band.y + LANE_PAD_TOP + n.row * (NODE_H + ROW_GAP)
    n.y = base + (NODE_H - n.h) / 2
    delete n.row
  }
  return { placed, bands, height: y }
}

const PORT_SPREAD = 16
const BACK_RISE = 16

function spread(count, i) {
  return count === 1 ? 0 : -PORT_SPREAD + (2 * PORT_SPREAD * i) / (count - 1)
}

function isForward(from, to) {
  return to.x >= from.x + from.w + 10
}

// Assign each edge a port offset on its node side, ordered by the other end's y.
function portOffsets(edges, byId) {
  const groups = {}
  for (const e of edges) {
    if (!isForward(byId[e.from], byId[e.to])) {
      ;(groups[`b:${e.from}`] ||= []).push({ e, other: byId[e.to], key: 'bout', axis: 'x' })
      ;(groups[`b:${e.to}`] ||= []).push({ e, other: byId[e.from], key: 'bin', axis: 'x' })
      continue
    }
    ;(groups[`out:${e.from}`] ||= []).push({ e, other: byId[e.to], key: 'out' })
    ;(groups[`in:${e.to}`] ||= []).push({ e, other: byId[e.from], key: 'in' })
  }
  const offsets = {}
  let depthIndex = 0
  for (const e of edges) {
    if (!isForward(byId[e.from], byId[e.to])) (offsets[e.id] ||= {}).depth = depthIndex++
  }
  for (const list of Object.values(groups)) {
    const ax = list[0].axis
    list.sort((p, q) => p.other[ax || 'y'] - q.other[ax || 'y'] || p.e.id.localeCompare(q.e.id))
    list.forEach((p, i) => {
      ;(offsets[p.e.id] ||= {})[p.key] = ax ? (i - (list.length - 1) / 2) * 14 : spread(list.length, i)
    })
  }
  return offsets
}

function bezierMid(p) {
  const [a, b, c, d] = p
  const at = (k) => (a[k] + 3 * b[k] + 3 * c[k] + d[k]) / 8
  return { x: at('x'), y: at('y') }
}

function curved(edge, pts, extra = {}) {
  const [start, c1, c2, end] = pts
  const mid = bezierMid(pts)
  const f = (n) => Math.round(n * 10) / 10
  return {
    id: edge.id,
    loop: edge.loop || null,
    points: pts,
    path: `M ${f(start.x)} ${f(start.y)} C ${f(c1.x)} ${f(c1.y)}, ${f(c2.x)} ${f(c2.y)}, ${f(end.x)} ${f(end.y)}`,
    labelX: mid.x,
    labelY: mid.y,
    ...extra,
  }
}

function forwardEdge(edge, from, to, port, ctx) {
  const sy = from.y + from.h / 2 + (port.out || 0)
  const ty = to.y + to.h / 2 + (port.in || 0)
  const sx = from.x + from.w
  const dx = Math.max(50, (to.x - sx) / 2)
  const direct = [{ x: sx, y: sy }, { x: sx + dx, y: sy }, { x: to.x - dx, y: ty }, { x: to.x, y: ty }]
  if (!hitsNode(direct, ctx.nodes, from, to)) return curved(edge, direct)
  const gy = gutterY(from, to, ctx.bands)
  const cy = sy + (gy - sy) * 1.35
  const cy2 = ty + (gy - ty) * 1.35
  // Residual grazing of long edges is a known limit: the renderer draws edges beneath nodes.
  const routed = [{ x: sx, y: sy }, { x: sx + dx, y: cy }, { x: to.x - dx, y: cy2 }, { x: to.x, y: ty }]
  return curved(edge, hitsNode(routed, ctx.nodes, from, to) >= hitsNode(direct, ctx.nodes, from, to) ? direct : routed)
}

function bezierAt(p, t) {
  const u = 1 - t
  const w = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t]
  return { x: p.reduce((s, q, i) => s + w[i] * q.x, 0), y: p.reduce((s, q, i) => s + w[i] * q.y, 0) }
}

// Number of sampled curve points that fall inside an intermediate node box.
function hitsNode(points, nodes, from, to) {
  let hits = 0
  for (let t = 0.05; t < 0.96; t += 0.05) {
    const p = bezierAt(points, t)
    for (const n of nodes) {
      if (n === from || n === to) continue
      if (p.x > n.x - 4 && p.x < n.x + n.w + 4 && p.y > n.y - 4 && p.y < n.y + n.h + 4) hits++
    }
  }
  return hits
}

// y of a lane gutter between the two lanes (or just below the source lane).
function gutterY(from, to, bands) {
  const fb = bands.find((b) => b.name === from.lane)
  const tb = bands.find((b) => b.name === to.lane)
  if (tb.y > fb.y) return fb.y + fb.height
  if (tb.y < fb.y) return fb.y
  return fb.y + fb.height - 8
}

function backwardEdge(edge, from, to, port) {
  const sx = from.x + from.w / 2 + (port.bout || 0)
  const tx = to.x + to.w / 2 + (port.bin || 0)
  const bottom = Math.max(from.y + from.h, to.y + to.h)
  const depth = bottom + BACK_RISE + 10 + (port.depth || 0) * 8
  return curved(edge, [
    { x: sx, y: from.y + from.h }, { x: sx, y: depth }, { x: tx, y: depth }, { x: tx, y: to.y + to.h },
  ])
}

function nodeBadges(graph) {
  const byNode = {}
  for (const e of graph.edges) {
    if (e.from !== e.to) continue
    const loop = e.loop || 'rework'
    const list = (byNode[e.from] ||= {})
    ;(list[loop] ||= []).push(e.id)
  }
  return byNode
}

// Edges sharing (from, to) collapse into one visual edge carrying all ids.
function mergeParallel(graph, byId) {
  const groups = new Map()
  const sorted = [...graph.edges].sort((a, b) => a.id.localeCompare(b.id))
  for (const e of sorted) {
    if (e.from === e.to || !byId[e.from] || !byId[e.to]) continue
    const key = `${e.from}>${e.to}`
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(e)
  }
  return [...groups.values()].map((list) => ({
    ...list[0],
    ids: list.map((e) => e.id),
    count: list.length,
    in_variant: list.some((e) => e.in_variant),
  }))
}

function buildEdges(graph, byId, ctx) {
  const merged = mergeParallel(graph, byId)
  const ports = portOffsets(merged, byId)
  return merged.map((e) => {
    const from = byId[e.from]
    const to = byId[e.to]
    const geometry = isForward(from, to)
      ? forwardEdge(e, from, to, ports[e.id] || {}, ctx)
      : backwardEdge(e, from, to, ports[e.id] || {})
    return { ...geometry, ids: e.ids, count: e.count, kind: e.kind, in_variant: e.in_variant }
  })
}

export async function layoutCycle(graph, { direction = 'RIGHT', manual = {} } = {}) {
  const lanes = laneOrder([...new Set([...graph.lanes, ...graph.nodes.map((n) => n.lane)])])
  const elkX = await layerX(graph, direction)
  const xs = hasStatusNodes(graph) ? stateMachineX(graph, elkX, (n) => nodeSize(n).w) : elkX
  const { placed, bands, height } = placeNodes(graph, xs, lanes)
  for (const n of placed) {
    if (manual[n.id]) Object.assign(n, manual[n.id])
  }
  const loops = nodeBadges(graph)
  for (const n of placed) {
    n.badges = Object.entries(loops[n.id] || {}).map(([loop, edgeIds]) => ({ loop, edgeIds }))
  }
  const byId = Object.fromEntries(placed.map((n) => [n.id, n]))
  const width = Math.max(0, ...placed.map((n) => n.x + n.w)) + MARGIN
  return { width, height, lanes: bands, nodes: placed, edges: buildEdges(graph, byId, { nodes: placed, bands }) }
}
