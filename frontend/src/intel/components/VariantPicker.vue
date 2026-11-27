<script setup>
// Tick the standard paths this company uses. Ticking or unticking asks the
// parent to recompute regenerate proposals; nothing changes on the map until
// the consultant applies them.
defineProps({ variants: { type: Array, required: true }, selected: { type: Array, required: true }, busy: Boolean, canWrite: Boolean })
const emit = defineEmits(['change'])

function toggle(selected, name) {
  const set = new Set(selected)
  set.has(name) ? set.delete(name) : set.add(name)
  emit('change', [...set])
}
</script>

<template>
  <div>
    <p class="mb-2 text-xs text-gray-500">Tick the standard paths this company uses. Changes become proposals to review.</p>
    <ul class="space-y-0.5">
      <li v-for="v in variants" :key="v.name">
        <label class="flex items-start gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-gray-50" :class="!v.available && 'opacity-50'">
          <input type="checkbox" class="mt-0.5" :checked="selected.includes(v.name)" :disabled="busy || !canWrite || !v.available" @change="toggle(selected, v.name)" />
          <span class="flex-1">
            {{ v.name }}
            <span v-if="v.is_default" class="ml-1 rounded bg-gray-200 px-1.5 text-[10px] text-gray-600">standard</span>
          </span>
        </label>
      </li>
    </ul>
  </div>
</template>
