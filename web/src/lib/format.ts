import { useEffect, useState } from "react"

import type { Usage } from "./types"

export const STATES: Record<string, string> = {
  ready: "Ready",
  new: "Not set up",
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
  passed: "Passed",
  input_required: "Waiting for you",
  answered: "Answered",
  cancelled: "Stopped",
}

export function duration(seconds: number) {
  if (seconds < 0.1) return `${Math.max(1, Math.round(seconds * 1000))} ms`
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  return `${Math.floor(seconds / 60)} min ${Math.floor(seconds % 60)} s`
}

/** Of a download, as in 2.1 GB. */
export const bytes = (size: number) =>
  size >= 1e9
    ? `${(size / 1e9).toFixed(1)} GB`
    : `${Math.max(1, Math.round(size / 1e6))} MB`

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

export const short = new Intl.NumberFormat("en", {
  notation: "compact",
  maximumFractionDigits: 1,
})

/** Every step of an agent reads the whole conversation again, mostly from a cache, so that part is told apart. */
export function tokens({ input_tokens, output_tokens, cached_tokens }: Usage) {
  const fresh = Math.max(0, input_tokens - (cached_tokens ?? 0))
  const again = cached_tokens ? ` + ${short.format(cached_tokens)} cached` : ""
  return `${short.format(fresh)}${again} tokens in, ${short.format(output_tokens)} out`
}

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
