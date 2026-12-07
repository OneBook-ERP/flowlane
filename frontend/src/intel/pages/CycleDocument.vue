<script setup>
// Client or builder view of one design, generated from the requirement model (standard §3): numbered sections 0–15
// with placeholders for what this version does not build yet. ?pack=<A pack> pins the client view to signed content.
import { ref, computed, watch } from 'vue'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { documentResource, downloadDocumentPdf, visibleSections } from '@/intel/data/register.js'
import DocSection from '@/intel/components/DocSection.vue'

const props = defineProps({ map: { type: String, required: true }, view: { type: String, required: true }, pack: { type: String, default: '' } })
const resource = documentResource(() => ({ map: props.map, view: props.view, ...(props.pack && props.view === 'client' ? { pack: props.pack } : {}) }))
watch(() => [props.map, props.view, props.pack], () => resource.reload())
const data = computed(() => resource.data)
const meta = computed(() => data.value?.meta)
const sections = computed(() => visibleSections(props.view, data.value?.sections))
const busy = ref(false)

async function pdf() {
  busy.value = true
  try {
    await downloadDocumentPdf(props.map, props.pack || null)
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900" data-testid="document-root">
    <header class="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 bg-white px-6 py-3">
      <div class="min-w-0">
        <div class="flex gap-3 text-sm">
          <router-link :to="{ name: 'IntelDesign', params: { map } }" class="text-gray-500 hover:text-gray-800">← Design</router-link>
          <router-link :to="{ name: 'IntelRegister', params: { map } }" class="text-gray-500 hover:text-gray-800">Register</router-link>
        </div>
        <h1 class="text-lg font-semibold">{{ view === 'builder' ? 'Builder view' : 'Client view' }}<span v-if="meta" class="font-normal text-gray-500"> · {{ meta.title }}</span></h1>
        <p v-if="meta && meta.pack_a && view === 'client' && pack" class="text-xs text-gray-500">
          Pinned to {{ meta.pack_a.stage === 'Full' ? 'Full' : 'A' }} v{{ meta.pack_a.version }} ({{ meta.pack_a.status }})<span v-if="meta.pack_b"> and B v{{ meta.pack_b.version }} ({{ meta.pack_b.status }})</span>
        </p>
      </div>
      <div class="flex items-center gap-3 text-sm">
        <router-link v-if="view === 'client'" :to="{ name: 'IntelDocument', params: { map, view: 'builder' } }" class="text-sky-700 hover:underline">Builder view</router-link>
        <router-link v-else :to="{ name: 'IntelDocument', params: { map, view: 'client' } }" class="text-sky-700 hover:underline">Client view</router-link>
        <Button v-if="view === 'client'" variant="solid" :loading="busy" @click="pdf">Download PDF</Button>
      </div>
    </header>
    <div v-if="meta?.draft" class="border-b border-amber-200 bg-amber-50 px-6 py-2 text-sm font-medium text-amber-900" role="status" data-testid="draft-banner">
      Draft — not signed.{{ pack ? '' : ` Built from the live design${view === 'builder' ? '; the builder view is never signed.' : '.'}` }}
    </div>
    <div v-for="n in meta?.notes || []" :key="n" class="border-b border-amber-200 bg-amber-50 px-6 py-2 text-sm text-amber-900">{{ n }}</div>

    <div v-if="resource.loading && !data" class="p-8 text-sm text-gray-500">Building the document…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <div v-else-if="data" class="mx-auto grid max-w-6xl gap-6 p-6 lg:grid-cols-[14rem_1fr]">
      <nav class="h-fit rounded-xl border border-gray-200 bg-white p-3 text-sm lg:sticky lg:top-20" aria-label="Contents">
        <div class="mb-1 text-xs font-semibold uppercase text-gray-500">Contents</div>
        <a v-for="s in sections" :key="s.no" :href="`#s${s.no}`" class="flex gap-2 py-0.5 hover:text-sky-700" :class="s.built ? '' : 'text-gray-400'">
          <span class="w-5 text-right text-gray-400">{{ s.no }}</span>{{ s.title }}
        </a>
      </nav>
      <div class="space-y-4">
        <DocSection v-for="s in sections" :key="s.no" :section="s" :view="view" />
      </div>
    </div>
  </div>
</template>
