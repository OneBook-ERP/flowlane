// Signed Process Pack data layer: flowlane.intel.api.pack over frappe-ui.
import { createResource, call } from 'frappe-ui'

const API = 'flowlane.intel.api.pack'
export const packApi = (method, params = {}) => call(`${API}.${method}`, params)

export const packResource = (getPack) =>
  createResource({ url: `${API}.get_pack`, makeParams: () => ({ pack: getPack() }), auto: true })

export const packsListResource = () => createResource({ url: `${API}.list_packs`, auto: true })

// download_pdf is POST-only and answers with the file itself: fetch the bytes and save them through
// a blob link, so no popup is opened after an await (popup blockers would stop it).
export async function downloadPackPdf(pack) {
  const res = await fetch(`/api/method/${API}.download_pdf`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': window.csrf_token },
    body: JSON.stringify({ pack }),
  })
  if (!res.ok) throw new Error(await serverMessage(res))
  const disposition = res.headers.get('Content-Disposition') || ''
  const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] || 'signed-pack.pdf'
  const url = URL.createObjectURL(await res.blob())
  const link = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function serverMessage(res) {
  try {
    const body = await res.json()
    const messages = JSON.parse(body._server_messages || '[]').map((m) => JSON.parse(m).message)
    return messages[0] || body.exception || 'Could not download the PDF.'
  } catch {
    return 'Could not download the PDF.'
  }
}
