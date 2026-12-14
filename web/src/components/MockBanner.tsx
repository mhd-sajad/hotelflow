import { API_MODE, resetMockData } from '@/api'

/** Shown only in mock mode so nobody mistakes demo data for the real API. */
export function MockBanner() {
  if (API_MODE !== 'mock') return null
  return (
    <div className="flex items-center justify-center gap-3 bg-primary-soft px-3 py-1 text-xs text-accent-ink">
      <span>Mock mode: demo data in this browser, scripted agent, no backend.</span>
      <button
        type="button"
        className="underline"
        onClick={() => {
          resetMockData()
          window.location.reload()
        }}
      >
        Reset demo data
      </button>
    </div>
  )
}
