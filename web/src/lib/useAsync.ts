import { useCallback, useEffect, useRef, useState } from 'react'

/** Load data for a page: `{ data, error, loading, reload, setData }`. Ignores stale results. */
export function useAsync<T>(load: () => Promise<T>, deps: readonly unknown[]) {
  const [data, setData] = useState<T | undefined>(undefined)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const run = useRef(0)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const loader = useCallback(load, deps)

  const reload = useCallback(() => {
    const id = ++run.current
    setLoading(true)
    loader()
      .then((d) => {
        if (id === run.current) {
          setData(d)
          setError(null)
        }
      })
      .catch((e: unknown) => id === run.current && setError(e))
      .finally(() => id === run.current && setLoading(false))
  }, [loader])

  useEffect(() => {
    reload()
  }, [reload])

  return { data, error, loading, reload, setData }
}
