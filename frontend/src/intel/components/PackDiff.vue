<script setup>
// What changed since the previous version: added green, removed red struck through, changed amber.
import { computed } from 'vue'
import { diffSections } from '@/intel/diagram/packDescribe.js'

const props = defineProps({ diff: { type: Object, default: null } })
const sections = computed(() => diffSections(props.diff))
const lanes = computed(() => props.diff?.changed_lanes || [])
</script>

<template>
  <div class="text-sm">
    <p v-if="!sections.length" class="text-gray-500">No changes from the previous version.</p>
    <div v-for="s in sections" :key="s.section" class="mb-3">
      <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">{{ s.label }}</div>
      <ul class="mt-1 space-y-1">
        <li v-for="t in s.added" :key="`a-${t}`" class="rounded bg-green-50 px-2 py-1 text-green-800"><b>+</b> {{ t }}</li>
        <li v-for="t in s.removed" :key="`r-${t}`" class="rounded bg-red-50 px-2 py-1 text-red-700 line-through"><b>−</b> {{ t }}</li>
        <li v-for="c in s.changed" :key="`c-${c.to}`" class="rounded bg-amber-50 px-2 py-1 text-amber-800">
          <b>~</b> <span class="line-through opacity-70">{{ c.from }}</span> → {{ c.to }}
        </li>
      </ul>
    </div>
    <p v-if="lanes.length" class="mt-2 text-xs text-gray-600">Needs a new signature: {{ lanes.join(', ') }}. Other lanes carry their earlier approval.</p>
  </div>
</template>
