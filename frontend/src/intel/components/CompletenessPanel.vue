<script setup>
// Build completeness (standard §5): one tile per automatic check. Undocumented customisations are informational
// (grey): on a takeover project they may be earlier work or scope creep, not a fault.
import { computed } from 'vue'
import { completenessTiles } from '@/intel/data/acceptance.js'

const props = defineProps({ summary: { type: Object, default: null } })
const tiles = computed(() => completenessTiles(props.summary))
const TONES = { green: 'border-green-200 bg-green-50 text-green-900', red: 'border-red-200 bg-red-50 text-red-900', grey: 'border-gray-200 bg-gray-50 text-gray-700' }
</script>

<template>
  <div class="grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-6" data-testid="completeness">
    <div v-for="t in tiles" :key="t.code" class="rounded-lg border p-3" :class="TONES[t.tone]" :data-tone="t.tone">
      <div class="text-2xl font-semibold">{{ t.count }}</div>
      <div class="text-xs">{{ t.label }}</div>
    </div>
  </div>
</template>
