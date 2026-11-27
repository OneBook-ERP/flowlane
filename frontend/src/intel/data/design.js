// Designer data layer: flowlane.intel.api.design over frappe-ui.
import { createResource, call } from 'frappe-ui'

const API = 'flowlane.intel.api.design'
export const api = (method, params = {}) => call(`${API}.${method}`, params)

export const designResource = (map) =>
  createResource({ url: `${API}.get_design`, params: { map }, auto: true })

export const designsListResource = () => createResource({ url: `${API}.list_designs`, auto: true })

export const companiesResource = () =>
  createResource({
    url: 'frappe.client.get_list',
    params: { doctype: 'Company', fields: ['name'], limit_page_length: 100 },
    auto: true,
  })

export const errorText = (e) => e?.messages?.[0] || e?.message || 'Something went wrong.'
