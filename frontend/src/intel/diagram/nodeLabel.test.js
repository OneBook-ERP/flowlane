import { describe, expect, it } from 'vitest'
import { nodeDoctype, nodeLabel, splitNode } from './nodeLabel.js'

describe('nodeLabel', () => {
  it('labels sub-typed nodes with a spaced middle dot', () => {
    expect(nodeLabel('Stock Entry·Manufacture')).toBe('Stock Entry · Manufacture')
    expect(splitNode('Stock Entry·Manufacture')).toEqual(['Stock Entry', 'Manufacture'])
    expect(nodeDoctype('Stock Entry·Manufacture')).toBe('Stock Entry')
  })
  it('keeps plain DocTypes and names the start node', () => {
    expect(nodeLabel('Purchase Order')).toBe('Purchase Order')
    expect(splitNode('Purchase Order')).toEqual(['Purchase Order', null])
    expect(nodeLabel('__new__')).toBe('New')
  })
})
