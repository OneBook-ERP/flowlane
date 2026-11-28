// Governance + setup data layers over frappe-ui.
import { createResource, call } from 'frappe-ui'

const GOVERN = 'flowlane.intel.api.govern'
const SETUP = 'flowlane.intel.api.govern_setup'
export const governApi = (method, params = {}) => call(`${GOVERN}.${method}`, params)
export const setupApi = (method, params = {}) => call(`${SETUP}.${method}`, params)

const clean = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== '' && v !== undefined))

export const governanceResource = (getParams) =>
  createResource({ url: `${GOVERN}.get_governance`, makeParams: () => clean(getParams()), auto: true })

export const exceptionsResource = (getParams) =>
  createResource({ url: `${GOVERN}.list_exceptions`, makeParams: () => clean(getParams()), auto: true })

export const summariesResource = () => createResource({ url: `${GOVERN}.list_summaries`, auto: true })

export const setupResource = () => createResource({ url: `${SETUP}.get_setup`, auto: true })

// download_audit is POST-only and answers with the file: fetch the bytes and save them through a blob link.
export async function downloadAudit(params) {
  const res = await fetch(`/api/method/${GOVERN}.download_audit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': window.csrf_token },
    body: JSON.stringify(clean(params)),
  })
  if (!res.ok) throw new Error(await serverMessage(res))
  const name = /filename="?([^";]+)"?/.exec(res.headers.get('Content-Disposition') || '')?.[1] || `audit.${params.fmt}`
  const url = URL.createObjectURL(await res.blob())
  const link = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// Private upload through Frappe's standard endpoint; resolves to the file_url.
export async function uploadPrivateFile(file) {
  const form = new FormData()
  form.append('file', file, file.name)
  form.append('is_private', '1')
  const res = await fetch('/api/method/upload_file', { method: 'POST', headers: { 'X-Frappe-CSRF-Token': window.csrf_token }, body: form })
  if (!res.ok) throw new Error(await serverMessage(res))
  return (await res.json()).message.file_url
}

async function serverMessage(res) {
  try {
    const body = await res.json()
    const messages = JSON.parse(body._server_messages || '[]').map((m) => JSON.parse(m).message)
    return messages[0] || body.exception || 'Request failed.'
  } catch {
    return 'Request failed.'
  }
}
