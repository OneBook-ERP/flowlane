<script setup>
// Documents behind one edge of the map, newest first, each with its Desk link.
import { ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { governApi } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'
import { nodeLabel } from '@/intel/diagram/nodeLabel.js'

const props = defineProps({ pack: { type: String, required: true }, edge: { type: Object, required: true } })
const emit = defineEmits(['close'])
const data = ref(null)
const error = ref(null)

watch(
  () => props.edge,
  async (edge) => {
    data.value = error.value = null
    try {
      data.value = await governApi('get_documents', { pack: props.pack, from_doctype: edge.from, to_doctype: edge.to })
    } catch (e) {
      error.value = errorText(e)
    }
  },
  { immediate: true }
)
</script>

<template>
  <aside class="fixed inset-y-0 right-0 z-30 flex w-[28rem] max-w-full flex-col border-l border-gray-200 bg-white shadow-xl" aria-label="Documents">
    <header class="flex items-start justify-between gap-3 border-b border-gray-200 px-5 py-4">
      <div>
        <h2 class="font-semibold">{{ nodeLabel(edge.from) }} → {{ nodeLabel(edge.to) }}</h2>
        <p v-if="data" class="text-xs text-gray-500">{{ data.total }} {{ edge.from === '__new__' ? 'document created without an upstream document' : 'linked pair' + (data.total === 1 ? '' : 's') }}<span v-if="data.total > data.rows.length"> · newest {{ data.rows.length }} shown</span></p>
      </div>
      <Button variant="ghost" @click="emit('close')">Close</Button>
    </header>
    <div class="min-h-0 flex-1 overflow-y-auto">
      <p v-if="error" class="p-5 text-sm text-red-700">{{ error }}</p>
      <p v-else-if="!data" class="p-5 text-sm text-gray-500">Loading…</p>
      <p v-else-if="!data.rows.length" class="p-5 text-sm text-gray-500">No linked documents.</p>
      <ul v-else class="divide-y divide-gray-100 text-sm">
        <li v-for="r in data.rows" :key="r.from_name + r.to_name" class="grid grid-cols-[1fr_auto_1fr] items-center gap-2 px-5 py-2.5">
          <a v-if="r.from_url" :href="r.from_url" target="_blank" rel="noopener" class="truncate text-blue-700 hover:underline">{{ r.from_name }}</a>
          <span v-else class="truncate">{{ r.from_name }}</span>
          <span class="text-gray-400">→</span>
          <a v-if="r.to_url" :href="r.to_url" target="_blank" rel="noopener" class="truncate text-blue-700 hover:underline">{{ r.to_name }}</a>
          <span v-else class="truncate">{{ r.to_name }}</span>
        </li>
      </ul>
    </div>
  </aside>
</template>
