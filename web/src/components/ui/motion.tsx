import { LazyMotion, MotionConfig, domAnimation } from 'motion/react'
import type { ReactNode } from 'react'
import { transition } from './motion-presets'

/**
 * Wraps the app once (main.tsx). Gives `m.*` Motion's `domAnimation` features (animate, exit,
 * hover/tap/focus, in-view) in the main bundle, not lazily: an `m.*` element with
 * `initial="hidden"` stays invisible until its features are present, so they must never be
 * missing (owner review of PR 34). `strict` makes an accidental `motion.*` import fail loudly so
 * the full bundle is never pulled in. Reduced motion follows the system setting.
 */
export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <LazyMotion features={domAnimation} strict>
      <MotionConfig reducedMotion="user" transition={transition}>
        {children}
      </MotionConfig>
    </LazyMotion>
  )
}
