<script setup>
// CSV import sources: which doctype the rows belong to, how to match them, and which columns hold what.
import { ref } from 'vue'
import { Button, toast } from 'frappe-ui'
import { setupApi, uploadPrivateFile } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'

const props = defineProps({ sources: { type: Array, required: true }, doctypes: { type: Array, required: true } })
const emit = defineEmits(['changed'])

const EXAMPLE = '{"ref": "Document number", "ts": "Approved on", "note": "Remarks", "user_or_lane": "Approver"}'
const draft = ref(null)
const busy = ref(false)
const result = ref(null)

async function run(fn, done) {
  busy.value = true
  try {
    await fn()
    if (done) toast.success(done)
    emit('changed')
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
const edit = (s) => (draft.value = { name: s?.name, title: s?.title || '', target_doctype: s?.target_doctype || props.doctypes[0] || '', match_field: s?.match_field || 'name', column_map: s?.column_map || EXAMPLE })
const save = () => run(async () => { await setupApi('save_import_source', { doc: draft.value }); draft.value = null }, 'Source saved')

function upload(source, event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  run(async () => {
    const file_url = await uploadPrivateFile(file)
    result.value = { source: source.name, ...(await setupApi('upload_import', { source: source.name, file_url })) }
  })
}
</script>

<template>
  <section class="rounded-xl border border-gray-200 bg-white" data-testid="import-sources">
    <header class="flex flex-wrap items-start justify-between gap-3 border-b border-gray-200 px-5 py-4">
      <div>
        <h2 class="font-semibold">Off-system steps</h2>
        <p class="text-sm text-gray-600">Bring in approvals that happen outside ERPNext (email, WhatsApp, paper) from a CSV. Imported events are marked approximate.</p>
      </div>
      <Button variant="solid" @click="edit(null)">New source</Button>
    </header>
    <form v-if="draft" class="space-y-3 border-b border-gray-200 px-5 py-4 text-sm" @submit.prevent="save">
      <div class="flex flex-wrap gap-3">
        <label>Title<br /><input v-model="draft.title" required class="w-56 rounded-lg border border-gray-300 px-2 py-1.5" placeholder="Plant head approvals" /></label>
        <label>Document type<br />
          <select v-model="draft.target_doctype" class="rounded-lg border border-gray-300 px-2 py-1.5"><option v-for="d in doctypes" :key="d" :value="d">{{ d }}</option></select>
        </label>
        <label>Match CSV reference to field<br /><input v-model="draft.match_field" required class="w-44 rounded-lg border border-gray-300 px-2 py-1.5" /></label>
      </div>
      <label class="block">Column map (JSON: which CSV column holds the reference, time, note and person or lane)
        <textarea v-model="draft.column_map" rows="3" class="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 font-mono text-xs" spellcheck="false" />
      </label>
      <div class="flex gap-2"><Button type="submit" variant="solid" :loading="busy">Save</Button><Button variant="ghost" @click="draft = null">Cancel</Button></div>
    </form>
    <p v-if="!sources.length && !draft" class="px-5 py-6 text-sm text-gray-500">No import sources yet.</p>
    <ul class="divide-y divide-gray-100">
      <li v-for="s in sources" :key="s.name" class="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm">
        <div>
          <div class="font-medium">{{ s.title }}</div>
          <div class="text-xs text-gray-500">{{ s.target_doctype }} matched on {{ s.match_field }}<span v-if="s.last_import"> · last import {{ s.imported_count }} rows, {{ s.unmatched_count }} unmatched</span></div>
          <div v-if="result?.source === s.name" class="mt-1 text-xs" :class="result.unmatched_count ? 'text-amber-700' : 'text-green-700'">
            Imported {{ result.imported }}; {{ result.unmatched_count }} unmatched<span v-if="result.unmatched_count">: {{ result.unmatched.map((u) => u.reason).slice(0, 3).join(', ') }}</span>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <Button size="sm" variant="ghost" @click="edit(s)">Edit</Button>
          <label class="inline-flex cursor-pointer items-center rounded-lg border border-gray-300 px-3 py-1 text-sm hover:bg-gray-50">
            Upload CSV<input type="file" accept=".csv,text/csv" class="sr-only" @change="upload(s, $event)" />
          </label>
        </div>
      </li>
    </ul>
  </section>
</template>
