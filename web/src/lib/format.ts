import { useEffect, useState } from "react"

export const STATES: Record<string, string> = {
  ready: "Ready",
  needs_key: "Needs a key",
  failed: "Failed",
  running: "Running",
  waiting: "Asked you",
  queued: "Queued",
  starting: "Starting",
  stopping: "Stopping",
  done: "Done",
  stopped: "Stopped",
  refused: "Refused",
  completed: "Done",
  input_required: "Waiting for you",
  answered: "Answered",
  cancelled: "Stopped",
}

export function duration(seconds: number) {
  if (seconds < 0.1) return `${Math.max(1, Math.round(seconds * 1000))} ms`
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  return `${Math.floor(seconds / 60)} min ${Math.floor(seconds % 60)} s`
}

/** An amount as the program reported it. Not every currency is a real one: some count credits. */
export function money({ amount, currency }: Spending): string {
  const few = amount > 0 && amount < 0.01
  if (few && amount < 0.00005) return `<${money({ amount: 0.0001, currency })}`
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      minimumFractionDigits: few ? 4 : 2,
      maximumFractionDigits: few ? 4 : 2,
    }).format(amount)
  } catch {
    return `${amount} ${currency}`
  }
}
type Spending = { amount: number; currency: string }

export function clock(seconds: number) {
  const at = new Date(seconds * 1000)
  const today = at.toDateString() === new Date().toDateString()
  return at.toLocaleString(undefined, {
    ...(today ? {} : { month: "short", day: "numeric" }),
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  })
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
