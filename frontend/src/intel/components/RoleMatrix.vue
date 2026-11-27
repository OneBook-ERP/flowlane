<script setup>
// Who may create, approve, submit or cancel each document, by lane.
import { ref } from 'vue'
import { Button } from 'frappe-ui'

defineProps({ rows: { type: Array, required: true }, lanes: { type: Array, required: true }, doctypes: { type: Array, required: true }, busy: Boolean })
const emit = defineEmits(['save', 'delete'])

const ACTIONS = ['Create', 'Approve', 'Submit', 'Cancel']
const blank = () => ({ lane: '', doctype_name: '', action: 'Approve', frappe_roles: '', users: '' })
const form = ref(blank())
const adding = ref(false)

function submit() {
  emit('save', { ...form.value })
  form.value = blank()
  adding.value = false
}
</script>

<template>
  <div class="space-y-3 text-sm">
    <p v-if="!rows.length" class="text-gray-500">No role rules yet.</p>
    <table v-else class="w-full text-left text-xs">
      <thead class="text-gray-500"><tr><th class="py-1">Document</th><th>Action</th><th>Lane</th><th>Roles</th><th /></tr></thead>
      <tbody>
        <tr v-for="r in rows" :key="r.name" class="border-t border-gray-200 align-top">
          <td class="py-1.5 pr-2">{{ r.doctype_name }}</td>
          <td class="pr-2">{{ r.action }}</td>
          <td class="pr-2">{{ r.lane }}</td>
          <td class="pr-2">{{ r.frappe_roles || r.users }}</td>
          <td><button class="text-gray-400 hover:text-red-600" aria-label="Delete role rule" @click="emit('delete', r.name)">✕</button></td>
        </tr>
      </tbody>
    </table>
    <Button v-if="!adding" variant="subtle" @click="adding = true">Add role rule</Button>
    <form v-else class="space-y-2 rounded-lg border border-gray-300 p-3" @submit.prevent="submit">
      <select v-model="form.doctype_name" class="w-full rounded border border-gray-300 px-2 py-1.5">
        <option value="" disabled>Document</option>
        <option v-for="d in doctypes" :key="d">{{ d }}</option>
      </select>
      <select v-model="form.action" class="w-full rounded border border-gray-300 px-2 py-1.5">
        <option v-for="a in ACTIONS" :key="a">{{ a }}</option>
      </select>
      <select v-model="form.lane" class="w-full rounded border border-gray-300 px-2 py-1.5">
        <option value="" disabled>Lane</option>
        <option v-for="l in lanes" :key="l">{{ l }}</option>
      </select>
      <input v-model="form.frappe_roles" placeholder="Roles, e.g. Purchase Manager" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <div class="flex gap-2">
        <Button variant="solid" type="submit" :disabled="!form.doctype_name || !form.lane" :loading="busy">Save</Button>
        <Button variant="ghost" @click="adding = false">Cancel</Button>
      </div>
    </form>
  </div>
</template>
