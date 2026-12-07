import { describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ createResource: vi.fn(), call: vi.fn() }))
const { completenessTiles, filterTests, gherkinLines, latestOnly, resultCounts, resultErrors, traceState } = await import('./acceptance.js')

describe('acceptance helpers', () => {
  it('splits gherkin lines into keyword and text', () => {
    const lines = gherkinLines('Scenario: Capex PO\n  Given a PO over 5,00,000\n  When the buyer submits it\n  Then it waits for approval\n  And nothing posts')
    expect(lines.map((l) => l.keyword)).toEqual(['Scenario', 'Given', 'When', 'Then', 'And'])
    expect(lines[0]).toEqual({ keyword: 'Scenario', rest: 'Capex PO', indent: false })
    expect(lines[1].rest).toBe('a PO over 5,00,000')
    expect(gherkinLines('free text')[0].keyword).toBe('')
  })

  it('filters tests by kind, status and text; hides retired ones', () => {
    const tests = [
      { test_id: 'A-T001a', kind: 'Gap', status: 'Ready', title: 'Capex', scenario: '' },
      { test_id: 'A-T001b', kind: 'Gap', status: 'Ready', negative: 1, title: 'Capex blocked', scenario: '' },
      { test_id: 'A-STD-01', kind: 'Standard', status: 'Draft', title: 'Standard path', scenario: 'Given a material request' },
      { test_id: 'A-T002a', kind: 'Requirement', status: 'Retired', title: 'Old', scenario: '' },
    ]
    expect(filterTests(tests).length).toBe(3)
    expect(filterTests(tests, { kind: 'Negative' }).map((t) => t.test_id)).toEqual(['A-T001b'])
    expect(filterTests(tests, { status: 'Retired' }).map((t) => t.test_id)).toEqual(['A-T002a'])
    expect(filterTests(tests, { q: 'material' }).map((t) => t.test_id)).toEqual(['A-STD-01'])
  })

  it('counts results and checks defect fields', () => {
    expect(resultCounts([{ result: 'Pass' }, { result: 'Fail' }, { result: null }, { result: 'Pass' }])).toEqual({ Pass: 2, Fail: 1, Blocked: 0, 'Not run': 1 })
    expect(resultErrors({ result: 'Fail' })).toEqual(['Defect reference is required', 'Severity is required'])
    expect(resultErrors({ result: 'Blocked', defect_ref: 'DEF-1', defect_severity: 'P3' })).toEqual([])
    expect(resultErrors({ result: 'Pass' })).toEqual([])
  })

  it('shows undocumented customisations grey, never red', () => {
    const tiles = completenessTiles({ counts: { MUST_WITHOUT_TEST: 0, GAP_WITHOUT_ARTEFACT: 2, UNDOCUMENTED_CUSTOMISATION: 3 }, labels: { UNDOCUMENTED_CUSTOMISATION: 'Undocumented' } })
    expect(tiles.map((t) => t.tone)).toEqual(['green', 'red', 'grey'])
    expect(tiles[2].label).toBe('Undocumented')
    expect(completenessTiles(null)).toEqual([])
  })

  it('keeps only the latest of overlapping requests', async () => {
    const latest = latestOnly()
    let slow
    const first = latest(new Promise((resolve) => (slow = resolve)))
    const second = latest(Promise.resolve('run B'))
    slow('run A')
    expect(await second).toEqual({ current: true, value: 'run B' })
    expect(await first).toEqual({ current: false })
    const failedEarly = latest(Promise.reject(new Error('old')))
    await latest(Promise.resolve('new'))
    expect(await failedEarly).toEqual({ current: false })
  })

  it('classifies trace rows', () => {
    expect(traceState({ note: 'Standard, no requirement', test_ids: [] })).toBe('standard')
    expect(traceState({ gap_id: 'G1', fix_type: 'C3', artefacts: [], test_ids: ['T1'] })).toBe('gap')
    expect(traceState({ gap_id: 'G1', fix_type: 'S1', artefacts: [], test_ids: ['T1'], latest_result: { result: 'Pass' } })).toBe('complete')
    expect(traceState({ req_id: 'R1', moscow: 'Must', test_ids: [] })).toBe('gap')
    expect(traceState({ req_id: 'R1', test_ids: ['T1'], latest_result: { result: 'Fail' } })).toBe('failing')
    expect(traceState({ req_id: 'R1', moscow: 'Could', test_ids: ['T1'] })).toBe('partial')
  })
})
