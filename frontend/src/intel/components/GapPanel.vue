<script setup>
// Gaps: things the standard ERP does not do for this company. A gap is not
// complete without an acceptance test, so the form requires one.
import { ref, computed, watch } from 'vue'
import { Button } from 'frappe-ui'

const props = defineProps({
  gaps: { type: Array, required: true },
  nodes: { type: Array, required: true }, // design nodes: { step, label }
  focusStep: { type: String, default: null },
  busy: Boolean,
  canWrite: Boolean,
  saver: { type: Function, required: true }, // async (doc) => saved?
})
const emit = defineEmits(['delete', 'clear-focus'])

const TYPES = ['Custom Field', 'Print Format', 'Custom DocType', 'Workflow', 'Report', 'Notification', 'Integration', 'Other']
const STATUSES = ['Open', 'Built', 'Verified']
const blank = () => ({ map_step: props.focusStep || '', gap_type: 'Custom Field', title: '', acceptance_test: '' })
const form = ref(blank())
const adding = ref(false)
const editing = ref(null) // name of the saved gap being edited
const dirty = computed(() => !!(form.value.title || form.value.acceptance_test))

// The form opens only from "Add gap" / "Edit"; focus changes never wipe typed text.
function startAdd() {
  if (!adding.value || !dirty.value) form.value = blank()
  editing.value = null
  adding.value = true
}
function startEdit(g) {
  form.value = { map_step: g.map_step || '', gap_type: g.gap_type, title: g.title, acceptance_test: g.acceptance_test }
  editing.value = g.name
  adding.value = true
}
const confirmDelete = (g) => confirm(`Delete gap "${g.title}"?`) && emit('delete', g.name)

const stepLabel = (step) => props.nodes.find((n) => n.step === step)?.label || 'Whole process'
const shown = computed(() => (props.focusStep ? props.gaps.filter((g) => g.map_step === props.focusStep) : props.gaps))
const valid = computed(() => form.value.title.trim() && form.value.acceptance_test.trim())

async function submit() {
  const doc = { ...form.value, map_step: form.value.map_step || null, ...(editing.value ? { name: editing.value } : {}) }
  if (!(await props.saver(doc))) return // keep what was typed
  form.value = blank()
  editing.value = null
  adding.value = false
}
</script>

<template>
  <div class="space-y-3 text-sm">
    <div v-if="focusStep" class="flex items-center justify-between rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">
      Showing {{ stepLabel(focusStep) }} only
      <button class="underline" @click="emit('clear-focus')">show all</button>
    </div>
    <p v-if="!shown.length" class="text-gray-500">No gaps recorded{{ focusStep ? ' on this step' : '' }}.</p>
    <ul class="space-y-2">
      <li v-for="g in shown" :key="g.name" class="rounded-lg border border-gray-200 p-2.5">
        <div class="flex items-start justify-between gap-2">
          <div class="font-medium">{{ g.title }}</div>
          <span v-if="canWrite" class="flex gap-2 text-xs">
            <button class="text-gray-500 hover:text-gray-800" @click="startEdit(g)">Edit</button>
            <button class="text-gray-400 hover:text-red-600" aria-label="Delete gap" @click="confirmDelete(g)">✕</button>
          </span>
        </div>
        <div class="text-xs text-gray-500">{{ g.gap_type }} · {{ stepLabel(g.map_step) }}</div>
        <div class="mt-1 text-gray-700"><span class="text-xs font-semibold uppercase text-gray-500">Accept when</span> {{ g.acceptance_test }}</div>
        <select class="mt-2 rounded border border-gray-300 px-1.5 py-0.5 text-xs disabled:opacity-60" :disabled="!canWrite" :value="g.status" @change="props.saver({ name: g.name, status: $event.target.value })">
          <option v-for="s in STATUSES" :key="s">{{ s }}</option>
        </select>
      </li>
    </ul>

    <Button v-if="canWrite && !adding" variant="subtle" @click="startAdd">Add gap</Button>
    <form v-else-if="canWrite" class="space-y-2 rounded-lg border border-gray-300 p-3" @submit.prevent="submit">
      <select v-model="form.map_step" class="w-full rounded border border-gray-300 px-2 py-1.5">
        <option value="">Whole process</option>
        <option v-for="n in nodes.filter((n) => n.step)" :key="n.step" :value="n.step">{{ n.label }}</option>
      </select>
      <select v-model="form.gap_type" class="w-full rounded border border-gray-300 px-2 py-1.5">
        <option v-for="t in TYPES" :key="t">{{ t }}</option>
      </select>
      <input v-model="form.title" placeholder="Title" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <textarea v-model="form.acceptance_test" rows="2" placeholder="Acceptance test (required)" class="w-full rounded border border-gray-300 px-2 py-1.5" />
      <div class="flex gap-2">
        <Button variant="solid" type="submit" :disabled="!valid" :loading="busy">{{ editing ? 'Update gap' : 'Save gap' }}</Button>
        <Button variant="ghost" @click="(adding = false), (editing = null)">Cancel</Button>
      </div>
    </form>
  </div>
</template>
