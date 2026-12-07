<script setup>
// Entry and exit criteria of a UAT run: automatic ones are evaluated by the server; manual ones a consultant ticks.
defineProps({ criteria: { type: Array, default: () => [] }, editable: { type: Boolean, default: false } })
const emit = defineEmits(['toggle'])
</script>

<template>
  <div class="grid gap-3 md:grid-cols-2">
    <div v-for="kind in ['Entry', 'Exit']" :key="kind">
      <div class="mb-1 text-xs font-semibold uppercase text-gray-500">{{ kind }} criteria</div>
      <ul class="space-y-1 text-sm">
        <li v-for="c in criteria.filter((x) => x.kind === kind)" :key="c.idx || c.text" class="flex items-start gap-2">
          <input v-if="!c.auto_key && editable" type="checkbox" :checked="!!c.met" class="mt-1" :aria-label="c.text" @change="emit('toggle', c)" />
          <span v-else class="mt-0.5 w-4 text-center" :class="c.met ? 'text-green-700' : 'text-amber-700'">{{ c.met ? '✓' : '•' }}</span>
          <span>{{ c.text }}<span v-if="c.auto_key" class="ml-1 rounded bg-gray-100 px-1 text-[10px] text-gray-500">auto</span>
            <span v-if="c.evidence" class="block text-xs text-gray-500">{{ c.evidence }}</span></span>
        </li>
      </ul>
    </div>
  </div>
</template>
