<script setup>
// Signed Process Pack: read-only frozen map, sections, signatory strip with approve/reject
// for the current user's scopes, version selector, diff against the previous version, PDF.
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { Button, toast } from 'frappe-ui'
import { downloadPackPdf, packApi, packResource } from '@/intel/data/pack.js'
import { errorText } from '@/intel/data/design.js'
import { designStyle, strongestState } from '@/intel/diagram/designStyle.js'
import { DEFAULT_FILTERS } from '@/intel/diagram/edgeStyle.js'
import { changedSteps } from '@/intel/diagram/packDescribe.js'
import CycleDiagram from '@/intel/diagram/CycleDiagram.vue'
import PackDiff from '@/intel/components/PackDiff.vue'
import StepCard from '@/intel/components/StepCard.vue'
import FixTypeChip from '@/intel/components/FixTypeChip.vue'
import { gapNo } from '@/intel/data/register.js'

const props = defineProps({ pack: { type: String, required: true } })
const router = useRouter()
const resource = packResource(() => props.pack)
const data = computed(() => resource.data)
const info = computed(() => data.value?.pack)
const snap = computed(() => data.value?.snapshot)
const graph = computed(() => data.value?.graph)
const differencesOnly = ref(true)
const showDiff = ref(true)
const busy = ref(false)
const rejecting = ref(null)
const comment = ref('')
const filters = { ...DEFAULT_FILTERS, other: true }
const stage = computed(() => info.value?.stage || 'Full')
const isB = computed(() => stage.value === 'B')
const STAGE_TONES = { A: 'bg-sky-100 text-sky-800', B: 'bg-violet-100 text-violet-800', Full: 'bg-gray-100 text-gray-700' }
// stage B: requirements with their elements, as signed
const requirements = computed(() => {
  const els = {}
  for (const e of snap.value?.gap_elements || []) (els[e.req_id] ||= []).push(e)
  return [...(snap.value?.requirements || [])].sort((a, b) => a.req_id.localeCompare(b.req_id)).map((r) => ({ ...r, elements: (els[r.req_id] || []).sort((a, b) => a.gap_id.localeCompare(b.gap_id, undefined, { numeric: true })) }))
})
const clientPack = computed(() => (isB.value ? info.value?.base_pack : info.value?.name))
const contextItems = computed(() => snap.value?.context || [])

const TONES = {
  'In Review': 'bg-amber-100 text-amber-800',
  Signed: 'bg-green-100 text-green-800',
  Superseded: 'bg-gray-200 text-gray-700',
  Withdrawn: 'bg-gray-200 text-gray-700',
}
const SIGN_TONES = { Approved: 'text-green-700', Carried: 'text-green-700', Rejected: 'text-red-700', Pending: 'text-amber-700' }

const hasDiff = computed(() => {
  const d = data.value?.diff
  return !!info.value?.previous_pack && !!d && ['added', 'removed', 'changed'].some((k) => Object.values(d[k] || {}).some((v) => v.length))
})
const touched = computed(() => (hasDiff.value ? changedSteps(data.value.diff) : null))
const stepName = computed(() => data.value?.step_names || Object.fromEntries((snap.value?.steps || []).map((s) => [s.step_id, s.name])))
// Frozen step cards (snapshot schema 2); packs signed before step cards have none.
const stepCards = computed(() =>
  (snap.value?.steps || [])
    .filter((s) => snap.value?.step_cards?.[s.step_id])
    .map((s) => ({ step: s, card: snap.value.step_cards[s.step_id] }))
)
const cardChanges = computed(() => data.value?.diff?.step_cards || {})
const integrations = computed(() => (snap.value?.steps || []).filter((s) => s.intel_state === 'Manual' || !s.doctype))
const scopeGroups = computed(() => {
  const groups = {}
  for (const s of snap.value?.scope || []) (groups[s.kind] ||= []).push(s.text)
  return groups
})

function edgeStyleFn(_edge, source) {
  const state = strongestState(source.map((s) => s.intel_state))
  const look = designStyle({ intel_state: state }, { differencesOnly: differencesOnly.value })
  const named = source.find((s) => s.intel_state === state && s.variant)
  return state === 'Deviation' && named ? { ...look, label: named.variant } : look
}
function nodeStyleFn(node) {
  if (touched.value?.added.has(node.step)) return { fill: '#dcfce7', stroke: '#16a34a', width: 2.5, opacity: 1 }
  if (touched.value?.changed.has(node.step)) return { fill: '#fef3c7', stroke: '#d97706', width: 2.5, opacity: 1 }
  const state = node.intel_state || 'Standard'
  if (state !== 'Standard') return designStyle(node, { differencesOnly: differencesOnly.value })
  const faded = differencesOnly.value && !changedNodeIds.value.has(node.id)
  return { opacity: faded ? 0.35 : 1 }
}
const changedNodeIds = computed(() => {
  const ids = new Set()
  for (const e of graph.value?.edges || []) if (e.intel_state !== 'Standard') [e.from, e.to].forEach((i) => ids.add(i))
  return ids
})

async function act(scope, decision) {
  busy.value = true
  try {
    await packApi('act', { pack: props.pack, scope, decision, comment: decision === 'Reject' ? comment.value : '' })
    rejecting.value = null
    comment.value = ''
    await resource.reload()
    toast.success(decision === 'Approve' ? `Approved ${scope}` : `Rejected ${scope}`)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}

async function withdraw() {
  busy.value = true
  try {
    await packApi('withdraw', { pack: props.pack })
    await resource.reload()
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}

async function downloadPdf() {
  busy.value = true
  try {
    await downloadPackPdf(props.pack)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}

const goVersion = (e) => router.push({ name: 'IntelPack', params: { pack: e.target.value } })
const fmt = (v) => (v ? new Date(v.replace(' ', 'T')).toLocaleDateString() : '')
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900">
    <div v-if="resource.loading && !data" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <template v-else-if="data">
      <header class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
        <div class="min-w-0">
          <router-link :to="{ name: 'IntelDesign', params: { map: info.process_map } }" class="text-sm text-gray-500 hover:text-gray-800">← Design</router-link>
          <div class="mt-0.5 flex flex-wrap items-center gap-3">
            <h1 class="truncate text-lg font-semibold">{{ info.cycle }} · {{ info.company }}</h1>
            <span class="rounded-full px-2.5 py-0.5 text-xs font-semibold" :class="STAGE_TONES[stage]" data-testid="stage-badge">{{ data.stage_label }}</span>
            <span class="rounded-full px-2.5 py-0.5 text-xs font-semibold" :class="TONES[info.status]">{{ info.status }}</span>
            <select :value="pack" class="rounded-lg border border-gray-300 px-2 py-1 text-sm" aria-label="Version" @change="goVersion">
              <option v-for="v in data.versions" :key="v.name" :value="v.name">{{ v.stage === 'Full' ? '' : v.stage + ' ' }}v{{ v.version }} · {{ v.status }}</option>
            </select>
          </div>
          <p class="mt-0.5 font-mono text-xs text-gray-500">hash {{ info.content_hash.slice(0, 12) }}<span v-if="info.effective_from"> · effective {{ fmt(info.effective_from) }}</span>
            <span v-if="data.base"> · on <router-link :to="{ name: 'IntelPack', params: { pack: data.base.name } }" class="text-sky-700 hover:underline">A v{{ data.base.version }}</router-link>
              <span v-if="data.base.status !== 'Signed'" class="ml-1 rounded bg-amber-100 px-1.5 font-sans font-semibold text-amber-900" data-testid="stale-base">A is {{ data.base.status }}</span></span></p>
        </div>
        <div class="flex items-center gap-3">
          <label class="flex cursor-pointer items-center gap-2 text-sm"><input v-model="differencesOnly" type="checkbox" /> Differences only</label>
          <Button v-if="data.can_withdraw" variant="subtle" :loading="busy" @click="withdraw">Withdraw</Button>
          <router-link v-if="clientPack" :to="{ name: 'IntelDocument', params: { map: info.process_map, view: 'client' }, query: { pack: clientPack } }" class="text-sm text-sky-700 hover:underline">Client view</router-link>
          <Button variant="solid" :loading="busy" @click="downloadPdf">PDF</Button>
        </div>
      </header>

      <div v-for="note in data.status_drift || []" :key="note" class="border-b border-amber-200 bg-amber-50 px-6 py-2 text-sm text-amber-900" role="status" data-testid="status-drift">
        {{ note }}
      </div>
      <section class="border-b border-gray-200 bg-white px-6 py-3" aria-label="Signatories">
        <div class="flex flex-wrap gap-3">
          <div v-for="s in data.signatories" :key="s.scope" class="min-w-[11rem] rounded-lg border border-gray-200 px-3 py-2 text-sm">
            <div class="flex items-center justify-between gap-3">
              <span class="font-medium">{{ s.scope }}</span>
              <span class="text-xs font-semibold" :class="SIGN_TONES[s.status]">{{ s.status }}</span>
            </div>
            <div class="text-xs text-gray-600">{{ s.full_name || s.user }}<span v-if="s.designation"> · {{ s.designation }}</span></div>
            <div v-if="s.acted_on" class="text-xs text-gray-400">{{ fmt(s.acted_on) }}<span v-if="s.status === 'Carried'"> · carried</span></div>
            <div v-if="s.comment" class="mt-1 text-xs italic text-gray-600">“{{ s.comment }}”</div>
            <div v-if="data.my_scopes.includes(s.scope)" class="mt-2">
              <div v-if="rejecting === s.scope" class="space-y-1.5">
                <textarea v-model="comment" rows="2" class="w-full rounded border border-gray-300 px-2 py-1 text-xs" placeholder="What needs to change?" />
                <div class="flex gap-1.5">
                  <Button size="sm" variant="solid" theme="red" :loading="busy" :disabled="!comment.trim()" @click="act(s.scope, 'Reject')">Reject</Button>
                  <Button size="sm" variant="ghost" @click="rejecting = null">Cancel</Button>
                </div>
              </div>
              <div v-else class="flex gap-1.5">
                <Button size="sm" variant="solid" :loading="busy" @click="act(s.scope, 'Approve')">Approve</Button>
                <Button size="sm" variant="subtle" @click="rejecting = s.scope">Reject</Button>
              </div>
            </div>
          </div>
        </div>
      </section>

      <div class="mx-auto grid max-w-[1560px] gap-5 p-6" :class="hasDiff && showDiff ? 'lg:grid-cols-[1fr_24rem]' : ''">
        <div class="space-y-5">
          <section class="overflow-hidden rounded-xl border border-gray-200 bg-white">
            <div class="h-[420px]">
              <CycleDiagram :graph="graph" :filters="filters" :selected-id="null" :edge-style-fn="edgeStyleFn" :node-style-fn="nodeStyleFn" />
            </div>
          </section>
          <section v-if="isB" class="rounded-xl border border-gray-200 bg-white p-4" aria-label="Requirement register" data-testid="pack-requirements">
            <h2 class="font-semibold">Requirement &amp; gap register <span class="text-xs font-normal text-gray-500">{{ requirements.length }}</span></h2>
            <table class="mt-2 w-full text-sm">
              <tr class="text-left text-xs uppercase text-gray-500"><th class="py-1">ID</th><th>Step</th><th>Requirement</th><th>MoSCoW</th><th>Disposition</th></tr>
              <tr v-for="r in requirements" :key="r.req_id" class="border-t border-gray-100 align-top">
                <td class="py-1.5 pr-2 font-mono text-xs">{{ r.req_id }}</td>
                <td class="pr-2 font-mono text-xs">{{ r.step_code || '—' }}</td>
                <td class="pr-2">{{ r.story }}
                  <div v-for="e in r.elements" :key="e.gap_id" class="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs"><span class="font-mono">{{ gapNo(e.gap_id) }}</span> {{ e.behaviour }} <FixTypeChip :code="e.fix_type" :tier="e.tier" :size="e.size" /><span v-if="e.solution_note" class="text-gray-500">— {{ e.solution_note }}</span></div>
                  <div v-if="r.reject_reason" class="text-xs text-red-700">Rejected: {{ r.reject_reason }}</div>
                </td>
                <td class="pr-2 text-xs">{{ r.moscow }}</td><td class="text-xs">{{ r.disposition }}</td>
              </tr>
            </table>
          </section>
          <section v-if="contextItems.length" class="rounded-xl border border-gray-200 bg-white p-4" aria-label="Business context">
            <h2 class="font-semibold">Business context</h2>
            <ul class="mt-2 space-y-1 text-sm"><li v-for="c in contextItems" :key="c.kind + c.text"><span class="mr-1 rounded bg-gray-100 px-1.5 text-xs">{{ c.kind }}</span>{{ c.text }}<b v-if="c.measure"> — {{ c.measure }}</b></li></ul>
          </section>
          <div v-if="!isB" class="grid gap-5 xl:grid-cols-2">
            <section v-if="snap.gaps" class="rounded-xl border border-gray-200 bg-white p-4">
              <h2 class="font-semibold">Gaps <span class="text-xs font-normal text-gray-500">{{ snap.gaps.length }}</span></h2>
              <p v-if="!snap.gaps.length" class="mt-2 text-sm text-gray-500">No gaps recorded.</p>
              <ul class="mt-2 space-y-2 text-sm">
                <li v-for="g in snap.gaps" :key="g.step_id + g.title">
                  <div><b>{{ g.title }}</b> <span class="text-xs text-gray-500">{{ g.gap_type }} · {{ stepName[g.step_id] || 'Whole process' }}</span></div>
                  <div v-if="g.acceptance_test" class="text-xs text-gray-600">Accepted when: {{ g.acceptance_test }}</div>
                </li>
              </ul>
            </section>
            <section class="rounded-xl border border-gray-200 bg-white p-4">
              <h2 class="font-semibold">Rules <span class="text-xs font-normal text-gray-500">{{ snap.rules.length }}</span></h2>
              <p v-if="!snap.rules.length" class="mt-2 text-sm text-gray-500">No rules recorded.</p>
              <ul class="mt-2 space-y-1.5 text-sm">
                <li v-for="r in snap.rules" :key="r.step_id + r.plain_text"><span class="text-xs text-gray-500">{{ stepName[r.step_id] || 'Whole process' }}</span><br />{{ r.plain_text }}</li>
              </ul>
            </section>
            <section class="rounded-xl border border-gray-200 bg-white p-4">
              <h2 class="font-semibold">Roles <span class="text-xs font-normal text-gray-500">{{ snap.roles.length }}</span></h2>
              <p v-if="!snap.roles.length" class="mt-2 text-sm text-gray-500">No role rules recorded.</p>
              <ul class="mt-2 space-y-1 text-sm">
                <li v-for="r in snap.roles" :key="r.lane + r.doctype_name + r.action"><b>{{ r.lane }}</b> can {{ r.action }} {{ r.doctype_name }}</li>
              </ul>
            </section>
            <section class="rounded-xl border border-gray-200 bg-white p-4">
              <h2 class="font-semibold">Integrations and scope</h2>
              <div class="mt-2 text-sm">
                <div class="text-xs font-semibold uppercase text-gray-500">Off-system steps</div>
                <p v-if="!integrations.length" class="text-gray-500">None.</p>
                <ul><li v-for="s in integrations" :key="s.step_id">{{ s.name }} <span class="text-xs text-gray-500">{{ s.lane }}</span></li></ul>
                <div v-for="(items, kind) in scopeGroups" :key="kind" class="mt-3">
                  <div class="text-xs font-semibold uppercase text-gray-500">{{ kind }}</div>
                  <ul class="list-disc pl-5"><li v-for="t in items" :key="t">{{ t }}</li></ul>
                </div>
              </div>
            </section>
          </div>
          <section v-if="!isB" class="rounded-xl border border-gray-200 bg-white p-4" aria-label="Step cards" data-testid="pack-step-cards">
            <h2 class="font-semibold">Step cards <span class="text-xs font-normal text-gray-500">{{ stepCards.length }}</span></h2>
            <p v-if="!snap.step_cards" class="mt-2 text-sm text-gray-500">This pack was signed before step cards were frozen into packs.</p>
            <p v-for="sc in stepCards.filter((x) => x.card.js_unread_ack)" :key="'js' + sc.step.step_id" class="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900" data-testid="js-unread-ack">
              {{ sc.step.name }}: JavaScript was not read when this pack was frozen, so its buttons and script rules are missing. Consultant's reason: {{ sc.card.js_unread_ack }}
            </p>
            <p v-if="data.diff?.schema_upgrade" class="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900" data-testid="schema-upgrade">
              {{ stage === 'A' ? 'First staged pack: every lane is asked to sign again because step codes and the business context are now part of what is signed, even where the design did not change.' : "First pack with step cards: every lane is asked to sign again because its steps' cards are now part of what is signed, even where the design did not change." }}
            </p>
            <details v-for="sc in stepCards" :key="sc.step.step_id" class="mt-2 rounded-lg border border-gray-200 px-3 py-2">
              <summary class="cursor-pointer text-sm">
                <b>{{ sc.step.name }}</b>
                <span class="text-xs text-gray-500"> · {{ sc.step.lane }}</span>
                <span v-if="cardChanges[sc.step.step_id]" class="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">changed since v{{ data.versions?.find((v) => v.name === info.previous_pack)?.version || 'previous' }}</span>
              </summary>
              <div class="mt-2 max-w-3xl">
                <ul v-if="cardChanges[sc.step.step_id]" class="mb-2 text-xs">
                  <li v-for="(a, i) in cardChanges[sc.step.step_id].added" :key="'a' + i" class="text-green-700">+ {{ a }}</li>
                  <li v-for="(r, i) in cardChanges[sc.step.step_id].removed" :key="'r' + i" class="text-red-700">− {{ r }}</li>
                </ul>
                <StepCard :card="sc.card" frozen />
              </div>
            </details>
          </section>
        </div>
        <aside v-if="hasDiff && showDiff" class="h-fit rounded-xl border border-gray-200 bg-white p-4">
          <div class="mb-2 flex items-center justify-between">
            <h2 class="font-semibold">Changes in v{{ info.version }}</h2>
            <button class="text-xs text-gray-500 hover:text-gray-800" @click="showDiff = false">Hide</button>
          </div>
          <PackDiff :diff="data.diff" />
        </aside>
      </div>
      <button v-if="hasDiff && !showDiff" class="fixed bottom-4 right-4 rounded-full bg-gray-900 px-4 py-2 text-sm text-white shadow" @click="showDiff = true">Show changes</button>
    </template>
  </div>
</template>
