<script setup>
// One gap element's fix type as a chip: code · tier · size, coloured by upgrade-safety tier (T3 = custom code).
import { computed } from 'vue'

const props = defineProps({ code: String, tier: String, size: String, label: String })
const TONES = { T0: 'bg-green-50 text-green-800 border-green-200', T1: 'bg-sky-50 text-sky-800 border-sky-200', T2: 'bg-amber-50 text-amber-800 border-amber-200', T3: 'bg-red-50 text-red-800 border-red-200' }
const tone = computed(() => TONES[props.tier] || 'bg-gray-50 text-gray-600 border-gray-200')
</script>

<template>
  <span class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-xs" :class="tone" :title="label">
    <b>{{ code || '?' }}</b><span v-if="tier">· {{ tier }}</span><span v-if="size">· {{ size }}</span>
  </span>
</template>
