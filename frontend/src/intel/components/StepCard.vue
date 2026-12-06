<script setup>
// Step card (roadmap §4.8.5): who acts, fields to fill, rules that block, buttons to the next step,
// notifications, print and customisations — each item chipped Standard / Configured / Custom with its source.
// Low noise by default: only Configured / Custom items and mandatory fields until "Show standard" is on.
import { computed, ref } from 'vue'
import { CHIP, buildSections, buttonTargets, fieldFlags, originLabel, sourceText } from '@/intel/data/stepCard.js'

const props = defineProps({
  card: { type: Object, required: true },
  frozen: { type: Boolean, default: false }, // a card frozen in a signed pack (no Standard items, no who/perms)
  initialShowStandard: { type: Boolean, default: false },
})

const showStandard = ref(props.initialShowStandard)
const sections = computed(() => buildSections(props.card, { showStandard: showStandard.value }))
const who = computed(() => props.card.who || null)
const workflow = computed(() => (props.frozen ? props.card.workflow : who.value?.workflow) || null)
const perms = computed(() => (who.value?.perms?.rows || []).filter((r) => !r.permlevel))
const focus = computed(() => props.card.focus || null)

function title(item) {
  const text = item.label || item.message || item.name || item.fieldname || item.to_doctype || item.handler || item.action || item.key
  return item.disabled && !item.type ? `${text} (disabled — does not run)` : text
}
function detail(item, sectionId) {
  if (item.fieldtype) return [item.table ? null : item.fieldname, item.fieldtype, ...fieldFlags(item)].filter(Boolean).join(' · ')
  if (item.action) return [item.handler && `in ${item.handler}`, item.property && `${item.property} = ${item.value}`, item.value && !item.property && `when ${item.value}`, item.table && `table ${item.table}`].filter(Boolean).join(' · ')
  if (sectionId === 'rules') return [item.events?.length ? `on ${item.events.join(', ')}` : null, item.method].filter(Boolean).join(' · ')
  if (item.group !== undefined || item.targets) return [item.group && `under ${item.group}`, ...buttonTargets(item)].filter(Boolean).join(' · ')
  if (item.recipients) return [item.event, item.channel, item.recipients.length ? `to ${item.recipients.join('; ')}` : null].filter(Boolean).join(' · ')
  if (item.rule) return [item.rule, item.users?.length ? `users ${item.users.join(', ')}` : null, item.user_count ? `${item.user_count} user(s)` : null].filter(Boolean).join(' · ')
  if (item.target) return [item.event, item.target].filter(Boolean).join(' · ')
  if (item.mandatory_for) return item.mandatory_for.length ? `mandatory for ${item.mandatory_for.join('; ')}` : 'optional'
  if (item.type) return [item.type, item.default ? 'default' : null, item.disabled ? 'disabled' : null].filter(Boolean).join(' · ')
  if (item.kind && sectionId === 'custom') return [item.kind, item.via && `via ${item.via}`].filter(Boolean).join(' · ')
  return item.via || item.event || ''
}
function condition(item) {
  return item.plain || item.condition || null
}
</script>

<template>
  <div class="space-y-4 text-sm" data-testid="step-card">
    <div class="flex items-center justify-between gap-2">
      <div class="text-xs text-gray-500">
        <span v-if="focus">{{ card.doctype }} · {{ focus.field }} = <b>{{ focus.value }}</b></span>
        <span v-else>{{ card.doctype }}</span>
      </div>
      <label class="inline-flex items-center gap-1.5 text-xs text-gray-700">
        <input v-model="showStandard" type="checkbox" class="rounded border-gray-300" aria-label="Show standard" />
        Show standard
      </label>
    </div>
    <ul v-if="card.notes?.length" class="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
      <li v-for="n in card.notes" :key="n">{{ n }}</li>
    </ul>
    <div v-if="card.error" class="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800">{{ card.error }}</div>
    <div v-if="card.redacted" class="rounded-lg bg-gray-50 px-3 py-2 text-xs text-gray-600" data-testid="redacted">
      Values inside site scripts and settings conditions are hidden; an Intel Consultant sees them in full.
    </div>

    <section data-section="who">
      <h3 class="text-xs font-semibold uppercase tracking-wide text-gray-500">Who</h3>
      <div v-if="who?.lane" class="mt-1 text-gray-800">{{ who.lane }} <span class="text-xs text-gray-500">(lane from {{ who.lane_source }})</span></div>
      <ul v-if="perms.length" class="mt-1 space-y-0.5">
        <li v-for="p in perms" :key="p.role" class="flex items-center justify-between gap-2">
          <span class="text-gray-800">{{ p.role }}</span>
          <span class="flex items-center gap-1">
            <span class="text-xs text-gray-500">{{ p.rights.filter((r) => r !== 'read').join(', ') || 'read' }}</span>
            <span class="rounded px-1.5 py-0.5 text-[10px] font-medium" :class="CHIP[p.origin]">{{ p.origin }}</span>
          </span>
        </li>
      </ul>
      <div v-if="workflow" class="mt-2 rounded-lg border border-blue-200 bg-blue-50 p-2">
        <div class="flex items-center justify-between gap-2">
          <span class="font-medium text-gray-900">Workflow: {{ typeof workflow === 'string' ? workflow : workflow.name }}</span>
          <span class="rounded px-1.5 py-0.5 text-[10px] font-medium" :class="CHIP.Configured">Configured</span>
        </div>
        <ul v-if="workflow.transitions" class="mt-1 space-y-0.5 text-xs text-gray-700">
          <li v-for="(t, i) in workflow.transitions" :key="i">{{ t.state }} → {{ t.next_state }} · {{ t.action }} by {{ t.allowed }}<span v-if="t.condition" class="text-gray-500"> · if {{ t.plain || t.condition }}</span></li>
        </ul>
      </div>
      <div v-if="!frozen && !who?.lane && !perms.length && !workflow" class="mt-1 text-xs text-gray-500">No permission rows.</div>
    </section>

    <section v-for="s in sections" :key="s.id" :data-section="s.id">
      <h3 class="flex items-baseline justify-between text-xs font-semibold uppercase tracking-wide text-gray-500">
        <span>{{ s.title }}</span>
        <span v-if="s.hidden || s.hiddenOther" class="font-normal normal-case tracking-normal text-gray-400">{{ [s.hidden ? `${s.hidden} standard hidden` : null, s.hiddenOther ? `${s.hiddenOther} for other sub-types` : null].filter(Boolean).join(' · ') }}</span>
      </h3>
      <div v-if="!s.count" class="mt-1 text-xs text-gray-500">{{ s.hidden ? 'Standard only.' : s.hiddenOther ? 'Only for other sub-types.' : 'Nothing here.' }}</div>
      <div v-for="g in s.groups.filter((x) => x.items.length)" :key="g.title" class="mt-2">
        <div class="text-[11px] font-medium text-gray-600">{{ g.title }}</div>
        <ul class="mt-1 space-y-1.5">
          <li v-for="(item, idx) in g.items" :key="item.key || `${g.title}-${idx}`" class="rounded-lg border p-2" :class="item.origin === 'Standard' ? 'border-gray-200' : item.origin === 'Custom' ? 'border-violet-200 bg-violet-50/40' : 'border-blue-200 bg-blue-50/40'">
            <div class="flex items-start justify-between gap-2">
              <span class="min-w-0 text-gray-900 [overflow-wrap:anywhere]" :class="{ 'opacity-60': item.scope === 'other' }">{{ title(item) }}<span v-if="item.mandatory && s.id === 'fields'" class="ml-1 text-red-600" title="mandatory">*</span></span>
              <span class="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium" :class="CHIP[item.origin] || CHIP.Standard" :title="item.via ? `via ${item.via}` : null">{{ originLabel(item) }}</span>
            </div>
            <div v-if="detail(item, s.id)" class="text-xs text-gray-600">{{ detail(item, s.id) }}</div>
            <div v-if="condition(item) && !item.fieldtype && !item.action" class="text-xs text-gray-700">if {{ condition(item) }}</div>
            <ul v-if="item.changes?.length" class="mt-1 space-y-0.5 text-xs">
              <li v-for="c in item.changes" :key="c.property + (c.source?.name || '')" class="flex items-center justify-between gap-2">
                <span class="text-gray-700">{{ c.property }}: {{ c.from || '∅' }} → <b>{{ c.to || '∅' }}</b></span>
                <span class="rounded px-1 text-[10px]" :class="CHIP[c.origin]" :title="c.via ? `via ${c.via}` : null">{{ originLabel(c) }}</span>
              </li>
            </ul>
            <div v-if="sourceText(item.source)" class="mt-1 break-all font-mono text-[10px] text-gray-400">{{ sourceText(item.source) }}</div>
          </li>
        </ul>
      </div>
    </section>
  </div>
</template>
