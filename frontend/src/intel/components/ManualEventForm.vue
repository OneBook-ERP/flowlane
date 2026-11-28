<script setup>
// One off-system step typed in by hand: "the plant head approved this PO by phone".
import { ref } from 'vue'
import { Button, toast } from 'frappe-ui'
import { setupApi } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'

const props = defineProps({ doctypes: { type: Array, required: true }, lanes: { type: Array, required: true } })
const blank = () => ({ ref_doctype: props.doctypes.includes('Purchase Order') ? 'Purchase Order' : props.doctypes[0] || '', ref_name: '', channel: 'Phone', lane: '', note: '', ts: '' })
const form = ref(blank())
const busy = ref(false)

async function save() {
  busy.value = true
  try {
    await setupApi('add_manual_event', { ...form.value, ts: form.value.ts ? form.value.ts.replace('T', ' ') : '' })
    toast.success('Event recorded')
    form.value = blank()
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="rounded-xl border border-gray-200 bg-white" data-testid="manual-event">
    <header class="border-b border-gray-200 px-5 py-4">
      <h2 class="font-semibold">Record an off-system step</h2>
      <p class="text-sm text-gray-600">Add a single event to a document. It counts as an approximate timestamp in the audit.</p>
    </header>
    <form class="grid gap-3 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-3" @submit.prevent="save">
      <label>Document type<br /><select v-model="form.ref_doctype" class="w-full rounded-lg border border-gray-300 px-2 py-1.5"><option v-for="d in doctypes" :key="d" :value="d">{{ d }}</option></select></label>
      <label>Document<br /><input v-model="form.ref_name" required class="w-full rounded-lg border border-gray-300 px-2 py-1.5" placeholder="PUR-ORD-2026-00012" /></label>
      <label>Channel<br /><select v-model="form.channel" class="w-full rounded-lg border border-gray-300 px-2 py-1.5"><option>Phone</option><option>WhatsApp</option><option>Email</option><option>In person</option><option>Paper</option></select></label>
      <label>Lane<br /><input v-model="form.lane" list="manual-lanes" class="w-full rounded-lg border border-gray-300 px-2 py-1.5" /></label>
      <datalist id="manual-lanes"><option v-for="l in lanes" :key="l" :value="l" /></datalist>
      <label>When<br /><input v-model="form.ts" type="datetime-local" class="w-full rounded-lg border border-gray-300 px-2 py-1.5" /></label>
      <label class="sm:col-span-2 lg:col-span-3">What happened<br /><input v-model="form.note" required class="w-full rounded-lg border border-gray-300 px-2 py-1.5" placeholder="Plant head approved by phone" /></label>
      <div><Button type="submit" variant="solid" :loading="busy">Record event</Button></div>
    </form>
  </section>
</template>
