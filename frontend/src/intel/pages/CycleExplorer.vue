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
const selectedId = ref(null)
const notesDismissed = ref(false)

const selectedNode = computed(() => graph.value?.nodes.find((n) => n.id === selectedId.value) || null)
const notes = computed(() => (graph.value?.notes || []).map((n) => (typeof n === 'string' ? n : n.text || n.message || JSON.stringify(n))))
const CYCLE_TITLES = { P2P: 'Procure to Pay', O2C: 'Order to Cash' }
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

    <div v-if="notes.length && !notesDismissed" class="flex items-start justify-between gap-3 border-b border-amber-200 bg-amber-50 px-6 py-2 text-sm text-amber-900">
      <ul><li v-for="(n, i) in notes" :key="i">{{ n }}</li></ul>
      <button class="text-amber-700 hover:text-amber-900" aria-label="Dismiss" @click="notesDismissed = true">✕</button>
    </div>

    <div v-if="resource.loading && !graph" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ resource.error.messages?.[0] || resource.error.message || 'Could not load this cycle.' }}</div>
    <div v-else-if="graph" class="flex min-h-0 flex-1">
      <main class="min-w-0 flex-1">
        <CycleDiagram
          :graph="graph"
          :filters="filters"
          :highlighted-variant="hovered"
          :selected-id="selectedId"
          @select="selectedId = $event"
        />
      </main>
      <NodeDetailPanel v-if="selectedNode" :node="selectedNode" class="w-80 shrink-0" @close="selectedId = null" />
      <aside class="w-64 shrink-0 overflow-y-auto border-l border-gray-200 p-4">
        <VariantList :variants="graph.variants" :active="hovered?.name" @hover="hovered = $event" />
      </aside>
    </div>
  </div>
</template>
