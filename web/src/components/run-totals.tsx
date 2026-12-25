// What the runs that are looked for come to, and how many there were each day.
import { useState } from "react"

import { duration, money, tokens } from "@/lib/format"
import type { Day, Totals } from "@/lib/runs"
import { cn } from "@/lib/utils"

const FEWEST = 7 // days on the bars, or one bar would fill the whole width
const HATCHED =
  "bg-[repeating-linear-gradient(135deg,var(--destructive)_0_1.5px,transparent_1.5px_3.5px)] ring-1 ring-destructive ring-inset"

const count = (n: number) => n.toLocaleString()

export function RunTotals({ sums, time }: { sums: Totals; time?: string }) {
  const { totals: all } = sums
  if (!all.runs) return null
  const ended = all.runs - all.running
  const share = ended ? (100 * all.failed) / ended : 0
  const paid = all.costs.reduce((sum, c) => sum + c.runs, 0)
  const days = shownDays(sums.days, !time)
  const cut = !time && all.first !== null && all.first < sums.days[0].start
  return (
    <div className="flex flex-wrap items-end gap-x-6 gap-y-3 border-b px-3 py-3">
      <dl className="flex flex-wrap gap-x-5 gap-y-2">
        <Stat name="Runs">{count(all.runs)}</Stat>
        <Stat name="Failed" title={`${count(all.failed)} of ${count(ended)}`}>
          {share > 0 && share < 1 ? "<1" : Math.round(share)}%
        </Stat>
        {all.median !== null && all.slow !== null && (
          <>
            <Stat name="Half took under">{duration(all.median)}</Stat>
            <Stat name="95% took under">{duration(all.slow)}</Stat>
          </>
        )}
        {all.usage && (
          <Stat name="Tokens" unknown={all.worked - all.counted}>
            {tokens(all.usage).replace(" tokens", "")}
          </Stat>
        )}
        {(paid > 0 || all.usage) && (
          <Stat
            name="Cost"
            unknown={paid ? all.worked - paid : 0}
            title={
              paid < all.worked
                ? "A cost is known when the model had a price, or the agent said it"
                : undefined
            }
          >
            {paid ? all.costs.map((c) => money(c)).join(" + ") : "Not known"}
          </Stat>
        )}
      </dl>
      {days.length > 1 && (
        <div className="flex min-w-48 flex-1 basis-72 gap-6">
          <Bars
            name={cut ? "Runs, last 90 days" : "Runs per day"}
            days={days}
            of={(day) => day.runs}
            failed={(day) => day.failed}
            words={(day) =>
              `${count(day.runs)} ${day.runs === 1 ? "run" : "runs"}${day.failed ? `, ${count(day.failed)} failed` : ""}`
            }
          />
          {all.costs.map(({ currency }) => (
            <Bars
              key={currency}
              name={`${cut ? "Cost, last 90 days" : "Cost per day"}${all.costs.length > 1 ? `, ${currency}` : ""}`}
              days={days}
              of={(day) => day.costs[currency] ?? 0}
              words={(day) =>
                money({ amount: day.costs[currency] ?? 0, currency })
              }
            />
          ))}
        </div>
      )}
    </div>
  )
}

/** All days of the time that is chosen; without one, from the first day with a run. */
function shownDays(days: Day[], all: boolean) {
  if (!all) return days
  const first = days.findIndex((day) => day.runs)
  return days.slice(
    Math.min(first < 0 ? days.length : first, Math.max(0, days.length - FEWEST))
  )
}

function Stat(props: {
  name: string
  title?: string
  unknown?: number
  children: React.ReactNode
}) {
  return (
    <div title={props.title}>
      <dt className="text-xs text-muted-foreground">{props.name}</dt>
      <dd className="text-sm font-medium tabular-nums">
        {props.children}
        {!!props.unknown && (
          <span className="block text-xs font-normal text-muted-foreground">
            {count(props.unknown)} {props.unknown === 1 ? "run" : "runs"} not
            known
          </span>
        )}
      </dd>
    </div>
  )
}

const dayOf = (day: Day) =>
  new Date(day.start * 1000).toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  })

/** One bar for each day. Tab goes to the last one, and the arrows to the others. */
function Bars(props: {
  name: string
  days: Day[]
  of: (day: Day) => number
  failed?: (day: Day) => number
  words: (day: Day) => string
}) {
  const { days, of, failed, words } = props
  const [near, setNear] = useState<number | null>(null)
  const last = days.length - 1
  const at = near === null ? null : Math.min(near, last)
  const most = Math.max(...days.map(of))
  const high = (n: number) => `${most ? (100 * n) / most : 0}%`
  return (
    <figure className="min-w-0 flex-1">
      <figcaption
        aria-hidden
        className="flex gap-2 text-xs whitespace-nowrap text-muted-foreground"
      >
        {at === null ? (
          <>
            <span className="truncate">{props.name}</span>
            {failed && days.some(failed) && (
              <span className="ml-auto flex items-center gap-1">
                <span className={cn("size-2 rounded-[1px]", HATCHED)} /> Failed
              </span>
            )}
          </>
        ) : (
          <span className="truncate text-foreground tabular-nums">
            {dayOf(days[at])}: {words(days[at])}
          </span>
        )}
      </figcaption>
      <div
        role="group"
        aria-label={props.name}
        className={cn(
          "mt-1 flex h-10 border-b border-input",
          days.length > 31 ? "gap-px" : "gap-0.5"
        )}
        onPointerLeave={() => setNear(null)}
        onKeyDown={(e) => {
          const to = {
            ArrowLeft: (at ?? last) - 1,
            ArrowRight: (at ?? last) + 1,
            Home: 0,
            End: last,
          }[e.key]
          if (to === undefined || to < 0 || to > last) return
          e.preventDefault()
          const bars =
            e.currentTarget.querySelectorAll<HTMLElement>("[role=img]")
          bars[to]?.focus()
        }}
      >
        {days.map((day, i) => {
          const bad = failed?.(day) ?? 0
          return (
            <div
              key={day.start}
              role="img"
              tabIndex={i === (at ?? last) ? 0 : -1}
              aria-label={`${dayOf(day)}: ${words(day)}`}
              className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-px rounded-t-sm outline-none hover:bg-muted focus-visible:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
              onPointerEnter={() => setNear(i)}
              onFocus={() => setNear(i)}
              onBlur={() => setNear(null)}
            >
              {of(day) > bad && (
                <span
                  className="min-h-0.5 w-full max-w-3 rounded-t-[2px] bg-primary"
                  style={{ height: high(of(day) - bad) }}
                />
              )}
              {bad > 0 && (
                <span
                  className={cn(
                    "min-h-[3px] w-full max-w-3 shrink-0",
                    HATCHED,
                    bad === of(day) && "rounded-t-[2px]"
                  )}
                  style={{ height: high(bad) }}
                />
              )}
            </div>
          )
        })}
      </div>
    </figure>
  )
}
