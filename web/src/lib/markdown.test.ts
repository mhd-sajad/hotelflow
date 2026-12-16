import { describe, expect, it } from 'vitest'
import { parseInline, parseMarkdown } from './markdown'

describe('agent reply Markdown (Day 6 QA)', () => {
  it('turns **bold**, *italic* and `code` into parts, keeps other text', () => {
    expect(parseInline('Breakfast is **₹450** per guest, *every* day at `Morning Table`.')).toEqual([
      { kind: 'text', text: 'Breakfast is ' },
      { kind: 'strong', text: '₹450' },
      { kind: 'text', text: ' per guest, ' },
      { kind: 'em', text: 'every' },
      { kind: 'text', text: ' day at ' },
      { kind: 'code', text: 'Morning Table' },
      { kind: 'text', text: '.' },
    ])
  })
  it('keeps only the text of links and never makes HTML', () => {
    expect(parseInline('See [our policy](https://example.test/p) <b>now</b>')).toEqual([
      { kind: 'text', text: 'See our policy <b>now</b>' },
    ])
  })
  it('leaves lone asterisks, prices and snake_case alone', () => {
    expect(parseInline('2 * 3 = 6, check_in_date and 5*')).toEqual([{ kind: 'text', text: '2 * 3 = 6, check_in_date and 5*' }])
  })
  it('groups lists, headings and paragraphs', () => {
    const blocks = parseMarkdown('### Today\nOccupancy:\n- **12** booked\n- 3 free\n\n1. Call guest\n2. Resolve')
    expect(blocks.map((b) => b.kind)).toEqual(['heading', 'p', 'ul', 'ol'])
    const ul = blocks[2]
    expect(ul.kind === 'ul' && ul.items.length).toBe(2)
  })
  it('keeps single line breaks inside a paragraph', () => {
    const [p] = parseMarkdown('Line one\nLine two')
    expect(p.kind === 'p' && p.lines.length).toBe(2)
  })
})
