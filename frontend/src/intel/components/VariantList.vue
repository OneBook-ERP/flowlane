<script setup>
// Right-hand list of the cycle's named paths. Hovering one highlights its edges.
defineProps({ variants: { type: Array, default: () => [] }, active: { type: String, default: null } })
const emit = defineEmits(['hover'])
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
        class="cursor-default rounded-lg border px-3 py-2 text-sm transition-colors"
        :class="[
          active === v.name ? 'border-gray-400 bg-gray-100' : 'border-transparent hover:bg-gray-50',
          v.available ? 'text-gray-800' : 'text-gray-400',
        ]"
        @mouseenter="emit('hover', v)"
        @mouseleave="emit('hover', null)"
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
