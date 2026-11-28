import { useEffect, useState } from 'react'

/** Milliseconds since `since`, ticking once a second; null when not running. */
export function useElapsed(since: string | null): number | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!since) return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [since])
  return since ? Math.max(0, now - Date.parse(since)) : null
}
