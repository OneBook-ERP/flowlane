<script setup>
// Toggle chips for the cycle diagram. v-model is the filters object
// ({ gates, loops, custom, blocked, other, code }).
const props = defineProps({ modelValue: { type: Object, required: true } })
const emit = defineEmits(['update:modelValue'])

const CHIPS = [
  { key: 'gates', label: 'Gates' },
  { key: 'loops', label: 'Loops' },
  { key: 'custom', label: 'Custom rules' },
  { key: 'blocked', label: 'Blocked paths' },
  { key: 'other', label: 'Other code paths' },
  { key: 'code', label: 'Code (inferred)' },
]

function toggle(key) {
  emit('update:modelValue', { ...props.modelValue, [key]: !props.modelValue[key] })
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-2">
    <button
      v-for="chip in CHIPS"
      :key="chip.key"
      type="button"
      :aria-pressed="modelValue[chip.key]"
      class="inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors"
      :class="
        modelValue[chip.key]
          ? 'border-gray-800 bg-gray-900 text-white'
          : 'border-gray-300 bg-white text-gray-600 hover:bg-gray-50'
      "
      @click="toggle(chip.key)"
    >
      <span class="w-3 text-center">{{ modelValue[chip.key] ? '✓' : '' }}</span>{{ chip.label }}
    </button>
  </div>
</template>
