<script setup>
// One numbered section of a generated document (client or builder view). Unbuilt sections show their placeholder.
import { computed } from 'vue'
import { sectionPlaceholder } from '@/intel/data/register.js'
import { gherkinLines } from '@/intel/data/acceptance.js'
import FixTypeChip from '@/intel/components/FixTypeChip.vue'
import CompletenessPanel from '@/intel/components/CompletenessPanel.vue'
import TraceTable from '@/intel/components/TraceTable.vue'
import { METHODS, ORIGIN_TONES } from '@/intel/data/catalog.js'

const props = defineProps({ section: { type: Object, required: true }, view: { type: String, default: 'client' } })
const c = computed(() => props.section.content || {})
const placeholder = computed(() => sectionPlaceholder(props.section))
const KIND_TITLES = { Why: 'Why', Outcome: 'Outcomes', 'Pain point': 'Pain points' }
</script>

<template>
  <section :id="`s${section.no}`" class="scroll-mt-20 rounded-xl border border-gray-200 bg-white p-5" :data-section="section.no">
    <h2 class="flex items-baseline gap-2 text-base font-semibold">
      <span class="text-gray-400">{{ section.no }}.</span> {{ section.title }}
      <span class="ml-auto text-xs font-normal text-gray-500">signed in: {{ section.signed_in }}</span>
    </h2>
    <p v-if="placeholder" class="mt-2 text-sm italic text-gray-500" data-testid="placeholder">{{ placeholder }}</p>

    <div v-else-if="section.key === 'control'" class="mt-3 space-y-3 text-sm">
      <p v-if="!c.packs.length" class="text-gray-500">No signed version yet.</p>
      <div v-for="p in c.packs" :key="p.name">
        <div class="font-medium">{{ p.label }} · v{{ p.version }} · {{ p.status }} <span class="font-mono text-xs text-gray-500">{{ (p.content_hash || '').slice(0, 12) }}</span></div>
        <table class="mt-1 w-full text-xs"><tr v-for="s in p.signatories" :key="s.scope" class="border-b border-gray-100"><td class="py-1 pr-3">{{ s.scope }}</td><td class="pr-3">{{ s.name }}</td><td class="pr-3 text-gray-500">{{ s.designation }}</td><td class="pr-3">{{ s.status }}</td><td>{{ s.date }}</td></tr></table>
      </div>
      <div class="text-xs text-gray-600"><b>App versions:</b> <span v-for="(v, app) in c.app_versions" :key="app" class="mr-2">{{ app }} {{ v }}</span></div>
      <div v-if="c.change_log.length" class="flex flex-wrap gap-x-4 text-xs"><b>Change log</b>
        <span v-for="v in c.change_log" :key="v.stage + v.version">{{ `${v.stage} v${v.version} · ${v.status}${v.effective ? ' · ' + v.effective : ''}` }}</span></div>
    </div>

    <div v-else-if="section.key === 'context'" class="mt-3 space-y-2 text-sm">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <template v-for="(items, kind) in c.items" :key="kind">
        <div v-if="items.length"><div class="text-xs font-semibold uppercase text-gray-500">{{ KIND_TITLES[kind] || kind }}</div>
          <ul class="list-disc pl-5"><li v-for="i in items" :key="i.text">{{ i.text }}<b v-if="i.measure"> — {{ i.measure }}</b></li></ul></div>
      </template>
    </div>

    <div v-else-if="section.key === 'scope'" class="mt-3 space-y-2 text-sm">
      <p>Company <b>{{ c.company }}</b> · paths: {{ (c.variants || []).join(', ') || 'Standard' }}</p>
      <div v-for="(items, kind) in c.items" :key="kind"><div class="text-xs font-semibold uppercase text-gray-500">{{ kind }}</div><ul class="list-disc pl-5"><li v-for="t in items" :key="t">{{ t }}</li></ul></div>
    </div>

    <div v-else-if="section.key === 'flow'" class="mt-3 text-sm">
      <table class="w-full"><tr v-for="s in c.steps" :key="s.step_code + s.name" class="border-b border-gray-100"><td class="w-24 py-1 font-mono text-xs">{{ s.step_code }}</td><td>{{ s.name }}</td><td class="text-gray-500">{{ s.lane }}</td><td class="text-xs">{{ s.state }}</td></tr></table>
      <div v-if="c.deviations.length" class="mt-2 text-xs"><b>Deviations:</b> <span v-for="d in c.deviations" :key="d.from + d.to" class="mr-3">{{ d.from }} → {{ d.to }}<span v-if="d.label"> ({{ d.label }})</span></span></div>
    </div>

    <div v-else-if="section.key === 'step_cards'" class="mt-3 space-y-2 text-sm">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <details v-for="s in c.steps" :key="s.step_code + s.name" class="rounded border border-gray-100 px-3 py-1.5">
        <summary class="cursor-pointer"><span class="font-mono text-xs">{{ s.step_code }}</span> {{ s.name }}
          <span class="text-xs text-gray-500">· {{ s.groups ? s.groups.reduce((n, g) => n + g.items.length, 0) : s.items.length }} items</span></summary>
        <template v-if="s.groups">
          <div v-for="g in s.groups" :key="g.title" class="mt-1.5">
            <div class="text-xs font-semibold text-gray-600">{{ g.title }}</div>
            <ul class="list-disc pl-5 text-xs"><li v-for="i in g.items" :key="i.text">{{ i.text }} <span class="rounded border border-gray-200 px-1 text-[10px] text-gray-500">{{ i.tag }}</span></li></ul>
          </div>
          <p v-if="s.other" class="mt-1 text-xs text-gray-500">{{ s.other }} other customisation(s): see the builder view.</p>
        </template>
        <ul v-else class="mt-1 list-disc pl-5 text-xs"><li v-for="i in s.items" :key="i">{{ i }}</li><li v-if="s.more" class="text-gray-500">… {{ s.more }} more</li></ul>
      </details>
    </div>

    <div v-else-if="section.key === 'settings'" class="mt-3 space-y-2 text-sm">
      <ul class="space-y-1"><li v-for="(r, i) in c.rules" :key="i"><span class="text-xs text-gray-500">{{ r.step }} · {{ r.type }}</span><br />{{ r.text }}</li></ul>
      <div v-if="c.gates?.length" class="text-xs"><b>Settings that switch the flow:</b> <span v-for="g in c.gates" :key="g.gate + g.from + g.to" class="mr-3">{{ g.from }} → {{ g.to }} ({{ g.open ? 'open' : 'closed' }})</span></div>
      <table v-if="c.settings?.length" class="mt-2 w-full text-xs" data-testid="doc-settings">
        <tr class="text-left text-gray-500"><th class="py-1 pr-2 font-medium">Setting</th><th class="pr-2 font-medium">Choice</th><th class="pr-2 font-medium">OneBook recommends</th><th class="pr-2 font-medium">Reason</th><th v-if="view === 'builder'" class="font-medium">Site now</th></tr>
        <tr v-for="r in c.settings" :key="r.setting" class="border-t border-gray-100 align-top" :class="r.deviates ? 'bg-amber-50' : ''">
          <td class="py-1 pr-2">{{ r.label }}<div v-if="r.flow_effect" class="text-gray-500">{{ r.flow_effect }}</div></td>
          <td class="pr-2 font-medium">{{ r.chosen_value }}<span v-if="r.deviates" class="ml-1 rounded bg-amber-200 px-1 text-[10px] text-amber-900">differs</span></td>
          <td class="pr-2">{{ r.recommended_value }}</td><td class="pr-2">{{ r.reason }}</td>
          <td v-if="view === 'builder'" class="text-gray-500">{{ r.current_value }} <span class="text-[10px]">{{ r.value_origin }}</span><span v-if="r.client_confirmed" class="ml-1 text-green-700">✓ client</span></td>
        </tr>
      </table>
      <p v-for="cf in c.conflicts || []" :key="cf.label" class="rounded bg-red-50 px-2 py-1 text-xs text-red-800" data-testid="setting-conflict">{{ cf.label }}: the company's designs chose different values ({{ cf.rows.map((r) => `${r.cycle} ${r.chosen_value}`).join('; ') }}). Keep one before signing.</p>
      <p v-if="c.note" class="text-xs italic text-gray-500">{{ c.note }}</p>
    </div>

    <div v-else-if="section.key === 'outputs'" class="mt-3 space-y-2 text-sm" data-testid="doc-outputs">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <p v-else-if="!c.groups?.length" class="text-gray-500">No reports, prints or notifications decided yet.</p>
      <p v-if="c.counts" class="text-xs text-gray-600"><span v-for="(n, k) in c.counts" :key="k" class="mr-3">{{ k }} {{ n }}</span></p>
      <p v-if="c.kept_standard && Object.keys(c.kept_standard).length" class="text-sm" data-testid="kept-standard">Standard, kept as delivered:
        <span v-for="(n, t) in c.kept_standard" :key="t" class="mr-2">{{ n }} {{ t.toLowerCase() }}{{ n === 1 ? '' : 's' }}</span></p>
      <div v-for="g in c.groups" :key="g.output_type"><div class="text-xs font-semibold uppercase text-gray-500">{{ g.output_type }}</div>
        <table class="w-full text-xs"><tr v-for="i in g.items" :key="i.ref_name" class="border-b border-gray-100"><td class="py-1 pr-2">{{ i.ref_name }} <span v-if="i.origin" class="rounded px-1 text-[10px]" :class="ORIGIN_TONES[i.origin]">{{ i.origin }}</span></td><td class="w-20 pr-2">{{ i.use }}</td><td class="w-20 font-mono">{{ i.step_code }}</td><td class="w-32 font-mono text-gray-500">{{ i.req_id }}</td></tr></table></div>
      <p v-if="view === 'builder' && c.undecided?.length" class="text-xs text-amber-800">{{ c.undecided.length }} output(s) on the site not decided yet: {{ c.undecided.slice(0, 6).map((u) => u.ref_name).join(', ') }}<span v-if="c.undecided.length > 6"> …</span></p>
    </div>

    <div v-else-if="section.key === 'integrations'" class="mt-3 text-sm" data-testid="doc-integrations">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <p v-else-if="!c.rows?.length" class="text-gray-500">No integrations.</p>
      <table v-else class="w-full text-xs">
        <tr class="text-left text-gray-500"><th class="py-1 pr-2 font-medium">ID</th><th class="pr-2 font-medium">Direction · system</th><th class="pr-2 font-medium">Trigger · payload</th><th class="pr-2 font-medium">Frequency</th><th class="pr-2 font-medium">When it fails</th><th class="pr-2 font-medium">Owner</th><th class="font-medium">Status</th></tr>
        <tr v-for="r in c.rows" :key="r.int_id" class="border-t border-gray-100 align-top"><td class="py-1 pr-2 font-mono">{{ r.int_id }}</td><td class="pr-2">{{ r.direction }} · <b>{{ r.system }}</b></td><td class="pr-2">{{ r.trigger }}<span v-if="r.payload"> · {{ r.payload }}</span></td><td class="pr-2">{{ r.frequency }}</td><td class="pr-2">{{ r.error_handling }}</td><td class="pr-2">{{ r.owner_name }}</td>
          <td>{{ r.status }}<div v-if="r.req_id" class="font-mono text-gray-500">{{ r.req_id }}</div><div v-for="w in r.warnings || []" :key="w" class="text-amber-800">{{ w }}</div></td></tr>
      </table>
    </div>

    <div v-else-if="section.key === 'migration'" class="mt-3 text-sm" data-testid="doc-migration">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <p v-else-if="!c.rows?.length" class="text-gray-500">No data migration entities.</p>
      <table v-if="c.rows?.length" class="w-full text-xs">
        <tr class="text-left text-gray-500"><th class="py-1 pr-2 font-medium">Data</th><th class="pr-2 font-medium">Source</th><th class="pr-2 text-right font-medium">Volume</th><th class="pr-2 font-medium">Cleansing owner</th><th class="pr-2 font-medium">Cut-off</th><th class="pr-2 font-medium">Checks</th><th class="font-medium">Method</th></tr>
        <tr v-for="r in c.rows" :key="r.entity" class="border-t border-gray-100 align-top"><td class="py-1 pr-2">{{ r.label }}<div v-if="view === 'builder' && r.template" class="text-[10px] text-gray-500">{{ r.template.columns }} columns · mandatory: {{ r.template.mandatory.join(', ') }}</div></td>
          <td class="pr-2">{{ r.source_system }}</td><td class="pr-2 text-right">{{ r.volume ? Number(r.volume).toLocaleString() : '' }}</td><td class="pr-2">{{ r.cleansing_owner }}</td><td class="pr-2">{{ r.cut_off }}</td><td class="pr-2">{{ r.checks }}</td>
          <td>{{ METHODS[r.method] || r.method }}<div v-if="r.req_id" class="font-mono text-gray-500">{{ r.req_id }}</div></td></tr>
      </table>
    </div>

    <div v-else-if="section.key === 'roles'" class="mt-3 grid gap-3 text-sm md:grid-cols-2">
      <div v-for="(rows, lane) in c.lanes" :key="lane"><div class="font-medium">{{ lane }}</div><ul class="text-xs"><li v-for="r in rows" :key="r.doctype + r.action">{{ r.action }} {{ r.doctype }}</li></ul></div>
    </div>

    <div v-else-if="section.key === 'register'" class="mt-3 text-sm">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <table v-if="c.gaps" class="mt-2 w-full text-xs" data-testid="signed-gaps">
        <tr v-for="(g, i) in c.gaps" :key="i" class="border-b border-gray-100 align-top"><td class="py-1 pr-2">{{ g.step }}</td><td class="pr-2">{{ g.gap_type }}</td><td class="pr-2">{{ g.title }}</td><td class="text-gray-500">{{ g.acceptance_test }}</td></tr>
      </table>
      <template v-if="!c.note">
        <p class="text-xs text-gray-600"><span v-for="(n, k) in c.counts" :key="k" class="mr-3">{{ k }} {{ n }}</span>Must {{ c.effort_share.must_pct }} % of effort</p>
        <table class="mt-2 w-full">
          <tr v-for="r in c.rows" :key="r.req_id" class="border-b border-gray-100 align-top">
            <td class="w-36 py-1.5 font-mono text-xs">{{ r.req_id }}<br /><span class="text-gray-500">{{ r.step_code }}</span></td>
            <td class="py-1.5">{{ r.story }}
              <div v-for="e in r.elements" :key="e.gap_id" class="font-mono text-xs text-gray-700">{{ e.line }}<span v-if="e.solution_note" class="font-sans text-gray-500"> — {{ e.solution_note }}</span></div>
              <div v-if="r.reject_reason" class="text-xs text-red-700">Rejected: {{ r.reject_reason }}</div></td>
            <td class="w-16 text-xs">{{ r.moscow }}</td><td class="w-20 text-xs">{{ r.disposition }}</td>
          </tr>
        </table>
      </template>
    </div>

    <div v-else-if="section.key === 'solution'" class="mt-3 space-y-3 text-sm">
      <p v-if="!c.elements.length" class="text-gray-500">No gap elements.</p>
      <div v-for="e in c.elements" :key="e.gap_id" class="rounded border border-gray-100 p-3">
        <div class="flex flex-wrap items-center gap-2"><span class="font-mono text-xs font-semibold">{{ e.gap_id }}</span> {{ e.behaviour }} <FixTypeChip :code="e.fix_type" :tier="e.tier" :size="e.size" /> <span class="text-xs text-gray-500">{{ e.status }} · {{ e.approval.status }}<span v-if="e.approval.by"> by {{ e.approval.by }} {{ e.approval.on }}</span></span></div>
        <p v-if="e.design_notes" class="mt-1 whitespace-pre-line">{{ e.design_notes }}</p>
        <div class="mt-1 text-xs text-gray-600"><b>Touch points:</b> {{ e.touch_points.doctype || '—' }}<span v-if="e.touch_points.child_tables.length"> · tables {{ e.touch_points.child_tables.join(', ') }}</span></div>
        <ul v-if="e.touch_points.customisations.length" class="list-disc pl-5 text-xs text-gray-600"><li v-for="t in e.touch_points.customisations" :key="t">{{ t }}</li></ul>
        <div v-if="e.needs.length || e.proposal_basis.length" class="mt-1 text-xs text-gray-600"><b>Needs:</b> {{ e.needs.join(', ') || '—' }} · <b>proposed</b> {{ e.proposed_fix_type || '—' }}<span v-if="e.proposal_basis.length"> ({{ e.proposal_basis.join('; ') }})</span></div>
      </div>
    </div>

    <div v-else-if="section.key === 'tests'" class="mt-3 space-y-2 text-sm" data-testid="doc-tests">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <p v-if="c.counts" class="text-xs text-gray-600">{{ c.counts.total }} tests · {{ c.counts.negative }} negative<span v-for="k in ['Standard', 'Requirement', 'Gap', 'Negative']" :key="k"><template v-if="c.counts[k]"> · {{ k }} {{ c.counts[k] }}</template></span></p>
      <details v-for="t in c.tests" :key="t.test_id" class="rounded border border-gray-100 px-3 py-1.5">
        <summary class="cursor-pointer"><span class="font-mono text-xs">{{ t.test_id }}</span> {{ t.title }}
          <span class="text-xs text-gray-500">· {{ t.gap_id || t.req_id || t.std_id }}<span v-if="t.negative"> · negative</span><span v-if="t.status"> · {{ t.status }}</span></span></summary>
        <div class="mt-1 font-mono text-xs"><div v-for="(l, i) in t.lines.map((x) => gherkinLines(x)[0]).filter(Boolean)" :key="i" :class="l.indent ? 'pl-4' : ''"><b>{{ l.keyword }}</b> {{ l.rest }}</div></div>
        <p v-if="t.test_data" class="mt-1 text-xs text-gray-600"><b>Test data:</b> {{ t.test_data }}</p>
      </details>
    </div>

    <div v-else-if="section.key === 'uat'" class="mt-3 space-y-2 text-sm" data-testid="doc-uat">
      <p v-if="c.note" class="text-gray-500">{{ c.note }}</p>
      <template v-if="c.run">
        <p><b class="font-mono">{{ c.run.run_id }}</b> {{ c.run.title }} · {{ c.run.status }} · {{ c.run.environment }} · {{ c.run.window[0] }} – {{ c.run.window[1] }} · business owner {{ c.run.business_owner }}</p>
        <ul class="text-xs"><li v-for="cr in c.criteria" :key="cr.kind + cr.text"><span :class="cr.met ? 'text-green-700' : 'text-amber-700'">{{ cr.met ? '✓' : '•' }}</span> {{ cr.kind }}: {{ cr.text }}<span v-if="cr.detail && !cr.met" class="text-gray-500"> — {{ cr.detail }}</span></li></ul>
        <p class="text-xs text-gray-600"><span v-for="(n, k) in c.counts" :key="k" class="mr-3">{{ k }} {{ n }}</span></p>
        <table class="w-full text-xs"><tr v-for="r in c.results" :key="r.test_id" class="border-b border-gray-100"><td class="py-1 pr-2 font-mono">{{ r.test_id }}</td><td class="pr-2">{{ r.result }}</td><td class="pr-2">{{ r.tester }}</td><td class="pr-2">{{ r.tested_on }}</td><td>{{ r.defect_ref }}<span v-if="r.defect_severity"> {{ r.defect_severity }}</span><span v-if="r.exception_note" class="text-gray-500"> — exception accepted by {{ r.exception_by }}: {{ r.exception_note }}</span></td></tr></table>
        <p v-if="c.signed" class="text-xs" :class="c.signed.intact ? 'text-green-800' : 'font-semibold text-red-700'">Signed by {{ c.signed.by }} on {{ c.signed.on }} · <span class="font-mono">{{ c.signed.results_hash.slice(0, 12) }}</span>{{ c.signed.intact ? ' · verified' : ' · results changed after sign-off' }}</p>
      </template>
    </div>

    <div v-else-if="section.key === 'trace'" class="mt-3 space-y-3 text-sm" data-testid="doc-trace">
      <CompletenessPanel :summary="c" />
      <TraceTable :rows="c.rows" />
    </div>

    <div v-else-if="section.key === 'raid'" class="mt-3 text-sm">
      <p v-if="!c.items.length" class="text-gray-500">No decisions, risks or open questions recorded.</p>
      <ul class="space-y-1"><li v-for="d in c.items" :key="d.name"><span class="rounded bg-gray-100 px-1.5 text-xs">{{ d.kind }}</span> {{ d.text }} <span class="text-xs text-gray-500">{{ d.decided_on }} · {{ d.status }}</span></li></ul>
    </div>
  </section>
</template>
