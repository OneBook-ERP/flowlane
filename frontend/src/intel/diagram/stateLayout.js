// State-machine columns for status steps (E3): a DocType's statuses sit in one
// row in position order, Won / Lost share the last column (stacked by placeNodes),
// other nodes keep ELK's left-to-right order around the block.
const TERMINAL = ['Won', 'Lost']
const COLUMN_GAP = 70
const STACK = 0.01 // tiny x offset: placeNodes stacks same-column nodes in position order

export function hasStatusNodes(graph) {
  return graph.nodes.some((n) => n.status)
}

function doctypeOf(node) {
  return node.id.split('·')[0]
}

function blocks(graph) {
  const out = {}
  for (const n of graph.nodes.filter((x) => x.status)) (out[doctypeOf(n)] ||= []).push(n)
  for (const list of Object.values(out)) list.sort((a, b) => a.status.position - b.status.position || a.id.localeCompare(b.id))
  return out
}

function columnsOf(list) {
  const open = list.filter((n) => !TERMINAL.includes(n.status.type)).map((n) => [n])
  const ends = list.filter((n) => TERMINAL.includes(n.status.type))
  return ends.length ? [...open, ends] : open
}

// Items in ELK order: plain nodes sharing an ELK x share a column; each status block expands into its columns.
// ELK layers a cyclic state machine freely, so a plain node that only feeds a block goes before it, and one the block
// only feeds goes after it.
function items(graph, xs) {
  const grouped = Object.values(blocks(graph)).map((nodes) => ({ x: xs[nodes[0].id], ids: new Set(nodes.map((n) => n.id)), columns: columnsOf(nodes) }))
  const list = graph.nodes.filter((n) => !n.status).map((n) => ({ x: sortKey(n, xs[n.id], grouped, graph.edges), elk: xs[n.id], columns: [[n]], plain: true }))
  list.push(...grouped)
  return list.sort((a, b) => a.x - b.x || (a.plain ? 0 : 1) - (b.plain ? 0 : 1))
}

function sortKey(node, x, grouped, edges) {
  for (const block of grouped) {
    const into = edges.some((e) => e.from === node.id && block.ids.has(e.to))
    const out = edges.some((e) => e.to === node.id && block.ids.has(e.from))
    if (into && !out) return Math.min(x, block.x - 0.5)
    if (out && !into) return Math.max(x, block.x + 0.5)
  }
  return x
}

export function stateMachineX(graph, xs, widthOf) {
  const out = {}
  let cursor = 0
  let last = null
  for (const item of items(graph, xs)) {
    if (item.plain && last && last.plain && last.elk === item.elk && last.x === item.x) {
      out[item.columns[0][0].id] = last.at
      last.width = Math.max(last.width, widthOf(item.columns[0][0]))
      continue
    }
    if (last) cursor += last.width + COLUMN_GAP
    for (const [i, column] of item.columns.entries()) {
      if (i) cursor += Math.max(...item.columns[i - 1].map(widthOf)) + COLUMN_GAP
      column.forEach((n, k) => (out[n.id] = cursor + k * STACK))
    }
    const tail = item.columns[item.columns.length - 1]
    last = { x: item.x, elk: item.elk, at: cursor, width: Math.max(...tail.map(widthOf)), plain: item.plain }
  }
  return out
}
