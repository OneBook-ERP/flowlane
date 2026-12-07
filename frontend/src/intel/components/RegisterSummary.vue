<script setup>
// Designer tab: the requirement register at a glance (counts by disposition) and the way into it; a selected step
// opens the register filtered to that step.
import { computed } from 'vue'
import FixTypeChip from '@/intel/components/FixTypeChip.vue'

const props = defineProps({ map: { type: String, required: true }, summary: { type: Object, default: null }, focusCode: { type: String, default: '' } })
const ORDER = ['Fit', 'Config', 'Gap', 'Parked', 'Rejected']
const counts = computed(() => ORDER.map((d) => ({ d, n: props.summary?.counts?.[d] || 0 })))
const query = computed(() => (props.focusCode ? { step: props.focusCode } : {}))
</script>

<template>
  <div class="space-y-3 text-sm">
    <div class="grid grid-cols-5 gap-1.5 text-center">
      <div v-for="c in counts" :key="c.d" class="rounded-lg border border-gray-200 px-1 py-2"><div class="text-lg font-semibold">{{ c.n }}</div><div class="text-xs text-gray-500">{{ c.d }}</div></div>
    </div>
    <p class="text-xs text-gray-600">{{ summary?.requirements || 0 }} requirements · {{ summary?.elements || 0 }} gap elements · {{ summary?.unapproved || 0 }} awaiting approval</p>
    <div v-if="summary?.step_rows?.length" class="space-y-1">
      <div class="text-xs font-semibold uppercase text-gray-500">On {{ focusCode }}</div>
      <div v-for="r in summary.step_rows" :key="r.req_id" class="rounded border border-gray-200 px-2 py-1 text-xs"><span class="font-mono">{{ r.req_id }}</span> {{ r.story }}
        <FixTypeChip v-for="e in r.elements" :key="e.gap_id" :code="e.fix_type" :tier="e.tier" :size="e.size" class="ml-1" /></div>
    </div>
    <router-link :to="{ name: 'IntelRegister', params: { map }, query }" class="inline-block rounded-lg bg-gray-900 px-3 py-1.5 text-sm text-white">{{ focusCode ? `Open register for ${focusCode}` : 'Open register' }}</router-link>
    <div class="flex gap-3 text-xs">
      <router-link :to="{ name: 'IntelDocument', params: { map, view: 'client' } }" class="text-sky-700 hover:underline">Client view</router-link>
      <router-link :to="{ name: 'IntelDocument', params: { map, view: 'builder' } }" class="text-sky-700 hover:underline">Builder view</router-link>
    </div>
  </div>
</template>
