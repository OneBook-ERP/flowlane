<script setup>
// Whole-ERP map: every installed business module as a zone (used = coloured, installed but unused = grey
// dashed), its key DocTypes as cards, and the hand-offs between modules as arrows.
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { landscapeResource } from '@/intel/data/explorer.js'
import { layoutZones } from '@/intel/diagram/layoutZones.js'

const router = useRouter()
const resource = landscapeResource()
const data = computed(() => resource.data)
const showUnused = ref(true)
const showMasters = ref(true)
const selected = ref(null)

const PALETTE = ['#2563eb', '#0d9488', '#d97706', '#9333ea', '#dc2626', '#4f46e5', '#0891b2', '#65a30d', '#c026d3', '#ea580c']
const GRID = { zoneW: 420, zoneH: 262, gap: 96 }
const PAD = 24

const box = ref(null)
const boxW = ref(0)
const boxH = ref(0)
let observer
onMounted(() => {
  observer = new ResizeObserver(([e]) => {
    boxW.value = e.contentRect.width
    boxH.value = e.contentRect.height
  })
  if (box.value) observer.observe(box.value)
})
onBeforeUnmount(() => observer?.disconnect())

const hasMasters = computed(() => !!data.value?.modules.some((m) => m.doctypes.some((d) => !d.is_transaction)))
const visible = computed(() => {
  if (!data.value) return null
  const modules = data.value.modules.filter((m) => showUnused.value || m.used)
  return { ...data.value, modules }
})
const colour = computed(() => {
  const used = (data.value?.modules || []).filter((m) => m.used).map((m) => m.name)
  return Object.fromEntries(used.map((n, i) => [n, PALETTE[i % PALETTE.length]]))
})

// Choose the column count whose grid fits the canvas at the largest scale.
const layout = computed(() => {
  if (!visible.value || !visible.value.modules.length) return null
  const n = visible.value.modules.length
  const avail = { w: Math.max(boxW.value - PAD * 2, 1), h: Math.max(boxH.value - PAD * 2, 1) }
  let best = null
  for (let columns = 1; columns <= Math.min(n, 7); columns++) {
    const l = layoutZones(visible.value, { ...GRID, columns, masters: showMasters.value })
    const s = Math.min(avail.w / l.width, avail.h / l.height)
    if (!best || s > best.s + 1e-6) best = { l, s }
  }
  return best.l
})
const scale = computed(() => {
  if (!layout.value || !boxW.value) return 1
  return Math.min(1, (boxW.value - PAD * 2) / layout.value.width, (boxH.value - PAD * 2) / layout.value.height)
})
const fontBoost = computed(() => Math.max(1, Math.min(1.7, 0.8 / scale.value)))

const trunc = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)
const accent = (z) => (z.used ? colour.value[z.module] : '#9ca3af')
const cyclesOf = (module) => (data.value?.cycles || []).filter((c) => c.modules.includes(module))
const pick = (z) => (selected.value = selected.value === z.module ? null : z.module)
const selectedCycles = computed(() => (selected.value ? cyclesOf(selected.value) : []))
const selectedZone = computed(() => layout.value?.zones.find((z) => z.module === selected.value))
const openCycle = (name) => router.push({ name: 'IntelCycle', params: { cycle: name } })
const dim = (a) => (selected.value ? a.from_module !== selected.value && a.to_module !== selected.value : false)
const selectedHandoffs = computed(() => (layout.value?.arrows || []).filter((a) => selected.value && (a.from_module === selected.value || a.to_module === selected.value)))
const count = (n) => n.toLocaleString()
</script>

<template>
  <div class="flex h-screen flex-col bg-gray-50 text-gray-900">
    <header class="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-gray-200 bg-white px-6 py-3">
      <router-link to="/intel" class="text-sm text-gray-600 hover:text-gray-900">&larr; Process Intel</router-link>
      <h1 class="text-lg font-semibold">Whole ERP map</h1>
      <div class="ml-auto flex flex-wrap items-center gap-5 text-sm text-gray-700">
        <label class="flex items-center gap-2"><input v-model="showUnused" type="checkbox" class="rounded border-gray-300" data-testid="toggle-unused" /> Show unused modules</label>
        <label v-if="hasMasters" class="flex items-center gap-2"><input v-model="showMasters" type="checkbox" class="rounded border-gray-300" data-testid="toggle-masters" /> Masters row</label>
      </div>
    </header>

    <div class="relative min-h-0 flex-1">
      <div ref="box" class="h-full overflow-auto" @click="selected = null">
        <p v-if="resource.error" class="p-8 text-sm text-red-700">{{ resource.error.messages?.[0] || 'Could not load the landscape.' }}</p>
        <p v-else-if="!layout" class="p-8 text-sm text-gray-500">{{ resource.loading ? 'Loading the ERP map…' : 'No modules to show.' }}</p>
        <svg
          v-else
          :width="layout.width * scale + PAD * 2"
          :height="layout.height * scale + PAD * 2"
          :viewBox="`${-PAD / scale} ${-PAD / scale} ${layout.width + (PAD * 2) / scale} ${layout.height + (PAD * 2) / scale}`"
          class="mx-auto block font-sans"
          data-testid="landscape-svg"
        >
          <defs>
            <marker id="ls-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="16" markerHeight="16" orient="auto-start-reverse">
              <path d="M0 1 L10 5 L0 9 z" fill="#475569" />
            </marker>
            <marker id="ls-arrow-off" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="16" markerHeight="16" orient="auto-start-reverse">
              <path d="M0 1 L10 5 L0 9 z" fill="#cbd5e1" />
            </marker>
          </defs>

          <g v-for="a in layout.arrows" :key="`${a.from_module}-${a.to_module}`" :opacity="dim(a) ? 0.15 : 1">
            <title>{{ a.from_module }} → {{ a.to_module }}: {{ a.fullLabel }}</title>
            <path
              :d="a.path" fill="none" :stroke="a.used ? '#475569' : '#cbd5e1'" :stroke-width="a.used ? 2 : 1.5"
              :stroke-dasharray="a.used ? null : '6 5'" :marker-end="`url(#${a.used ? 'ls-arrow' : 'ls-arrow-off'})`"
            />
            <g v-if="a.used && a.adjacent && a.vertical">
              <rect :x="a.labelAt.x - Math.min(a.label.length, 30) * 3.4 - 6" :y="a.labelAt.y - 11" :width="Math.min(a.label.length, 30) * 6.8 + 12" height="20" rx="4" fill="#ffffff" stroke="#e5e7eb" />
              <text :x="a.labelAt.x" :y="a.labelAt.y + 3" text-anchor="middle" :font-size="11" :fill="a.used ? '#334155' : '#9ca3af'">{{ trunc(a.label, 30) }}</text>
            </g>
          </g>
          <g v-for="z in layout.zones" :key="z.module" class="cursor-pointer" :data-testid="`zone-${z.module}`" @click.stop="pick(z)">
            <rect
              :x="z.x" :y="z.y" :width="z.w" :height="z.h" rx="14"
              :fill="z.used ? '#ffffff' : '#f3f4f6'"
              :stroke="selected === z.module ? '#111827' : z.used ? '#d1d5db' : '#9ca3af'"
              :stroke-width="selected === z.module ? 2.5 : 1.5"
              :stroke-dasharray="z.used ? null : '8 6'"
            />
            <path v-if="z.used" :d="`M ${z.x} ${z.y + 14} a 14 14 0 0 1 14 -14 h ${z.w - 28} a 14 14 0 0 1 14 14 v 2 h ${-z.w} z`" :fill="accent(z)" />
            <text :x="z.x + 18" :y="z.y + 36" :font-size="20" font-weight="600" :fill="z.used ? '#111827' : '#6b7280'">{{ z.module }}</text>
            <text :x="z.x + 18" :y="z.y + 54" :font-size="12" fill="#6b7280">{{ z.app }}</text>
            <text :x="z.x + z.w - 18" :y="z.y + 36" text-anchor="end" :font-size="14" :font-weight="z.used ? 600 : 400" :fill="z.used ? accent(z) : '#9ca3af'">
              {{ z.used ? `${count(z.doc_count)} docs` : 'not used' }}
            </text>
            <g v-for="c in z.cards" :key="c.doctype">
              <rect
                :x="c.x" :y="c.y" :width="c.w" :height="c.h" rx="8"
                :fill="c.is_transaction ? (c.used ? '#ffffff' : '#f9fafb') : '#f9fafb'"
                :stroke="c.is_transaction && c.used ? accent(z) : '#d1d5db'"
                :stroke-width="c.is_transaction ? 2 : 1"
                :stroke-dasharray="c.used ? null : '4 4'"
              />
              <text :x="c.x + 10" :y="c.y + 19" :font-size="13" :font-weight="c.is_transaction ? 600 : 400" :fill="c.used ? '#111827' : '#6b7280'">{{ trunc(c.doctype, 24) }}</text>
              <text :x="c.x + 10" :y="c.y + 35" :font-size="11" fill="#6b7280">{{ c.is_transaction ? 'Transaction' : 'Master' }} · {{ c.used ? count(c.doc_count) : 'none' }}</text>
            </g>
            <text v-if="z.more" :x="z.x + 18" :y="z.y + z.h - 14" :font-size="12" fill="#6b7280">+{{ z.more }} more</text>
          </g>

        </svg>
      </div>

      <div v-if="selected" class="absolute right-4 top-4 w-72 rounded-xl border border-gray-200 bg-white p-4 shadow-lg" data-testid="zone-panel">
        <div class="flex items-start justify-between gap-2">
          <div>
            <div class="font-semibold">{{ selected }}</div>
            <div class="text-xs text-gray-500">{{ selectedZone?.used ? `${count(selectedZone.doc_count)} documents` : 'Installed, not used' }}</div>
          </div>
          <button class="text-gray-400 hover:text-gray-700" aria-label="Close" @click="selected = null">&times;</button>
        </div>
        <div v-if="selectedCycles.length" class="mt-3 flex flex-col gap-2">
          <button v-for="c in selectedCycles" :key="c.name" class="rounded-lg bg-gray-900 px-3 py-2 text-left text-sm font-medium text-white hover:bg-gray-700" :data-testid="`open-${c.name}`" @click="openCycle(c.name)">
            Open {{ c.name }} flow &rarr;
          </button>
        </div>
        <ul v-if="selectedHandoffs.length" class="mt-3 max-h-56 space-y-1.5 overflow-auto border-t border-gray-100 pt-3 text-xs text-gray-600">
          <li v-for="a in selectedHandoffs" :key="`${a.from_module}-${a.to_module}`" :class="a.used ? '' : 'text-gray-400'">
            <b class="font-medium text-gray-800">{{ a.from_module === selected ? '→ ' + a.to_module : '← ' + a.from_module }}</b>: {{ a.fullLabel }}
          </li>
        </ul>
        <p v-if="!selectedCycles.length" class="mt-3 text-sm text-gray-500">This module is not part of a mapped cycle yet.</p>
      </div>

      <div class="pointer-events-none absolute bottom-4 left-4 flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg border border-gray-200 bg-white/95 px-4 py-2 text-xs text-gray-600" data-testid="legend">
        <span class="flex items-center gap-1.5"><span class="inline-block h-3 w-5 rounded-sm border border-gray-300 border-t-4 border-t-blue-600 bg-white"></span>Module in use</span>
        <span class="flex items-center gap-1.5"><span class="inline-block h-3 w-5 rounded-sm border border-dashed border-gray-400 bg-gray-100"></span>Installed, unused</span>
        <span class="flex items-center gap-1.5"><span class="inline-block h-3 w-5 rounded-sm border-2 border-gray-600 bg-white"></span>Transaction</span>
        <span class="flex items-center gap-1.5"><span class="inline-block h-3 w-5 rounded-sm border border-gray-300 bg-gray-50"></span>Master</span>
        <span class="flex items-center gap-1.5"><span class="inline-block w-5 border-t-2 border-slate-600"></span>Hand-off</span>
      </div>
    </div>
  </div>
</template>
