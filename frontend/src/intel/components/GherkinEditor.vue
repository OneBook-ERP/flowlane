<script setup>
// Scenario editor with a live check: the server parses the text (gherkin.parse) and returns the canonical form, the
// error and its line, and whether the scenario is negative. The preview shows the keywords highlighted.
import { ref, watch, computed } from 'vue'
import { registerApi } from '@/intel/data/register.js'
import { gherkinLines, latestOnly } from '@/intel/data/acceptance.js'

const props = defineProps({ modelValue: { type: String, default: '' }, readonly: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue', 'checked'])
const check = ref(null)
let timer = null
const latest = latestOnly() // only the latest check is shown: answers can arrive out of order
const lines = computed(() => gherkinLines(props.modelValue))

watch(
  () => props.modelValue,
  (text) => {
    clearTimeout(timer)
    if (!text?.trim()) return (check.value = null)
    timer = setTimeout(async () => {
      try {
        const answer = await latest(registerApi('parse_scenario', { text }))
        if (!answer.current) return
        check.value = answer.value
        emit('checked', answer.value)
      } catch {
        check.value = null
      }
    }, 300)
  },
  { immediate: true },
)
</script>

<template>
  <div class="grid gap-2 md:grid-cols-2">
    <textarea
      v-if="!readonly"
      :value="modelValue"
      rows="7"
      class="w-full rounded border border-gray-300 p-2 font-mono text-xs"
      placeholder="Scenario: …&#10;  Given …&#10;  When …&#10;  Then …"
      aria-label="Scenario"
      @input="emit('update:modelValue', $event.target.value)"
    />
    <div class="rounded border border-gray-100 bg-gray-50 p-2 font-mono text-xs" data-testid="gherkin-preview">
      <div v-for="(l, i) in lines" :key="i" :class="[l.indent ? 'pl-4' : '', check && !check.ok && check.line === i + 1 ? 'bg-red-50' : '']">
        <b v-if="l.keyword" :class="l.keyword === 'Scenario' ? 'text-gray-900' : 'text-sky-700'">{{ l.keyword }}{{ l.keyword === 'Scenario' ? ':' : '' }}</b> {{ l.rest }}
      </div>
      <p v-if="check && !check.ok" class="mt-2 font-sans text-red-700">Line {{ check.line }}: {{ check.error }}</p>
      <p v-else-if="check?.ok" class="mt-2 font-sans text-green-700">Well formed<span v-if="check.negative"> · negative test</span></p>
    </div>
  </div>
</template>
