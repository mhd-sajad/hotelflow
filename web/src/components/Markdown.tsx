/** Renders an agent reply's basic Markdown as React elements (`lib/markdown.ts`); never raw HTML. */
import { Fragment } from 'react'
import { parseMarkdown, type Inline } from '@/lib/markdown'
import { cn } from '@/lib/utils'

function Inlines({ parts }: { parts: Inline[] }) {
  return (
    <>
      {parts.map((p, i) =>
        p.kind === 'strong' ? (
          <strong key={i} className="font-semibold">
            {p.text}
          </strong>
        ) : p.kind === 'em' ? (
          <em key={i}>{p.text}</em>
        ) : p.kind === 'code' ? (
          <code key={i} className="rounded bg-surface px-1 font-mono text-[0.9em]">
            {p.text}
          </code>
        ) : (
          <Fragment key={i}>{p.text}</Fragment>
        ),
      )}
    </>
  )
}

export function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks = parseMarkdown(text)
  return (
    <div className={cn('flex flex-col gap-2 break-words', className)}>
      {blocks.map((b, i) => {
        if (b.kind === 'heading')
          return (
            <p key={i} className="font-semibold">
              <Inlines parts={b.content} />
            </p>
          )
        if (b.kind !== 'p') {
          const List = b.kind
          return (
            <List key={i} className={cn('flex flex-col gap-1 pl-5', b.kind === 'ul' ? 'list-disc' : 'list-decimal')}>
              {b.items.map((item, j) => (
                <li key={j}>
                  <Inlines parts={item} />
                </li>
              ))}
            </List>
          )
        }
        return (
          <p key={i}>
            {b.lines.map((line, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                <Inlines parts={line} />
              </Fragment>
            ))}
          </p>
        )
      })}
    </div>
  )
}
