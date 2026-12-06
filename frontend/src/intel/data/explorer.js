// Process Intel data layer: frappe-ui resources over flowlane.intel.api.*.
import { createResource } from 'frappe-ui'

export function cycleGraphResource(cycle) {
  return createResource({
    url: 'flowlane.intel.api.explorer.get_cycle_graph',
    params: { cycle },
    auto: true,
  })
}

export function lifecycleResource(doctype) {
  return createResource({
    url: 'flowlane.intel.api.explorer.get_lifecycle',
    params: { doctype },
    auto: true,
  })
}

// get_last_run raises PermissionError for anyone but System Manager / Intel
// Consultant, so a loaded result (even `{}`) also tells us Re-scan is allowed.
export function lastRunResource() {
  return createResource({ url: 'flowlane.intel.api.extract.get_last_run', auto: true })
}

export function rescanResource() {
  return createResource({ url: 'flowlane.intel.api.extract.rescan' })
}

export function landscapeResource() {
  return createResource({ url: 'flowlane.intel.api.landscape.get_landscape', auto: true })
}

// Step card of a node (roadmap §4.8): fetched when the panel's Step card tab opens.
export function stepCardResource(options = {}) {
  return createResource({ url: 'flowlane.intel.api.stepcard.get_step_card', ...options })
}
