<script setup>
// Audit view of one design (standard §5, section 15): build completeness, the customisations no artefact documents,
// and the trace from step to sign-off. Always live; builder roles only.
import { ref, computed } from 'vue'
import { Button, toast, createResource } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { traceCsvUrl, traceResource } from '@/intel/data/acceptance.js'
import CompletenessPanel from '@/intel/components/CompletenessPanel.vue'
import TraceTable from '@/intel/components/TraceTable.vue'

const props = defineProps({ map: { type: String, required: true } })
const trace = traceResource(props.map)
const undocumented = createResource({ url: 'flowlane.intel.api.register.untagged_customisations', params: { map: props.map }, auto: true })
const data = computed(() => trace.data)
const busy = ref(false)
const blockers = computed(() => (data.value?.findings || []).filter((f) => f.severity === 'blocker'))

async function act(method, params, ok) {
  busy.value = true
  try {
    const result = await registerApi(method, params)
    await Promise.all([trace.reload(), undocumented.reload()])
    if (ok) toast.success(typeof ok === 'function' ? ok(result) : ok)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
const scan = () => act('scan_artefacts', { map: props.map }, (r) => `${r.tagged} tagged artefact(s) found`)
const link = (u, gap_id) => act('link_artefact', { gap_id, artefact_type: u.artefact_type, ref_doctype: u.ref_doctype, ref_name: u.ref_name }, `Linked to ${gap_id}`)
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900" data-testid="audit-root">
    <header class="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
      <div class="min-w-0">
        <div class="flex gap-3 text-sm">
          <router-link :to="{ name: 'IntelDesign', params: { map } }" class="text-gray-500 hover:text-gray-800">← Design</router-link>
          <router-link :to="{ name: 'IntelTests', params: { map } }" class="text-gray-500 hover:text-gray-800">Tests</router-link>
          <router-link :to="{ name: 'IntelUat', params: { map } }" class="text-gray-500 hover:text-gray-800">UAT</router-link>
        </div>
        <h1 class="text-lg font-semibold">Audit <span v-if="data" class="font-normal text-gray-500">· {{ data.cycle }} · {{ data.company }}</span></h1>
      </div>
      <div class="flex items-center gap-3 text-sm">
        <a :href="traceCsvUrl(map)" class="text-sky-700 hover:underline">Download CSV</a>
        <Button variant="subtle" :loading="busy" @click="scan">Scan for tags</Button>
      </div>
    </header>

    <div v-if="trace.loading && !data" class="p-8 text-sm text-gray-500">Building the trace…</div>
    <div v-else-if="trace.error" class="p-8 text-sm text-red-700">{{ errorText(trace.error) }}</div>
    <div v-else-if="data" class="mx-auto max-w-7xl space-y-4 p-6">
      <section class="rounded-xl border border-gray-200 bg-white p-4">
        <h2 class="mb-2 font-semibold">Build completeness</h2>
        <CompletenessPanel :summary="data" />
        <ul v-if="blockers.length" class="mt-3 list-disc pl-5 text-sm text-red-800"><li v-for="f in blockers" :key="f.code + f.ref">{{ f.message }}</li></ul>
        <p v-else class="mt-3 text-sm text-green-800">Every requirement and gap element is built, tested and has a result.</p>
      </section>

      <section class="rounded-xl border border-gray-200 bg-white p-4" data-testid="undocumented">
        <h2 class="font-semibold">Undocumented <span class="text-xs font-normal text-gray-500">customisations on the design's steps that no gap element documents — earlier work or scope creep, for review</span></h2>
        <p v-if="undocumented.data && !undocumented.data.length" class="mt-2 text-sm text-gray-500">None: every customisation is documented.</p>
        <ul class="mt-2 space-y-1.5 text-sm">
          <li v-for="u in undocumented.data || []" :key="u.ref_doctype + u.ref_name" class="flex flex-wrap items-center gap-2 rounded border border-gray-200 bg-gray-50 px-2 py-1.5">
            <span class="rounded bg-gray-200 px-1.5 text-xs text-gray-700">{{ u.label }}</span>
            <span>{{ u.kind }} <b>{{ u.name }}</b></span>
            <span class="text-xs text-gray-500">{{ u.doctype }} · {{ u.ref_name }}</span>
            <span class="ml-auto flex flex-wrap gap-1">
              <Button v-for="s in u.suggestions.slice(0, 3)" :key="s.gap_id" size="sm" variant="subtle" :loading="busy" @click="link(u, s.gap_id)">Link to {{ s.gap_id }}</Button>
            </span>
          </li>
        </ul>
      </section>

      <section class="rounded-xl border border-gray-200 bg-white p-4">
        <h2 class="mb-2 font-semibold">Traceability <span class="text-xs font-normal text-gray-500">step → requirement → gap element → artefact → test → result → sign-off</span></h2>
        <TraceTable :rows="data.rows" />
      </section>
    </div>
  </div>
</template>
