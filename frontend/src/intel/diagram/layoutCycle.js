import ELK from 'elkjs/lib/elk.bundled.js'

const NODE_W = 160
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
    : { w: NODE_W, h: NODE_H, shape: 'box' }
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
    edges: graph.edges
      .filter((e) => e.from !== e.to && ids.has(e.from) && ids.has(e.to))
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
    if (!isForward(byId[e.from], byId[e.to])) continue
    ;(groups[`out:${e.from}`] ||= []).push({ e, other: byId[e.to], key: 'out' })
    ;(groups[`in:${e.to}`] ||= []).push({ e, other: byId[e.from], key: 'in' })
  }
  const offsets = {}
  for (const list of Object.values(groups)) {
    list.sort((p, q) => p.other.y - q.other.y || p.e.id.localeCompare(q.e.id))
    list.forEach((p, i) => {
      ;(offsets[p.e.id] ||= {})[p.key] = spread(list.length, i)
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
    labelY: mid.y - 6,
    ...extra,
  }
}

function forwardEdge(edge, from, to, port, k) {
  const sy = from.y + from.h / 2 + (port.out || 0)
  const ty = to.y + to.h / 2 + (port.in || 0)
  const sx = from.x + from.w
  const dx = Math.max(50, (to.x - sx) / 2) + k * 14
  return curved(edge, [
    { x: sx, y: sy }, { x: sx + dx, y: sy }, { x: to.x - dx, y: ty }, { x: to.x, y: ty },
  ])
}

function backwardEdge(edge, from, to, k, n) {
  const sx = from.x + from.w / 2 + (k - (n - 1) / 2) * 14
  const tx = to.x + to.w / 2 + (k - (n - 1) / 2) * 14
  const bottom = Math.max(from.y + from.h, to.y + to.h)
  const depth = bottom + BACK_RISE + k * 8
  return curved(edge, [
    { x: sx, y: from.y + from.h }, { x: sx, y: depth + 10 }, { x: tx, y: depth + 10 }, { x: tx, y: to.y + to.h },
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

function buildEdges(graph, byId) {
  const edges = graph.edges.filter((e) => e.from !== e.to && byId[e.from] && byId[e.to])
  const ports = portOffsets(edges, byId)
  const total = {}
  for (const e of edges) total[`${e.from}>${e.to}`] = (total[`${e.from}>${e.to}`] || 0) + 1
  const seen = {}
  return edges.map((e) => {
    const key = `${e.from}>${e.to}`
    const k = seen[key] || 0
    seen[key] = k + 1
    const from = byId[e.from]
    const to = byId[e.to]
    return isForward(from, to)
      ? forwardEdge(e, from, to, ports[e.id] || {}, k)
      : backwardEdge(e, from, to, k, total[key])
  })
}

export async function layoutCycle(graph, { direction = 'RIGHT', manual = {} } = {}) {
  const lanes = laneOrder(graph.lanes)
  const xs = await layerX(graph, direction)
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
  return { width, height, lanes: bands, nodes: placed, edges: buildEdges(graph, byId) }
}
