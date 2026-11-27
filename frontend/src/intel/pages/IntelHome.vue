<script setup>
// Process Intel landing page: the cycles we can map, plus the extractor's last
// run and a Re-scan button for Intel Consultants.
import { computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { lastRunResource, rescanResource, cycleGraphResource } from '@/intel/data/explorer.js'

const CYCLES = [
  { key: 'P2P', title: 'Procure to Pay', blurb: 'Material request, quotation, purchase order, receipt, invoice and payment.' },
  { key: 'O2C', title: 'Order to Cash', blurb: 'Lead, quotation, sales order, delivery, invoice and payment.' },
]

// O2C variants arrive in a later plan: a cycle with no variants is "coming soon".
const graphs = Object.fromEntries(CYCLES.map((c) => [c.key, cycleGraphResource(c.key)]))
const comingSoon = (key) => {
  const g = graphs[key]
  return !g.loading && !!g.data && !g.data.variants?.length
}
const loadError = (key) => {
  const g = graphs[key]
  return g.loading ? null : g.error?.messages?.[0] || g.error?.message || null
}

const lastRun = lastRunResource()
const rescan = rescanResource()
// get_last_run is restricted to the same roles as rescan, so an error means "not allowed".
const canRescan = computed(() => lastRun.data !== null && !lastRun.error)
const run = computed(() => lastRun.data || null)

function formatTime(value) {
  return value ? new Date(value.replace(' ', 'T')).toLocaleString() : null
}

async function startRescan() {
  try {
    await rescan.submit()
    toast.success('Re-scan queued. Refresh in a minute to see the result.')
  } catch (e) {
    toast.error(e.messages?.[0] || e.message || 'Could not start the re-scan.')
  }
}
</script>

<template>
  <div class="min-h-screen bg-gray-50 text-gray-900">
    <div class="mx-auto max-w-4xl px-6 py-10">
      <h1 class="text-2xl font-semibold">Process Intel</h1>
      <p class="mt-1 text-sm text-gray-600">Every standard ERPNext path for a business cycle, drawn as a swimlane map.</p>

      <div class="mt-8 grid gap-4 sm:grid-cols-2">
        <component
          :is="comingSoon(c.key) ? 'div' : 'router-link'"
          v-for="c in CYCLES"
          :key="c.key"
          v-bind="comingSoon(c.key) ? { 'aria-disabled': true } : { to: { name: 'IntelCycle', params: { cycle: c.key } } }"
          class="rounded-xl border border-gray-200 bg-white p-5"
          :class="comingSoon(c.key) ? 'opacity-60' : 'transition-shadow hover:shadow-md'"
        >
          <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">{{ c.key }}</div>
          <div class="mt-1 text-lg font-semibold">{{ c.title }}</div>
          <p class="mt-2 text-sm text-gray-600">{{ c.blurb }}</p>
          <span v-if="comingSoon(c.key)" class="mt-3 inline-block rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600">coming soon</span>
          <span v-else-if="loadError(c.key)" class="mt-3 block text-xs text-red-700">Could not load: {{ loadError(c.key) }}</span>
        </component>
      </div>

      <section v-if="canRescan" class="mt-8 flex items-center justify-between gap-4 rounded-xl border border-gray-200 bg-white p-5">
        <div class="text-sm">
          <div class="font-medium">Code scan</div>
          <div v-if="run && run.name" class="mt-0.5 text-gray-600">
            Last run {{ formatTime(run.finished_on || run.started_on) }} · {{ run.status }}
          </div>
          <div v-else class="mt-0.5 text-gray-600">Not run yet.</div>
        </div>
        <Button variant="subtle" :loading="rescan.loading" @click="startRescan">Re-scan</Button>
      </section>
    </div>
  </div>
</template>
