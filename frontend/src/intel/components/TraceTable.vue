<script setup>
// Traceability: step → requirement → gap element → build artefact → test → result → sign-off.
import { traceState } from '@/intel/data/acceptance.js'

defineProps({ rows: { type: Array, default: () => [] } })
const STATE = { complete: 'border-l-green-500', failing: 'border-l-red-500', gap: 'border-l-amber-500', partial: 'border-l-sky-400', standard: 'border-l-gray-200' }
const TONES = { Pass: 'text-green-700', Fail: 'text-red-700', Blocked: 'text-amber-800', 'Not run': 'text-gray-500' }
</script>

<template>
  <div class="overflow-x-auto">
    <table class="w-full text-xs" data-testid="trace-table">
      <thead><tr class="border-b border-gray-200 text-left text-gray-500">
        <th class="py-1 pl-2">Step</th><th>Requirement</th><th>Gap element</th><th>Build artefact</th><th>Test</th><th>Result</th><th>Signed</th>
      </tr></thead>
      <tbody>
        <tr v-for="(r, i) in rows" :key="i" class="border-b border-l-4 border-gray-100 align-top" :class="STATE[traceState(r)]">
          <td class="py-1 pl-2 pr-2"><span class="font-mono">{{ r.step_code }}</span><br /><span class="text-gray-500">{{ r.step_name }}</span></td>
          <td class="pr-2"><span v-if="r.req_id" class="font-mono">{{ r.req_id }}</span><span v-if="r.moscow" class="text-gray-500"> · {{ r.moscow }}</span><span v-if="r.note" class="italic text-gray-400">{{ r.note }}</span></td>
          <td class="pr-2"><span v-if="r.gap_id" class="font-mono">{{ r.gap_id }}</span><span v-if="r.fix_type" class="text-gray-500"> · {{ r.fix_type }} {{ r.tier }}</span><span v-if="r.approval_status && r.approval_status !== 'Approved'" class="block text-amber-800">{{ r.approval_status }}</span></td>
          <td class="pr-2"><div v-for="a in r.artefacts" :key="a">{{ a }}</div><span v-if="r.gap_id && !r.artefacts.length" class="text-amber-800">none</span></td>
          <td class="pr-2 font-mono">{{ r.test_ids.join(', ') }}</td>
          <td class="pr-2"><span v-if="r.latest_result" :class="TONES[r.latest_result.result]">{{ r.latest_result.result }}</span><span v-if="r.latest_result?.tested_on" class="block text-gray-500">{{ r.latest_result.tested_on }}</span></td>
          <td class="text-gray-600"><span v-if="r.signed?.a_version">A v{{ r.signed.a_version }}</span><span v-if="r.signed?.b_version"> · B v{{ r.signed.b_version }}</span><span v-if="r.signed?.uat_run" class="block">{{ r.signed.uat_run }}</span></td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
