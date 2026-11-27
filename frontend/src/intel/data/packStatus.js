// "Draft" when the design was never submitted, else the most recent live pack.
const RANK = { 'In Review': 0, Signed: 1 }
export function packStatusFor(packs, map) {
  const live = (packs || []).filter((p) => p.process_map === map && p.status in RANK)
  if (!live.length) return { label: 'Draft', tone: 'gray', pack: null }
  const best = live.sort((a, b) => RANK[a.status] - RANK[b.status])[0]
  return { label: `${best.status} v${best.version}`, tone: best.status === 'Signed' ? 'green' : 'amber', pack: best.name }
}
