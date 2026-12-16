/**
 * Toasts: short notes after an action ("Copied", "Booking cancelled"). A tiny store outside
 * React so any code can call `toast()`; `<Toaster />` (main.tsx) shows them. Each toast hides
 * itself after `duration` ms (default 4 s; errors 6 s); at most 3 are shown.
 */
export type ToastTone = 'success' | 'error' | 'info'
export type Toast = { id: number; tone: ToastTone; title: string; description?: string }

let toasts: Toast[] = []
let nextId = 1
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())

export const MAX_TOASTS = 3

export function toast(t: { title: string; description?: string; tone?: ToastTone; duration?: number }): number {
  const tone = t.tone ?? 'info'
  const item: Toast = { id: nextId++, tone, title: t.title, description: t.description }
  toasts = [...toasts, item].slice(-MAX_TOASTS)
  emit()
  const ms = t.duration ?? (tone === 'error' ? 6000 : 4000)
  if (ms > 0 && typeof setTimeout !== 'undefined') setTimeout(() => dismissToast(item.id), ms)
  return item.id
}

export function dismissToast(id: number): void {
  if (!toasts.some((t) => t.id === id)) return
  toasts = toasts.filter((t) => t.id !== id)
  emit()
}

export function subscribeToasts(l: () => void): () => void {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export const getToasts = (): Toast[] => toasts
