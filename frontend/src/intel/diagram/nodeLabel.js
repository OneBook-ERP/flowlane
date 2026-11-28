// Cycle node ids: a DocType ("Purchase Order") or a DocType narrowed to one sub-type ("Stock Entry·Manufacture", U+00B7).
export const SEP = '·'
export const NEW = '__new__'

export function splitNode(id) {
  const i = (id || '').indexOf(SEP)
  return i < 0 ? [id, null] : [id.slice(0, i), id.slice(i + 1)]
}

// "Stock Entry · Manufacture"; "New" for the start node; plain DocTypes unchanged.
export function nodeLabel(id) {
  if (id === NEW) return 'New'
  const [doctype, subtype] = splitNode(id)
  return subtype ? `${doctype} · ${subtype}` : id
}

export const nodeDoctype = (id) => splitNode(id)[0]
