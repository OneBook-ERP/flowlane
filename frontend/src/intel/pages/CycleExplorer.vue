<script setup>
// Process Intel: one cycle (e.g. Procure-to-Pay) drawn as a swimlane map of
// every standard ERPNext path, with filters, a path list and a node panel.
import { ref, computed } from 'vue'
import { cycleGraphResource } from '@/intel/data/explorer.js'
import { DEFAULT_FILTERS } from '@/intel/diagram/edgeStyle.js'
import CycleDiagram from '@/intel/diagram/CycleDiagram.vue'
import FilterChips from '@/intel/components/FilterChips.vue'
import VariantList from '@/intel/components/VariantList.vue'
import NodeDetailPanel from '@/intel/components/NodeDetailPanel.vue'

const props = defineProps({ cycle: { type: String, required: true } })

const resource = cycleGraphResource(props.cycle)
const graph = computed(() => resource.data)
const filters = ref({ ...DEFAULT_FILTERS })
const hovered = ref(null)
const pinned = ref(null)
const active = computed(() => hovered.value || pinned.value)
const togglePin = (v) => (pinned.value = pinned.value?.name === v.name ? null : v)
const selectedId = ref(null)
const panelTab = ref('overview')
const notesDismissed = ref(false)

const selectedNode = computed(() => graph.value?.nodes.find((n) => n.id === selectedId.value) || null)
const notes = computed(() => (graph.value?.notes || []).map((n) => (typeof n === 'string' ? n : n?.text || n?.message)).filter(Boolean))
const LEGEND = [
  { line: '#475569', text: 'standard path' },
  { line: '#cbd5e1', dash: '6 6', text: 'new, no source' },
  { line: '#b45309', dash: '6 4', text: 'open only by a setting' },
  { line: '#a3a3a3', text: 'blocked' },
  { line: '#8b5cf6', dash: '3 3', text: 'inferred from code' },
  { glyph: '↻', color: '#6b46c1', text: 'cancel & amend' },
  { glyph: '⤺', color: '#0f766e', text: 'returns' },
  { glyph: '⚑', color: '#b45309', text: 'custom rule' },
  { glyph: '◆', color: '#6b46c1', text: 'workflow approval' },
  { glyph: 'partial', color: '#4b5563', text: 'partial allowed' },
]
const CYCLE_TITLES = { P2P: 'Procure to Pay', O2C: 'Order to Cash', MFG: 'Plan to Produce', INV: 'Inventory' }
</script>

<template>
  <div class="flex h-screen flex-col bg-white text-gray-900">
    <header class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 px-6 py-3">
      <div class="flex items-center gap-3">
        <router-link :to="{ name: 'IntelHome' }" class="text-sm text-gray-500 hover:text-gray-800">← Process Intel</router-link>
        <h1 class="text-lg font-semibold">{{ CYCLE_TITLES[cycle] || cycle }}</h1>
      </div>
      <FilterChips v-model="filters" />
    </header>
    <div class="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-gray-200 bg-gray-50 px-6 py-1.5 text-xs text-gray-600">
      <span v-for="l in LEGEND" :key="l.text" class="inline-flex items-center gap-1.5">
        <svg v-if="l.line" width="26" height="8"><line x1="0" y1="4" x2="26" y2="4" :stroke="l.line" stroke-width="1.8" :stroke-dasharray="l.dash" /></svg>
        <span v-else class="font-semibold" :style="{ color: l.color }">{{ l.glyph }}</span>
        {{ l.text }}
      </span>
    </div>

    <div v-if="notes.length && !notesDismissed" class="flex items-start justify-between gap-3 border-b border-amber-200 bg-amber-50 px-6 py-2 text-sm text-amber-900">
      <ul><li v-for="(n, i) in notes" :key="i">{{ n }}</li></ul>
      <button class="text-amber-700 hover:text-amber-900" aria-label="Dismiss" @click="notesDismissed = true">✕</button>
    </div>

    <div v-if="resource.loading && !graph" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ resource.error.messages?.[0] || resource.error.message || 'Could not load this cycle.' }}</div>
    <div v-else-if="graph" class="flex min-h-0 flex-1">
      <main class="relative min-w-0 flex-1">
        <CycleDiagram
          :graph="graph"
          :filters="filters"
          :highlighted-variant="active"
          :selected-id="selectedId"
          @select="selectedId = $event"
        />
        <NodeDetailPanel
          v-if="selectedNode"
          :node="selectedNode"
          :edges="graph.edges"
          :outside="graph.code_outside || []"
          :show-core-code="!!filters.code"
          :cycle="cycle"
          class="absolute inset-y-0 right-0 z-20 shadow-xl"
          :class="panelTab === 'card' ? 'w-[32rem] max-w-full' : 'w-80'"
          @tab="panelTab = $event"
          @close="selectedId = null; panelTab = 'overview'"
        />
      </main>
      <aside class="w-64 shrink-0 overflow-y-auto border-l border-gray-200 p-4">
        <VariantList :variants="graph.variants" :active="active?.name" :pinned="pinned?.name" @hover="hovered = $event" @pin="togglePin" />
      </aside>
    </div>
  </div>
</template>
