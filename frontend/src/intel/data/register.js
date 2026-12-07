// Requirement register data layer (Plan 11): flowlane.intel.api.register over frappe-ui, plus the pure helpers the
// register, element form and document pages share (tested in register.test.js).
import { createResource, call } from 'frappe-ui'

const API = 'flowlane.intel.api.register'
export const registerApi = (method, params = {}) => call(`${API}.${method}`, params)
export const registerResource = (map) => createResource({ url: `${API}.list_register`, params: { map }, auto: true })
export const documentResource = (getParams) =>
  createResource({ url: `${API}.get_document`, makeParams: getParams, auto: true })

export const SIZE_HOURS = { 0: 0, XS: 1, S: 5, M: 16, L: 52, XL: 80 }
export const MUST_LIMIT = 60
export const MOSCOW = ['Must', 'Should', 'Could', "Won't"]
export const DISPOSITIONS = ['Fit', 'Config', 'Gap', 'Parked', 'Rejected']
export const APPROVALS = ['Proposed', 'Approved', 'Returned']
const LIVE = ['Open', 'Built', 'Verified']

// Effort by MoSCoW over the live elements of in-scope requirements (as the server's effort_share).
export function mustEffortShare(rows) {
  const hours = { Must: 0, Should: 0, Could: 0 }
  for (const r of rows || []) {
    if (['Rejected', 'Parked'].includes(r.disposition) || !(r.moscow in hours)) continue
    for (const e of r.elements || []) if (LIVE.includes(e.status || 'Open')) hours[r.moscow] += SIZE_HOURS[e.size] || 0
  }
  const total = hours.Must + hours.Should + hours.Could
  const pct = (k) => (total ? Math.round((1000 * hours[k]) / total) / 10 : 0)
  const must = pct('Must')
  return { total_hours: total, must_pct: must, should_pct: pct('Should'), could_pct: pct('Could'), warning: must > MUST_LIMIT }
}

const fixType = (fixTypes, code) => (fixTypes || []).find((f) => f.code === code)
export const allowedTiers = (fixTypes, code) => fixType(fixTypes, code)?.tiers || []
// Sizes outside the band are allowed but warned about; the band comes first.
export function allowedSizes(fixTypes, code) {
  const band = fixType(fixTypes, code)?.sizes || []
  return { band, all: Object.keys(SIZE_HOURS), warn: (size) => !!size && !!code && (size === 'XL' || !band.includes(size)) }
}
export const isT3 = (element) => element?.tier === 'T3'

// The element form's starting values: the element's own, or blanks for a new one.
export function elementFormState(element) {
  const keys = ['title', 'fix_type', 'tier', 'size', 'business_reason', 'solution_note', 'design_notes']
  const needs = Array.isArray(element?.needs) ? element.needs : element?.needs ? JSON.parse(element.needs) : []
  return { form: Object.fromEntries(keys.map((k) => [k, element?.[k] || ''])), needs: [...needs] }
}

// Builder-only sections never appear in the client view, whatever the server sends.
export const BUILDER_ONLY = [8, 14, 15]
export const visibleSections = (view, sections) => (sections || []).filter((s) => view === 'builder' || !BUILDER_ONLY.includes(s.no))
export const sectionPlaceholder = (section) => (!section?.built ? section?.content?.note || 'Not in scope of this version' : null)

export function filterRegister(rows, f = {}) {
  return (rows || []).filter((r) => {
    if (f.step && r.step_code !== f.step && r.map_step !== f.step) return false
    if (f.moscow && r.moscow !== f.moscow) return false
    if (f.disposition && r.disposition !== f.disposition) return false
    if (f.approval && !(r.elements || []).some((e) => e.approval_status === f.approval && e.status !== 'Withdrawn')) return false
    if (f.warnings && !warningsOf(r).length) return false
    return true
  })
}

export const warningsOf = (r) => [...(r.quality_warnings || []), ...(r.disposition_warnings || []), ...(r.t3_problems || [])]
export const gapNo = (gapId) => (gapId || '').split('-').pop()
export const elementLine = (e) => `${gapNo(e.gap_id)} · ${e.title || e.behaviour} — ${e.fix_type || '?'} · ${e.tier || '?'} · ${e.size || '?'}`

// download_document_pdf is POST-only and answers with the file (same pattern as downloadPackPdf).
export async function downloadDocumentPdf(map, pack) {
  const res = await fetch(`/api/method/${API}.download_document_pdf`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': window.csrf_token },
    body: JSON.stringify(pack ? { map, pack } : { map }),
  })
  if (!res.ok) throw new Error('Could not download the PDF.')
  const name = /filename="?([^";]+)"?/.exec(res.headers.get('Content-Disposition') || '')?.[1] || 'client-view.pdf'
  const url = URL.createObjectURL(await res.blob())
  const link = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
