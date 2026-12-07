<script setup>
// Assumptions, risks and decisions (standard §14): a dated log, never signed.
import { ref } from 'vue'
import { Button } from 'frappe-ui'

const props = defineProps({ items: { type: Array, required: true }, busy: Boolean, canWrite: Boolean, saver: { type: Function, required: true } })
const emit = defineEmits(['delete'])
const KINDS = ['Decision', 'Risk', 'Open question']
const today = () => new Date().toISOString().slice(0, 10)
const form = ref({ kind: 'Decision', text: '', decided_on: today(), status: 'Open' })
async function submit() {
  if (await props.saver({ ...form.value })) form.value.text = ''
}
const close = (d) => props.saver({ name: d.name, status: d.status === 'Open' ? 'Closed' : 'Open' })
const confirmDelete = (d) => confirm('Delete this entry?') && emit('delete', d.name)
</script>

<template>
  <div class="space-y-3 text-sm">
    <p class="text-xs text-gray-500">Not signed: the builder view lists it under §14.</p>
    <p v-if="!items.length" class="text-gray-500">No decisions, risks or open questions yet.</p>
    <ul class="space-y-1.5">
      <li v-for="d in items" :key="d.name" class="rounded-lg border border-gray-200 p-2" :class="d.status === 'Closed' ? 'opacity-60' : ''">
        <div class="flex items-start justify-between gap-2">
          <div><span class="mr-1 rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{{ d.kind }}</span>{{ d.text }}</div>
          <button v-if="canWrite" class="text-gray-400 hover:text-red-600" aria-label="Delete entry" @click="confirmDelete(d)">✕</button>
        </div>
        <div class="mt-1 flex gap-3 text-xs text-gray-500">{{ d.decided_on }} · {{ d.status }}<button v-if="canWrite" class="underline" @click="close(d)">{{ d.status === 'Open' ? 'Close' : 'Reopen' }}</button></div>
      </li>
    </ul>
    <form v-if="canWrite" class="space-y-2 rounded-lg border border-gray-300 p-3" @submit.prevent="submit">
      <div class="grid grid-cols-2 gap-2">
        <select v-model="form.kind" class="rounded border border-gray-300 px-2 py-1.5"><option v-for="k in KINDS" :key="k">{{ k }}</option></select>
        <input v-model="form.decided_on" type="date" class="rounded border border-gray-300 px-2 py-1.5" />
      </div>
      <textarea v-model="form.text" rows="2" placeholder="e.g. Department-wise PO numbering is covered by naming series" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <Button variant="solid" type="submit" :disabled="!form.text.trim()" :loading="busy">Add</Button>
    </form>
  </div>
</template>
