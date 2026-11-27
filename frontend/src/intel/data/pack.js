// Signed Process Pack data layer: flowlane.intel.api.pack over frappe-ui.
import { createResource, call } from 'frappe-ui'

const API = 'flowlane.intel.api.pack'
export const packApi = (method, params = {}) => call(`${API}.${method}`, params)

export const packResource = (getPack) =>
  createResource({ url: `${API}.get_pack`, makeParams: () => ({ pack: getPack() }), auto: true })

export const packsListResource = () => createResource({ url: `${API}.list_packs`, auto: true })
