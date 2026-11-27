<script setup>
// Out-of-scope items and assumptions that bound the design.
import { ref } from 'vue'
import { Button } from 'frappe-ui'

const props = defineProps({ items: { type: Array, required: true }, busy: Boolean, canWrite: Boolean, saver: { type: Function, required: true } })
const emit = defineEmits(['delete'])

const form = ref({ kind: 'Out of scope', text: '' })
async function submit() {
  if (await props.saver({ ...form.value })) form.value.text = ''
}
const confirmDelete = (s) => confirm('Delete this item?') && emit('delete', s.name)
</script>

<template>
  <div class="space-y-3 text-sm">
    <p v-if="!items.length" class="text-gray-500">Nothing recorded yet.</p>
    <ul class="space-y-2">
      <li v-for="s in items" :key="s.name" class="flex items-start justify-between gap-2 rounded-lg border border-gray-200 p-2.5">
        <div><span class="mr-1 rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{{ s.kind }}</span>{{ s.text }}</div>
        <button v-if="canWrite" class="text-gray-400 hover:text-red-600" aria-label="Delete scope item" @click="confirmDelete(s)">✕</button>
      </li>
    </ul>
    <form v-if="canWrite" class="space-y-2 rounded-lg border border-gray-300 p-3" @submit.prevent="submit">
      <select v-model="form.kind" class="w-full rounded border border-gray-300 px-2 py-1.5">
        <option>Out of scope</option>
        <option>Assumption</option>
      </select>
      <textarea v-model="form.text" rows="2" placeholder="e.g. Import purchases are handled outside the ERP" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <Button variant="solid" type="submit" :disabled="!form.text.trim()" :loading="busy">Add</Button>
    </form>
  </div>
</template>
