<script setup>
// Freeze the design as a pack: one signatory per lane plus Overall, pre-filled from the previous version.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { packApi } from '@/intel/data/pack.js'
import { errorText } from '@/intel/data/design.js'

const props = defineProps({
  map: { type: String, required: true },
  getSvg: { type: Function, required: true },
})
const emit = defineEmits(['close', 'submitted'])

const prep = ref(null)
const rows = ref({})
const busy = ref(false)
const error = ref('')
// A step's JavaScript could not be read on this bench: the consultant may submit with a reason, frozen into the pack.
const jsUnread = ref('')
const jsReason = ref('')

packApi('prepare_submit', { map: props.map })
  .then((data) => {
    prep.value = data
    rows.value = Object.fromEntries(
      data.scopes.map((scope) => [scope, { user: data.defaults[scope]?.user || '', designation: data.defaults[scope]?.designation || '' }])
    )
  })
  .catch((e) => (error.value = errorText(e)))

const ready = computed(
  () => prep.value && !prep.value.in_review && !prep.value.empty && Object.values(rows.value).every((r) => r.user) && (!jsUnread.value || jsReason.value.trim())
)
const blocker = computed(() => {
  if (prep.value?.in_review) return 'A pack for this design is already In Review. Withdraw it before submitting a new version.'
  if (prep.value?.empty) return 'The design has no steps yet.'
  if (prep.value && !prep.value.approvers.length) return 'No user has the Intel Approver role yet.'
  return ''
})

async function submit() {
  busy.value = true
  try {
    const signatories = Object.entries(rows.value).map(([scope, r]) => ({ scope, user: r.user, designation: r.designation }))
    const params = { map: props.map, signatories: JSON.stringify(signatories), diagram_svg: props.getSvg() }
    if (jsUnread.value) params.js_unread_reason = jsReason.value.trim()
    const pack = await packApi('submit_for_review', params)
    toast.success('Submitted for review')
    emit('submitted', pack)
  } catch (e) {
    const text = errorText(e)
    if (isJsUnread(text)) jsUnread.value = text
    else toast.error(text)
  } finally {
    busy.value = false
  }
}

function isJsUnread(text) {
  return /JavaScript could not be read/.test(text || '')
}
</script>

<template>
  <div class="fixed inset-0 z-50 flex items-center justify-center bg-gray-900/40 p-4" @click.self="emit('close')">
    <div class="w-full max-w-2xl rounded-xl bg-white p-6 shadow-xl">
      <h2 class="text-lg font-semibold">Submit for review</h2>
      <p class="mt-1 text-sm text-gray-600">The design is frozen as a pack. Each lane owner and an overall approver must sign it. Lanes unchanged since the last signed version keep their approval.</p>
      <p v-if="error" class="mt-3 text-sm text-red-700">{{ error }}</p>
      <p v-else-if="blocker" class="mt-3 rounded bg-amber-50 px-3 py-2 text-sm text-amber-800">{{ blocker }}</p>
      <div v-if="prep" class="mt-4 max-h-80 overflow-y-auto">
        <div class="grid grid-cols-[9rem_1fr_9rem] gap-x-3 gap-y-2 text-sm">
          <div class="text-xs font-semibold uppercase text-gray-500">Lane</div>
          <div class="text-xs font-semibold uppercase text-gray-500">Signatory</div>
          <div class="text-xs font-semibold uppercase text-gray-500">Designation</div>
          <template v-for="scope in prep.scopes" :key="scope">
            <div class="self-center font-medium">{{ scope }}</div>
            <select v-model="rows[scope].user" class="rounded-lg border border-gray-300 px-2 py-1.5 text-sm" :aria-label="`Signatory for ${scope}`">
              <option value="" disabled>Choose approver…</option>
              <option v-for="u in prep.approvers" :key="u.name" :value="u.name">{{ u.full_name || u.name }}</option>
            </select>
            <input v-model="rows[scope].designation" class="rounded-lg border border-gray-300 px-2 py-1.5 text-sm" placeholder="e.g. Head of Stores" :aria-label="`Designation for ${scope}`" />
          </template>
        </div>
      </div>
      <div v-if="jsUnread" class="mt-4 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900" data-testid="js-unread">
        <p>{{ jsUnread }}</p>
        <label class="mt-2 block text-xs font-medium">Reason (frozen into the pack and shown to signatories)</label>
        <textarea v-model="jsReason" rows="2" maxlength="500" class="mt-1 w-full rounded-lg border border-amber-300 px-2 py-1 text-sm" aria-label="Reason for submitting without JavaScript" placeholder="e.g. node is not installed on the production bench; buttons checked by hand" />
      </div>
      <div class="mt-6 flex justify-end gap-2">
        <Button variant="ghost" @click="emit('close')">Cancel</Button>
        <Button variant="solid" :loading="busy" :disabled="!ready" @click="submit">{{ jsUnread ? 'Submit with this reason' : 'Submit for review' }}</Button>
      </div>
    </div>
  </div>
</template>
