/**
 * Shared animation settings (hotelflow-ui skill, "Motion"). Every animation in the app uses these
 * durations (180–250 ms) and this easing, so movement feels the same everywhere.
 *
 * - Animate with `m.*` from `motion/react` (never `motion.*`): `<MotionProvider>` gives only the
 *   `domAnimation` feature set (in the main bundle), in strict mode.
 * - `MotionConfig reducedMotion="user"` turns transform/opacity animations off for people who
 *   ask for reduced motion; CSS transitions are cut by the rule in index.css.
 * - An `m.*` element with `initial="hidden"` renders at opacity 0 and stays there if its
 *   animation never runs (JS error, blocked script). Start from `hidden` only for content that
 *   appears after the page is interactive (a new chat message, a toast, a menu); content present
 *   on load (hero, sections, cards) must be visible without JS: animate it with CSS, or render
 *   it visible and only enhance it.
 */
import type { Transition, Variants } from 'motion/react'

/** Seconds, for Motion. CSS uses the matching `--dur-*` variables in index.css. */
export const DURATION = { fast: 0.18, base: 0.22, slow: 0.25 } as const
export const EASE_OUT = [0.2, 0.8, 0.2, 1] as const

export const transition: Transition = { duration: DURATION.base, ease: EASE_OUT }

export const fadeIn: Variants = {
  hidden: { opacity: 0 },
  show: { opacity: 1, transition },
}

/** Soft entrance: 8 px up and fade. New messages, list rows, sections. */
export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 8 },
  show: { opacity: 1, y: 0, transition },
}

/** Pop-overs and menus: grow a little from their anchor. */
export const popIn: Variants = {
  hidden: { opacity: 0, scale: 0.96, y: -4 },
  show: { opacity: 1, scale: 1, y: 0, transition: { duration: DURATION.fast, ease: EASE_OUT } },
}

/** Parent of a staggered list: children use `fadeUp`. */
export function stagger(step = 0.06): Variants {
  return { hidden: {}, show: { transition: { staggerChildren: step } } }
}
