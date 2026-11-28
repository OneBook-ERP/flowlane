<script setup>
// Key for the diagram: Compare colours, or the thickness rule in Actual.
import { COMPARE_KEY } from '@/intel/diagram/governStyle.js'

defineProps({ mode: { type: String, required: true } })
</script>

<template>
  <div class="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-gray-600" data-testid="legend">
    <template v-if="mode === 'compare'">
      <span v-for="k in COMPARE_KEY" :key="k.label" class="inline-flex items-center gap-2">
        <svg width="28" height="8" aria-hidden="true"><line x1="0" y1="4" x2="28" y2="4" :stroke="k.color" stroke-width="3" :stroke-dasharray="k.dashed ? '5 4' : undefined" /></svg>
        {{ k.label }}
      </span>
    </template>
    <span v-else class="inline-flex items-center gap-2">
      <svg width="28" height="10" aria-hidden="true"><line x1="0" y1="5" x2="28" y2="5" stroke="#475569" stroke-width="6" /></svg>
      Thicker line, more cases
    </span>
    <span class="text-gray-500">Label: cases · median days between the documents. Click a line to see them.</span>
  </div>
</template>
