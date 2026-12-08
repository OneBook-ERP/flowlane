<script setup>
// §10 integrations register of one design: direction, system, trigger, payload, frequency, error handling and owner.
// IDs are server-assigned and never reused (drop, never delete). Webhooks found on the step DocTypes are offered as a
// prefill (host only). A row linked to a requirement without an I1 / I2 gap element shows a warning.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { integrationsResource, DIRECTIONS, INTEGRATION_STATUSES } from '@/intel/data/catalog.js'

const props = defineProps({ map: { type: String, required: true } })
const resource = integrationsResource(props.map)
const data = computed(() => resource.data)
const live = computed(() => (data.value?.rows || []).filter((r) => r.status !== 'Dropped'))
const dropped = computed(() => (data.value?.rows || []).filter((r) => r.status === 'Dropped'))
const editing = ref(null)
const form = ref({})
const busy = ref(false)
const FIELDS = ['direction', 'system', 'trigger', 'payload', 'frequency', 'error_handling', 'owner_name', 'requirement', 'status', 'step_code', 'source_ref']
const blank = { direction: 'Outbound', system: '', trigger: '', payload: '', frequency: '', error_handling: '', owner_name: '', requirement: '', status: 'Proposed' }

function startEdit(r, prefill) {
  editing.value = r || 'new'
  form.value = r ? Object.fromEntries(FIELDS.map((f) => [f, r[f] ?? ''])) : { ...blank, ...(prefill || {}) }
}
async function save() {
  busy.value = true
  const doc = editing.value === 'new' ? { process_map: props.map, ...form.value } : { name: editing.value.name, ...form.value }
  delete doc.recorded
  delete doc.disabled
  delete doc.host // builder-side: the server derives it from the webhook (never signed)
  if (editing.value !== 'new') delete doc.source_ref
  try {
    const r = await registerApi('save_integration', { doc: JSON.stringify(doc) })
    await resource.reload()
    editing.value = null
    toast.success(`${r.int_id} saved`)
    for (const w of r.warnings || []) toast.warning(w)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
const reqLabel = (name) => data.value?.requirements.find((q) => q.name === name)?.req_id || name
</script>

<template>
  <div class="space-y-3" data-testid="integration-register">
    <div v-if="resource.loading && !data" class="text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <template v-else-if="data">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <span class="text-gray-600">{{ live.length }} integrations<span v-if="dropped.length"> · {{ dropped.length }} dropped</span></span>
        <Button v-if="data.can_write" class="ml-auto" variant="solid" @click="startEdit(null)">New integration</Button>
      </div>
      <div v-if="data.found.filter((f) => !f.recorded).length" class="rounded-xl border border-sky-100 bg-sky-50 p-3 text-sm">
        <div class="text-xs font-semibold text-sky-900">Found on the site (webhooks)</div>
        <div v-for="f in data.found.filter((f) => !f.recorded)" :key="f.source_ref" class="mt-1 flex flex-wrap items-center gap-2 text-xs">
          <span>{{ f.trigger }} → <b>{{ f.host }}</b></span><span v-if="f.disabled" class="text-gray-500">(disabled)</span>
          <button v-if="data.can_write" class="text-sky-700 hover:underline" @click="startEdit(null, f)">Record</button>
        </div>
      </div>
      <section v-if="editing" class="grid gap-2 rounded-xl border border-sky-200 bg-white p-4 text-sm md:grid-cols-3" data-testid="integration-form">
        <h3 class="font-semibold md:col-span-3">{{ editing === 'new' ? 'New integration' : `Edit ${editing.int_id}` }}</h3>
        <select v-model="form.direction" class="rounded border border-gray-300 px-2 py-1" aria-label="Direction"><option v-for="d in DIRECTIONS" :key="d">{{ d }}</option></select>
        <input v-model="form.system" class="rounded border border-gray-300 px-2 py-1" placeholder="Other system, e.g. Supplier portal" aria-label="System" />
        <input v-model="form.trigger" class="rounded border border-gray-300 px-2 py-1" placeholder="Trigger, e.g. Purchase Order submitted" aria-label="Trigger" />
        <input v-model="form.payload" class="rounded border border-gray-300 px-2 py-1" placeholder="What is sent or received" aria-label="Payload" />
        <input v-model="form.frequency" class="rounded border border-gray-300 px-2 py-1" placeholder="Frequency, e.g. nightly" aria-label="Frequency" />
        <input v-model="form.owner_name" class="rounded border border-gray-300 px-2 py-1" placeholder="Owner (team or person)" aria-label="Owner" />
        <textarea v-model="form.error_handling" rows="2" class="rounded border border-gray-300 p-2 md:col-span-2" placeholder="When it fails: who is told, how it is retried" aria-label="Error handling" />
        <div class="space-y-2">
          <select v-model="form.requirement" class="w-full rounded border border-gray-300 px-2 py-1" aria-label="Requirement">
            <option value="">Requirement…</option>
            <option v-for="q in data.requirements" :key="q.name" :value="q.name">{{ q.req_id }} · {{ q.story.slice(0, 40) }}</option>
          </select>
          <select v-model="form.status" class="w-full rounded border border-gray-300 px-2 py-1" aria-label="Status"><option v-for="s in INTEGRATION_STATUSES" :key="s">{{ s }}</option></select>
        </div>
        <div class="flex gap-2 md:col-span-3"><Button variant="solid" :disabled="!form.system" :loading="busy" @click="save">Save</Button><Button variant="ghost" @click="editing = null">Cancel</Button></div>
      </section>
      <p v-if="!data.rows.length" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">No integrations recorded.</p>
      <ul class="space-y-2">
        <li v-for="r in [...live, ...dropped]" :key="r.name" class="rounded-xl border border-gray-200 bg-white px-4 py-3 text-sm" :class="r.status === 'Dropped' ? 'opacity-60' : ''" :data-int="r.int_id">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-mono text-xs font-semibold">{{ r.int_id }}</span>
            <span class="rounded bg-gray-100 px-1.5 text-xs">{{ r.direction }}</span>
            <span class="font-medium">{{ r.system }}</span>
            <span v-if="r.requirement" class="font-mono text-xs text-gray-500">{{ reqLabel(r.requirement) }}</span>
            <span v-if="r.source_host" class="text-[11px] text-gray-400" title="Builder only, never signed">webhook {{ r.source_host }}</span>
            <span class="ml-auto rounded-full px-2 py-0.5 text-xs" :class="r.status === 'Agreed' ? 'bg-green-100 text-green-800' : r.status === 'Dropped' ? 'bg-gray-200 text-gray-600' : 'bg-amber-100 text-amber-900'">{{ r.status }}</span>
            <button v-if="data.can_write" class="text-xs text-sky-700 hover:underline" @click="startEdit(r)">Edit</button>
          </div>
          <div class="mt-1 grid gap-x-4 text-xs text-gray-600 md:grid-cols-4">
            <span><b>Trigger</b> {{ r.trigger || '—' }}</span><span><b>Payload</b> {{ r.payload || '—' }}</span><span><b>Frequency</b> {{ r.frequency || '—' }}</span><span><b>Owner</b> {{ r.owner_name || '—' }}</span>
          </div>
          <p v-if="r.error_handling" class="mt-1 text-xs text-gray-600"><b>When it fails</b> {{ r.error_handling }}</p>
          <p v-for="w in r.warnings" :key="w" class="mt-1 text-xs text-amber-800">{{ w }}</p>
        </li>
      </ul>
    </template>
  </div>
</template>
