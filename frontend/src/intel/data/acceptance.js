// Acceptance tests, UAT runs and the audit view (Plan 12): flowlane.intel.api.register over frappe-ui, plus the pure
// helpers the three pages share (tested in acceptance.test.js).
import { createResource } from 'frappe-ui'

const API = 'flowlane.intel.api.register'
export const testsResource = (map) => createResource({ url: `${API}.list_tests`, params: { map }, auto: true })
export const runsResource = (map) => createResource({ url: `${API}.list_runs`, params: { map }, auto: true })
export const traceResource = (map) => createResource({ url: `${API}.get_trace`, params: { map }, auto: true })
export const traceCsvUrl = (map) => `/api/method/${API}.download_trace_csv?map=${encodeURIComponent(map)}`

export const KINDS = ['Standard', 'Requirement', 'Gap', 'Negative']
export const RESULTS = ['Pass', 'Fail', 'Blocked', 'Not run']
export const SEVERITIES = ['P1', 'P2', 'P3', 'P4']
const KEYWORDS = ['Scenario', 'Given', 'When', 'Then', 'And', 'But']

// One scenario line split for display: its keyword (if any) and the rest.
export function gherkinLines(text) {
  return (text || '').split('\n').filter((l) => l.trim()).map((line) => {
    const t = line.trim()
    const kw = KEYWORDS.find((k) => t === k || t.startsWith(`${k} `) || (k === 'Scenario' && t.startsWith('Scenario:')))
    return kw ? { keyword: kw, rest: t.slice(kw.length).replace(/^:?\s*/, ''), indent: kw !== 'Scenario' } : { keyword: '', rest: t, indent: true }
  })
}

export function filterTests(tests, f = {}) {
  const q = (f.q || '').toLowerCase()
  return (tests || []).filter((t) => {
    if (f.kind && t.kind !== f.kind && !(f.kind === 'Negative' && t.negative)) return false
    if (f.status && t.status !== f.status) return false
    if (!f.retired && t.status === 'Retired' && f.status !== 'Retired') return false
    if (q && !`${t.test_id} ${t.title} ${t.scenario}`.toLowerCase().includes(q)) return false
    return true
  })
}

export function resultCounts(results) {
  const out = Object.fromEntries(RESULTS.map((r) => [r, 0]))
  for (const r of results || []) out[r.result || 'Not run'] += 1
  return out
}

// What the tester must fill before saving a result; mirrors the server's checks.
export function resultErrors(form) {
  const errs = []
  if (['Fail', 'Blocked'].includes(form.result)) {
    if (!form.defect_ref) errs.push('Defect reference is required')
    if (!form.defect_severity) errs.push('Severity is required')
  }
  return errs
}

// Completeness tiles: one per check; Undocumented is informational and shown grey, never red.
export function completenessTiles(summary) {
  const counts = summary?.counts || {}
  const labels = summary?.labels || {}
  return Object.keys(counts).map((code) => {
    const info = code === 'UNDOCUMENTED_CUSTOMISATION'
    return { code, label: labels[code] || code, count: counts[code], tone: info ? 'grey' : counts[code] ? 'red' : 'green' }
  })
}

// A trace row is complete when its chain reaches a passed test (or it needs nothing to be built or tested).
export function traceState(row) {
  if (row.note && !row.test_ids?.length) return 'standard'
  if (row.gap_id && !(row.artefacts || []).length && !['S0', 'S1', 'P1'].includes(row.fix_type)) return 'gap'
  if (!row.test_ids?.length) return row.moscow === 'Must' || row.gap_id ? 'gap' : 'partial'
  const res = row.latest_result?.result
  if (res === 'Pass') return 'complete'
  if (res === 'Fail' || res === 'Blocked') return 'failing'
  return 'partial'
}

// Only the latest of overlapping requests counts: a slow earlier answer resolves as { current: false }.
export function latestOnly() {
  let token = 0
  return (promise) => {
    const mine = ++token
    return Promise.resolve(promise).then(
      (value) => (mine === token ? { current: true, value } : { current: false }),
      (error) => {
        if (mine === token) throw error
        return { current: false }
      },
    )
  }
}
