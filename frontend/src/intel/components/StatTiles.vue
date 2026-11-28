<script setup>
// Headline numbers of the governance page. A rate tile turns amber/red as conformance drops.
import { computed } from 'vue'

const props = defineProps({ headline: { type: Object, required: true } })
const emit = defineEmits(['open-exceptions'])

const pct = (v) => (v == null ? '–' : `${v}%`)
const tone = (v) => (v == null ? 'text-gray-400' : v >= 95 ? 'text-green-700' : v >= 80 ? 'text-amber-700' : 'text-red-700')
const tiles = computed(() => {
  const h = props.headline
  return [
    { key: 'cases', label: 'Cases', value: h.cases, hint: `${h.measured} measured` },
    { key: 'conforming', label: 'Conforming', value: pct(h.conforming_pct), cls: tone(h.conforming_pct), hint: 'path, roles and approvals' },
    { key: 'path', label: 'Path', value: pct(h.path_pct), cls: tone(h.path_pct), hint: 'followed the signed route' },
    { key: 'role', label: 'Roles', value: pct(h.role_pct), cls: tone(h.role_pct), hint: 'right lane did the step' },
    { key: 'approval', label: 'Approvals', value: pct(h.approval_pct), cls: tone(h.approval_pct), hint: h.approval_unchecked ? `${h.approval_unchecked} cases: approval not checked` : 'before submit' },
    { key: 'open', label: 'Open exceptions', value: h.exceptions_open, cls: h.exceptions_open ? 'text-amber-700' : 'text-green-700', hint: 'waiting for review (click to list)', action: true },
  ]
})
</script>

<template>
  <div class="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6" data-testid="stat-tiles">
    <component
      :is="t.action ? 'button' : 'div'"
      v-for="t in tiles"
      :key="t.key"
      class="rounded-xl border border-gray-200 bg-white px-4 py-3 text-left"
      :class="{ 'hover:border-gray-400': t.action }"
      :data-tile="t.key"
      :type="t.action ? 'button' : undefined"
      @click="t.action && emit('open-exceptions')"
    >
      <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">{{ t.label }}</div>
      <div class="mt-1 text-2xl font-semibold" :class="t.cls">{{ t.value }}</div>
      <div class="mt-0.5 truncate text-xs text-gray-500" :title="t.hint">{{ t.hint }}</div>
    </component>
  </div>
</template>
