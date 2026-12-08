<script setup>
// §9 outputs of one design: the reports, prints, notifications and dashboards of its step DocTypes (AUTO, grouped by
// type with Standard / Configured / Custom chips) and what the design decided for each. New and Change need a requirement.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { outputsResource, groupOutputs, OUTPUT_TYPES, OUTPUT_USES, ORIGIN_TONES, afterSave } from '@/intel/data/catalog.js'

const props = defineProps({ map: { type: String, required: true } })
const resource = outputsResource(props.map)
const data = computed(() => resource.data)
const groups = computed(() => groupOutputs(data.value?.rows))
const busy = ref('')
const adding = ref(null)
const needsReq = (use) => ['New', 'Change'].includes(use)
const keyOf = (r) => `${r.output_type}:${r.ref_name}`
const edits = ref({})
const editOf = (r) => (edits.value[keyOf(r)] ||= { use: r.use || '', requirement: r.requirement || '' })

async function call(method, params, ok, key) {
  busy.value = key
  try {
    const result = await registerApi(method, params)
    await resource.reload()
    edits.value = afterSave(edits.value, key)
    if (key === 'new') adding.value = null
    toast.success(typeof ok === 'function' ? ok(result) : ok)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = ''
  }
}
function save(r) {
  const e = editOf(r)
  const doc = r.item ? { name: r.item, use: e.use, requirement: e.requirement } : { process_map: props.map, output_type: r.output_type, ref_name: r.ref_name, step_code: r.step_code, use: e.use, requirement: e.requirement }
  call('save_output', { doc: JSON.stringify(doc) }, `${r.ref_name}: ${e.use}`, keyOf(r))
}
const draft = () => call('draft_outputs', { map: props.map }, (r) => `${r.created} standard outputs marked Use`, 'draft')
const startNew = () => (adding.value = { output_type: 'Print Format', ref_name: '', use: 'New', requirement: '', notes: '' })
const saveNew = () => call('save_output', { doc: JSON.stringify({ process_map: props.map, ...adding.value }) }, `${adding.value.ref_name} added`, 'new')
</script>

<template>
  <div class="space-y-3" data-testid="output-inventory">
    <div v-if="resource.loading && !data" class="text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <template v-else-if="data">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <span class="text-gray-600">{{ data.rows.length }} outputs · {{ data.rows.filter((r) => r.use).length }} decided</span>
        <template v-if="data.can_write">
          <Button class="ml-auto" variant="subtle" :loading="busy === 'draft'" @click="draft">Keep the standard ones</Button>
          <Button variant="solid" @click="startNew">New output</Button>
        </template>
      </div>
      <section v-if="adding" class="flex flex-wrap items-center gap-2 rounded-xl border border-sky-200 bg-white p-3 text-sm" data-testid="new-output">
        <select v-model="adding.output_type" class="rounded border border-gray-300 px-2 py-1" aria-label="Output type"><option v-for="t in OUTPUT_TYPES" :key="t">{{ t }}</option></select>
        <input v-model="adding.ref_name" class="min-w-[16rem] flex-1 rounded border border-gray-300 px-2 py-1" placeholder="Name, e.g. PO with capex block" aria-label="Output name" />
        <select v-model="adding.requirement" class="min-w-[16rem] rounded border border-gray-300 px-2 py-1" aria-label="Requirement">
          <option value="">Requirement it answers…</option>
          <option v-for="q in data.requirements" :key="q.name" :value="q.name">{{ q.req_id }} · {{ q.story.slice(0, 50) }}</option>
        </select>
        <Button variant="solid" :disabled="!adding.ref_name || !adding.requirement" :loading="busy === 'new'" @click="saveNew">Add</Button>
        <Button variant="ghost" @click="adding = null">Cancel</Button>
      </section>
      <p v-if="!groups.length" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">No reports, prints or notifications found for the steps of this design.</p>
      <section v-for="g in groups" :key="g.type" class="rounded-xl border border-gray-200 bg-white" :data-output-type="g.type">
        <h3 class="flex flex-wrap items-center gap-2 border-b border-gray-100 px-4 py-2 text-sm font-semibold">{{ g.type }}
          <span v-for="(n, o) in g.counts" :key="o" class="rounded px-1.5 text-xs font-normal" :class="ORIGIN_TONES[o] || ORIGIN_TONES.Standard">{{ n }} {{ o }}</span></h3>
        <table class="w-full text-sm">
          <tr v-for="r in g.items" :key="keyOf(r)" class="border-b border-gray-50 align-top last:border-0">
            <td class="px-4 py-1.5">{{ r.ref_name }} <span class="rounded px-1 text-[11px]" :class="ORIGIN_TONES[r.origin] || ORIGIN_TONES.New">{{ r.origin || 'New' }}</span>
              <span v-if="r.disabled" class="text-[11px] text-gray-400"> disabled</span><div class="text-[11px] text-gray-400">{{ r.ref_doctype }} {{ r.kind ? '· ' + r.kind : '' }}</div></td>
            <td class="w-20 font-mono text-xs text-gray-500">{{ r.step_code }}</td>
            <td class="w-[26rem] py-1.5 pr-4">
              <div class="flex items-center gap-1.5">
                <select v-model="editOf(r).use" :disabled="!data.can_write" class="rounded border border-gray-300 px-1.5 py-0.5 text-xs" :aria-label="`Use of ${r.ref_name}`">
                  <option value="">Undecided</option><option v-for="u in OUTPUT_USES.filter((u) => r.on_site || u === 'New')" :key="u">{{ u }}</option>
                </select>
                <select v-if="needsReq(editOf(r).use)" v-model="editOf(r).requirement" :disabled="!data.can_write" class="min-w-0 flex-1 rounded border px-1.5 py-0.5 text-xs" :class="editOf(r).requirement ? 'border-gray-300' : 'border-amber-400'" :aria-label="`Requirement for ${r.ref_name}`">
                  <option value="">Requirement (required)…</option>
                  <option v-for="q in data.requirements" :key="q.name" :value="q.name">{{ q.req_id }} · {{ q.story.slice(0, 40) }}</option>
                </select>
                <Button v-if="data.can_write && editOf(r).use && (editOf(r).use !== (r.use || '') || editOf(r).requirement !== (r.requirement || ''))" size="sm" variant="solid"
                  :disabled="needsReq(editOf(r).use) && !editOf(r).requirement" :loading="busy === keyOf(r)" @click="save(r)">Save</Button>
              </div>
            </td>
          </tr>
        </table>
      </section>
    </template>
  </div>
</template>
