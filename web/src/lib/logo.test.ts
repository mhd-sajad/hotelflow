import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'
import { LOGO_BARS, LOGO_RADIUS } from './logo'

test('the Logo component and the browser-tab icon are the same drawing', () => {
  const svg = readFileSync(new URL('../../public/favicon.svg', import.meta.url), 'utf8')
  const rects = [...svg.matchAll(/<rect ([^>]*)\/>/g)].map((m) =>
    Object.fromEntries([...m[1].matchAll(/([\w-]+)="([^"]*)"/g)].map((a) => [a[1], a[2]])),
  )
  const [ground, ...bars] = rects
  expect(Number(ground.rx)).toBe(LOGO_RADIUS)
  expect(bars.map((r) => ({ x: +r.x, y: +r.y, width: +r.width, height: +r.height }))).toEqual(LOGO_BARS)
})
