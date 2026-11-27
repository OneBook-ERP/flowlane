<script setup>
// Right-hand list of the cycle's named paths. Hovering one highlights its edges.
defineProps({
  variants: { type: Array, default: () => [] },
  active: { type: String, default: null },
  pinned: { type: String, default: null },
})
const emit = defineEmits(['hover', 'pin'])
</script>

<template>
  <div>
    <h2 class="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">
      Paths ({{ variants.length }})
    </h2>
    <ul class="space-y-1">
      <li
        v-for="v in variants"
        :key="v.name"
        role="button"
        tabindex="0"
        :aria-pressed="pinned === v.name"
        class="cursor-pointer rounded-lg border px-3 py-2 text-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-gray-400"
        :class="[
          active === v.name ? (pinned === v.name ? 'border-gray-700 bg-gray-100' : 'border-gray-400 bg-gray-100') : 'border-transparent hover:bg-gray-50',
          v.available ? 'text-gray-800' : 'text-gray-400',
        ]"
        @mouseenter="emit('hover', v)"
        @mouseleave="emit('hover', null)"
        @focus="emit('hover', v)"
        @blur="emit('hover', null)"
        @click="emit('pin', v)"
        @keydown.enter.prevent="emit('pin', v)"
        @keydown.space.prevent="emit('pin', v)"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="font-medium">{{ v.name }}</span>
          <span
            v-if="v.is_default"
            class="rounded bg-gray-200 px-1.5 py-0.5 text-[10px] font-medium text-gray-600"
          >default</span>
        </div>
        <div class="text-xs text-gray-500">
          <template v-if="v.available">{{ v.edge_ids.length }} step{{ v.edge_ids.length === 1 ? '' : 's' }}</template>
          <template v-else>not available on this version</template>
        </div>
      </li>
    </ul>
  </div>
</template>
