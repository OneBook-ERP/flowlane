<script setup>
// Side panel for a clicked document node: lane + roles, customisation markers,
// and workflow transitions.
import { computed, ref, watch } from 'vue'
import { nodeDoctype } from '@/intel/diagram/nodeLabel.js'
import { stepCardResource } from '@/intel/data/explorer.js'
import StepCard from '@/intel/components/StepCard.vue'

const props = defineProps({
  node: { type: Object, required: true },
  edges: { type: Array, default: () => [] },
  outside: { type: Array, default: () => [] }, // custom Code edges to DocTypes outside this cycle
  showCoreCode: { type: Boolean, default: false }, // the Code (inferred) filter: standard-app Code edges too
  cycle: { type: String, default: null }, // enables the Step card tab
})
const emit = defineEmits(['close', 'tab'])

const tab = ref('overview')
// The card shown is the one for the node in the panel now: a slower answer for a node clicked earlier is dropped (M12).
const shownCard = ref(null)
const card = stepCardResource({
  onSuccess(data) {
    if (data?.node === props.node.id) shownCard.value = data
  },
})
function loadCard() {
  if (shownCard.value?.node !== props.node.id) shownCard.value = null
  if (tab.value === 'card' && props.cycle && props.node.id !== '__new__') card.fetch({ cycle: props.cycle, node: props.node.id })
}
function setTab(value) {
  tab.value = value
  emit('tab', value)
  loadCard()
}
watch(() => props.node.id, () => {
  if (props.node.id === '__new__' && tab.value === 'card') setTab('overview')
  else loadCard()
})

const MARKER_LABELS = {
  custom_fields: 'Custom fields',
  property_setters: 'Property setters',
  server_scripts: 'Server scripts',
  client_scripts: 'Client scripts',
  print_formats: 'Print formats',
}

const markerRows = computed(() => {
  const m = props.node.markers || {}
  const rows = Object.entries(MARKER_LABELS)
    .filter(([key]) => m[key] > 0)
    .map(([key, label]) => ({ label, value: m[key] }))
  if (m.doc_events?.length) rows.push({ label: 'Doc events', value: m.doc_events.join(', ') })
  return rows
})
// Documents code builds by hand to or from this step, and paths an app has overridden.
const codeRows = computed(() =>
  [...props.edges, ...props.outside.map((e) => ({ ...e, outside: true }))]
    .filter((e) => (e.kind === 'Code' || e.overridden_by) && (e.from === props.node.id || e.to === props.node.id))
    .filter((e) => e.kind !== 'Code' || e.is_custom_app || props.showCoreCode)
    .map((e) => ({
      id: `${e.id}|${e.from}|${e.to}`,
      other: (e.from === props.node.id ? `→ ${e.to}` : `← ${e.from}`) + (e.outside ? ' (outside this cycle)' : ''),
      detail: e.kind === 'Code'
        ? [e.app, e.inferred_via, e.observed ? `seen ${e.observed}×` : null].filter(Boolean).join(' · ')
        : `overridden by ${e.overridden_by}`,
      source: e.kind === 'Code' ? (e.source || '').replace(/^.*\/apps\//, '') : null,
      custom: e.is_custom_app,
    }))
    .sort((a, b) => Number(b.custom) - Number(a.custom))
)
const isReal = computed(() => props.node.id !== '__new__')
</script>

<template>
  <aside class="flex h-full flex-col gap-4 overflow-y-auto border-l border-gray-200 bg-white p-4 text-sm">
    <div class="flex items-start justify-between gap-2">
      <h2 class="text-base font-semibold text-gray-900">{{ node.label }}</h2>
      <button class="text-gray-400 hover:text-gray-700" aria-label="Close" @click="$emit('close')">✕</button>
    </div>

    <div v-if="cycle && isReal" class="flex gap-1 rounded-lg bg-gray-100 p-0.5 text-xs font-medium" role="tablist">
      <button
        v-for="t in [{ id: 'overview', label: 'Overview' }, { id: 'card', label: 'Step card' }]"
        :key="t.id"
        role="tab"
        :aria-selected="tab === t.id"
        class="flex-1 rounded-md px-2 py-1"
        :class="tab === t.id ? 'bg-white text-gray-900 shadow-sm' : 'text-gray-600 hover:text-gray-900'"
        @click="setTab(t.id)"
      >
        {{ t.label }}
      </button>
    </div>

    <template v-if="tab === 'card' && isReal">
      <div v-if="card.loading && !shownCard" class="text-gray-500">Reading the step…</div>
      <div v-else-if="card.error && !shownCard" class="text-red-700">{{ card.error.messages?.[0] || card.error.message || 'Could not read the step card.' }}</div>
      <StepCard v-else-if="shownCard" :key="node.id" :card="shownCard" />
      <div v-else class="text-gray-500">Reading the step…</div>
    </template>

    <template v-else>
    <section>
      <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">Lane</div>
      <div class="mt-1 text-gray-800">{{ node.lane }}</div>
      <div v-if="node.roles?.length" class="mt-2 flex flex-wrap gap-1">
        <span v-for="r in node.roles" :key="r" class="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-700">{{ r }}</span>
      </div>
      <div v-else class="mt-1 text-xs text-gray-500">Lane from {{ node.lane_source }}</div>
    </section>

    <section>
      <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">Customisations</div>
      <dl v-if="markerRows.length" class="mt-1 space-y-1">
        <div v-for="row in markerRows" :key="row.label" class="flex justify-between gap-3">
          <dt class="text-gray-600">{{ row.label }}</dt>
          <dd class="text-right font-medium text-gray-900">{{ row.value }}</dd>
        </div>
      </dl>
      <div v-else class="mt-1 text-gray-500">Standard, nothing customised.</div>
    </section>

    <section v-if="codeRows.length">
      <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">From code</div>
      <ul class="mt-2 space-y-2">
        <li v-for="row in codeRows" :key="row.id" class="rounded-lg border p-2" :class="row.custom ? 'border-violet-300 bg-violet-50' : 'border-gray-200'">
          <div class="text-gray-900">{{ row.other }}</div>
          <div class="text-xs text-gray-600">{{ row.detail }}</div>
          <div v-if="row.source" class="mt-1 break-all font-mono text-[11px] text-gray-500">{{ row.source }}</div>
        </li>
      </ul>
    </section>

    <section v-if="node.workflow">
      <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">Workflow: {{ node.workflow.name }}</div>
      <ul class="mt-2 space-y-2">
        <li v-for="(t, i) in node.workflow.transitions" :key="i" class="rounded-lg border border-gray-200 p-2">
          <div class="text-gray-900">{{ t.state }} → {{ t.next_state }}</div>
          <div class="text-xs text-gray-500">{{ t.action }} · {{ t.allowed }}</div>
          <div v-if="t.condition" class="mt-1 text-xs">
            <span class="text-gray-700">{{ t.plain || t.condition }}</span>
            <span v-if="!t.machine_checkable" class="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">not machine-checkable</span>
          </div>
        </li>
      </ul>
    </section>

    </template>

    <router-link
      v-if="isReal && tab === 'overview'"
      :to="{ name: 'IntelDoctype', params: { doctype: nodeDoctype(node.id) } }"
      class="mt-auto rounded-lg border border-gray-300 px-3 py-2 text-center font-medium text-gray-800 hover:bg-gray-50"
    >
      View lifecycle →
    </router-link>
  </aside>
</template>
