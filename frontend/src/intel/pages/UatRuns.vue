<script setup>
// UAT runs of one design (standard §6): plan a run (window, business owner, criteria), start it with testers, record
// results per tester, and the business owner signs the run once the exit criteria hold. ?run=<name> opens a run.
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { latestOnly, resultCounts, runsResource } from '@/intel/data/acceptance.js'
import CriteriaList from '@/intel/components/CriteriaList.vue'
import UatResultGrid from '@/intel/components/UatResultGrid.vue'

const props = defineProps({ map: { type: String, required: true } })
const route = useRoute()
const router = useRouter()
const runs = runsResource(props.map)
const run = ref(null)
const busy = ref(false)
const creating = ref(false)
const form = ref({ title: '', environment: 'UAT', window_from: '', window_to: '', business_owner: '' })
const tester = ref('')
const selected = computed(() => route.query.run || runs.data?.runs?.[0]?.name || '')
const counts = computed(() => resultCounts(run.value?.results))
const STATUS_TONES = { Planned: 'bg-gray-100 text-gray-700', 'In Progress': 'bg-sky-100 text-sky-800', Completed: 'bg-amber-100 text-amber-900', Signed: 'bg-green-100 text-green-800', Abandoned: 'bg-gray-200 text-gray-500' }

const latest = latestOnly() // a slow answer for an earlier run never replaces the current one
async function load() {
  if (!selected.value) return (run.value = null)
  try {
    const answer = await latest(registerApi('get_run', { run: selected.value }))
    if (answer.current) run.value = answer.value
  } catch (e) {
    toast.error(errorText(e))
  }
}
watch(selected, () => (tester.value = ''))
watch(selected, load, { immediate: true })

async function act(method, params, ok) {
  busy.value = true
  try {
    const result = await registerApi(method, params)
    await Promise.all([runs.reload(), load()])
    if (ok) toast.success(ok)
    return result || true
  } catch (e) {
    toast.error(errorText(e))
    return false
  } finally {
    busy.value = false
  }
}
async function create() {
  const r = await act('save_run', { doc: JSON.stringify({ ...form.value, process_map: props.map }) }, 'Run planned')
  if (r) {
    creating.value = false
    router.replace({ query: { run: r.name } })
  }
}
const toggle = (c) => act('save_run', { doc: JSON.stringify({ name: run.value.name, criteria: run.value.criteria.map((x) => (x.name === c.name ? { ...x, met: x.met ? 0 : 1 } : x)) }) })
// the tester is named every time: the consultant who starts the run is never the default
const start = () => tester.value.trim() && act('start_run', { run: run.value.name, testers: JSON.stringify({ '*': tester.value.trim() }) }, 'Run started')
const record = (r) => act('record_result', { run: run.value.name, ...r }, `${r.test_id}: ${r.result}`)
async function evidence(r) {
  const out = await act('find_evidence', { run: run.value.name, test_id: r.test_id })
  if (out?.note) toast.info(out.note)
  else if (out?.cases) toast.success(`${out.cases.length} matching case(s) from the event log`)
}
const exception = (e) => act('accept_exception', { run: run.value.name, ...e }, e.note ? `${e.test_id}: exception accepted` : `${e.test_id}: exception withdrawn`)
function reopen() {
  const reason = prompt(`Reopen ${run.value.run_id}? Its signature is cleared and the owner signs again. Why?`)
  if (reason) act('reopen_run', { run: run.value.name, reason }, 'Run reopened')
}
const sign = () => confirm(`Sign ${run.value.run_id}? Signing records your acceptance of these results.`) && act('sign_run', { run: run.value.name }, 'Run signed')
const abandon = () => confirm(`Abandon ${run.value.run_id}?`) && act('abandon_run', { run: run.value.name }, 'Run abandoned')
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900" data-testid="uat-root">
    <header class="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
      <div class="min-w-0">
        <div class="flex gap-3 text-sm">
          <router-link :to="{ name: 'IntelDesign', params: { map } }" class="text-gray-500 hover:text-gray-800">← Design</router-link>
          <router-link :to="{ name: 'IntelTests', params: { map } }" class="text-gray-500 hover:text-gray-800">Tests</router-link>
          <router-link :to="{ name: 'IntelAudit', params: { map } }" class="text-gray-500 hover:text-gray-800">Audit</router-link>
        </div>
        <h1 class="text-lg font-semibold">User acceptance testing <span v-if="runs.data" class="font-normal text-gray-500">· {{ runs.data.cycle }} · {{ runs.data.company }}</span></h1>
      </div>
      <Button v-if="runs.data?.can_write" variant="solid" @click="creating = !creating">Plan a run</Button>
    </header>

    <div v-if="runs.loading && !runs.data" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="runs.error" class="p-8 text-sm text-red-700">{{ errorText(runs.error) }}</div>
    <div v-else-if="runs.data" class="mx-auto grid max-w-6xl gap-6 p-6 lg:grid-cols-[15rem_1fr]">
      <nav class="h-fit space-y-1 rounded-xl border border-gray-200 bg-white p-2 text-sm" aria-label="Runs">
        <p v-if="!runs.data.runs.length" class="p-2 text-gray-500">No runs yet.</p>
        <router-link v-for="r in runs.data.runs" :key="r.name" :to="{ query: { run: r.name } }" class="block rounded px-2 py-1.5" :class="r.name === selected ? 'bg-sky-50' : 'hover:bg-gray-50'">
          <div class="font-mono text-xs font-semibold">{{ r.run_id }}</div>
          <div class="text-xs text-gray-600">{{ r.title }}</div>
          <span class="rounded-full px-1.5 text-[10px] font-semibold" :class="STATUS_TONES[r.status]">{{ r.status }}</span>
        </router-link>
      </nav>

      <div class="space-y-4">
        <section v-if="creating" class="space-y-2 rounded-xl border border-sky-200 bg-white p-4 text-sm" data-testid="run-form">
          <h2 class="font-semibold">Plan a UAT run</h2>
          <div class="grid gap-2 md:grid-cols-2">
            <input v-model="form.title" class="rounded border border-gray-300 px-2 py-1" placeholder="Title" aria-label="Title" />
            <input v-model="form.environment" class="rounded border border-gray-300 px-2 py-1" placeholder="Environment" aria-label="Environment" />
            <label class="flex items-center gap-2">From <input v-model="form.window_from" type="date" class="rounded border border-gray-300 px-2 py-1" /></label>
            <label class="flex items-center gap-2">To <input v-model="form.window_to" type="date" class="rounded border border-gray-300 px-2 py-1" /></label>
            <input v-model="form.business_owner" class="rounded border border-gray-300 px-2 py-1 md:col-span-2" placeholder="Business owner (an Intel Approver's user ID)" aria-label="Business owner" />
          </div>
          <div class="flex gap-2"><Button variant="solid" :loading="busy" @click="create">Save</Button><Button variant="ghost" @click="creating = false">Cancel</Button></div>
        </section>

        <template v-if="run">
          <section class="rounded-xl border border-gray-200 bg-white p-4">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="font-mono text-base font-semibold">{{ run.run_id }}</h2>
              <span class="font-medium">{{ run.title }}</span>
              <span class="rounded-full px-2 py-0.5 text-xs font-semibold" :class="STATUS_TONES[run.status]">{{ run.status }}</span>
              <span class="ml-auto text-xs text-gray-600">{{ run.environment }} · {{ run.window_from }} – {{ run.window_to }} · owner {{ run.business_owner }}</span>
            </div>
            <p class="mt-2 text-xs text-gray-600"><span v-for="(n, k) in counts" :key="k" class="mr-3">{{ k }} {{ n }}</span></p>
            <p v-if="run.status === 'Signed'" class="mt-1 text-xs" :class="run.intact ? 'text-green-800' : 'font-semibold text-red-700'" data-testid="signature">
              Signed {{ run.signed_on }} · results <span class="font-mono">{{ (run.results_hash || '').slice(0, 12) }}</span>
              <span v-if="run.intact"> · verified</span><span v-else> · results changed after sign-off</span>
            </p>
            <div class="mt-3 flex flex-wrap items-center gap-2 text-sm">
              <template v-if="run.status === 'Planned' && run.can_write">
                <input v-model="tester" class="rounded border border-gray-300 px-2 py-1" placeholder="Tester for all tests (user ID, required)" aria-label="Tester" />
                <Button variant="solid" :loading="busy" :disabled="!tester.trim()" @click="start">Start run</Button>
              </template>
              <Button v-if="run.can_sign" variant="solid" :loading="busy" @click="sign">Sign as business owner</Button>
              <Button v-if="run.can_write && !['Signed', 'Abandoned'].includes(run.status)" variant="ghost" :loading="busy" @click="abandon">Abandon</Button>
              <Button v-if="run.status === 'Signed' && (run.can_write || run.is_owner)" variant="ghost" :loading="busy" @click="reopen">Reopen</Button>
            </div>
            <ul v-if="run.exit_findings?.length && run.status !== 'Signed'" class="mt-2 list-disc pl-5 text-xs text-amber-800"><li v-for="f in run.exit_findings" :key="f">{{ f }}</li></ul>
          </section>
          <section class="rounded-xl border border-gray-200 bg-white p-4"><CriteriaList :criteria="run.criteria" :editable="run.can_write && !['Signed', 'Abandoned'].includes(run.status)" @toggle="toggle" /></section>
          <section v-if="run.results.length" class="rounded-xl border border-gray-200 bg-white p-4">
            <UatResultGrid :run="run.name" :results="run.results" :editable="['In Progress', 'Completed'].includes(run.status)" :owner="run.is_owner && ['In Progress', 'Completed'].includes(run.status)" :can-find-evidence="!!run.can_write" :busy="busy" @record="record" @evidence="evidence" @exception="exception" />
          </section>
        </template>
        <p v-else-if="!creating" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">Plan a run once stage B is signed and the tests are ready.</p>
      </div>
    </div>
  </div>
</template>
