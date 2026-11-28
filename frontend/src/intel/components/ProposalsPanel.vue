<script setup>
// Regenerate proposals: tick what to apply, nothing happens on its own.
import { ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { nodeLabel } from '@/intel/diagram/nodeLabel.js'

const props = defineProps({ proposals: { type: Array, required: true }, busy: Boolean, canWrite: Boolean })
const emit = defineEmits(['apply'])

const ACTIONS = { add_connection: 'Add path', unavailable: 'No longer available', relink: 'Update link', remove_variant_connection: 'Remove path' }
const ticked = ref([])
watch(() => props.proposals, (list) => (ticked.value = list.map((p) => p.id)), { immediate: true })
const toggle = (id) => (ticked.value = ticked.value.includes(id) ? ticked.value.filter((i) => i !== id) : [...ticked.value, id])
</script>

<template>
  <div>
    <p v-if="!proposals.length" class="text-sm text-gray-500">No proposals. The map matches the ticked paths.</p>
    <template v-else>
      <ul class="space-y-2">
        <li v-for="p in proposals" :key="p.id" class="rounded-lg border border-gray-200 p-2.5 text-sm">
          <label class="flex items-start gap-2">
            <input type="checkbox" class="mt-1" :checked="ticked.includes(p.id)" @change="toggle(p.id)" />
            <span>
              <span class="font-medium">{{ ACTIONS[p.action] || p.action }}</span>
              <span class="block text-gray-800">{{ nodeLabel(p.from === 'START' ? '__new__' : p.from) }} → {{ nodeLabel(p.to) }}</span>
              <span class="block text-xs text-gray-500">{{ p.reason }}</span>
            </span>
          </label>
        </li>
      </ul>
      <Button v-if="canWrite" class="mt-3" variant="solid" :loading="busy" :disabled="!ticked.length" @click="emit('apply', ticked)">
        Apply {{ ticked.length }} change{{ ticked.length === 1 ? '' : 's' }}
      </Button>
    </template>
  </div>
</template>
