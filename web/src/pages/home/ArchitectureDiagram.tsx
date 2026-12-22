/**
 * The architecture picture (SPEC §4), drawn as SVG from `ARCHITECTURE.nodes`. Two layouts of the
 * same boxes: wide from 1024 px, tall below, so the text stays readable on a phone. Only one is
 * displayed at a time; screen readers get its title and the same words sighted readers see under it.
 */
import { useId } from 'react'
import { ARCHITECTURE } from '@/content/home'
import { cn } from '@/lib/utils'

type NodeId = keyof typeof ARCHITECTURE.nodes
type Layout = {
  width: number
  height: number
  box: { w: number; h: number }
  font: { title: number; line: number }
  at: Record<NodeId, [x: number, y: number]>
  edges: { d: string; dashed?: boolean }[]
}

/** Solid = every message; dashed = only sometimes (fallback, photos, evals). */
const WIDE: Layout = {
  width: 1064,
  height: 412,
  box: { w: 184, h: 78 },
  font: { title: 16, line: 13 },
  at: {
    evals: [441, 2],
    mlflow: [661, 2],
    web: [1, 166],
    api: [221, 166],
    agents: [441, 166],
    gateway: [661, 166],
    groq: [879, 112],
    nim: [879, 220],
    blob: [221, 332],
    postgres: [441, 332],
    langfuse: [661, 332],
  },
  edges: [
    { d: 'M185 205H219' },
    { d: 'M405 205H439' },
    { d: 'M625 205H659' },
    { d: 'M845 190H861V151H877' },
    { d: 'M845 220H861V259H877', dashed: true },
    { d: 'M533 244V330' },
    { d: 'M375 244V287H487V330' },
    { d: 'M753 244V330' },
    { d: 'M579 244V287H707V330' },
    { d: 'M285 244V330', dashed: true },
    { d: 'M533 80V164', dashed: true },
    { d: 'M625 41H659', dashed: true },
  ],
}

const TALL: Layout = {
  width: 376,
  height: 654,
  box: { w: 168, h: 78 },
  font: { title: 15, line: 12.5 },
  at: {
    web: [14, 2],
    api: [14, 114],
    blob: [206, 114],
    agents: [14, 226],
    postgres: [206, 226],
    gateway: [14, 338],
    langfuse: [206, 338],
    groq: [14, 450],
    nim: [206, 450],
    evals: [14, 574],
    mlflow: [206, 574],
  },
  edges: [
    { d: 'M98 80V112' },
    { d: 'M98 192V224' },
    { d: 'M98 304V336' },
    { d: 'M98 416V448' },
    { d: 'M150 416V432H290V448', dashed: true },
    { d: 'M182 153H204', dashed: true },
    { d: 'M150 192V208H290V224' },
    { d: 'M182 265H204' },
    { d: 'M150 304V320H290V336' },
    { d: 'M182 377H204' },
    { d: 'M14 613H3V265H12', dashed: true },
    { d: 'M182 613H204', dashed: true },
  ],
}

export function ArchitectureDiagram({ describedBy }: { describedBy: string }) {
  return (
    <>
      <Drawing layout={WIDE} describedBy={describedBy} className="hidden lg:block" />
      <Drawing layout={TALL} describedBy={describedBy} className="mx-auto max-w-md lg:hidden" />
    </>
  )
}

function Drawing({ layout: l, describedBy, className }: { layout: Layout; describedBy: string; className: string }) {
  const id = useId()
  return (
    <svg
      viewBox={`0 0 ${l.width} ${l.height}`}
      role="img"
      aria-label={ARCHITECTURE.diagramTitle}
      aria-describedby={describedBy}
      className={cn('h-auto w-full font-sans', className)}
    >
      <defs>
        <marker id={id} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M1 1L7 4L1 7" className="fill-none stroke-accent-ink" strokeWidth="1.5" />
        </marker>
      </defs>
      {l.edges.map((e) => (
        <path
          key={e.d}
          d={e.d}
          className="fill-none stroke-accent-ink"
          strokeWidth="1.5"
          strokeLinejoin="round"
          strokeDasharray={e.dashed ? '4 4' : undefined}
          markerEnd={`url(#${id})`}
        />
      ))}
      {(Object.keys(l.at) as NodeId[]).map((key) => {
        const [x, y] = l.at[key]
        const node = ARCHITECTURE.nodes[key]
        const step = l.font.line + 4
        const top = y + (l.box.h - l.font.title - node.lines.length * step) / 2
        const main = key === 'agents'
        return (
          <g key={key}>
            <rect
              x={x}
              y={y}
              width={l.box.w}
              height={l.box.h}
              rx="10"
              className={main ? 'fill-primary stroke-primary' : 'fill-surface stroke-line-strong'}
            />
            <text textAnchor="middle" className={main ? 'fill-on-primary' : 'fill-ink'}>
              <tspan x={x + l.box.w / 2} y={top + l.font.title * 0.85} fontSize={l.font.title} fontWeight="600">
                {node.title}
              </tspan>
              {node.lines.map((line, i) => (
                <tspan key={line} x={x + l.box.w / 2} y={top + l.font.title + step * (i + 0.85)} fontSize={l.font.line}>
                  {line}
                </tspan>
              ))}
            </text>
          </g>
        )
      })}
    </svg>
  )
}
