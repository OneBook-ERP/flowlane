import ELK from 'elkjs/lib/elk.bundled.js'

const NODE_W = 150
const NODE_H = 56
const START_SIZE = 40
const ROW_GAP = 24
const LANE_PAD_TOP = 40
const LANE_PAD_BOTTOM = 20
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
      'elk.layered.spacing.nodeNodeBetweenLayers': '70',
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
    const height = LANE_PAD_TOP + rows * NODE_H + (rows - 1) * ROW_GAP + LANE_PAD_BOTTOM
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

function loopEdge(edge, node, index) {
  const rise = LOOP_RISE + index * 10
  const left = node.x + node.w * (0.3 - index * 0.08)
  const right = node.x + node.w * (0.7 - index * 0.08)
  const top = node.y - rise
  return {
    id: edge.id,
    loop: edge.loop || null,
    points: [
      { x: left, y: node.y - 1 },
      { x: left, y: top },
      { x: right, y: top },
      { x: right, y: node.y - 1 },
    ],
    labelX: (left + right) / 2,
    labelY: top - 4,
  }
}

function routedEdge(edge, from, to, offset) {
  const fy = from.y + from.h / 2 + offset
  const ty = to.y + to.h / 2 + offset
  let points
  if (to.x >= from.x + from.w + 10) {
    const mid = (from.x + from.w + to.x) / 2 + offset
    points = [
      { x: from.x + from.w, y: fy }, { x: mid, y: fy }, { x: mid, y: ty }, { x: to.x, y: ty },
    ]
  } else {
    // backward or same-column link: leave from the bottom, arrive at the bottom
    const drop = Math.max(from.y + from.h, to.y + to.h) + 14 + Math.abs(offset)
    const fx = from.x + from.w / 2 + offset
    const tx = to.x + to.w / 2 + offset
    points = [
      { x: fx, y: from.y + from.h }, { x: fx, y: drop }, { x: tx, y: drop }, { x: tx, y: to.y + to.h },
    ]
  }
  const a = points[1]
  const b = points[2]
  return { id: edge.id, loop: edge.loop || null, points, labelX: (a.x + b.x) / 2, labelY: (a.y + b.y) / 2 - 4 }
}

function buildEdges(graph, byId) {
  const pairCount = {}
  const loopCount = {}
  return graph.edges
    .filter((e) => byId[e.from] && byId[e.to])
    .map((e) => {
      if (e.from === e.to) {
        const i = loopCount[e.from] || 0
        loopCount[e.from] = i + 1
        return loopEdge(e, byId[e.from], i)
      }
      const key = `${e.from}>${e.to}`
      const i = pairCount[key] || 0
      pairCount[key] = i + 1
      return routedEdge(e, byId[e.from], byId[e.to], i * 6)
    })
}

export async function layoutCycle(graph, { direction = 'RIGHT', manual = {} } = {}) {
  const lanes = laneOrder(graph.lanes)
  const xs = await layerX(graph, direction)
  const { placed, bands, height } = placeNodes(graph, xs, lanes)
  for (const n of placed) {
    if (manual[n.id]) Object.assign(n, manual[n.id])
  }
  const byId = Object.fromEntries(placed.map((n) => [n.id, n]))
  const width = Math.max(0, ...placed.map((n) => n.x + n.w)) + MARGIN
  return { width, height, lanes: bands, nodes: placed, edges: buildEdges(graph, byId) }
}
