<script setup>
// Acceptance tests of one design (standard §6): standard tests adopted from the library, requirement and gap tests
// written in Gherkin. Tests are retired, never deleted; IDs are server-assigned. Scrolls inside its own root.
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { KINDS, filterTests, gherkinLines, testsResource } from '@/intel/data/acceptance.js'
import GherkinEditor from '@/intel/components/GherkinEditor.vue'

const props = defineProps({ map: { type: String, required: true } })
const route = useRoute()
const router = useRouter()
const resource = testsResource(props.map)
const data = computed(() => resource.data)
const busy = ref(false)
const filters = ref({ kind: '', status: '', q: route.query.q || '' })
const rows = computed(() => filterTests(data.value?.tests, filters.value))
const editing = ref(null)
const form = ref({})
const STATUS_TONES = { Draft: 'bg-amber-100 text-amber-900', Ready: 'bg-green-100 text-green-800', Retired: 'bg-gray-200 text-gray-600' }
const counts = computed(() => {
  const out = { total: 0, Ready: 0, Draft: 0, negative: 0 }
  for (const t of data.value?.tests || []) {
    if (t.status === 'Retired') continue
    out.total += 1
    out[t.status] += 1
    if (t.negative) out.negative += 1
  }
  return out
})

function startEdit(t) {
  editing.value = t || 'new'
  form.value = t
    ? { name: t.name, title: t.title, scenario: t.scenario, test_data: t.test_data || '', status: t.status, chain: (t.expected_chain || []).join(', ') }
    : { kind: 'Requirement', requirement: route.query.req || '', gap: '', title: '', scenario: '', test_data: '', status: 'Draft', chain: '' }
}
watch(() => route.query.req, (req) => req && startEdit(null), { immediate: true })

async function run(method, params, ok) {
  busy.value = true
  try {
    const result = await registerApi(method, params)
    await resource.reload()
    if (ok) toast.success(typeof ok === 'function' ? ok(result) : ok)
    return result || true
  } catch (e) {
    toast.error(errorText(e))
    return false
  } finally {
    busy.value = false
  }
}
async function save() {
  const { chain, ...doc } = form.value
  const expected_chain = chain.split(',').map((x) => x.trim()).filter(Boolean)
  const payload = { ...doc, expected_chain, ...(doc.name ? {} : { process_map: props.map }) }
  if (payload.kind !== 'Gap') delete payload.gap
  if (await run('save_test', { doc: JSON.stringify(payload) }, (r) => `${r.test_id} saved`)) {
    editing.value = null
    if (route.query.req) router.replace({ query: {} })
  }
}
const retire = (t) => confirm(`Retire ${t.test_id}? Its ID is kept and never reused.`) && run('retire_test', { name: t.name }, `${t.test_id} retired`)
const adopt = () => run('adopt_standard_tests', { map: props.map }, (r) => `Library: ${r.created} added, ${r.refreshed} refreshed`)
const elementsOf = (req) => (data.value?.elements || []).filter((e) => e.requirement === req && e.status !== 'Withdrawn')
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900" data-testid="tests-root">
    <header class="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
      <div class="min-w-0">
        <div class="flex gap-3 text-sm">
          <router-link :to="{ name: 'IntelDesign', params: { map } }" class="text-gray-500 hover:text-gray-800">← Design</router-link>
          <router-link :to="{ name: 'IntelRegister', params: { map } }" class="text-gray-500 hover:text-gray-800">Register</router-link>
          <router-link :to="{ name: 'IntelUat', params: { map } }" class="text-gray-500 hover:text-gray-800">UAT</router-link>
          <router-link :to="{ name: 'IntelAudit', params: { map } }" class="text-gray-500 hover:text-gray-800">Audit</router-link>
        </div>
        <h1 class="text-lg font-semibold">Acceptance tests <span v-if="data" class="font-normal text-gray-500">· {{ data.cycle }} · {{ data.company }}</span></h1>
      </div>
      <div v-if="data" class="flex flex-wrap items-center gap-3 text-sm">
        <span class="text-xs text-gray-600">{{ counts.total }} tests · {{ counts.Ready }} ready · {{ counts.Draft }} draft · {{ counts.negative }} negative</span>
        <Button v-if="data.can_write" variant="subtle" :loading="busy" @click="adopt">Adopt standard tests</Button>
        <Button v-if="data.can_write" variant="solid" @click="startEdit(null)">Add test</Button>
      </div>
    </header>

    <div v-if="resource.loading && !data" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <div v-else-if="data" class="mx-auto max-w-6xl space-y-4 p-6">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <select v-model="filters.kind" class="rounded border border-gray-300 px-2 py-1" aria-label="Filter by kind"><option value="">Any kind</option><option v-for="k in KINDS" :key="k">{{ k }}</option></select>
        <select v-model="filters.status" class="rounded border border-gray-300 px-2 py-1" aria-label="Filter by status"><option value="">Live (draft and ready)</option><option>Draft</option><option>Ready</option><option>Retired</option></select>
        <input v-model="filters.q" class="rounded border border-gray-300 px-2 py-1" placeholder="Search" aria-label="Search tests" />
        <span class="ml-auto text-gray-500">{{ rows.length }} shown</span>
      </div>

      <section v-if="editing" class="space-y-3 rounded-xl border border-sky-200 bg-white p-4" data-testid="test-form">
        <h2 class="font-semibold">{{ editing === 'new' ? 'New test' : `Edit ${editing.test_id}` }}</h2>
        <div v-if="editing === 'new'" class="flex flex-wrap gap-2 text-sm">
          <select v-model="form.kind" class="rounded border border-gray-300 px-2 py-1" aria-label="Kind"><option>Requirement</option><option>Gap</option><option>Negative</option></select>
          <select v-model="form.requirement" class="min-w-[18rem] rounded border border-gray-300 px-2 py-1" aria-label="Requirement">
            <option value="">Requirement…</option>
            <option v-for="r in data.requirements" :key="r.name" :value="r.name">{{ r.req_id }} · {{ r.story.slice(0, 60) }}</option>
          </select>
          <select v-if="form.kind === 'Gap'" v-model="form.gap" class="rounded border border-gray-300 px-2 py-1" aria-label="Gap element">
            <option value="">Gap element…</option>
            <option v-for="e in elementsOf(form.requirement)" :key="e.name" :value="e.name">{{ e.gap_id }} · {{ e.title }}</option>
          </select>
        </div>
        <input v-model="form.title" class="w-full rounded border border-gray-300 px-2 py-1 text-sm" placeholder="Title" aria-label="Title" />
        <GherkinEditor v-model="form.scenario" />
        <div class="grid gap-2 text-sm md:grid-cols-2">
          <textarea v-model="form.test_data" rows="2" class="rounded border border-gray-300 p-2" placeholder="Test data (supplier, item, amounts…)" aria-label="Test data" />
          <input v-model="form.chain" class="rounded border border-gray-300 px-2 py-1" placeholder="Expected chain for the builder, e.g. Purchase Order, Purchase Receipt" aria-label="Expected chain" />
        </div>
        <div class="flex items-center gap-2 text-sm">
          <select v-model="form.status" class="rounded border border-gray-300 px-2 py-1" aria-label="Status"><option>Draft</option><option>Ready</option></select>
          <Button variant="solid" :loading="busy" @click="save">Save</Button>
          <Button variant="ghost" @click="editing = null">Cancel</Button>
        </div>
      </section>

      <p v-if="!rows.length" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">No tests match. Adopt the standard tests, or add one for a requirement.</p>
      <ul class="space-y-2">
        <li v-for="t in rows" :key="t.name" class="rounded-xl border border-gray-200 bg-white px-4 py-3" :data-test="t.test_id">
          <div class="flex flex-wrap items-center gap-2 text-sm">
            <span class="font-mono text-xs font-semibold">{{ t.test_id }}</span>
            <span class="rounded bg-gray-100 px-1.5 text-xs">{{ t.kind }}</span>
            <span v-if="t.negative && t.kind !== 'Negative'" class="rounded bg-rose-50 px-1.5 text-xs text-rose-800">negative</span>
            <span class="font-medium">{{ t.title }}</span>
            <span class="text-xs text-gray-500">{{ t.gap_id || '' }} {{ t.step_code || '' }}</span>
            <span class="ml-auto rounded-full px-2 py-0.5 text-xs font-semibold" :class="STATUS_TONES[t.status]">{{ t.status }}</span>
            <template v-if="data.can_write && t.status !== 'Retired'">
              <button class="text-xs text-sky-700 hover:underline" @click="startEdit(t)">Edit</button>
              <button class="text-xs text-gray-400 hover:text-red-600" @click="retire(t)">Retire</button>
            </template>
          </div>
          <div class="mt-1 font-mono text-xs text-gray-700"><div v-for="(l, i) in gherkinLines(t.scenario).slice(1)" :key="i" class="pl-4"><b class="text-sky-700">{{ l.keyword }}</b> {{ l.rest }}</div></div>
          <p v-if="t.test_data" class="mt-1 text-xs text-gray-500"><b>Data:</b> {{ t.test_data }}</p>
        </li>
      </ul>
    </div>
  </div>
</template>
