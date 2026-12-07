<script setup>
// The results of a UAT run, one row per test. A tester records only their own rows; Fail and Blocked need a defect
// reference and a severity. Mined evidence (cases from the event log) is advisory.
import { ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { RESULTS, SEVERITIES, gherkinLines, resultErrors } from '@/intel/data/acceptance.js'

const props = defineProps({
  run: { type: String, default: '' },
  results: { type: Array, default: () => [] },
  editable: { type: Boolean, default: false },
  owner: { type: Boolean, default: false }, // the business owner accepts exceptions
  canFindEvidence: { type: Boolean, default: false }, // find_evidence is builder-only (R121)
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['record', 'evidence', 'exception'])
const open = ref(null)
const form = ref({})
// another run: no form carries over
watch(() => props.run, () => {
  open.value = null
  form.value = {}
})
const exceptable = (r) => r.result === 'Blocked' || (r.result === 'Fail' && r.defect_open && ['P3', 'P4'].includes(r.defect_severity))
function except(r) {
  const note = prompt(`Accept ${r.test_id} as an exception? Give the reason (empty withdraws it).`, r.exception_note || '')
  if (note !== null) emit('exception', { test_id: r.test_id, note })
}
const TONES = { Pass: 'bg-green-100 text-green-800', Fail: 'bg-red-100 text-red-800', Blocked: 'bg-amber-100 text-amber-900', 'Not run': 'bg-gray-100 text-gray-600' }

function edit(r) {
  open.value = open.value === r.test_id ? null : r.test_id
  form.value = { result: r.result === 'Not run' ? 'Pass' : r.result, evidence: r.evidence || '', defect_ref: r.defect_ref || '', defect_severity: r.defect_severity || '' }
}
function save(r) {
  if (resultErrors(form.value).length) return
  emit('record', { test_id: r.test_id, ...form.value })
  open.value = null
}
</script>

<template>
  <table class="w-full text-sm" data-testid="uat-results">
    <thead><tr class="border-b border-gray-200 text-left text-xs text-gray-500"><th class="py-1">Test</th><th>Title</th><th>Tester</th><th>Result</th><th>Defect</th><th /></tr></thead>
    <tbody>
      <template v-for="r in results" :key="r.test_id">
        <tr class="border-b border-gray-100 align-top">
          <td class="py-1.5 pr-2 font-mono text-xs">{{ r.test_id }}</td>
          <td class="pr-2">{{ r.title }}<span v-if="r.exception_note" class="block text-xs text-gray-500">Exception accepted by {{ r.exception_by }}: {{ r.exception_note }}</span></td>
          <td class="pr-2 text-xs text-gray-600">{{ r.tester }}<span v-if="r.tested_on" class="block">{{ r.tested_on }}</span></td>
          <td class="pr-2"><span class="rounded-full px-2 py-0.5 text-xs font-semibold" :class="TONES[r.result || 'Not run']">{{ r.result || 'Not run' }}</span></td>
          <td class="pr-2 text-xs">{{ r.defect_ref }}<span v-if="r.defect_severity"> · {{ r.defect_severity }}</span><span v-if="r.defect_ref" :class="r.defect_open ? 'text-red-700' : 'text-green-700'"> · {{ r.defect_open ? 'open' : 'closed' }}</span></td>
          <td class="whitespace-nowrap text-right text-xs">
            <button v-if="editable && r.mine" class="text-sky-700 hover:underline" @click="edit(r)">Record</button>
            <button v-if="owner && exceptable(r)" class="ml-2 text-sky-700 hover:underline" @click="except(r)">{{ r.exception_note ? 'Change exception' : 'Accept exception' }}</button>
            <button v-if="r.has_chain && canFindEvidence" class="ml-2 text-sky-700 hover:underline" @click="emit('evidence', r)">Evidence</button>
          </td>
        </tr>
        <tr v-if="open === r.test_id || r.mined_evidence">
          <td colspan="6" class="bg-gray-50 px-3 py-2">
            <div v-if="r.mined_evidence" class="mb-2 text-xs text-gray-600">
              <b>From the event log (advisory):</b>
              <span v-for="c in r.mined_evidence" :key="c.case" class="mr-2 font-mono">{{ c.anchor }}</span>
              <span v-if="!r.mined_evidence.length">no matching case in the run window</span>
            </div>
            <div v-if="open === r.test_id" class="space-y-2">
              <div class="font-mono text-xs text-gray-600"><div v-for="(l, i) in gherkinLines(r.scenario)" :key="i" :class="l.indent ? 'pl-4' : ''"><b>{{ l.keyword }}</b> {{ l.rest }}</div></div>
              <p v-if="r.test_data" class="text-xs"><b>Test data:</b> {{ r.test_data }}</p>
              <div class="flex flex-wrap items-center gap-2 text-sm">
                <select v-model="form.result" class="rounded border border-gray-300 px-2 py-1" aria-label="Result"><option v-for="x in RESULTS.filter((x) => x !== 'Not run')" :key="x">{{ x }}</option></select>
                <input v-model="form.evidence" class="min-w-[14rem] flex-1 rounded border border-gray-300 px-2 py-1" placeholder="Evidence (document numbers, notes)" />
                <template v-if="['Fail', 'Blocked'].includes(form.result)">
                  <input v-model="form.defect_ref" class="w-28 rounded border border-gray-300 px-2 py-1" placeholder="Defect ref" />
                  <select v-model="form.defect_severity" class="rounded border border-gray-300 px-2 py-1" aria-label="Severity"><option value="">Severity</option><option v-for="s in SEVERITIES" :key="s">{{ s }}</option></select>
                </template>
                <Button size="sm" variant="solid" :loading="busy" :disabled="!!resultErrors(form).length" @click="save(r)">Save</Button>
              </div>
              <p v-for="e in resultErrors(form)" :key="e" class="text-xs text-amber-800">{{ e }}</p>
            </div>
          </td>
        </tr>
      </template>
    </tbody>
  </table>
</template>
