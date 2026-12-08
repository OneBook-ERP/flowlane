<script setup>
// §5 settings inventory of one design: the business label and what it changes in the flow, the value the site has now,
// the OneBook recommendation and the client's choice. A choice that differs from the recommendation is amber and needs
// a reason (inline). Current values and origins are builder-side and never signed.
import { ref, computed } from 'vue'
import { Button, toast } from 'frappe-ui'
import { errorText } from '@/intel/data/design.js'
import { registerApi } from '@/intel/data/register.js'
import { settingsResource, settingProblems, deviates, displayValue, afterSave, resolveWarning } from '@/intel/data/catalog.js'

const props = defineProps({ map: { type: String, required: true } })
const resource = settingsResource(props.map)
const data = computed(() => resource.data)
const forms = ref({})
const busy = ref('')
const formOf = (r) => (forms.value[r.setting_key] ||= { chosen_value: r.choice ? r.chosen_value : r.recommended_value, reason: r.reason || '', client_confirmed: r.client_confirmed })
const dirty = (r) => {
  const f = formOf(r)
  return !r.choice || f.chosen_value !== r.chosen_value || (f.reason || '') !== (r.reason || '') || !!f.client_confirmed !== !!r.client_confirmed
}
const counts = computed(() => {
  const rows = data.value?.rows || []
  return { total: rows.length, decided: rows.filter((r) => r.choice).length, deviating: rows.filter((r) => r.deviates).length, confirmed: rows.filter((r) => r.client_confirmed).length }
})

async function call(method, params, ok, key = null) {
  try {
    const result = await registerApi(method, params)
    await resource.reload()
    forms.value = key ? afterSave(forms.value, key) : {}
    toast.success(typeof ok === 'function' ? ok(result) : ok)
  } catch (e) {
    toast.error(errorText(e))
  }
}
async function save(r) {
  busy.value = r.setting_key
  const f = formOf(r)
  const doc = r.choice ? { name: r.choice, ...f } : { process_map: props.map, setting_item: r.setting_key, ...f }
  await call('save_setting_choice', { doc: JSON.stringify(doc) }, `${r.label} saved`, r.setting_key)
  busy.value = ''
}
async function keep(r, row) {
  if (!window.confirm(resolveWarning(r.label, r.conflict, row))) return // N-m2: other designs' signed A go stale
  busy.value = r.setting_key
  await call('resolve_setting_conflict', { map: props.map, keep: row.choice }, `${r.label}: ${row.cycle} choice kept for every cycle`, r.setting_key)
  busy.value = ''
}
async function draft() {
  busy.value = 'draft'
  await call('draft_setting_choices', { map: props.map }, (r) => `${r.created} recommendations drafted as choices`)
  busy.value = ''
}
</script>

<template>
  <div class="space-y-3" data-testid="settings-inventory">
    <div v-if="resource.loading && !data" class="text-sm text-gray-500">Loading…</div>
    <div v-else-if="resource.error" class="text-sm text-red-700">{{ errorText(resource.error) }}</div>
    <template v-else-if="data">
      <p v-if="!data.catalog.curated" class="rounded-xl border border-dashed border-gray-300 bg-white p-4 text-sm text-gray-600" data-testid="not-curated">{{ data.catalog.note }}. Record settings as business rules for now.</p>
      <template v-else>
        <div class="flex flex-wrap items-center gap-3 text-sm">
          <span class="text-gray-600">{{ counts.decided }} of {{ counts.total }} decided · <b :class="counts.deviating ? 'text-amber-700' : ''">{{ counts.deviating }} differ from OneBook</b> · {{ counts.confirmed }} confirmed by the client</span>
          <Button v-if="data.can_write && counts.decided < counts.total" class="ml-auto" variant="subtle" :loading="busy === 'draft'" @click="draft">Take the recommendations as a draft</Button>
        </div>
        <ul class="space-y-2">
          <li v-for="r in data.rows" :key="r.setting_key" class="rounded-xl border bg-white px-4 py-3" :class="deviates(r, formOf(r)) ? 'border-amber-300 bg-amber-50/40' : 'border-gray-200'" :data-setting="r.setting_key">
            <div class="flex flex-wrap items-start gap-x-4 gap-y-1">
              <div class="min-w-[16rem] flex-1">
                <div class="font-medium">{{ r.label }}</div>
                <div class="text-xs text-gray-600">{{ r.flow_effect }}</div>
                <div v-if="r.settings_doctype" class="mt-0.5 text-[11px] text-gray-400">{{ r.settings_doctype }} · {{ r.value_origin }}</div>
                <div v-if="r.shared_with?.length" class="mt-0.5 text-[11px] text-sky-700">One value for the company: shared with {{ r.shared_with.join(', ') }}</div>
              </div>
              <div v-if="'current_value' in r" class="w-28 text-xs"><div class="text-gray-500">Site now</div><div class="font-medium" :class="r.site_differs ? 'text-rose-700' : ''">{{ displayValue(r, r.current_value) || '—' }}</div></div>
              <div class="w-40 text-xs"><div class="text-gray-500">OneBook recommends</div><div class="font-medium">{{ displayValue(r, r.recommended_value) || '—' }}</div>
                <div v-if="r.recommendation_reason" class="text-[11px] text-gray-500">{{ r.recommendation_reason }}</div></div>
              <div class="w-44 text-xs">
                <div class="text-gray-500">Client's choice</div>
                <select v-if="r.options.length" v-model="formOf(r).chosen_value" :disabled="!data.can_write" class="w-full rounded border border-gray-300 px-1.5 py-0.5 text-xs" :aria-label="`Choice for ${r.label}`">
                  <option v-for="o in r.options" :key="o" :value="o">{{ displayValue(r, o) }}</option>
                </select>
                <input v-else v-model="formOf(r).chosen_value" :disabled="!data.can_write" class="w-full rounded border border-gray-300 px-1.5 py-0.5 text-xs" :aria-label="`Choice for ${r.label}`" />
              </div>
            </div>
            <div v-if="r.conflict?.length" class="mt-2 rounded bg-red-50 p-2 text-xs text-red-800" data-testid="setting-conflict">
              The company's designs chose different values; stage A cannot be signed until one is kept.
              <div v-for="c in r.conflict" :key="c.choice" class="mt-1 flex flex-wrap items-center gap-2">
                <b>{{ c.cycle }}</b> {{ displayValue(r, c.chosen_value) }}<span v-if="c.reason" class="text-red-700">— {{ c.reason }}</span>
                <button v-if="data.can_write" class="text-sky-700 hover:underline" :disabled="busy === r.setting_key" @click="keep(r, c)">Keep this for every cycle</button>
              </div>
            </div>
            <ul v-if="r.gate_effect.length" class="mt-1 flex flex-wrap gap-2 text-[11px]">
              <li v-for="g in r.gate_effect" :key="g.path" class="rounded px-1.5" :class="g.open ? 'bg-green-50 text-green-800' : 'bg-gray-100 text-gray-500 line-through'">{{ g.path }}</li>
            </ul>
            <div class="mt-2 flex flex-wrap items-center gap-2 text-sm">
              <input v-model="formOf(r).reason" :disabled="!data.can_write" class="min-w-[18rem] flex-1 rounded border px-2 py-1 text-xs" :class="settingProblems(r, formOf(r)).length ? 'border-amber-400' : 'border-gray-300'"
                :placeholder="deviates(r, formOf(r)) ? 'Why the client differs from OneBook (required)' : 'Reason (optional)'" :aria-label="`Reason for ${r.label}`" />
              <label class="flex items-center gap-1 text-xs text-gray-600"><input v-model="formOf(r).client_confirmed" type="checkbox" :disabled="!data.can_write" /> client confirmed</label>
              <Button v-if="data.can_write" size="sm" :variant="dirty(r) ? 'solid' : 'subtle'" :disabled="!!settingProblems(r, formOf(r)).length || !dirty(r)" :loading="busy === r.setting_key" @click="save(r)">{{ r.choice ? 'Save' : 'Record choice' }}</Button>
              <span v-for="p in settingProblems(r, formOf(r))" :key="p" class="text-xs text-amber-800">{{ p }}</span>
            </div>
          </li>
        </ul>
      </template>
    </template>
  </div>
</template>
