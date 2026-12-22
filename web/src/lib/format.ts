import { useEffect, useState } from "react"

export const STATES: Record<string, string> = {
  ready: "Ready",
  needs_key: "Needs a key",
  failed: "Failed",
  running: "Running",
  waiting: "Waiting for an answer",
  queued: "Queued",
  stopping: "Stopping",
  done: "Done",
  stopped: "Stopped",
  refused: "Refused",
  completed: "Done",
  input_required: "Asked",
  cancelled: "Stopped",
}

export function duration(seconds: number) {
  if (seconds < 0.1) return `${Math.max(1, Math.round(seconds * 1000))} ms`
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  return `${Math.floor(seconds / 60)} min ${Math.floor(seconds % 60)} s`
}

/** The time in seconds, moving while `on`. */
export function useNow(on: boolean) {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (!on) return
    const timer = setInterval(() => setNow(Date.now() / 1000), 200)
    return () => clearInterval(timer)
  }, [on])
  return now
}
