<script setup>
// Process Intel landing page: the cycles we can map, plus the extractor's last
// run and a Re-scan button for Intel Consultants.
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { Button, toast } from 'frappe-ui'
import { lastRunResource, rescanResource, cycleGraphResource } from '@/intel/data/explorer.js'
import { designsListResource } from '@/intel/data/design.js'
import { packsListResource } from '@/intel/data/pack.js'
import { summariesResource } from '@/intel/data/govern.js'
import { packStatusFor } from '@/intel/data/packStatus.js'
import { catalogChip } from '@/intel/data/catalog.js'
import NewDesignDialog from '@/intel/components/NewDesignDialog.vue'

const CYCLES = [
  { key: 'P2P', title: 'Procure to Pay', blurb: 'Material request, quotation, purchase order, receipt, invoice and payment.' },
  { key: 'O2C', title: 'Order to Cash', blurb: 'Lead, quotation, sales order, delivery, invoice and payment.' },
  { key: 'MFG', title: 'Plan to Produce', blurb: 'Production plan, work order, job cards, material transfer and finished goods.' },
  { key: 'INV', title: 'Inventory', blurb: 'Stock transfers, issues, receipts, repacks, pick lists and stock counts.' },
  { key: 'HTP', title: 'Hire to Pay', blurb: 'Salary structure, payroll entry, salary slips, salary accrual and bank payment (HRMS).' },
  { key: 'EXP', title: 'Expense', blurb: 'Employee advances, expense claims, approval and reimbursement (HRMS).' },
  { key: 'LEAD', title: 'Lead management', blurb: 'Lead statuses from new to qualified, disqualified or converted into a deal (Frappe CRM).' },
  { key: 'DEAL', title: 'Deal pipeline', blurb: 'Deal stages from qualification to won or lost, and the quotation handed to ERPNext (Frappe CRM).' },
]

// A cycle whose catalogue has no variants yet is shown as "coming soon".
const graphs = Object.fromEntries(CYCLES.map((c) => [c.key, cycleGraphResource(c.key)]))
const comingSoon = (key) => {
  const g = graphs[key]
  return !g.loading && !!g.data && !g.data.variants?.length
}
// A cycle of an app the site lacks (HTP / EXP without hrms): the graph says so in its notes.
const appMissing = (key) => (graphs[key].data?.notes || []).some((n) => String(n).startsWith('App not installed'))
const loadError = (key) => {
  const g = graphs[key]
  return g.loading ? null : g.error?.messages?.[0] || g.error?.message || null
}

// Designs: list_designs is restricted to Intel roles, so an error hides the section.
const router = useRouter()
const designs = designsListResource()
const canDesign = computed(() => !designs.error && !!designs.data)
const canWrite = computed(() => !!designs.data?.can_write)
const packs = packsListResource()
const summaries = summariesResource()
// The newest signed pack of a design: list_packs is newest first.
const signedPack = (map) => (packs.data || []).find((p) => p.process_map === map && p.status === 'Signed')?.name
const summaryOf = (map) => summaries.data?.[signedPack(map)] || null
const conformTone = (v) => (v == null ? 'text-gray-500' : v >= 95 ? 'text-green-700' : v >= 80 ? 'text-amber-700' : 'text-red-700')
const statusOf = (map) => packStatusFor(packs.data, map)
const TONES = { gray: 'bg-gray-100 text-gray-600', amber: 'bg-amber-100 text-amber-800', green: 'bg-green-100 text-green-800' }
const chipOf = (cycle) => catalogChip(designs.data?.catalog, cycle)
const CHIP_TONES = { green: 'bg-green-50 text-green-800', amber: 'bg-amber-100 text-amber-800', gray: 'bg-gray-100 text-gray-500' }
const newFor = ref(null)
const openDesign = (map) => router.push({ name: 'IntelDesign', params: { map } })

const lastRun = lastRunResource()
const rescan = rescanResource()
// get_last_run is restricted to the same roles as rescan, so an error means "not allowed".
const canRescan = computed(() => lastRun.data !== null && !lastRun.error)
const run = computed(() => lastRun.data || null)

function formatTime(value) {
  return value ? new Date(value.replace(' ', 'T')).toLocaleString() : null
}

async function startRescan() {
  try {
    await rescan.submit()
    toast.success('Re-scan queued. Refresh in a minute to see the result.')
  } catch (e) {
    toast.error(e.messages?.[0] || e.message || 'Could not start the re-scan.')
  }
}
</script>

<template>
  <div class="h-full overflow-y-auto bg-gray-50 text-gray-900">
    <div class="mx-auto max-w-4xl px-6 py-10">
      <div class="flex items-start justify-between gap-4">
        <h1 class="text-2xl font-semibold">Process Intel</h1>
        <router-link v-if="canWrite" :to="{ name: 'IntelSetup' }" class="text-sm text-gray-600 hover:text-gray-900">Setup</router-link>
      </div>
      <p class="mt-1 text-sm text-gray-600">Every standard ERPNext path for a business cycle, drawn as a swimlane map.</p>
      <router-link :to="{ name: 'IntelLandscape' }" class="mt-2 inline-block text-sm text-blue-700 hover:underline" data-testid="landscape-link">Whole ERP map &rarr;</router-link>

      <div class="mt-8 grid gap-4 sm:grid-cols-2">
        <component
          :is="comingSoon(c.key) ? 'div' : 'router-link'"
          v-for="c in CYCLES"
          :key="c.key"
          v-bind="comingSoon(c.key) ? { 'aria-disabled': true } : { to: { name: 'IntelCycle', params: { cycle: c.key } } }"
          class="rounded-xl border border-gray-200 bg-white p-5"
          :class="comingSoon(c.key) ? 'opacity-60' : 'transition-shadow hover:shadow-md'"
        >
          <div class="text-xs font-semibold uppercase tracking-wide text-gray-500">{{ c.key }}</div>
          <div class="mt-1 text-lg font-semibold">{{ c.title }}</div>
          <p class="mt-2 text-sm text-gray-600">{{ c.blurb }}</p>
          <span v-if="chipOf(c.key) && !comingSoon(c.key)" class="mr-2 mt-3 inline-block rounded px-2 py-0.5 text-xs" :class="CHIP_TONES[chipOf(c.key).tone]" :title="designs.data.catalog.note || ''" :data-testid="`catalog-${c.key}`">{{ chipOf(c.key).label }}</span>
          <span v-if="appMissing(c.key)" class="mt-3 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800" data-testid="app-missing">app not installed</span>
          <span v-else-if="comingSoon(c.key)" class="mt-3 inline-block rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600">coming soon</span>
          <span v-else-if="loadError(c.key)" class="mt-3 block text-xs text-red-700">Could not load: {{ loadError(c.key) }}</span>
        </component>
      </div>

      <section v-if="canDesign" class="mt-8">
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-semibold">To-Be designs</h2>
          <div v-if="canWrite" class="flex gap-2">
            <Button v-for="c in CYCLES.filter((c) => !comingSoon(c.key))" :key="c.key" variant="subtle" @click="newFor = c.key">New {{ c.key }} design</Button>
          </div>
        </div>
        <p v-if="!designs.data.designs.length" class="mt-3 text-sm text-gray-600">No designs yet. Start one from a cycle above.</p>
        <ul v-else class="mt-3 divide-y divide-gray-200 rounded-xl border border-gray-200 bg-white">
          <li v-for="d in designs.data.designs" :key="d.map">
            <router-link :to="{ name: 'IntelDesign', params: { map: d.map } }" class="flex flex-wrap items-center justify-between gap-2 px-5 py-3 hover:bg-gray-50">
              <div>
                <div class="font-medium">{{ d.cycle }} · {{ d.company }}</div>
                <div class="text-xs text-gray-500">{{ d.variants.join(', ') || 'no paths selected' }}<span v-if="d.catalog_version"> · catalog {{ d.catalog_version }}</span></div>
              </div>
              <div class="flex items-center gap-3 text-xs text-gray-600">
                <router-link
                  v-if="statusOf(d.map).pack"
                  :to="{ name: 'IntelPack', params: { pack: statusOf(d.map).pack } }"
                  class="rounded-full px-2 py-0.5 font-semibold hover:underline"
                  :class="TONES[statusOf(d.map).tone]"
                  @click.stop
                >{{ statusOf(d.map).label }}</router-link>
                <span v-else class="rounded-full px-2 py-0.5 font-semibold" :class="TONES.gray">Draft</span>
                {{ d.counts.deviations }} deviations · {{ d.counts.gaps_open }} gaps · {{ d.counts.rules }} rules · {{ d.counts.roles }} role rules
              </div>
            </router-link>
            <router-link
              v-if="signedPack(d.map)"
              :to="{ name: 'IntelGovern', params: { pack: signedPack(d.map) } }"
              class="flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 bg-gray-50 px-5 py-2 text-sm hover:bg-gray-100"
              :data-testid="`govern-${d.map}`"
            >
              <span v-if="summaryOf(d.map)?.measured" class="flex flex-wrap items-center gap-x-4">
                <span><b class="text-base" :class="conformTone(summaryOf(d.map).conforming_pct)">{{ summaryOf(d.map).conforming_pct }}%</b> conforming</span>
                <span><b class="text-base" :class="summaryOf(d.map).exceptions_open ? 'text-amber-700' : 'text-green-700'">{{ summaryOf(d.map).exceptions_open }}</b> open exceptions</span>
              </span>
              <span v-else class="text-gray-500">No cases measured yet</span>
              <span class="text-blue-700">Governance →</span>
            </router-link>
          </li>
        </ul>
      </section>

      <section v-if="canRescan" class="mt-8 flex items-center justify-between gap-4 rounded-xl border border-gray-200 bg-white p-5">
        <div class="text-sm">
          <div class="font-medium">Code scan</div>
          <div v-if="run && run.name" class="mt-0.5 text-gray-600">
            Last run {{ formatTime(run.finished_on || run.started_on) }} · {{ run.status }}
          </div>
          <div v-else class="mt-0.5 text-gray-600">Not run yet.</div>
        </div>
        <Button variant="subtle" :loading="rescan.loading" @click="startRescan">Re-scan</Button>
      </section>
    </div>
    <NewDesignDialog v-if="newFor" :cycle="newFor" @close="newFor = null" @created="openDesign" />
  </div>
</template>
