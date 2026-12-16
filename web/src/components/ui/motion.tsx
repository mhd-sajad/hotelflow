import { LazyMotion, MotionConfig } from 'motion/react'
import type { ReactNode } from 'react'
import { transition } from './motion-presets'

const loadFeatures = () => import('./motion-features').then((r) => r.default)

/**
 * Wraps the app once (main.tsx). Loads only Motion's `domAnimation` features (animate, exit,
 * hover/tap/focus, in-view), lazily in their own chunk; until they arrive, `m.*` elements render
 * in their final state, so nothing is hidden. `strict` makes an accidental `motion.*` import fail
 * loudly so the full bundle is never pulled in. Reduced motion follows the system setting.
 */
export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <LazyMotion features={loadFeatures} strict>
      <MotionConfig reducedMotion="user" transition={transition}>
        {children}
      </MotionConfig>
    </LazyMotion>
  )
}
