<script setup>
// Catalog & inventories of one design (Plan 13): the settings inventory (§5) and the reports / prints / notifications
// (§9), integrations (§10) and data migration (§11) registers, one tab each. Scrolls inside its own root.
import { computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import { designResource } from '@/intel/data/design.js'
import SettingsInventory from '@/intel/components/SettingsInventory.vue'
import OutputInventory from '@/intel/components/OutputInventory.vue'
import IntegrationRegister from '@/intel/components/IntegrationRegister.vue'
import MigrationPlan from '@/intel/components/MigrationPlan.vue'

const props = defineProps({ map: { type: String, required: true }, tab: { type: String, default: 'settings' } })
const router = useRouter()
const TABS = [
  { key: 'settings', label: 'Settings', section: '§5', component: SettingsInventory },
  { key: 'outputs', label: 'Reports & prints', section: '§9', component: OutputInventory },
  { key: 'integrations', label: 'Integrations', section: '§10', component: IntegrationRegister },
  { key: 'migration', label: 'Data migration', section: '§11', component: MigrationPlan },
]
const current = computed(() => TABS.find((t) => t.key === props.tab) || TABS[0])
const design = designResource(props.map)
watch(() => props.map, (map) => design.update({ params: { map } }) || design.reload())
const info = computed(() => design.data?.catalog || null)
const go = (key) => router.replace({ query: { tab: key } })
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900" data-testid="inventories-root">
    <header class="sticky top-0 z-10 border-b border-gray-200 bg-white px-6 pt-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <div class="flex gap-3 text-sm">
            <router-link :to="{ name: 'IntelDesign', params: { map } }" class="text-gray-500 hover:text-gray-800">← Design</router-link>
            <router-link :to="{ name: 'IntelRegister', params: { map } }" class="text-gray-500 hover:text-gray-800">Register</router-link>
            <router-link :to="{ name: 'IntelTests', params: { map } }" class="text-gray-500 hover:text-gray-800">Tests</router-link>
            <router-link :to="{ name: 'IntelDocument', params: { map, view: 'client' } }" class="text-gray-500 hover:text-gray-800">Client view</router-link>
          </div>
          <h1 class="text-lg font-semibold">Catalog &amp; inventories <span v-if="design.data" class="font-normal text-gray-500">· {{ design.data.cycle }} · {{ design.data.company }}</span></h1>
        </div>
        <div v-if="info" class="flex items-center gap-2 text-xs" data-testid="catalog-chip">
          <span class="rounded-full px-2 py-0.5 font-semibold" :class="info.curated ? 'bg-green-100 text-green-800' : 'bg-gray-100 text-gray-600'">{{ info.curated ? `OneBook catalog ${info.design_version || info.version}` : 'not curated' }}</span>
          <span v-if="info.note" class="text-gray-500">{{ info.note }}</span>
        </div>
      </div>
      <nav class="mt-2 flex gap-1 text-sm" role="tablist">
        <button v-for="t in TABS" :key="t.key" role="tab" :aria-selected="t.key === current.key" class="-mb-px border-b-2 px-3 py-2" :class="t.key === current.key ? 'border-sky-600 font-semibold text-sky-800' : 'border-transparent text-gray-500 hover:text-gray-800'" @click="go(t.key)">
          {{ t.label }} <span class="text-xs text-gray-400">{{ t.section }}</span></button>
      </nav>
    </header>
    <div class="mx-auto max-w-6xl p-6">
      <ul v-if="design.data?.can_write && info?.load_notes?.length" class="mb-4 space-y-0.5 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900" data-testid="catalog-notes">
        <li class="font-semibold">Last catalog load skipped:</li>
        <li v-for="n in info.load_notes" :key="n">{{ n }}</li>
      </ul>
      <component :is="current.component" :key="`${map}:${current.key}`" :map="map" />
    </div>
  </div>
</template>
