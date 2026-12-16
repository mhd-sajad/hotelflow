/**
 * Light/dark theme: follows `prefers-color-scheme` until the user picks one with the toggle;
 * the pick is remembered in localStorage. The value lives on <html data-theme>, which the
 * CSS variables in index.css read. index.html applies it before first paint.
 */
import { useEffect, useState } from 'react'

export type Theme = 'light' | 'dark'
const KEY = 'hotelflow-theme'

function system(): Theme {
  return typeof matchMedia !== 'undefined' && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function savedTheme(): Theme | null {
  try {
    const t = localStorage.getItem(KEY)
    return t === 'light' || t === 'dark' ? t : null
  } catch {
    return null
  }
}

/** Colours cross-fade for 300 ms when the person switches theme (`.theme-switching` in index.css). */
function crossFade() {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const root = document.documentElement
  root.classList.add('theme-switching')
  window.setTimeout(() => root.classList.remove('theme-switching'), 300)
}

function apply(t: Theme) {
  document.documentElement.dataset.theme = t
}

export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme as Theme) ?? savedTheme() ?? system())

  useEffect(() => {
    // Follow the system setting live while the user hasn't picked one.
    const mq = matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => {
      if (!savedTheme()) {
        const t = system()
        apply(t)
        setTheme(t)
      }
    }
    mq.addEventListener('change', onChange)
    // Keep several open tabs in step.
    const onStorage = (e: StorageEvent) => {
      if (e.key === KEY) {
        const t = savedTheme() ?? system()
        apply(t)
        setTheme(t)
      }
    }
    window.addEventListener('storage', onStorage)
    return () => {
      mq.removeEventListener('change', onChange)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const choose = (t: Theme) => {
    localStorage.setItem(KEY, t)
    crossFade()
    apply(t)
    setTheme(t)
  }
  return [theme, choose]
}
