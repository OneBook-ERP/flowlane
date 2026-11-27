// Look of a To-Be design item (edge or node) by intel_state. Standard items
// fade back when the consultant only wants to see differences.
const LOOKS = {
  Standard: { stroke: '#94a3b8', width: 1.5, dash: null },
  Deviation: { stroke: '#c2410c', width: 2.5, dash: null },
  Configured: { stroke: '#2457a6', width: 2.5, dash: null },
  Gap: { stroke: '#b45309', width: 2, dash: null },
  Manual: { stroke: '#6b6b6b', width: 2, dash: '6 4' },
}
const FADED = 0.35
// Most significant first, for merged parallel edges.
const PRECEDENCE = ['Deviation', 'Gap', 'Configured', 'Manual', 'Standard']

export const STATE_LOOKS = LOOKS

export function strongestState(states) {
  return PRECEDENCE.find((s) => states.includes(s)) || 'Standard'
}

export function designStyle(item, { differencesOnly = true } = {}) {
  const state = LOOKS[item?.intel_state] ? item.intel_state : 'Standard'
  const faded = state === 'Standard' && differencesOnly
  return { fill: null, ...LOOKS[state], opacity: faded ? FADED : 1 }
}
