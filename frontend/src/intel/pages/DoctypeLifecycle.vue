<script setup>
// One DocType's lifecycle: docstatus chain, workflow states and the status rules.
import { computed } from 'vue'
import { lifecycleResource } from '@/intel/data/explorer.js'

const props = defineProps({ doctype: { type: String, required: true } })
const resource = lifecycleResource(props.doctype)
const data = computed(() => resource.data)
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900">
    <div class="mx-auto max-w-4xl px-6 py-8">
      <button class="text-sm text-gray-500 hover:text-gray-800" @click="$router.back()">← Back</button>
      <h1 class="mt-2 text-2xl font-semibold">{{ doctype }}</h1>
      <p class="text-sm text-gray-600">Lifecycle</p>

      <div v-if="resource.loading && !data" class="mt-8 text-sm text-gray-500">Loading…</div>
      <div v-else-if="resource.error" class="mt-8 text-sm text-red-700">{{ resource.error.messages?.[0] || 'Could not load this DocType.' }}</div>
      <template v-else-if="data">
        <section class="mt-6">
          <h2 class="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">Document state</h2>
          <div class="flex flex-wrap items-center gap-2">
            <template v-for="(d, i) in data.docstatus" :key="d.value">
              <span v-if="i" class="text-gray-400">→</span>
              <span class="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm">{{ d.label }}</span>
            </template>
          </div>
        </section>

        <section v-if="data.workflow" class="mt-6">
          <h2 class="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">Workflow: {{ data.workflow.name }}</h2>
          <div class="mb-3 flex flex-wrap gap-2">
            <span v-for="s in data.workflow.states" :key="s" class="rounded-full bg-purple-50 px-3 py-1 text-xs text-purple-800">{{ s }}</span>
          </div>
          <ul class="space-y-1 text-sm">
            <li v-for="(t, i) in data.workflow.transitions" :key="i" class="rounded-lg border border-gray-200 bg-white px-3 py-2">
              {{ t.state }} → {{ t.next_state }}
              <span class="text-gray-500">({{ t.action }}, {{ t.allowed }})</span>
              <span v-if="t.condition" class="ml-1">{{ t.plain || t.condition }}</span>
              <span v-if="t.condition && !t.machine_checkable" class="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">not machine-checkable</span>
            </li>
          </ul>
        </section>
        <section v-else class="mt-6 text-sm text-gray-500">No active workflow on this DocType.</section>

        <section class="mt-6">
          <h2 class="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">Status rules</h2>
          <div class="overflow-hidden rounded-xl border border-gray-200 bg-white">
            <table class="w-full text-left text-sm">
              <thead class="bg-gray-50 text-xs text-gray-500">
                <tr><th class="px-3 py-2 font-medium">Status</th><th class="px-3 py-2 font-medium">When (plain)</th><th class="px-3 py-2 font-medium">Raw rule</th></tr>
              </thead>
              <tbody>
                <tr v-for="s in data.statuses" :key="s.status" class="border-t border-gray-100 align-top">
                  <td class="whitespace-nowrap px-3 py-2 font-medium">{{ s.status }}</td>
                  <td class="px-3 py-2">{{ s.rule_plain || '—' }}</td>
                  <td class="px-3 py-2 font-mono text-xs text-gray-500">{{ s.rule_raw || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </template>
    </div>
  </div>
</template>
