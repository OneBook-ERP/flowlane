<script setup>
// Exception register for one pack: filters (type, status, stale), paged table, review drawer.
import { ref, computed, watch } from 'vue'
import { Button } from 'frappe-ui'
import { exceptionsResource } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'
import ExceptionReview from '@/intel/components/ExceptionReview.vue'

const props = defineProps({
  pack: { type: String, required: true },
  period: { type: Object, required: true }, // { from, to }
  canReview: { type: Boolean, default: false },
  reloadKey: { type: Number, default: 0 },
})
const emit = defineEmits(['changed'])

const TYPES = ['Path', 'Role', 'Approval']
const STATUSES = ['Unreviewed', 'Justified', 'Rejected', 'Accepted into design']
const TONES = {
  Unreviewed: 'bg-amber-100 text-amber-800',
  Justified: 'bg-green-100 text-green-800',
  Rejected: 'bg-red-100 text-red-800',
  'Accepted into design': 'bg-blue-100 text-blue-800',
}
const type = ref('')
const status = defineModel('status', { type: String, default: 'Unreviewed' }) // '' = all statuses
const includeStale = ref(false)
const page = ref(0)
const open = ref(null)

const resource = exceptionsResource(() => ({
  pack: props.pack,
  type: type.value,
  status: status.value,
  include_stale: includeStale.value ? 1 : 0,
  period_from: props.period.from,
  period_to: props.period.to,
  page: page.value,
}))
watch([type, status, includeStale, () => props.period.from, () => props.period.to, () => props.pack], () => {
  page.value = 0
  resource.reload()
})
watch(page, () => resource.reload())
watch(() => props.reloadKey, () => resource.reload())

const rows = computed(() => resource.data?.rows || [])
const total = computed(() => resource.data?.total || 0)
const pages = computed(() => Math.max(1, Math.ceil(total.value / (resource.data?.page_size || 50))))
const fmt = (v) => (v ? new Date(v.replace(' ', 'T')).toLocaleDateString() : '')

function saved() {
  open.value = null
  resource.reload()
  emit('changed')
}
</script>

<template>
  <section class="rounded-xl border border-gray-200 bg-white" data-testid="exception-register">
    <header class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 px-5 py-3">
      <h2 class="font-semibold">Exception register <span class="text-sm font-normal text-gray-500" data-testid="register-count">{{ total }}{{ status ? ` ${status.toLowerCase()}` : ' in all statuses' }}</span></h2>
      <div class="flex flex-wrap items-center gap-3 text-sm">
        <select v-model="type" class="rounded-lg border border-gray-300 px-2 py-1" aria-label="Type">
          <option value="">All types</option>
          <option v-for="t in TYPES" :key="t" :value="t">{{ t }}</option>
        </select>
        <select v-model="status" class="rounded-lg border border-gray-300 px-2 py-1" aria-label="Status">
          <option value="">All statuses</option>
          <option v-for="s in STATUSES" :key="s" :value="s">{{ s }}</option>
        </select>
        <label class="flex cursor-pointer items-center gap-2"><input v-model="includeStale" type="checkbox" /> Show stale</label>
      </div>
    </header>
    <p v-if="resource.error" class="px-5 py-4 text-sm text-red-700">{{ errorText(resource.error) }}</p>
    <p v-else-if="!rows.length && !resource.loading" class="px-5 py-8 text-center text-sm text-gray-500">No exceptions match.</p>
    <div v-else class="overflow-x-auto">
      <table class="w-full text-left text-sm">
        <thead class="border-b border-gray-200 text-xs uppercase text-gray-500">
          <tr><th class="px-5 py-2">Type</th><th class="px-3 py-2">Document</th><th class="px-3 py-2">What happened</th><th class="px-3 py-2">Who</th><th class="px-3 py-2">When</th><th class="px-3 py-2">Status</th><th class="px-5 py-2" /></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="r in rows" :key="r.name" class="align-top hover:bg-gray-50" :class="{ 'opacity-60': r.stale }">
            <td class="px-5 py-2.5 font-medium">{{ r.exception_type }}</td>
            <td class="px-3 py-2.5"><div>{{ r.ref_name }}</div><div class="text-xs text-gray-500">{{ r.ref_doctype }}</div></td>
            <td class="max-w-md px-3 py-2.5"><div>{{ r.actual }}</div><div v-if="r.justification" class="mt-0.5 text-xs italic text-gray-600">“{{ r.justification }}”</div></td>
            <td class="px-3 py-2.5 text-xs text-gray-700">{{ r.user || r.lane || '–' }}<span v-if="r.user && r.lane" class="text-gray-400"> · {{ r.lane }}</span></td>
            <td class="whitespace-nowrap px-3 py-2.5 text-xs text-gray-600">{{ fmt(r.ts) || '–' }}</td>
            <td class="px-3 py-2.5">
              <span class="rounded-full px-2 py-0.5 text-xs font-semibold" :class="TONES[r.status]">{{ r.status }}</span>
              <span v-if="r.stale" class="ml-1 text-xs text-gray-500">stale</span>
            </td>
            <td class="px-5 py-2.5 text-right"><Button size="sm" variant="subtle" @click="open = r">{{ canReview ? 'Review' : 'View' }}</Button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <footer v-if="pages > 1" class="flex items-center justify-end gap-3 border-t border-gray-200 px-5 py-2 text-sm text-gray-600">
      <Button size="sm" variant="ghost" :disabled="page === 0" @click="page--">Previous</Button>
      Page {{ page + 1 }} of {{ pages }}
      <Button size="sm" variant="ghost" :disabled="page + 1 >= pages" @click="page++">Next</Button>
    </footer>
    <ExceptionReview v-if="open" :key="open.name" :row="open" :can-review="canReview" @close="open = null" @saved="saved" />
  </section>
</template>
