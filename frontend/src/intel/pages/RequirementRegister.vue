<script setup>
// Requirement & gap register (standard §7): one row per requirement with its gap elements; the consultant proposes
// and picks fix types, a senior consultant approves them. Scrolls inside its own root (the app shell does not).
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { APPROVALS, DISPOSITIONS, MOSCOW, MUST_LIMIT, filterRegister, gapNo, registerApi, registerResource, warningsOf } from '@/intel/data/register.js'
import FixTypeChip from '@/intel/components/FixTypeChip.vue'
import RequirementForm from '@/intel/components/RequirementForm.vue'
import { INVENTORY_PRESETS } from '@/intel/data/catalog.js'
import GapElementForm from '@/intel/components/GapElementForm.vue'

const props = defineProps({ map: { type: String, required: true } })
const route = useRoute()
const router = useRouter()
const resource = registerResource(props.map)
const data = computed(() => resource.data)
const busy = ref(false)
const filters = ref({ step: route.query.step || '', moscow: '', disposition: '', approval: '', warnings: false })
watch(() => filters.value.step, (step) => router.replace({ query: step ? { step } : {} }))
const rows = computed(() => filterRegister(data.value?.rows, filters.value))
const share = computed(() => data.value?.effort_share)
const editingReq = ref(null) // 'new' | requirement
const preset = ref(null) // an INVENTORY_PRESETS entry for a new requirement
const startPreset = (key) => { preset.value = INVENTORY_PRESETS[key] || null; editingReq.value = 'new' }
const editingEl = ref(null) // { requirement, element|null }
const open = ref(new Set())
const drafts = ref(null)
const fixLabel = (code) => data.value?.fix_types.find((f) => f.code === code)?.label || ''
const DISP_TONES = { Fit: 'bg-green-100 text-green-800', Config: 'bg-sky-100 text-sky-800', Gap: 'bg-amber-100 text-amber-800', Parked: 'bg-gray-200 text-gray-700', Rejected: 'bg-red-100 text-red-700' }
const APPROVAL_TONES = { Approved: 'text-green-700', Proposed: 'text-amber-700', Returned: 'text-red-700' }

async function run(method, params, ok) {
  busy.value = true
  try {
    const result = await registerApi(method, params)
    await resource.reload()
    if (ok) toast.success(ok)
    return result || true
  } catch (e) {
    toast.error(errorText(e))
    return false
  } finally {
    busy.value = false
  }
}

async function saveReq(doc) {
  if (await run('save_requirement', { doc: JSON.stringify({ ...doc, process_map: props.map }) }, 'Requirement saved')) editingReq.value = null
}
async function saveEl(doc) {
  if (await run('save_gap_element', { doc: JSON.stringify(doc) }, 'Gap element saved')) editingEl.value = null
}
const withdraw = (el) => confirm(`Withdraw ${el.gap_id}? Its ID is kept and never reused.`) && run('withdraw_gap_element', { name: el.name }, `${el.gap_id} withdrawn`)
async function decide(el, decision) {
  const comment = decision === 'Return' ? prompt(`Why return ${el.gap_id}?`) : ''
  if (decision === 'Return' && !comment) return
  await run('approve_gap', { gap_id: el.gap_id, decision, comment }, `${el.gap_id} ${decision === 'Approve' ? 'approved' : 'returned'}`)
}
function toggle(name) {
  const next = new Set(open.value)
  next.has(name) ? next.delete(name) : next.add(name)
  open.value = next
}

async function draftFromSite() {
  busy.value = true
  try {
    drafts.value = await registerApi('draft_from_site', { map: props.map })
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
async function adopt(p) {
  const req = await run('save_requirement', { doc: JSON.stringify({ process_map: props.map, map_step: p.map_step, story: p.story, moscow: 'Should', disposition: p.disposition, source: 'Proposed from site' }) })
  if (!req) return
  const el = await run('save_gap_element', { doc: JSON.stringify({ requirement: req.name, title: `${p.evidence[0] || p.need}`.slice(0, 140), fix_type: p.fix_type, tier: p.tier, size: p.size, needs: [p.need], evidence_keys: p.evidence_keys }) }, `${req.req_id} added from the site`)
  if (el) drafts.value = drafts.value.filter((x) => x !== p)
}
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900" data-testid="register-root">
    <header class="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
      <div class="min-w-0">
        <router-link :to="{ name: 'IntelDesign', params: { map } }" class="text-sm text-gray-500 hover:text-gray-800">← Design</router-link>
        <h1 class="text-lg font-semibold">Requirement register <span v-if="data" class="font-normal text-gray-500">· {{ data.cycle }} · {{ data.company }}</span></h1>
      </div>
      <div v-if="data" class="flex flex-wrap items-center gap-3 text-sm">
        <span class="rounded-full px-2.5 py-1 text-xs font-semibold" :class="share?.warning ? 'bg-amber-100 text-amber-900' : 'bg-gray-100 text-gray-700'" data-testid="must-share">
          Must {{ share?.must_pct || 0 }} % of effort<span v-if="share?.warning"> · above {{ MUST_LIMIT }} %</span> · {{ share?.total_hours || 0 }} h
        </span>
        <router-link :to="{ name: 'IntelTests', params: { map } }" class="text-sm text-sky-700 hover:underline">Tests</router-link>
        <router-link :to="{ name: 'IntelDocument', params: { map, view: 'client' } }" class="text-sm text-sky-700 hover:underline">Client view</router-link>
        <router-link :to="{ name: 'IntelDocument', params: { map, view: 'builder' } }" class="text-sm text-sky-700 hover:underline">Builder view</router-link>
        <Button v-if="data.can_write" variant="subtle" :loading="busy" @click="draftFromSite">Draft from site</Button>
        <router-link :to="{ name: 'IntelInventories', params: { map } }" class="text-sm text-sky-700 hover:underline">Catalog &amp; inventories</router-link>
        <select v-if="data.can_write" class="rounded border border-gray-300 px-2 py-1 text-sm" aria-label="New output, integration or migration requirement" :value="''" @change="startPreset($event.target.value); $event.target.value = ''">
          <option value="">New output / integration / migration…</option>
          <option v-for="(p, k) in INVENTORY_PRESETS" :key="k" :value="k">{{ p.label }}</option>
        </select>
        <Button v-if="data.can_write" variant="solid" @click="preset = null; editingReq = 'new'">Add requirement</Button>
      </div>
    </header>

    <div v-if="resource.loading && !data" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <div v-else-if="data" class="mx-auto max-w-6xl space-y-4 p-6">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <select v-model="filters.step" class="rounded border border-gray-300 px-2 py-1" aria-label="Filter by step">
          <option value="">All steps</option>
          <option v-for="s in data.steps" :key="s.name" :value="s.step_code">{{ s.step_code }} · {{ s.step_name }}</option>
        </select>
        <select v-model="filters.moscow" class="rounded border border-gray-300 px-2 py-1" aria-label="Filter by MoSCoW"><option value="">Any MoSCoW</option><option v-for="m in MOSCOW" :key="m">{{ m }}</option></select>
        <select v-model="filters.disposition" class="rounded border border-gray-300 px-2 py-1" aria-label="Filter by disposition"><option value="">Any disposition</option><option v-for="d in DISPOSITIONS" :key="d">{{ d }}</option></select>
        <select v-model="filters.approval" class="rounded border border-gray-300 px-2 py-1" aria-label="Filter by approval"><option value="">Any approval</option><option v-for="a in APPROVALS" :key="a">{{ a }}</option></select>
        <label class="flex items-center gap-1.5"><input v-model="filters.warnings" type="checkbox" /> With warnings</label>
        <span class="ml-auto text-gray-500">{{ rows.length }} of {{ data.rows.length }}</span>
      </div>

      <RequirementForm v-if="editingReq === 'new'" :key="preset?.label || 'blank'" :preset="preset" :steps="data.steps" :default-step="data.steps.find((s) => s.step_code === filters.step)?.name || ''" :busy="busy" @save="saveReq" @cancel="editingReq = null" />

      <section v-if="drafts" class="rounded-xl border border-sky-200 bg-white p-4" data-testid="drafts">
        <div class="flex items-center justify-between"><h2 class="font-semibold">Proposed from the site <span class="text-xs font-normal text-gray-500">{{ drafts.length }} · nothing is saved until you add it</span></h2>
          <button class="text-xs text-gray-500" @click="drafts = null">Close</button></div>
        <p v-if="!drafts.length" class="mt-2 text-sm text-gray-500">No non-standard customisation on the design's steps.</p>
        <ul class="mt-2 space-y-2 text-sm">
          <li v-for="(p, i) in drafts" :key="i" class="flex items-start justify-between gap-3 rounded border border-gray-200 p-2">
            <div><span class="font-mono text-xs text-gray-500">{{ p.step_code }}</span> {{ p.step_name }} · <FixTypeChip :code="p.fix_type" :tier="p.tier" :size="p.size" /> <span class="text-xs text-gray-500">{{ p.disposition }}</span>
              <div class="text-xs text-gray-600">{{ p.evidence.join(' · ') }}</div></div>
            <Button size="sm" variant="subtle" :loading="busy" @click="adopt(p)">Add</Button>
          </li>
        </ul>
      </section>

      <p v-if="!data.rows.length" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">No requirements yet. Add one, or draft from what the site already customises.</p>
      <ul class="space-y-2">
        <li v-for="r in rows" :key="r.name" class="rounded-xl border border-gray-200 bg-white" :data-req="r.req_id">
          <div class="grid cursor-pointer grid-cols-[8.5rem_8rem_1fr_5rem_6rem_auto] items-start gap-3 px-4 py-3 text-sm" @click="toggle(r.name)">
            <span class="font-mono text-xs font-semibold">{{ r.req_id }}</span>
            <span><span class="font-mono text-xs">{{ r.step_code || '—' }}</span><br /><span class="text-xs text-gray-500">{{ r.step_name || 'Whole process' }}</span></span>
            <span>{{ r.story }}
              <span v-for="w in warningsOf(r)" :key="w" class="mt-0.5 block text-xs text-amber-800">⚠ {{ w }}</span>
              <span v-if="r.reject_reason" class="mt-0.5 block text-xs text-red-700">Rejected: {{ r.reject_reason }}</span></span>
            <span class="text-xs font-medium">{{ r.moscow }}</span>
            <span><span class="rounded-full px-2 py-0.5 text-xs font-semibold" :class="DISP_TONES[r.disposition]">{{ r.disposition }}</span></span>
            <span class="flex flex-wrap justify-end gap-1">
              <FixTypeChip v-for="e in r.elements.filter((x) => x.status !== 'Withdrawn')" :key="e.name" :code="e.fix_type" :tier="e.tier" :size="e.size" :label="fixLabel(e.fix_type)" />
              <span class="text-xs text-gray-400">{{ r.elements.length }} el.</span>
              <span class="text-xs" :class="r.tests?.Ready ? 'text-green-700' : r.moscow === 'Must' && !['Rejected', 'Parked'].includes(r.disposition) ? 'text-amber-700' : 'text-gray-400'" data-testid="test-count">{{ r.tests?.Ready || 0 }}/{{ (r.tests?.Ready || 0) + (r.tests?.Draft || 0) }} tests</span>
            </span>
          </div>
          <div v-if="open.has(r.name)" class="space-y-2 border-t border-gray-100 px-4 py-3">
            <RequirementForm v-if="editingReq === r" :key="r.name" :requirement="r" :steps="data.steps" :busy="busy" @save="saveReq" @cancel="editingReq = null" />
            <div v-else-if="data.can_write" class="flex gap-3 text-xs">
              <button class="text-sky-700 hover:underline" @click="editingReq = r">Edit requirement</button>
              <button v-if="r.disposition !== 'Rejected'" class="text-sky-700 hover:underline" @click="editingEl = { requirement: r, element: null }">Add gap element</button>
              <router-link v-if="r.disposition !== 'Rejected'" :to="{ name: 'IntelTests', params: { map }, query: { req: r.name } }" class="text-sky-700 hover:underline">Add test</router-link>
            </div>
            <ul class="space-y-1.5">
              <li v-for="e in r.elements" :key="e.name" class="flex flex-wrap items-center gap-2 rounded border border-gray-100 px-2 py-1.5 text-sm" :class="e.status === 'Withdrawn' ? 'opacity-50' : ''">
                <span class="font-mono text-xs">{{ gapNo(e.gap_id) }}</span>
                <span class="min-w-0 flex-1">{{ e.title }}<span v-if="e.solution_note" class="text-xs text-gray-500"> — {{ e.solution_note }}</span></span>
                <FixTypeChip :code="e.fix_type" :tier="e.tier" :size="e.size" :label="fixLabel(e.fix_type)" />
                <span class="text-xs font-semibold" :class="APPROVAL_TONES[e.approval_status]">{{ e.status === 'Withdrawn' ? 'Withdrawn' : e.approval_status }}</span>
                <span v-if="e.legacy" class="rounded bg-gray-100 px-1 text-xs text-gray-500" title="Migrated from the gap list">legacy</span>
                <template v-if="e.status !== 'Withdrawn'">
                  <Button v-if="data.can_approve && e.approval_status !== 'Approved'" size="sm" variant="solid" :loading="busy" @click="decide(e, 'Approve')">Approve</Button>
                  <Button v-if="data.can_approve" size="sm" variant="subtle" :loading="busy" @click="decide(e, 'Return')">Return</Button>
                  <button v-if="data.can_write" class="text-xs text-sky-700 hover:underline" @click="editingEl = { requirement: r, element: e }">Edit</button>
                  <button v-if="data.can_write" class="text-xs text-gray-400 hover:text-red-600" @click="withdraw(e)">Withdraw</button>
                </template>
              </li>
            </ul>
            <GapElementForm v-if="editingEl && editingEl.requirement.name === r.name" :key="editingEl.element?.name || `new-${r.name}`" :element="editingEl.element" :requirement="r" :fix-types="data.fix_types" :needs="data.needs" :busy="busy" @save="saveEl" @cancel="editingEl = null" />
          </div>
        </li>
      </ul>
    </div>
  </div>
</template>
