<script setup>
// Business context (standard §1): why the client is doing this, 3–5 measurable outcomes and the pain points. Signed in A.
import { ref } from 'vue'
import { Button } from 'frappe-ui'

const props = defineProps({ items: { type: Array, required: true }, busy: Boolean, canWrite: Boolean, saver: { type: Function, required: true } })
const emit = defineEmits(['delete'])
const KINDS = ['Why', 'Outcome', 'Pain point']
const form = ref({ kind: 'Outcome', text: '', measure: '' })
async function submit() {
  if (await props.saver({ ...form.value, sequence: props.items.length + 1 })) Object.assign(form.value, { text: '', measure: '' })
}
const confirmDelete = (c) => confirm('Delete this item?') && emit('delete', c.name)
const outcomes = () => props.items.filter((c) => c.kind === 'Outcome').length
</script>

<template>
  <div class="space-y-3 text-sm">
    <p v-if="!items.length" class="text-gray-500">Say why the client is changing this process and how success is measured.</p>
    <p v-else-if="outcomes() < 3 || outcomes() > 5" class="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">The standard asks for 3–5 measurable outcomes ({{ outcomes() }} now).</p>
    <div v-for="k in KINDS" :key="k">
      <div v-if="items.some((c) => c.kind === k)" class="mb-1 text-xs font-semibold uppercase text-gray-500">{{ k }}</div>
      <ul class="space-y-1.5">
        <li v-for="c in items.filter((x) => x.kind === k)" :key="c.name" class="flex items-start justify-between gap-2 rounded-lg border border-gray-200 p-2">
          <div>{{ c.text }}<div v-if="c.measure" class="text-xs font-medium text-gray-700">{{ c.measure }}</div></div>
          <button v-if="canWrite" class="text-gray-400 hover:text-red-600" aria-label="Delete context item" @click="confirmDelete(c)">✕</button>
        </li>
      </ul>
    </div>
    <form v-if="canWrite" class="space-y-2 rounded-lg border border-gray-300 p-3" @submit.prevent="submit">
      <select v-model="form.kind" class="w-full rounded border border-gray-300 px-2 py-1.5"><option v-for="k in KINDS" :key="k">{{ k }}</option></select>
      <textarea v-model="form.text" rows="2" placeholder="e.g. Capex buying bypasses budget control" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <input v-if="form.kind === 'Outcome'" v-model="form.measure" placeholder="Measure, e.g. PO cycle time ≤ 2 days" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <Button variant="solid" type="submit" :disabled="!form.text.trim()" :loading="busy">Add</Button>
    </form>
  </div>
</template>
