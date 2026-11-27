<script setup>
// Pick a company and the variants to start from; the default variant is pre-ticked.
import { ref, computed, watch } from 'vue'
import { Button, toast } from 'frappe-ui'
import { cycleGraphResource } from '@/intel/data/explorer.js'
import { api, companiesResource, errorText } from '@/intel/data/design.js'

const props = defineProps({ cycle: { type: String, required: true } })
const emit = defineEmits(['close', 'created'])

const companies = companiesResource()
const graph = cycleGraphResource(props.cycle)
const company = ref('')
const picked = ref(null)
const busy = ref(false)

const variants = computed(() => (graph.data?.variants || []).filter((v) => v.available))
const selected = computed(() => picked.value ?? variants.value.filter((v) => v.is_default).map((v) => v.name))
const names = computed(() => (companies.data || []).map((c) => c.name))
watch(names, (list) => { if (!company.value && list.length) company.value = list[0] }, { immediate: true })

function toggle(name) {
  const set = new Set(selected.value)
  set.has(name) ? set.delete(name) : set.add(name)
  picked.value = [...set]
}

async function create() {
  busy.value = true
  try {
    const map = await api('create_design', { cycle: props.cycle, company: company.value, variants: selected.value })
    emit('created', map)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="fixed inset-0 z-50 flex items-center justify-center bg-gray-900/40 p-4" @click.self="emit('close')">
    <div class="w-full max-w-md rounded-xl bg-white p-6 shadow-xl">
      <h2 class="text-lg font-semibold">New {{ cycle }} design</h2>
      <label class="mt-4 block text-sm font-medium text-gray-700">Company</label>
      <select v-model="company" class="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm">
        <option v-for="n in names" :key="n" :value="n">{{ n }}</option>
      </select>
      <div class="mt-4 text-sm font-medium text-gray-700">Start from these paths</div>
      <ul class="mt-1 max-h-60 space-y-1 overflow-y-auto">
        <li v-for="v in variants" :key="v.name">
          <label class="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-gray-50">
            <input type="checkbox" :checked="selected.includes(v.name)" @change="toggle(v.name)" />
            {{ v.name }}
            <span v-if="v.is_default" class="rounded bg-gray-200 px-1.5 text-[10px] text-gray-600">standard</span>
          </label>
        </li>
      </ul>
      <div class="mt-6 flex justify-end gap-2">
        <Button variant="ghost" @click="emit('close')">Cancel</Button>
        <Button variant="solid" :loading="busy" :disabled="!company" @click="create">Create design</Button>
      </div>
    </div>
  </div>
</template>
