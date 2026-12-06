<script setup>
// Process Intel setup: event capture, mining, who is in which lane, imports and manual events.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { setupResource, setupApi } from '@/intel/data/govern.js'
import { errorText } from '@/intel/data/design.js'
import UserLanes from '@/intel/components/UserLanes.vue'
import ImportSources from '@/intel/components/ImportSources.vue'
import ManualEventForm from '@/intel/components/ManualEventForm.vue'

const resource = setupResource()
const data = computed(() => resource.data)
const busy = ref('')

async function act(key, fn, message) {
  busy.value = key
  try {
    await fn()
    if (message) toast.success(message)
    await resource.reload()
  } catch (e) {
    toast.error(errorText(e))
  } finally {
    busy.value = ''
  }
}
const toggleCapture = () => act('capture', () => setupApi('set_capture', { enabled: data.value.settings.enable_event_capture ? 0 : 1 }))
const mineNow = () => act('mine', () => setupApi('run_mining_now'), 'Mining queued. Refresh in a minute.')
const backfill = () => act('backfill', () => setupApi('run_backfill_now'), 'Full backfill queued. Refresh in a few minutes.')
const fmt = (v) => (v ? new Date(v.replace(' ', 'T')).toLocaleString() : 'never')
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900">
    <div v-if="resource.loading && !data" class="p-8 text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="p-8 text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <div v-else-if="data" class="mx-auto max-w-4xl space-y-5 px-6 py-8">
      <router-link :to="{ name: 'IntelHome' }" class="text-sm text-gray-500 hover:text-gray-800">← Process Intel</router-link>
      <h1 class="text-2xl font-semibold">Governance setup</h1>

      <section class="rounded-xl border border-gray-200 bg-white p-5" data-testid="capture">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="max-w-xl">
            <h2 class="font-semibold">Event capture</h2>
            <p class="mt-1 text-sm text-gray-600">When on, every create, submit, cancel and workflow change on the mapped documents is recorded with its exact time and user. Older history is rebuilt from document versions (approximate times).</p>
          </div>
          <button
            type="button"
            role="switch"
            :aria-checked="!!data.settings.enable_event_capture"
            class="relative h-7 w-12 shrink-0 rounded-full transition-colors"
            :class="data.settings.enable_event_capture ? 'bg-green-600' : 'bg-gray-300'"
            :disabled="busy === 'capture'"
            aria-label="Event capture"
            @click="toggleCapture"
          >
            <span class="absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition-all" :class="data.settings.enable_event_capture ? 'left-[1.4rem]' : 'left-0.5'" />
          </button>
        </div>
        <div class="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 pt-4 text-sm">
          <div>
            <div>Last mined: <b>{{ fmt(data.settings.last_mined_at) }}</b> <span class="text-gray-500">· {{ data.settings.mining_schedule || 'Nightly' }}</span></div>
            <div v-if="data.mining" class="text-xs text-gray-500">
              {{ data.mining.full ? 'Full backfill' : 'Incremental run' }}: {{ data.mining.events_backfilled }} events, {{ data.mining.links }} new links, {{ data.mining.cases }} cases, {{ data.mining.exceptions_new }} new exceptions · {{ data.mining.duration_seconds }}s
            </div>
          </div>
          <div class="flex gap-2">
            <Button variant="subtle" :loading="busy === 'backfill'" @click="backfill">Rebuild history</Button>
            <Button variant="solid" :loading="busy === 'mine'" @click="mineNow">Run mining now</Button>
          </div>
        </div>
      </section>

      <UserLanes :rows="data.user_lanes" :lanes="data.lanes" :companies="data.companies" @changed="resource.reload()" />
      <ImportSources :sources="data.import_sources" :doctypes="data.doctypes" @changed="resource.reload()" />
      <ManualEventForm :doctypes="data.doctypes" :lanes="data.lanes" />
    </div>
  </div>
</template>
