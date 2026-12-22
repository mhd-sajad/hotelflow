/**
 * The HotelFlow "H" as shapes on a 64-unit square, on a 4-unit grid so edges stay sharp at 16 px.
 * Same drawing as `public/favicon.svg` (`logo.test.ts` checks that they match).
 */
export const LOGO_RADIUS = 14
export const LOGO_BARS = [
  { x: 16, y: 12, width: 8, height: 40 },
  { x: 40, y: 12, width: 8, height: 40 },
  { x: 20, y: 28, width: 24, height: 8 },
  { x: 12, y: 12, width: 16, height: 4 },
  { x: 12, y: 48, width: 16, height: 4 },
  { x: 36, y: 12, width: 16, height: 4 },
  { x: 36, y: 48, width: 16, height: 4 },
] as const
