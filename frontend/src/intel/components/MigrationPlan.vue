<script setup>
// §11 data migration plan of one design: per entity the source system, volume, cleansing owner, cut-off, checks and
// method (D2 needs a requirement). Each entity expands to its import columns (derived from the site's meta, mandatory
// first) with a CSV header download for Data Import.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { migrationResource, orderTemplateColumns, templateCsvUrl, METHODS, ORIGIN_TONES, afterSave } from '@/intel/data/catalog.js'

const props = defineProps({ map: { type: String, required: true } })
const resource = migrationResource(props.map)
const data = computed(() => resource.data)
const busy = ref('')
const forms = ref({})
const open = ref({})
const FIELDS = ['source_system', 'volume', 'cleansing_owner', 'cut_off', 'checks', 'method', 'requirement']
const formOf = (r) => (forms.value[r.name] ||= Object.fromEntries(FIELDS.map((f) => [f, r[f] ?? ''])))
const dirty = (r) => FIELDS.some((f) => String(formOf(r)[f] ?? '') !== String(r[f] ?? ''))
const total = computed(() => (data.value?.rows || []).reduce((n, r) => n + (r.volume || 0), 0))

async function call(method, params, ok, key) {
  busy.value = key
  try {
    const result = await registerApi(method, params)
    await resource.reload()
    forms.value = afterSave(forms.value, key)
    toast.success(typeof ok === 'function' ? ok(result) : ok)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = ''
  }
}
const save = (r) => call('save_migration_entity', { doc: JSON.stringify({ name: r.name, ...formOf(r), volume: Number(formOf(r).volume) || 0 }) }, `${r.label} saved`, r.name)
const draft = () => call('draft_migration', { map: props.map }, (r) => `${r.created} entities added from the catalog`, 'draft')
</script>

<template>
  <div class="space-y-3" data-testid="migration-plan">
    <div v-if="resource.loading && !data" class="text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <template v-else-if="data">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <span class="text-gray-600">{{ data.rows.length }} entities · {{ total.toLocaleString() }} records</span>
        <span v-if="!data.catalog.curated" class="rounded bg-gray-100 px-2 text-xs text-gray-600">{{ data.catalog.note }}</span>
        <Button v-if="data.can_write && data.catalog.curated" class="ml-auto" variant="subtle" :loading="busy === 'draft'" @click="draft">Add the catalog entities</Button>
      </div>
      <p v-if="!data.rows.length" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">No entities in the migration plan yet.</p>
      <ul class="space-y-2">
        <li v-for="r in data.rows" :key="r.name" class="rounded-xl border border-gray-200 bg-white px-4 py-3 text-sm" :data-entity="r.entity">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-medium">{{ r.label }}</span><span class="text-xs text-gray-400">{{ r.entity }}</span>
            <span class="rounded bg-gray-100 px-1.5 text-xs">{{ METHODS[r.method] || r.method }}</span>
            <span v-if="r.template?.columns" class="text-xs text-gray-500">{{ r.template.columns.length }} columns · {{ r.template.columns.filter((c) => c.reqd).length }} mandatory</span>
            <span v-else-if="r.template" class="text-xs text-gray-500">{{ r.template.count }} columns · {{ r.template.mandatory_count }} mandatory</span>
            <template v-if="data.can_write && r.template?.columns">
              <button class="ml-auto text-xs text-sky-700 hover:underline" @click="open[r.name] = !open[r.name]">{{ open[r.name] ? 'Hide columns' : 'Columns' }}</button>
              <a :href="templateCsvUrl(map, r.entity)" class="text-xs text-sky-700 hover:underline">CSV template</a>
            </template>
          </div>
          <div class="mt-2 grid gap-2 text-xs md:grid-cols-4">
            <label>Source system<input v-model="formOf(r).source_system" :disabled="!data.can_write" class="mt-0.5 w-full rounded border border-gray-300 px-1.5 py-0.5" /></label>
            <label>Volume<input v-model="formOf(r).volume" type="number" min="0" :disabled="!data.can_write" class="mt-0.5 w-full rounded border border-gray-300 px-1.5 py-0.5" /></label>
            <label>Cleansing owner<input v-model="formOf(r).cleansing_owner" :disabled="!data.can_write" class="mt-0.5 w-full rounded border border-gray-300 px-1.5 py-0.5" /></label>
            <label>Cut-off<input v-model="formOf(r).cut_off" type="date" :disabled="!data.can_write" class="mt-0.5 w-full rounded border border-gray-300 px-1.5 py-0.5" /></label>
            <label class="md:col-span-2">Checks after load<input v-model="formOf(r).checks" :disabled="!data.can_write" class="mt-0.5 w-full rounded border border-gray-300 px-1.5 py-0.5" placeholder="e.g. count and balance tie to the old system" /></label>
            <label>Method<select v-model="formOf(r).method" :disabled="!data.can_write" class="mt-0.5 w-full rounded border border-gray-300 px-1.5 py-0.5"><option v-for="(t, k) in METHODS" :key="k" :value="k">{{ k }} · {{ t }}</option></select></label>
            <label>Requirement<select v-model="formOf(r).requirement" :disabled="!data.can_write" class="mt-0.5 w-full rounded border px-1.5 py-0.5" :class="formOf(r).method === 'D2' && !formOf(r).requirement ? 'border-amber-400' : 'border-gray-300'">
              <option value="">{{ formOf(r).method === 'D2' ? 'Required for D2…' : '—' }}</option>
              <option v-for="q in data.requirements" :key="q.name" :value="q.name">{{ q.req_id }} · {{ q.story.slice(0, 30) }}</option></select></label>
          </div>
          <div v-if="data.can_write && dirty(r)" class="mt-2"><Button size="sm" variant="solid" :disabled="formOf(r).method === 'D2' && !formOf(r).requirement" :loading="busy === r.name" @click="save(r)">Save</Button></div>
          <div v-if="open[r.name] && r.template?.columns" class="mt-2 rounded border border-gray-100 bg-gray-50 p-2 text-xs" data-testid="template-columns">
            <div class="flex flex-wrap gap-1">
              <span v-for="c in orderTemplateColumns(r.template.columns)" :key="c.fieldname" class="rounded border px-1.5" :class="c.reqd ? 'border-gray-500 font-semibold' : 'border-gray-200'" :title="c.options ? `${c.fieldtype}: ${c.options}` : c.fieldtype">
                {{ c.label }}<span v-if="c.origin !== 'Standard'" class="ml-1 rounded px-1 text-[10px]" :class="ORIGIN_TONES[c.origin]">{{ c.origin }}</span></span>
            </div>
            <div v-for="(t, f) in r.template.child_tables" :key="f" class="mt-1.5"><b>{{ t.label }}</b> <span class="text-gray-500">({{ t.columns.length }} columns)</span>
              <span v-for="c in t.columns.filter((c) => c.reqd)" :key="c.fieldname" class="ml-1 rounded border border-gray-400 px-1">{{ c.label }}</span></div>
          </div>
        </li>
      </ul>
    </template>
  </div>
</template>
