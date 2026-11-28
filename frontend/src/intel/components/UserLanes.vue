<script setup>
// User -> lane table. A lane is what the role checks compare against; "Suggest" proposes one from each user's roles.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { setupApi } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'

const props = defineProps({ rows: { type: Array, required: true }, lanes: { type: Array, required: true }, companies: { type: Array, required: true } })
const emit = defineEmits(['changed'])

const suggestions = ref(null)
const draft = ref(null)
const busy = ref(false)
const withSuggestion = computed(() => (suggestions.value || []).filter((s) => s.lane))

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
const loadSuggestions = () => run(async () => (suggestions.value = await setupApi('suggest_user_lanes')))
const remove = (r) => run(() => setupApi('delete_user_lane', { name: r.name }))
const save = () => run(async () => { await setupApi('save_user_lane', { doc: draft.value }); draft.value = null }, 'Lane saved')
const accept = (s) => run(async () => { await setupApi('save_user_lane', { doc: { user: s.user, lane: s.lane } }); suggestions.value = suggestions.value.filter((x) => x !== s) })
const acceptAll = () => run(async () => {
  for (const s of withSuggestion.value) await setupApi('save_user_lane', { doc: { user: s.user, lane: s.lane } })
  suggestions.value = null
}, 'Lanes saved')
</script>

<template>
  <section class="rounded-xl border border-gray-200 bg-white" data-testid="user-lanes">
    <header class="flex flex-wrap items-start justify-between gap-3 border-b border-gray-200 px-5 py-4">
      <div>
        <h2 class="font-semibold">Users and lanes</h2>
        <p class="text-sm text-gray-600">Role checks compare the lane of whoever acted with the signed role matrix. Users without a lane show up as "unmapped user" exceptions.</p>
      </div>
      <div class="flex gap-2">
        <Button variant="subtle" :loading="busy" @click="loadSuggestions">Suggest from roles</Button>
        <Button variant="solid" @click="draft = { user: '', lane: lanes[0] || '', company: '' }">Add</Button>
      </div>
    </header>

    <div v-if="suggestions" class="border-b border-gray-200 bg-blue-50/50 px-5 py-3 text-sm">
      <div class="flex items-center justify-between">
        <b>{{ withSuggestion.length }} suggested</b>
        <div class="flex gap-2">
          <Button v-if="withSuggestion.length" size="sm" variant="solid" :loading="busy" @click="acceptAll">Accept all</Button>
          <Button size="sm" variant="ghost" @click="suggestions = null">Dismiss</Button>
        </div>
      </div>
      <ul class="mt-2 divide-y divide-blue-100">
        <li v-for="s in suggestions" :key="s.user" class="flex items-center justify-between gap-3 py-1.5">
          <span>{{ s.full_name || s.user }} <span class="text-xs text-gray-500">{{ s.user }}</span></span>
          <span v-if="s.lane" class="flex items-center gap-2">{{ s.lane }} <Button size="sm" variant="subtle" @click="accept(s)">Accept</Button></span>
          <span v-else class="text-xs text-gray-500">no matching lane for roles</span>
        </li>
      </ul>
    </div>

    <form v-if="draft" class="flex flex-wrap items-end gap-3 border-b border-gray-200 px-5 py-3 text-sm" @submit.prevent="save">
      <label>User<br /><input v-model="draft.user" required class="w-64 rounded-lg border border-gray-300 px-2 py-1.5" placeholder="user@company.com" /></label>
      <label>Lane<br /><input v-model="draft.lane" required list="known-lanes" class="w-40 rounded-lg border border-gray-300 px-2 py-1.5" /></label>
      <datalist id="known-lanes"><option v-for="l in lanes" :key="l" :value="l" /></datalist>
      <label>Company<br />
        <select v-model="draft.company" class="rounded-lg border border-gray-300 px-2 py-1.5"><option value="">Any</option><option v-for="c in companies" :key="c" :value="c">{{ c }}</option></select>
      </label>
      <Button type="submit" variant="solid" :loading="busy">Save</Button>
      <Button variant="ghost" @click="draft = null">Cancel</Button>
    </form>

    <p v-if="!rows.length" class="px-5 py-6 text-sm text-gray-500">No users mapped yet.</p>
    <table v-else class="w-full text-left text-sm">
      <thead class="border-b border-gray-200 text-xs uppercase text-gray-500"><tr><th class="px-5 py-2">User</th><th class="px-3 py-2">Lane</th><th class="px-3 py-2">Company</th><th class="px-5 py-2" /></tr></thead>
      <tbody class="divide-y divide-gray-100">
        <tr v-for="r in rows" :key="r.name">
          <td class="px-5 py-2">{{ r.full_name || r.user }} <span class="text-xs text-gray-500">{{ r.user }}</span></td>
          <td class="px-3 py-2">{{ r.lane }}</td>
          <td class="px-3 py-2 text-gray-600">{{ r.company || 'Any' }}</td>
          <td class="px-5 py-2 text-right"><button class="text-xs text-gray-500 hover:text-red-700" @click="remove(r)">Remove</button></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
