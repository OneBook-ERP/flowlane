import { describe, it, expect } from 'vitest'
import { packStatusFor } from './packStatus.js'

describe('packStatusFor', () => {
  it('is Draft without live packs', () => {
    expect(packStatusFor([{ process_map: 'm', status: 'Withdrawn', version: '1.0' }], 'm').label).toBe('Draft')
  })
  it('prefers In Review over Signed', () => {
    const packs = [
      { name: 'a', process_map: 'm', status: 'Signed', version: '1.0' },
      { name: 'b', process_map: 'm', status: 'In Review', version: '1.1' },
    ]
    expect(packStatusFor(packs, 'm')).toEqual({ label: 'In Review v1.1', tone: 'amber', pack: 'b' })
  })
})
