<script setup>
// Swimlane SVG for one cycle graph. Layout is computed once from the full
// graph; filters and variant hover only change visibility/styling, so boxes
// never jump. SVG order: lanes, edges, nodes, labels (edges sit beneath nodes).
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { layoutCycle } from './layoutCycle.js'
import { edgeStyle, mergeSources } from './edgeStyle.js'
import { nodeLabel } from './nodeLabel.js'

const props = defineProps({
  graph: { type: Object, required: true },
  filters: { type: Object, required: true },
  highlightedVariant: { type: Object, default: null },
  selectedId: { type: String, default: null },
  // Optional overrides (the designer): (edge) => style, (node info) => style.
  edgeStyleFn: { type: Function, default: null },
  nodeStyleFn: { type: Function, default: null },
  flagFn: { type: Function, default: null }, // replaces the customisation-marker test
  selectableEdges: { type: Boolean, default: false }, // governance: clicking an edge emits select-edge
})
const emit = defineEmits(['select', 'select-edge'])

const LABEL_W = 96
const TINTS = [
  { band: '#f8fafc', fill: '#eff6ff', stroke: '#93c5fd' },
  { band: '#ffffff', fill: '#f0fdf4', stroke: '#86efac' },
  { band: '#f8fafc', fill: '#fffbeb', stroke: '#fcd34d' },
  { band: '#ffffff', fill: '#fdf2f8', stroke: '#f9a8d4' },
  { band: '#f8fafc', fill: '#f5f3ff', stroke: '#c4b5fd' },
]
const GENERIC_BADGE = { icon: '•', title: 'loop', color: '#6b46c1', fill: '#f5f3ff' }
const badgeFor = (loop) => BADGES[loop] || GENERIC_BADGE
const BADGES = {
  rework: { icon: '↻', title: 'can be cancelled & amended', color: '#6b46c1', fill: '#f5f3ff' },
  return: { icon: '⤺', title: 'returns allowed', color: '#0f766e', fill: '#f0fdfa' },
}

const layout = ref(null)
const box = ref(null)
const boxWidth = ref(0)
const boxHeight = ref(0)
const startHover = ref(false)
let observer
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    boxWidth.value = entry.contentRect.width
    boxHeight.value = entry.contentRect.height
  })
  if (box.value) observer.observe(box.value)
})
onBeforeUnmount(() => observer?.disconnect())
// Fit the whole diagram into the canvas (true ratio, floor 0.4); the zoom
// buttons override this with an explicit scale.
const zoom = ref(null)
const totalW = computed(() => (layout.value ? layout.value.width + LABEL_W + 40 : 1))
const totalH = computed(() => (layout.value ? layout.value.height + 8 : 1))
const fit = computed(() => {
  if (!layout.value || !boxWidth.value || !boxHeight.value) return 1
  return Math.min(1, Math.max(0.4, Math.min(boxWidth.value / totalW.value, boxHeight.value / totalH.value)))
})
const overflowing = computed(() => totalW.value * scale.value > boxWidth.value + 1 || totalH.value * scale.value > boxHeight.value + 1)
const scale = computed(() => zoom.value ?? fit.value)
const zoomBy = (f) => (zoom.value = Math.min(1.5, Math.max(0.4, scale.value * f)))
watch(
  () => props.graph,
  async (graph) => {
    layout.value = await layoutCycle(graph)
  },
  { immediate: true }
)

const nodeById = computed(() => Object.fromEntries(props.graph.nodes.map((n) => [n.id, n])))
const laneIndex = computed(() => Object.fromEntries((layout.value?.lanes || []).map((l, i) => [l.name, i])))
const tint = (lane) => TINTS[(laneIndex.value[lane] ?? 0) % TINTS.length]
const edgeById = computed(() => Object.fromEntries(props.graph.edges.map((e) => [e.id, e])))

const edges = computed(() =>
  (layout.value?.edges || []).map((e) => {
    const source = (e.ids || [e.id]).map((id) => edgeById.value[id]).filter(Boolean)
    const merged = mergeSources(source)
    const plain = source.filter((s) => s.kind !== 'Code')
    const full = { ...merged, ...e, kind: merged.kind, blocked: plain.length > 0 && plain.every((s) => s.blocked), gate: source.find((s) => s.gate)?.gate || null }
    const base = edgeStyle(full, { highlightedVariant: props.highlightedVariant, filters: props.filters, activeStart: startHover.value })
    const style = props.edgeStyleFn ? { ...base, ...props.edgeStyleFn(full, source) } : base
    return {
      ...e,
      from: full.from,
      to: full.to,
      style,
      partial: source.some((s) => s.partial_allowed),
      title: `${nodeLabel(full.from)} → ${nodeLabel(full.to)}${e.count > 1 ? ` (${e.count} routes)` : ''}${full.gate ? ` · gate: ${full.gate.plain_label}` : ''}${codeTitle(source)}`,
    }
  }).filter((e) => e.style.visible)
)
const codeTitle = (source) =>
  source
    .filter((s) => s.kind === 'Code')
    .map((s) => `\ninferred from code${s.app ? ` (${s.app})` : ''}: ${s.inferred_via || ''} ${s.source || ''}`)
    .join('')
const colors = computed(() => [...new Set(edges.value.map((e) => e.style.stroke))])
const markerId = (c) => `arrow-${c.slice(1)}`

function flagged(node) {
  if (props.flagFn) return props.flagFn(info(node))
  const m = nodeById.value[node.id]?.markers
  if (!m) return false
  return m.custom_fields + m.property_setters + m.server_scripts + m.client_scripts + m.print_formats + (m.doc_events?.length || 0) > 0
}
const info = (node) => nodeById.value[node.id] || {}
const nodeLook = (node) => (props.nodeStyleFn ? props.nodeStyleFn(info(node)) : {})
// status steps (E3): a terminal status keeps its outcome colour under any lane tint
const STATUS_STROKE = { Won: '#16a34a', Lost: '#dc2626' }
const statusStroke = (node) => STATUS_STROKE[info(node).status?.type]
const splitLabel = (node) => {
  const [main, sub] = (info(node).label || node.id).split(' · ')
  return { main, sub }
}
const trunc = (s, n = 22) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)
</script>

<template>
  <div class="relative h-full">
  <div ref="box" class="h-full overflow-auto">
    <template v-if="layout">
      <svg
      :width="(layout.width + LABEL_W + 40) * scale"
      :height="(layout.height + 8) * scale"
      :viewBox="`0 0 ${layout.width + LABEL_W + 40} ${layout.height + 8}`"
      class="block font-sans"
      @click="emit('select', null)"
    >
      <defs>
        <marker
          v-for="c in colors"
          :id="markerId(c)"
          :key="c"
          viewBox="0 0 10 10"
          refX="9"
          refY="5"
          markerUnits="userSpaceOnUse"
          markerWidth="10"
          markerHeight="10"
          orient="auto-start-reverse"
        >
          <path d="M0,1 L10,5 L0,9 z" :fill="c" />
        </marker>
      </defs>

      <g v-for="(lane, i) in layout.lanes" :key="lane.name">
        <rect x="0" :y="lane.y" :width="layout.width + LABEL_W + 40" :height="lane.height" :fill="TINTS[i % TINTS.length].band" />
        <line x1="0" :y1="lane.y" :x2="layout.width + LABEL_W + 40" :y2="lane.y" stroke="#e5e7eb" />
        <text x="14" :y="lane.y + lane.height / 2" dominant-baseline="middle" font-size="12" font-weight="600" fill="#6b7280">{{ lane.name }}</text>
      </g>

      <g :transform="`translate(${LABEL_W},0)`">
        <g fill="none">
          <g v-for="e in edges" :key="e.ids.join()" :opacity="e.style.opacity">
            <path
              :d="e.path"
              :stroke="e.style.stroke"
              :stroke-width="e.style.width"
              :stroke-dasharray="e.style.dash || undefined"
              :marker-end="`url(#${markerId(e.style.stroke)})`"
            >
              <title>{{ e.title }}</title>
            </path>
            <path
              v-if="selectableEdges"
              :d="e.path"
              stroke="transparent"
              stroke-width="14"
              class="cursor-pointer"
              style="pointer-events: stroke"
              @click.stop="emit('select-edge', { from: e.from, to: e.to })"
            >
              <title>{{ e.title }}</title>
            </path>
          </g>
        </g>

        <g>
          <g
            v-for="n in layout.nodes"
            :key="n.id"
            class="cursor-pointer"
            @click.stop="emit('select', n.id)"
            @mouseenter="n.shape === 'start' && (startHover = true)"
            @mouseleave="n.shape === 'start' && (startHover = false)"
          >
            <circle
              v-if="n.shape === 'start'"
              :cx="n.x + n.w / 2"
              :cy="n.y + n.h / 2"
              :r="n.w / 2"
              fill="#111827"
            />
            <text v-if="n.shape === 'start'" :x="n.x + n.w / 2" :y="n.y + n.h / 2" text-anchor="middle" dominant-baseline="middle" font-size="10" font-weight="600" fill="#fff">Start</text>
            <template v-else>
              <rect
                :x="n.x"
                :y="n.y"
                :width="n.w"
                :height="n.h"
                rx="8"
                :fill="nodeLook(n).fill || tint(n.lane).fill"
                :stroke="selectedId === n.id ? '#111827' : nodeLook(n).stroke || statusStroke(n) || tint(n.lane).stroke"
                :stroke-width="selectedId === n.id ? 2.5 : nodeLook(n).width || 1.25"
                :stroke-dasharray="nodeLook(n).dash || (info(n).missing ? '4 3' : undefined)"
                :opacity="nodeLook(n).opacity ?? 1"
              />
              <text v-if="splitLabel(n).sub" :x="n.x + 12" :y="n.y + n.h / 2 - 9" dominant-baseline="middle" font-size="11" font-weight="500" fill="#6b7280" :opacity="nodeLook(n).opacity ?? 1">
                {{ splitLabel(n).main }}
                <title>{{ info(n).label || n.id }}</title>
              </text>
              <text v-if="splitLabel(n).sub" :x="n.x + 12" :y="n.y + n.h / 2 + 8" dominant-baseline="middle" font-size="11" font-weight="700" fill="#4338ca" :opacity="nodeLook(n).opacity ?? 1">
                {{ splitLabel(n).sub }}
                <title>{{ info(n).label || n.id }}</title>
              </text>
              <text v-else :x="n.x + 12" :y="n.y + n.h / 2" dominant-baseline="middle" font-size="12.5" font-weight="500" fill="#1f2937" :opacity="nodeLook(n).opacity ?? 1">
                {{ trunc(info(n).label || n.id) }}
                <title>{{ info(n).label || n.id }}</title>
              </text>
              <text v-if="filters.custom && flagged(n)" :x="n.x + n.w - 12" :y="n.y + 14" text-anchor="middle" font-size="12" fill="#b45309">
                ⚑<title>Has customisations</title>
              </text>
              <g v-if="info(n).gap_count" :transform="`translate(${n.x + n.w - 4},${n.y - 4})`">
                <circle r="10" fill="#b45309" stroke="#fff" stroke-width="2" />
                <text text-anchor="middle" dominant-baseline="central" font-size="11" font-weight="700" fill="#fff">{{ info(n).gap_count }}</text>
                <title>{{ info(n).gap_count }} open gap{{ info(n).gap_count === 1 ? '' : 's' }}</title>
              </g>
              <g v-if="info(n).workflow" :transform="`translate(${n.x + n.w - 14},${n.y + n.h - 13})`">
                <path d="M0,-6 L6,0 L0,6 L-6,0 z" fill="#6b46c1" />
                <title>Workflow: {{ info(n).workflow.name }}</title>
              </g>
              <g v-if="filters.loops">
                <g
                  v-for="(b, i) in n.badges"
                  :key="b.loop"
                  :transform="`translate(${n.x + 8 + i * 30},${n.y - 8})`"
                >
                  <rect width="26" height="16" rx="8" :fill="badgeFor(b.loop).fill" :stroke="badgeFor(b.loop).color" />
                  <text x="13" y="8.5" text-anchor="middle" dominant-baseline="middle" font-size="11" :fill="badgeFor(b.loop).color">{{ badgeFor(b.loop).icon }}</text>
                  <title>{{ badgeFor(b.loop).title }}</title>
                </g>
              </g>
            </template>
          </g>
        </g>

        <g>
          <template v-for="e in edges" :key="`l-${e.ids.join()}`">
            <g v-if="e.style.label" :transform="`translate(${e.labelX},${e.labelY - 22})`">
              <rect :x="-e.style.label.length * 3.4 - 8" y="-9" :width="e.style.label.length * 6.8 + 16" height="18" rx="9" fill="#fff" :stroke="e.style.stroke" />
              <text x="0" y="0.5" text-anchor="middle" dominant-baseline="middle" font-size="10.5" font-weight="600" :fill="e.style.stroke">{{ e.style.label }}</text>
            </g>
            <g v-if="e.partial && e.style.width > 1.5" :opacity="e.style.opacity" :transform="`translate(${e.labelX},${e.labelY})`">
              <rect x="-18" y="-8" width="36" height="14" rx="7" fill="#fff" stroke="#9ca3af" />
              <text x="0" y="0" text-anchor="middle" dominant-baseline="middle" font-size="9" fill="#4b5563">partial</text>
            </g>
          </template>
        </g>
      </g>
    </svg>
    </template>
    <div v-else class="p-8 text-sm text-gray-500">Laying out…</div>
  </div>
  <div v-if="overflowing" class="pointer-events-none absolute bottom-4 right-4 rounded-full bg-gray-900/80 px-3 py-1 text-xs text-white">scroll for more</div>
  <div class="absolute bottom-4 left-4 flex overflow-hidden rounded-lg border border-gray-300 bg-white text-sm shadow-sm">
    <button class="px-2.5 py-1 hover:bg-gray-50" aria-label="Zoom out" @click="zoomBy(0.85)">−</button>
    <button class="border-x border-gray-300 px-2.5 py-1 text-xs hover:bg-gray-50" @click="zoom = null">Fit</button>
    <button class="px-2.5 py-1 hover:bg-gray-50" aria-label="Zoom in" @click="zoomBy(1.18)">+</button>
  </div>
</div>
</template>
