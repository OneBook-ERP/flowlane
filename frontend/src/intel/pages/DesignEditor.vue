<script setup>
// Process Intel Designer: one company's To-Be map for a cycle. By default only
// differences from the standard flow are emphasised; the right-hand tabs hold
// the variants, gaps, rules, role matrix, scope and regenerate proposals.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { api, designResource, errorText } from '@/intel/data/design.js'
import { designStyle, strongestState } from '@/intel/diagram/designStyle.js'
import { DEFAULT_FILTERS } from '@/intel/diagram/edgeStyle.js'
import CycleDiagram from '@/intel/diagram/CycleDiagram.vue'
import VariantPicker from '@/intel/components/VariantPicker.vue'
import GapPanel from '@/intel/components/GapPanel.vue'
import RulesPanel from '@/intel/components/RulesPanel.vue'
import RoleMatrix from '@/intel/components/RoleMatrix.vue'
import ScopePanel from '@/intel/components/ScopePanel.vue'
import ProposalsPanel from '@/intel/components/ProposalsPanel.vue'
import SubmitForReviewDialog from '@/intel/components/SubmitForReviewDialog.vue'
import { useRouter } from 'vue-router'
import { nodeDoctype } from '@/intel/diagram/nodeLabel.js'

const props = defineProps({ map: { type: String, required: true } })

const router = useRouter()
const submitting = ref(false)
const canvas = ref(null)

// The diagram as currently drawn, frozen into the pack and its PDF.
function diagramSvg() {
  const svg = canvas.value?.querySelector('svg')
  if (!svg) return ''
  const copy = svg.cloneNode(true)
  copy.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  copy.setAttribute('font-family', 'Helvetica, Arial, sans-serif')
  copy.removeAttribute('class')
  return new XMLSerializer().serializeToString(copy)
}

const resource = designResource(props.map)
const design = computed(() => resource.data)
const graph = computed(() => design.value?.graph)
const differencesOnly = ref(true)
const tab = ref('variants')
const selectedId = ref(null)
const busy = ref(false)
const filters = { ...DEFAULT_FILTERS, other: true }
const canWrite = computed(() => !!design.value?.can_write)
// Client customisation, not the site-wide marker counts, drives the flag here.
const flagFn = (node) => node.intel_state === 'Configured'

const selectedNode = computed(() => graph.value?.nodes.find((n) => n.id === selectedId.value) || null)
const focusStep = computed(() => selectedNode.value?.step || null)
const lanes = computed(() => graph.value?.lanes || [])
// role rows are per DocType: two sub-typed steps (Stock Entry·Transfer, Stock Entry·Manufacture) share one
const doctypes = computed(() => [...new Set((graph.value?.nodes || []).map((n) => n.id).filter((id) => !id.startsWith('manual:') && id !== '__new__').map(nodeDoctype))])

const TABS = computed(() => [
  { key: 'variants', label: 'Variants' },
  { key: 'gaps', label: 'Gaps', count: design.value?.gaps.length },
  { key: 'rules', label: 'Rules', count: design.value?.rules.length },
  { key: 'roles', label: 'Roles', count: design.value?.roles.length },
  { key: 'scope', label: 'Scope', count: design.value?.scope.length },
  { key: 'proposals', label: 'Proposals', count: design.value?.proposals.length, alert: true },
])

// Standard nodes stay emphasised when they touch a changed connection.
const changedNodeIds = computed(() => {
  const ids = new Set()
  for (const e of graph.value?.edges || []) {
    if (e.intel_state !== 'Standard') [e.from, e.to].forEach((i) => ids.add(i))
  }
  return ids
})
function edgeStyleFn(_edge, source) {
  const state = strongestState(source.map((s) => s.intel_state))
  const look = designStyle({ intel_state: state }, { differencesOnly: differencesOnly.value })
  const named = source.find((s) => s.intel_state === state && s.variant)
  return state === 'Deviation' && named ? { ...look, label: named.variant } : look
}
function nodeStyleFn(node) {
  const state = node.intel_state || 'Standard'
  if (state !== 'Standard') return designStyle(node, { differencesOnly: differencesOnly.value })
  const faded = differencesOnly.value && !changedNodeIds.value.has(node.id)
  return { opacity: faded ? 0.35 : 1 }
}

function selectNode(id) {
  selectedId.value = id
  if (id && !['gaps', 'rules'].includes(tab.value)) tab.value = 'gaps'
}

async function run(method, params, done) {
  busy.value = true
  try {
    const result = await api(method, params)
    await resource.reload()
    done?.(result)
    return true
  } catch (e) {
    toast.error(errorText(e))
    return false
  } finally {
    busy.value = false
  }
}

const withMap = (doc) => ({ doc: { ...doc, process_map: props.map } })
const saveGap = (doc) => run('save_gap', withMap(doc))
const saveRule = (doc) => run('save_rule', withMap(doc))
const saveRole = (doc) => run('save_role_row', withMap(doc))
const saveScope = (doc) => run('save_scope', withMap(doc))
const remove = (method) => (name) => run(method, { name })

const changeVariants = (variants) =>
  run('set_variants', { map: props.map, variants }, (proposals) => {
    tab.value = 'proposals'
    if (!proposals.length) toast.info('No changes to the map from that selection.')
  })
const applyProposals = (ids) =>
  run('apply_proposals', { map: props.map, ids }, (c) => {
    toast.success(`Applied: ${c.added} added, ${c.marked_unavailable} marked unavailable, ${c.relinked || 0} relinked, ${c.removed} removed`)
    tab.value = 'variants'
  })

const LEGEND = [
  { line: '#94a3b8', text: 'standard' },
  { line: '#c2410c', w: 3, text: 'deviation from standard' },
  { line: '#6b6b6b', dash: '6 4', text: 'manual step or path' },
  { gap: true, text: 'open gap' },
]
</script>

<template>
  <div class="flex h-screen flex-col bg-white text-gray-900">
    <header class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 px-6 py-3">
      <div class="min-w-0">
        <div class="flex items-center gap-3">
          <router-link :to="{ name: 'IntelHome' }" class="text-sm text-gray-500 hover:text-gray-800">← Process Intel</router-link>
          <h1 v-if="design" class="truncate text-lg font-semibold">{{ design.cycle }} · {{ design.company }}</h1>
        </div>
        <p v-if="design" class="mt-0.5 text-sm font-medium text-gray-700">{{ design.summary.text }}</p>
      </div>
      <div class="flex items-center gap-4">
        <label class="flex cursor-pointer items-center gap-2 text-sm">
          <input v-model="differencesOnly" type="checkbox" />
          Differences only
        </label>
        <Button v-if="canWrite" variant="subtle" :disabled="!graph?.nodes.length" @click="submitting = true">Submit for review</Button>
      </div>
    </header>
    <div class="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-gray-200 bg-gray-50 px-6 py-1.5 text-xs text-gray-600">
      <span v-for="l in LEGEND" :key="l.text" class="inline-flex items-center gap-1.5">
        <svg v-if="l.line" width="26" height="8"><line x1="0" y1="4" x2="26" y2="4" :stroke="l.line" :stroke-width="l.w || 1.8" :stroke-dasharray="l.dash" /></svg>
        <span v-else class="inline-block h-3.5 w-3.5 rounded-full bg-amber-700" />
        {{ l.text }}
      </span>
    </div>

    <div v-if="resource.loading && !design" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <div v-else-if="design" class="flex min-h-0 flex-1">
      <main ref="canvas" class="min-w-0 flex-1">
        <CycleDiagram
          :graph="graph"
          :filters="filters"
          :selected-id="selectedId"
          :edge-style-fn="edgeStyleFn"
          :node-style-fn="nodeStyleFn"
          :flag-fn="flagFn"
          @select="selectNode"
        />
      </main>
      <aside class="flex w-[26rem] shrink-0 flex-col border-l border-gray-200">
        <nav class="flex flex-wrap gap-x-3 gap-y-1 border-b border-gray-200 px-3 pt-2 text-sm">
          <button
            v-for="t in TABS"
            :key="t.key"
            class="border-b-2 px-1 pb-1.5"
            :class="tab === t.key ? 'border-gray-900 font-medium text-gray-900' : 'border-transparent text-gray-500 hover:text-gray-800'"
            @click="tab = t.key"
          >
            {{ t.label }}
            <span v-if="t.count" class="ml-0.5 rounded-full px-1.5 text-xs" :class="t.alert ? 'bg-amber-600 text-white' : 'bg-gray-100 text-gray-600'">{{ t.count }}</span>
          </button>
        </nav>
        <div v-if="selectedNode" class="flex items-center justify-between gap-2 border-b border-gray-200 bg-gray-50 px-4 py-2 text-sm">
          <span class="truncate font-medium">{{ selectedNode.label }}</span>
          <span class="flex gap-2">
            <Button size="sm" variant="subtle" @click="tab = 'gaps'">Gaps</Button>
            <button class="text-gray-400 hover:text-gray-700" aria-label="Clear selection" @click="selectedId = null">✕</button>
          </span>
        </div>
        <div class="min-h-0 flex-1 overflow-y-auto p-4">
          <VariantPicker v-if="tab === 'variants'" :variants="graph.variants" :selected="design.variants_selected" :busy="busy" :can-write="canWrite" @change="changeVariants" />
          <GapPanel v-else-if="tab === 'gaps'" :gaps="design.gaps" :nodes="graph.nodes" :focus-step="focusStep" :busy="busy" :can-write="canWrite" :saver="saveGap" @delete="remove('delete_gap')($event)" @clear-focus="selectedId = null" />
          <RulesPanel v-else-if="tab === 'rules'" :rules="design.rules" :nodes="graph.nodes" :focus-step="focusStep" :busy="busy" :can-write="canWrite" :saver="saveRule" @delete="remove('delete_rule')($event)" @clear-focus="selectedId = null" />
          <RoleMatrix v-else-if="tab === 'roles'" :rows="design.roles" :lanes="lanes" :doctypes="doctypes" :busy="busy" :can-write="canWrite" :saver="saveRole" @delete="remove('delete_role_row')($event)" />
          <ScopePanel v-else-if="tab === 'scope'" :items="design.scope" :busy="busy" :can-write="canWrite" :saver="saveScope" @delete="remove('delete_scope')($event)" />
          <ProposalsPanel v-else :proposals="design.proposals" :busy="busy" :can-write="canWrite" @apply="applyProposals" />
        </div>
      </aside>
    </div>
    <SubmitForReviewDialog
      v-if="submitting"
      :map="map"
      :get-svg="diagramSvg"
      @close="submitting = false"
      @submitted="(pack) => router.push({ name: 'IntelPack', params: { pack } })"
    />
  </div>
</template>
