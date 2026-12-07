<script setup>
// One gap element: the consultant ticks the business needs and the step-card evidence, Process Intel proposes the
// fix type (with its basis and a split hint), the consultant picks it; tier and size stay inside the fix type's range.
import { ref, computed, watch } from 'vue'
import { Button, toast } from 'frappe-ui'
import { allowedSizes, allowedTiers, elementFormState, registerApi } from '@/intel/data/register.js'
import { errorText } from '@/intel/data/design.js'
import FixTypeChip from '@/intel/components/FixTypeChip.vue'

const props = defineProps({
  element: { type: Object, default: null },
  requirement: { type: Object, required: true },
  fixTypes: { type: Array, required: true },
  needs: { type: Array, required: true }, // [{need, code, label}]
  busy: Boolean,
})
const emit = defineEmits(['save', 'cancel'])

// The parent keys this form by element, and it also re-initialises when the element prop changes (I4): an edit never
// carries another element's values or name.
const e = computed(() => props.element)
const form = ref({})
const picked = ref(new Set())
const evidenceKeys = ref(new Set())
function init() {
  const state = elementFormState(props.element)
  form.value = state.form
  picked.value = new Set(state.needs)
  evidenceKeys.value = new Set()
}
init()
watch(() => props.element?.name || 'new', init)
const evidence = ref([])
const proposal = ref(null)

registerApi('step_evidence', { requirement: props.requirement.name })
  .then((items) => (evidence.value = items))
  .catch(() => (evidence.value = []))

const toggle = (set, key) => {
  const next = new Set(set.value)
  next.has(key) ? next.delete(key) : next.add(key)
  set.value = next
}

let seq = 0
watch([picked, evidenceKeys], async () => {
  const mine = ++seq
  if (!picked.value.size && !evidenceKeys.value.size) return (proposal.value = null)
  try {
    const p = await registerApi('propose', { requirement: props.requirement.name, needs: JSON.stringify([...picked.value]), evidence_keys: JSON.stringify([...evidenceKeys.value]) })
    if (mine === seq) proposal.value = p
  } catch (err) {
    toast.error(errorText(err))
  }
}, { immediate: true })

const tiers = computed(() => allowedTiers(props.fixTypes, form.value.fix_type))
const sizes = computed(() => allowedSizes(props.fixTypes, form.value.fix_type))
watch(() => form.value.fix_type, (code) => {
  if (!tiers.value.includes(form.value.tier)) form.value.tier = tiers.value[0] || ''
  if (code && !form.value.size) form.value.size = sizes.value.band[0] || ''
})
const useProposal = () => Object.assign(form.value, { fix_type: proposal.value.code, tier: proposal.value.tier, size: proposal.value.size })
const label = (code) => props.fixTypes.find((f) => f.code === code)?.label || ''
const t3 = computed(() => form.value.tier === 'T3')
const valid = computed(() => form.value.title.trim() && form.value.fix_type)

function submit() {
  const doc = { ...form.value, needs: [...picked.value], ...(e.value ? { name: e.value.name } : { requirement: props.requirement.name }) }
  if (evidenceKeys.value.size) doc.evidence_keys = [...evidenceKeys.value]
  emit('save', doc)
}
</script>

<template>
  <form class="space-y-3 rounded-lg border border-gray-300 bg-white p-3 text-sm" @submit.prevent="submit">
    <div class="text-xs font-semibold uppercase text-gray-500">{{ e ? e.gap_id : 'New gap element' }} · {{ requirement.req_id }}</div>
    <input v-model="form.title" class="w-full rounded border border-gray-300 px-2 py-1.5" placeholder="Behaviour in business words, e.g. Capex POs carry a budget code" aria-label="Behaviour" />
    <div>
      <div class="mb-1 text-xs font-medium text-gray-600">What does the business need?</div>
      <div class="flex flex-wrap gap-1.5">
        <button v-for="n in needs" :key="n.need" type="button" class="rounded-full border px-2 py-0.5 text-xs" :class="picked.has(n.need) ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 text-gray-700 hover:border-gray-500'" @click="toggle(picked, n.need)">{{ n.label }}</button>
      </div>
    </div>
    <div v-if="evidence.length">
      <div class="mb-1 text-xs font-medium text-gray-600">Evidence on this step (step card, non-standard)</div>
      <label v-for="i in evidence" :key="i.key" class="flex items-start gap-2 text-xs">
        <input type="checkbox" :checked="evidenceKeys.has(i.key)" @change="toggle(evidenceKeys, i.key)" />
        <span><b>{{ i.kind }}</b> {{ i.label }} <span class="text-gray-500">· {{ i.origin }}</span></span>
      </label>
    </div>
    <div v-if="proposal" class="rounded bg-sky-50 px-3 py-2 text-xs text-sky-900" data-testid="proposal">
      <div class="flex items-center gap-2">Proposed: <FixTypeChip :code="proposal.code" :tier="proposal.tier" :size="proposal.size" :label="label(proposal.code)" /> {{ label(proposal.code) }}
        <button type="button" class="ml-auto underline" @click="useProposal">Use</button></div>
      <ul class="mt-1 list-disc pl-4"><li v-for="b in proposal.basis" :key="b">{{ b }}</li></ul>
      <p v-if="proposal.split_hint" class="mt-1 text-amber-800">These needs map to different fix types: consider splitting into cheaper elements.</p>
    </div>
    <div class="grid grid-cols-3 gap-2">
      <select v-model="form.fix_type" class="rounded border border-gray-300 px-2 py-1.5" aria-label="Fix type">
        <option value="" disabled>Fix type…</option>
        <option v-for="f in fixTypes" :key="f.code" :value="f.code">{{ f.code }} · {{ f.label }}</option>
      </select>
      <select v-model="form.tier" class="rounded border border-gray-300 px-2 py-1.5" aria-label="Tier" :disabled="!form.fix_type">
        <option v-for="t in tiers" :key="t">{{ t }}</option>
      </select>
      <select v-model="form.size" class="rounded border border-gray-300 px-2 py-1.5" aria-label="Size" :disabled="!form.fix_type">
        <option v-for="s in sizes.all" :key="s" :value="s">{{ s }}{{ sizes.band.includes(s) ? '' : ' (outside band)' }}</option>
      </select>
    </div>
    <p v-if="sizes.warn(form.size)" class="text-xs text-amber-800">{{ form.size === 'XL' ? 'XL (> 10 days): re-quote as a change request.' : `Outside the usual size of ${form.fix_type}.` }}</p>
    <p v-if="t3" class="rounded bg-red-50 px-2 py-1 text-xs text-red-800">T3 (custom code) needs a Must requirement, a named business reason and a senior consultant's approval.</p>
    <input v-model="form.business_reason" class="w-full rounded border px-2 py-1.5" :class="t3 && !form.business_reason && !requirement.business_reason ? 'border-red-300' : 'border-gray-300'" placeholder="Business reason" />
    <input v-model="form.solution_note" class="w-full rounded border border-gray-300 px-2 py-1.5" placeholder="Solution note (one line, client-visible)" />
    <textarea v-model="form.design_notes" rows="2" class="w-full rounded border border-gray-300 px-2 py-1.5" placeholder="Design notes for the builder (never signed)" />
    <div class="flex gap-2">
      <Button variant="solid" type="submit" :disabled="!valid" :loading="busy">{{ e ? 'Update element' : 'Add element' }}</Button>
      <Button variant="ghost" @click="emit('cancel')">Cancel</Button>
    </div>
  </form>
</template>
