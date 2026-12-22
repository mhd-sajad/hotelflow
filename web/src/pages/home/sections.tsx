/**
 * The "how it is built" half of the homepage. Each section opens with one plain sentence for hotel
 * owners (`lead`), then gives the technical detail. Text: `content/home.ts`. Scroll reveal only on
 * the step rail and the diagram.
 */
import { Fragment, type ReactNode } from 'react'
import {
  AGENTS,
  ARCHITECTURE,
  CONFIRM,
  DEPLOYMENT,
  DOCUMENTS,
  EVALS,
  HOW,
  SAFETY,
  STACK,
  type SectionId,
} from '@/content/home'
import { cn } from '@/lib/utils'
import { ArchitectureDiagram } from './ArchitectureDiagram'
import { clearDelay, reveal, useReveal } from './reveal'

const LINK = 'font-medium text-accent-ink underline underline-offset-4 hover:decoration-2'

export function BuildSections() {
  return (
    <>
      <HowItWorks />
      <Architecture />
      <Agents />
      <ConfirmGate />
      <Documents />
      <Safety />
      <Evals />
      <Deployment />
      <Stack />
    </>
  )
}

/* ---------------------------------------------------------------- shared pieces */

function Section({ id, title, lead, children }: { id: SectionId; title: string; lead: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="mt-16 scroll-mt-20 border-t border-line pt-12 lg:mt-20 lg:pt-16">
      <h2 id={`${id}-title`} className="text-3xl font-semibold sm:text-4xl">
        {title}
      </h2>
      <p className="mt-3 max-w-2xl text-lg text-pretty">{lead}</p>
      <div className="mt-8 lg:mt-10">{children}</div>
    </section>
  )
}

/** Text from the content file: `backticks` become code. */
function Rich({ children }: { children: string }) {
  return children.split('`').map((part, i) =>
    i % 2 ? (
      <code key={i} className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[0.86em] text-ink [overflow-wrap:anywhere]">
        {part}
      </code>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  )
}

/** Scrolls sideways inside its own box; focusable so a keyboard can scroll it. */
function Code({ label, children }: { label: string; children: string }) {
  return (
    <pre
      role="region"
      aria-label={label}
      tabIndex={0}
      className="overflow-x-auto rounded-xl border border-line bg-surface-2 p-4 font-mono text-[0.8125rem] leading-relaxed"
    >
      <code>{children}</code>
    </pre>
  )
}

/** Short facts side by side: a rule on top of each, no boxes. */
function Notes({ items, className }: { items: { title: string; text: string }[]; className?: string }) {
  return (
    <dl className={cn('grid gap-x-10 gap-y-6', className)}>
      {items.map((n) => (
        <div key={n.title} className="border-t border-line-strong pt-3">
          <dt className="font-semibold">{n.title}</dt>
          <dd className="mt-1 text-muted text-pretty">
            <Rich>{n.text}</Rich>
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** Numbered steps joined by a vertical line (real sequences only). */
function Steps({ items }: { items: { title: string; text: string }[] }) {
  return (
    <ol>
      {items.map((s, i) => (
        <li key={s.title} className="relative flex gap-4 pb-6 last:pb-0 not-last:before:absolute not-last:before:top-8 not-last:before:bottom-0 not-last:before:left-4 not-last:before:w-px not-last:before:bg-line-strong">
          <StepNumber n={i + 1} />
          <div className="min-w-0 pt-0.5">
            <h3 className="text-lg leading-snug font-semibold">{s.title}</h3>
            <p className="mt-1 text-muted text-pretty">
              <Rich>{s.text}</Rich>
            </p>
          </div>
        </li>
      ))}
    </ol>
  )
}

function StepNumber({ n }: { n: number }) {
  return (
    <span aria-hidden="true" className="num inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-primary font-display font-semibold text-on-primary">
      {n}
    </span>
  )
}

/* ---------------------------------------------------------------- sections, in page order */

/** Five key tags hanging from the reception's brass rail (a plain list on phones). */
function HowItWorks() {
  const { ref, waiting, delayFor } = useReveal<HTMLOListElement>()
  return (
    <Section id="how-it-works" title={HOW.title} lead={HOW.lead}>
      <ol ref={ref} className="grid gap-4 lg:grid-cols-5 lg:gap-3 lg:border-t-4 lg:border-brass">
        {HOW.steps.map((s, i) => (
          <li
            key={s.title}
            className={cn(
              'relative flex flex-col rounded-xl border border-line bg-surface p-4 shadow-card lg:mt-6',
              'lg:before:absolute lg:before:-top-6 lg:before:left-8 lg:before:h-6 lg:before:w-0.5 lg:before:bg-brass',
              reveal(waiting),
            )}
            style={delayFor(i)}
            onTransitionEnd={clearDelay}
          >
            <div className="flex items-center gap-3 lg:block">
              <StepNumber n={i + 1} />
              <h3 className="text-lg leading-snug font-semibold lg:mt-3">{s.title}</h3>
            </div>
            <p className="mt-2 text-pretty">{s.text}</p>
            <p className="mt-3 border-t border-dashed border-line-strong pt-3 text-sm text-muted text-pretty">
              <Rich>{s.tech}</Rich>
            </p>
          </li>
        ))}
      </ol>
    </Section>
  )
}

function Architecture() {
  const { ref, waiting } = useReveal<HTMLElement>()
  return (
    <Section id="architecture" title={ARCHITECTURE.title} lead={ARCHITECTURE.lead}>
      <figure ref={ref} className={reveal(waiting)}>
        <ArchitectureDiagram describedBy="architecture-text" />
        <figcaption className="mt-5">
          <details>
            <summary className={cn('w-fit cursor-pointer rounded', LINK)}>{ARCHITECTURE.textTitle}</summary>
            <ul className="mt-3 flex max-w-3xl list-disc flex-col gap-1.5 pl-5 text-muted">
              {ARCHITECTURE.text.map((t) => (
                <li key={t}>{t}</li>
              ))}
            </ul>
          </details>
          {/* The picture's description must exist even while the list above is closed. */}
          <p id="architecture-text" className="sr-only">
            {ARCHITECTURE.text.join(' ')}
          </p>
        </figcaption>
      </figure>
      <Notes items={ARCHITECTURE.notes} className="mt-10 md:grid-cols-3" />
    </Section>
  )
}

function Agents() {
  return (
    <Section id="agents" title={AGENTS.title} lead={AGENTS.lead}>
      <ul className="divide-y divide-line rounded-xl border border-line bg-surface shadow-card">
        {AGENTS.list.map((a) => (
          <li key={a.name} className="grid gap-4 p-5 md:grid-cols-[11rem_1fr_1fr] md:gap-8 lg:p-7">
            <div>
              <h3 className="text-2xl leading-tight font-semibold">{a.name}</h3>
              <p className="mt-1 text-accent-ink">{a.pattern}</p>
            </div>
            <div>
              <h4 className="text-sm font-semibold">{AGENTS.what}</h4>
              <p className="mt-1 text-muted text-pretty">
                <Rich>{a.what}</Rich>
              </p>
            </div>
            <div>
              <h4 className="text-sm font-semibold">{AGENTS.why}</h4>
              <p className="mt-1 text-muted text-pretty">
                <Rich>{a.why}</Rich>
              </p>
            </div>
            {'path' in a && a.path && (
              <ol aria-label={a.pathLabel} className="flex flex-wrap gap-x-1.5 gap-y-2 font-mono text-[0.8125rem] md:col-span-3">
                {a.path.map((p, i) => (
                  <li key={p} className="flex items-center gap-1.5">
                    <span className={cn('rounded-md border px-2 py-1', p === 'confirm_gate' ? 'border-primary bg-primary text-on-primary' : 'border-line-strong')}>
                      {p}
                    </span>
                    {i < a.path.length - 1 && (
                      <span aria-hidden="true" className="text-muted">
                        →
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </li>
        ))}
      </ul>
      <p className="mt-5 max-w-3xl text-muted text-pretty">{AGENTS.manager}</p>
    </Section>
  )
}

function ConfirmGate() {
  return (
    <Section id="confirm-gate" title={CONFIRM.title} lead={CONFIRM.lead}>
      <div className="grid gap-8 lg:grid-cols-2 lg:gap-14">
        <Steps items={CONFIRM.steps} />
        <figure className="min-w-0">
          <Code label={CONFIRM.code.label}>{CONFIRM.code.text}</Code>
          <figcaption className="mt-2 text-sm text-muted">
            {CONFIRM.code.label}:{' '}
            {CONFIRM.code.links.map((l, i) => (
              <Fragment key={l.href}>
                {i > 0 && ' and '}
                <a href={l.href} target="_blank" rel="noreferrer" className={LINK}>
                  {l.label}
                </a>
              </Fragment>
            ))}
          </figcaption>
        </figure>
      </div>
      <h3 className="mt-12 text-2xl font-semibold">{CONFIRM.casesTitle}</h3>
      <dl className="mt-4 divide-y divide-line border-y border-line">
        {CONFIRM.cases.map((c) => (
          <div key={c.when} className="grid gap-1 py-4 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:gap-8">
            <dt className="font-semibold">{c.when}</dt>
            <dd className="text-muted text-pretty">
              <Rich>{c.then}</Rich>
            </dd>
          </div>
        ))}
      </dl>
    </Section>
  )
}

function Documents() {
  const ex = DOCUMENTS.example
  return (
    <Section id="documents" title={DOCUMENTS.title} lead={DOCUMENTS.lead}>
      <div className="grid gap-10 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] lg:gap-14">
        <Steps items={DOCUMENTS.steps} />
        <div>
          <figure className="rounded-2xl border border-line bg-surface p-5 shadow-card">
            <figcaption className="text-sm text-muted">{ex.label}</figcaption>
            <p className="mt-4 ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-on-primary">{ex.question}</p>
            <div className="mt-3 w-fit max-w-[90%] rounded-2xl rounded-bl-md bg-surface-2 px-4 py-2.5">
              <p>{ex.answer}</p>
              <p className="mt-2 font-semibold text-accent-ink">{ex.source}</p>
            </div>
            <p className="mt-3 text-sm text-muted">{ex.note}</p>
          </figure>
          <p className="mt-6 text-muted text-pretty">{DOCUMENTS.gaps}</p>
        </div>
      </div>
    </Section>
  )
}

function Safety() {
  return (
    <Section id="safety" title={SAFETY.title} lead={SAFETY.lead}>
      <div className="flex flex-col gap-10">
        {SAFETY.items.map((s) => (
          <div key={s.title} className="grid gap-3 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:gap-8">
            <h3 className="text-2xl leading-tight font-semibold text-balance">{s.title}</h3>
            <div className="flex min-w-0 flex-col gap-3 text-muted">
              {s.text.map((t) => (
                <p key={t} className="text-pretty">
                  {t}
                </p>
              ))}
              {s.code && (
                <div className="text-ink">
                  <Code label={s.codeLabel}>{s.code}</Code>
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </Section>
  )
}

function Evals() {
  return (
    <Section id="evals" title={EVALS.title} lead={EVALS.lead}>
      <div className="overflow-hidden rounded-xl border border-line bg-surface shadow-card">
        <table className="w-full text-left">
          <caption className="border-b border-line px-4 py-3 text-left text-sm text-muted sm:px-6">{EVALS.tableCaption}</caption>
          <thead className="text-sm">
            <tr>
              {EVALS.columns.map((c, i) => (
                <th key={c} scope="col" className={cn('px-3 py-2.5 font-semibold first:pl-4 last:pr-4 sm:first:pl-6 sm:last:pr-6', i > 0 && 'text-right')}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          {EVALS.groups.map((g) => (
            <tbody key={g.title}>
              <tr>
                <th scope="rowgroup" colSpan={3} className="border-y border-line bg-surface-2 px-4 py-2 font-display font-semibold sm:px-6">
                  {g.title}
                </th>
              </tr>
              {g.rows.map(([name, result, target]) => (
                <tr key={name}>
                  <th scope="row" className="py-2 pr-3 pl-4 font-normal sm:pl-6">
                    {name}
                  </th>
                  <td className="num px-3 py-2 text-right font-semibold">{result}</td>
                  <td className="num py-2 pr-4 pl-3 text-right whitespace-nowrap text-muted sm:pr-6">{target}</td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
      <p className="mt-3 text-sm">
        <a href={EVALS.report.href} target="_blank" rel="noreferrer" className={LINK}>
          {EVALS.report.label}
        </a>
      </p>
      <Notes items={EVALS.notes} className="mt-10 md:grid-cols-3" />
    </Section>
  )
}

function Deployment() {
  return (
    <Section id="deployment" title={DEPLOYMENT.title} lead={DEPLOYMENT.lead}>
      <div className="grid gap-12 lg:grid-cols-2 lg:gap-14">
        <div>
          <h3 className="mb-5 text-2xl font-semibold">{DEPLOYMENT.stepsTitle}</h3>
          <Steps items={DEPLOYMENT.steps} />
        </div>
        <Notes items={DEPLOYMENT.facts} className="content-start" />
      </div>
    </Section>
  )
}

function Stack() {
  return (
    <Section id="stack" title={STACK.title} lead={STACK.lead}>
      <dl className="divide-y divide-line border-y border-line">
        {STACK.groups.map((g) => (
          <div key={g.title} className="grid gap-3 py-4 sm:grid-cols-[8rem_1fr] sm:items-baseline">
            <dt className="font-display text-lg font-semibold">{g.title}</dt>
            <dd>
              <ul className="flex flex-wrap gap-2">
                {g.items.map((t) => (
                  <li key={t} className="rounded-md border border-line-strong bg-surface px-2.5 py-1 text-sm">
                    {t}
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        ))}
      </dl>
    </Section>
  )
}
