<script setup>
// Add or edit one requirement: the step it belongs to, a user story, MoSCoW and disposition (standard §6).
import { ref, computed } from 'vue'
import { Button } from 'frappe-ui'
import { DISPOSITIONS, MOSCOW } from '@/intel/data/register.js'

const props = defineProps({
  requirement: { type: Object, default: null },
  steps: { type: Array, required: true },
  defaultStep: { type: String, default: '' },
  preset: { type: Object, default: null }, // a new requirement started from an inventory need (Plan 13)
  busy: Boolean,
})
const emit = defineEmits(['save', 'cancel'])

const r = props.requirement
const p = props.preset || {}
const form = ref({
  map_step: r?.map_step || props.defaultStep || '',
  story: r?.story || p.story || '',
  moscow: r?.moscow || p.moscow || 'Should',
  disposition: r?.disposition || p.disposition || 'Fit',
  req_class: r?.req_class || 'Solution',
  business_reason: r?.business_reason || '',
  solution_note: r?.solution_note || p.solution_note || '',
  reject_reason: r?.reject_reason || '',
})
const valid = computed(() => form.value.story.trim() && (form.value.disposition !== 'Rejected' || form.value.reject_reason.trim()))
const submit = () => emit('save', { ...form.value, map_step: form.value.map_step || null, ...(r ? { name: r.name } : {}) })
</script>

<template>
  <form class="space-y-2 rounded-lg border border-gray-300 bg-white p-3 text-sm" @submit.prevent="submit">
    <div class="text-xs font-semibold uppercase text-gray-500">{{ r ? r.req_id : 'New requirement' }}</div>
    <select v-model="form.map_step" class="w-full rounded border border-gray-300 px-2 py-1.5" aria-label="Step">
      <option value="">Whole process (no step)</option>
      <option v-for="s in steps" :key="s.name" :value="s.name">{{ s.step_code }} · {{ s.step_name }}</option>
    </select>
    <textarea v-model="form.story" rows="2" class="w-full rounded border border-gray-300 px-2 py-1.5" placeholder="As a … I want … so that …" aria-label="Story" />
    <div class="grid grid-cols-3 gap-2">
      <select v-model="form.moscow" class="rounded border border-gray-300 px-2 py-1.5" aria-label="MoSCoW"><option v-for="m in MOSCOW" :key="m">{{ m }}</option></select>
      <select v-model="form.disposition" class="rounded border border-gray-300 px-2 py-1.5" aria-label="Disposition"><option v-for="d in DISPOSITIONS" :key="d">{{ d }}</option></select>
      <select v-model="form.req_class" class="rounded border border-gray-300 px-2 py-1.5" aria-label="Class"><option v-for="c in ['Business', 'Stakeholder', 'Solution', 'Transition']" :key="c">{{ c }}</option></select>
    </div>
    <input v-model="form.business_reason" class="w-full rounded border border-gray-300 px-2 py-1.5" placeholder="Business reason (needed for T3 elements)" />
    <input v-model="form.solution_note" class="w-full rounded border border-gray-300 px-2 py-1.5" placeholder="Solution note — one line the client sees" />
    <textarea v-if="form.disposition === 'Rejected'" v-model="form.reject_reason" rows="2" class="w-full rounded border border-red-300 px-2 py-1.5" placeholder="Why is it rejected? (required; the ID is kept)" />
    <div class="flex gap-2">
      <Button variant="solid" type="submit" :disabled="!valid" :loading="busy">{{ r ? 'Update' : 'Add requirement' }}</Button>
      <Button variant="ghost" @click="emit('cancel')">Cancel</Button>
    </div>
  </form>
</template>
