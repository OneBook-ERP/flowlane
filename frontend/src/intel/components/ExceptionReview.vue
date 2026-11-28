<script setup>
// Review drawer for one exception: decision + justification. Read-only for people who cannot review.
import { ref } from 'vue'
import { Button, toast } from 'frappe-ui'
import { governApi } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'

const props = defineProps({ row: { type: Object, required: true }, canReview: { type: Boolean, default: false } })
const emit = defineEmits(['close', 'saved'])

const DECISIONS = [
  { value: 'Justified', label: 'Justified', hint: 'A legitimate one-off. Keeps the signed process as is.' },
  { value: 'Accepted into design', label: 'Accept into design', hint: 'The process should change: adds a change request to the next design version.' },
  { value: 'Rejected', label: 'Rejected', hint: 'Not acceptable. Stays on the record.' },
]
const status = ref(props.row.status === 'Unreviewed' ? 'Justified' : props.row.status)
const justification = ref(props.row.justification || '')
const busy = ref(false)

async function save() {
  busy.value = true
  try {
    await governApi('review_exception', { name: props.row.name, status: status.value, justification: justification.value })
    toast.success('Exception reviewed')
    emit('saved')
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
const fmt = (v) => (v ? new Date(v.replace(' ', 'T')).toLocaleString() : '')
</script>

<template>
  <aside class="fixed inset-y-0 right-0 z-30 flex w-[30rem] max-w-full flex-col border-l border-gray-200 bg-white shadow-xl" aria-label="Review exception">
    <header class="flex items-start justify-between gap-3 border-b border-gray-200 px-5 py-4">
      <div>
        <h2 class="font-semibold">{{ row.exception_type }} exception</h2>
        <p class="text-xs text-gray-500">{{ row.ref_doctype }} {{ row.ref_name }}</p>
      </div>
      <Button variant="ghost" @click="emit('close')">Close</Button>
    </header>
    <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4 text-sm">
      <section>
        <div class="text-xs font-semibold uppercase text-gray-500">What happened</div>
        <p class="mt-1">{{ row.actual }}</p>
      </section>
      <section>
        <div class="text-xs font-semibold uppercase text-gray-500">What the signed process says</div>
        <p class="mt-1">{{ row.expected }}</p>
      </section>
      <section class="grid grid-cols-2 gap-3 text-xs text-gray-600">
        <div><span class="font-semibold uppercase text-gray-500">Who</span><br />{{ row.user || row.lane || 'not recorded' }}<span v-if="row.user && row.lane"> · {{ row.lane }}</span></div>
        <div><span class="font-semibold uppercase text-gray-500">When</span><br />{{ fmt(row.ts) || 'not recorded' }}</div>
      </section>
      <section v-if="row.stale" class="rounded-lg bg-gray-100 px-3 py-2 text-xs text-gray-600">Stale: the latest mining run no longer produces this exception.</section>
      <section v-if="canReview" class="space-y-3 border-t border-gray-200 pt-4">
        <fieldset class="space-y-2">
          <legend class="text-xs font-semibold uppercase text-gray-500">Decision</legend>
          <label v-for="d in DECISIONS" :key="d.value" class="flex cursor-pointer items-start gap-2">
            <input v-model="status" type="radio" :value="d.value" class="mt-1" />
            <span><span class="font-medium">{{ d.label }}</span><br /><span class="text-xs text-gray-500">{{ d.hint }}</span></span>
          </label>
        </fieldset>
        <label class="block">
          <span class="text-xs font-semibold uppercase text-gray-500">Justification</span>
          <textarea v-model="justification" rows="4" class="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm" placeholder="Why did this happen, and who approved it?" />
        </label>
      </section>
      <section v-else-if="row.justification">
        <div class="text-xs font-semibold uppercase text-gray-500">Justification ({{ row.status }})</div>
        <p class="mt-1">{{ row.justification }}</p>
      </section>
    </div>
    <footer v-if="canReview" class="flex justify-end gap-2 border-t border-gray-200 px-5 py-3">
      <Button variant="ghost" @click="emit('close')">Cancel</Button>
      <Button variant="solid" :loading="busy" :disabled="status !== 'Rejected' && !justification.trim()" @click="save">Save review</Button>
    </footer>
  </aside>
</template>
