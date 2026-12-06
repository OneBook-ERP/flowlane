<script setup>
// Governance: how the organisation actually runs against the signed process. Actual / Compare map with mined
// volumes, headline rates, the exception register and the audit export.
import { ref, computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Button, toast } from 'frappe-ui'
import { governanceResource, downloadAudit } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'
import { DEFAULT_FILTERS } from '@/intel/diagram/edgeStyle.js'
import { governEdgeStyle, governNodeStyle, maxCount, periodRange } from '@/intel/diagram/governStyle.js'
import CycleDiagram from '@/intel/diagram/CycleDiagram.vue'
import StatTiles from '@/intel/components/StatTiles.vue'
import CompareLegend from '@/intel/components/CompareLegend.vue'
import ExceptionRegister from '@/intel/components/ExceptionRegister.vue'
import DocumentsDrawer from '@/intel/components/DocumentsDrawer.vue'

const props = defineProps({ pack: { type: String, required: true } })
const router = useRouter()

const mode = ref('actual')
const preset = ref('all')
const custom = ref({ from: '', to: '' })
const period = computed(() => (preset.value === 'custom' ? { from: custom.value.from || null, to: custom.value.to || null } : periodRange(preset.value)))
const resource = governanceResource(() => ({ pack: props.pack, period_from: period.value.from, period_to: period.value.to }))
watch([() => props.pack, period], () => resource.reload())

const data = computed(() => resource.data)
const graph = computed(() => data.value?.graph)
const info = computed(() => data.value?.pack)
const max = computed(() => maxCount(graph.value?.edges || []))
const filters = { ...DEFAULT_FILTERS, other: true }
const edge = ref(null)
const reloadKey = ref(0)
const exporting = ref('')
const statusFilter = ref('Unreviewed')

function openExceptions() {
  statusFilter.value = 'Unreviewed'
  document.getElementById('exceptions')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// count and usage live on the source edges: merged parallel edges carry the route count in `count`.
const edgeStyleFn = (_edge, source) => governEdgeStyle(source[0], mode.value, max.value)
const nodeStyleFn = (node) => governNodeStyle(node, mode.value)
const flagFn = () => false

async function exportAudit(fmt) {
  exporting.value = fmt
  try {
    await downloadAudit({ pack: props.pack, fmt, period_from: period.value.from, period_to: period.value.to })
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    exporting.value = ''
  }
}

// The diagram speaks node ids; documents are listed per doctype pair.
function pickEdge(e) {
  const doctype = (id) => graph.value.nodes.find((n) => n.id === id)?.doctype
  const [from, to] = [doctype(e.from), doctype(e.to)]
  edge.value = from && to ? { from, to } : null
}

function changed() {
  resource.reload()
  reloadKey.value++
}
const goVersion = (e) => router.push({ name: 'IntelGovern', params: { pack: e.target.value } })
const fmt = (v) => (v ? new Date(v.replace(' ', 'T')).toLocaleDateString() : '')
const fmtTime = (v) => (v ? new Date(v.replace(' ', 'T')).toLocaleString() : 'never')
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900">
    <div v-if="resource.loading && !data" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <template v-else-if="data">
      <header class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
        <div class="min-w-0">
          <router-link :to="{ name: 'IntelHome' }" class="text-sm text-gray-500 hover:text-gray-800">← Process Intel</router-link>
          <div class="mt-0.5 flex flex-wrap items-center gap-3">
            <h1 class="truncate text-lg font-semibold">{{ info.cycle }} · {{ info.company }}</h1>
            <select :value="pack" class="rounded-lg border border-gray-300 px-2 py-1 text-sm" aria-label="Pack version" @change="goVersion">
              <option v-for="v in data.versions" :key="v.name" :value="v.name">Signed pack v{{ v.version }}{{ v.status === 'Superseded' ? ' (superseded)' : '' }}</option>
            </select>
            <router-link :to="{ name: 'IntelPack', params: { pack } }" class="text-sm text-blue-700 hover:underline">View signed pack</router-link>
          </div>
          <p class="mt-0.5 text-xs text-gray-500">
            Measured against v{{ info.version }} · hash {{ (info.content_hash || '').slice(0, 12) }}<span v-if="info.effective_from"> · in force from {{ fmt(info.effective_from) }}</span> · last mined {{ fmtTime(data.last_mined_at) }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <div class="flex items-center gap-2 text-sm">
            <select v-model="preset" class="rounded-lg border border-gray-300 px-2 py-1" aria-label="Period">
              <option value="all">All time</option>
              <option value="30">Last 30 days</option>
              <option value="90">Last 90 days</option>
              <option value="365">Last 12 months</option>
              <option value="custom">Custom…</option>
            </select>
            <template v-if="preset === 'custom'">
              <input v-model="custom.from" type="date" class="rounded-lg border border-gray-300 px-2 py-1" aria-label="From" />
              <input v-model="custom.to" type="date" class="rounded-lg border border-gray-300 px-2 py-1" aria-label="To" />
            </template>
          </div>
          <div v-if="data.can_export" class="flex items-center gap-1.5">
            <Button variant="solid" :loading="exporting === 'pdf'" @click="exportAudit('pdf')">Export audit PDF</Button>
            <Button variant="subtle" :loading="exporting === 'csv'" @click="exportAudit('csv')">CSV</Button>
          </div>
          <router-link v-if="data.can_export" :to="{ name: 'IntelSetup' }" class="text-sm text-gray-600 hover:text-gray-900">Setup</router-link>
        </div>
      </header>

      <div class="mx-auto max-w-[1560px] space-y-5 p-6">
        <StatTiles :headline="data.headline" @open-exceptions="openExceptions" />
        <p v-if="data.masked" class="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">Names outside your own lane are shown as lane names.</p>

        <section class="overflow-hidden rounded-xl border border-gray-200 bg-white">
          <div class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 px-5 py-3">
            <div class="inline-flex overflow-hidden rounded-lg border border-gray-300 text-sm" role="group" aria-label="View">
              <button type="button" class="px-4 py-1.5" :class="mode === 'actual' ? 'bg-gray-900 text-white' : 'bg-white hover:bg-gray-50'" :aria-pressed="mode === 'actual'" @click="mode = 'actual'">Actual</button>
              <button type="button" class="border-l border-gray-300 px-4 py-1.5" :class="mode === 'compare' ? 'bg-gray-900 text-white' : 'bg-white hover:bg-gray-50'" :aria-pressed="mode === 'compare'" @click="mode = 'compare'">Compare with signed design</button>
            </div>
            <CompareLegend :mode="mode" />
          </div>
          <div class="h-[460px]">
            <CycleDiagram :graph="graph" :filters="filters" :selected-id="null" :edge-style-fn="edgeStyleFn" :node-style-fn="nodeStyleFn" :flag-fn="flagFn" selectable-edges @select-edge="pickEdge" />
          </div>
        </section>

        <ExceptionRegister id="exceptions" v-model:status="statusFilter" :pack="pack" :period="period" :can-review="data.can_review" :reload-key="reloadKey" @changed="changed" />
      </div>
      <DocumentsDrawer v-if="edge" :key="edge.from + edge.to" :pack="pack" :edge="edge" @close="edge = null" />
    </template>
  </div>
</template>
