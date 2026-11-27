import { describe, it, expect } from 'vitest'
import { designStyle, strongestState } from './designStyle.js'

describe('designStyle', () => {
  it('fades Standard items to 0.35 when only differences are shown', () => {
    expect(designStyle({ intel_state: 'Standard' }, { differencesOnly: true })).toMatchObject({ stroke: '#94a3b8', opacity: 0.35 })
  })
  it('shows Standard items fully when differences-only is off', () => {
    expect(designStyle({ intel_state: 'Standard' }, { differencesOnly: false })).toMatchObject({ stroke: '#94a3b8', opacity: 1 })
  })
  it('draws Deviation thick orange, always fully opaque', () => {
    expect(designStyle({ intel_state: 'Deviation' }, { differencesOnly: true })).toMatchObject({ stroke: '#c2410c', width: 2.5, opacity: 1 })
  })
  it('draws Configured blue', () => {
    expect(designStyle({ intel_state: 'Configured' }, { differencesOnly: true })).toMatchObject({ stroke: '#2457a6', opacity: 1 })
  })
  it('draws Gap nodes with an amber 2px border', () => {
    expect(designStyle({ intel_state: 'Gap', gap_count: 2 }, { differencesOnly: true })).toMatchObject({ stroke: '#b45309', width: 2, opacity: 1 })
  })
  it('dashes Manual items grey', () => {
    expect(designStyle({ intel_state: 'Manual' }, { differencesOnly: true })).toMatchObject({ stroke: '#6b6b6b', dash: '6 4', opacity: 1 })
  })
  it('treats an unknown state as Standard', () => {
    expect(designStyle({}, { differencesOnly: true }).opacity).toBe(0.35)
  })
  it('picks the most significant state of merged edges', () => {
    expect(strongestState(['Standard', 'Deviation', 'Manual'])).toBe('Deviation')
    expect(strongestState(['Standard'])).toBe('Standard')
  })
})
