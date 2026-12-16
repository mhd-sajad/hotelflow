/**
 * Tiny, safe Markdown subset for agent replies (Day 6 QA, owner 16 Dec): the models sometimes
 * answer with `**bold**`, lists or headings, which showed up raw. Parsed into plain data and
 * rendered as React elements by `components/Markdown.tsx`: no HTML is ever injected, so a reply
 * (or a document quoted in it) can't add markup or scripts. Links keep only their text.
 *
 * Supported: paragraphs and line breaks, `- ` / `* ` / `• ` bullets, `1. ` numbered lists,
 * `#`–`######` headings (shown as a bold line), `**bold**` / `__bold__`, `*italic*`, `` `code` ``,
 * `[text](url)` → text. Anything else stays as written.
 */

export type Inline = { kind: 'text' | 'strong' | 'em' | 'code'; text: string }
export type Block =
  | { kind: 'p'; lines: Inline[][] }
  | { kind: 'heading'; content: Inline[] }
  | { kind: 'ul' | 'ol'; items: Inline[][] }

const INLINE = /(\*\*([^*\n]+?)\*\*|__([^_\n]+?)__|`([^`\n]+?)`|\[([^\]\n]+)\]\([^)\s]+\)|(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*]))/g

export function parseInline(text: string): Inline[] {
  const out: Inline[] = []
  let last = 0
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) out.push({ kind: 'text', text: text.slice(last, m.index) })
    if (m[2] ?? m[3]) out.push({ kind: 'strong', text: (m[2] ?? m[3])! })
    else if (m[4]) out.push({ kind: 'code', text: m[4] })
    else if (m[5]) out.push({ kind: 'text', text: m[5] })
    else if (m[6]) out.push({ kind: 'em', text: m[6] })
    last = m.index + m[0].length
  }
  if (last < text.length) out.push({ kind: 'text', text: text.slice(last) })
  // merge neighbouring text pieces (a link's text next to plain text)
  return out.reduce<Inline[]>((acc, x) => {
    const prev = acc[acc.length - 1]
    if (prev && prev.kind === 'text' && x.kind === 'text') prev.text += x.text
    else acc.push({ ...x })
    return acc
  }, [])
}

const BULLET = /^\s*[-*•]\s+(.*)$/
const NUMBERED = /^\s*\d{1,3}[.)]\s+(.*)$/
const HEADING = /^\s*#{1,6}\s+(.*?)\s*#*\s*$/

export function parseMarkdown(text: string): Block[] {
  const blocks: Block[] = []
  let para: string[] = []
  const flush = () => {
    if (para.length) blocks.push({ kind: 'p', lines: para.map(parseInline) })
    para = []
  }
  for (const raw of text.replace(/\r\n?/g, '\n').split('\n')) {
    const line = raw.trimEnd()
    const bullet = BULLET.exec(line)
    const numbered = bullet ? null : NUMBERED.exec(line)
    const heading = bullet || numbered ? null : HEADING.exec(line)
    if (bullet || numbered) {
      flush()
      const kind = bullet ? 'ul' : 'ol'
      const item = parseInline((bullet ?? numbered)![1])
      const prev = blocks[blocks.length - 1]
      if (prev && prev.kind === kind) prev.items.push(item)
      else blocks.push({ kind, items: [item] })
    } else if (heading) {
      flush()
      blocks.push({ kind: 'heading', content: parseInline(heading[1]) })
    } else if (line.trim() === '') {
      flush()
    } else {
      para.push(line)
    }
  }
  flush()
  return blocks
}
