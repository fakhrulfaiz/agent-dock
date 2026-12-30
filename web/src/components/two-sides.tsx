// The tests of an agent on two sides, each with a version and a model, next to each other.
import { TriangleAlertIcon, XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Check, Field, Problem } from "@/components/form"
import { Findings, Mark, Progress } from "@/components/trial"
import { Button } from "@/components/ui/button"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { get, messageOf, of } from "@/lib/api"
import { dock } from "@/lib/dock"
import { duration, money, short } from "@/lib/format"
import { lineOf } from "@/lib/objects"
import { askedBy, LIKELY, TIMES } from "@/lib/tests"
import type { Agent, Case, Side, Trial, TrialSide } from "@/lib/types"
import { cn } from "@/lib/utils"

type Version = { number: number; why: string; current: boolean }
type Chosen = { code: string; model: string; unchecked?: boolean } // the number of a version, "now" or "change"

const sideOf = ({ code, model, unchecked }: Chosen): Partial<Side> => ({
  ...(code === "change"
    ? { changed: true }
    : code === "now"
      ? {}
      : { version: Number(code) }),
  ...(model ? { model } : {}),
  ...(unchecked ? { unchecked } : {}),
})

export function TimesField(props: {
  value: number
  onChange: (times: number) => void
}) {
  return (
    <Field label="Tries of each test">
      {(id) => (
        <NativeSelect
          id={id}
          value={props.value}
          onChange={(e) => props.onChange(Number(e.target.value))}
        >
          {TIMES.map((n) => (
            <NativeSelectOption key={n} value={n}>
              {n}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      )}
    </Field>
  )
}

/** `begin`: the version to look at, or "change" for the one that is not saved. */
export function ChooseSides(props: {
  agent: Agent
  tests: Case[]
  begin: string
  busy: boolean
  onStart: (sides: Partial<Side>[], times: number) => void
  onAgents: (others: string[], times: number) => void
  onClose: () => void
}) {
  const { agent, tests, begin } = props
  const { id } = agent
  const [versions, setVersions] = useState<Version[] | null>(null)
  const [unsaved, setUnsaved] = useState(false)
  const [problem, setProblem] = useState("")
  const [checked, setChecked] = useState(false)
  const [others, setOthers] = useState<string[]>([])
  const [times, setTimes] = useState(1)
  const [sides, setSides] = useState<[Chosen, Chosen] | null>(null)
  useEffect(() => {
    let current = true
    Promise.all([
      get<{ versions: Version[] }>(of(id, "/versions")),
      get<{ changes: unknown[] }>(of(id, "/ask/changes")),
    ]).then(
      ([found, { changes }]) => {
        if (!current) return
        setUnsaved(changes.length > 0)
        setVersions(found.versions)
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, agent.version])
  useEffect(() => {
    let current = true
    get<{ check: unknown }>(of(id, "/inside")).then(
      ({ check }) => current && setChecked(!!check),
      () => {}
    )
    return () => {
      current = false
    }
  }, [id, agent.version])
  if (!versions) return <Problem>{problem}</Problem>
  const earlier = versions.filter((v) => !v.current)
  const models = [...new Set([agent.model ?? "", ...agent.models])].filter(
    Boolean
  )
  const known = earlier.some((v) => String(v.number) === begin)
  const change = unsaved && (begin === "change" || !earlier.length)
  const first = known
    ? begin
    : change
      ? "now"
      : String(earlier[0]?.number ?? "")
  const [one, other] = sides ?? [
    { code: first || "now", model: "" },
    {
      code: change ? "change" : "now",
      // Without another version, only the model can differ.
      model: first ? "" : (models.find((m) => m !== agent.model) ?? ""),
    },
  ]
  const same =
    one.code === other.code &&
    !!one.unchecked === !!other.unchecked &&
    (one.model || agent.model) === (other.model || agent.model)
  const { messages, judged } = askedBy(
    tests,
    others.length ? others.length + 1 : 2,
    times
  )
  const mates = dock.agents.filter(
    (one) => one.id !== id && dock.kindOf(one).code !== false
  )
  const choices = [
    { code: "now", name: "As it is now" },
    ...(unsaved ? [{ code: "change", name: "The change not saved yet" }] : []),
    ...earlier.map((v) => ({
      code: String(v.number),
      name: `Version ${v.number}: ${v.why}`,
    })),
  ]
  const choose = (title: string, value: Chosen, set: (to: Chosen) => void) => (
    <fieldset className="grid min-w-0 content-start gap-3 rounded-lg bg-well p-3">
      <legend className="px-1 text-xs font-medium">{title}</legend>
      <Field label="Version">
        {(at) => (
          <NativeSelect
            id={at}
            className="w-full"
            value={value.code}
            onChange={(e) => set({ ...value, code: e.target.value })}
          >
            {choices.map(({ code, name }) => (
              <NativeSelectOption key={code} value={code}>
                {name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        )}
      </Field>
      {models.length > 1 && (
        <Field label="Model">
          {(at) => (
            <NativeSelect
              id={at}
              className="w-full"
              value={value.model}
              onChange={(e) => set({ ...value, model: e.target.value })}
            >
              <NativeSelectOption value="">Its own model</NativeSelectOption>
              {models.map((model) => (
                <NativeSelectOption key={model} value={model}>
                  {model}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </Field>
      )}
      {checked && (
        <div className="text-sm">
          <Check
            checked={!!value.unchecked}
            onChange={(unchecked) => set({ ...value, unchecked })}
          >
            Without the check of its answers
          </Check>
        </div>
      )}
    </fieldset>
  )
  return (
    <section
      aria-label="Compare two sides"
      className="grid gap-3 rounded-xl bg-well p-4"
    >
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Compare</h3>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          title="Close"
          aria-label="Close"
          onClick={props.onClose}
        >
          <XIcon />
        </Button>
      </div>
      {mates.length > 0 && (
        <fieldset className="grid gap-2 rounded-lg bg-well p-3 text-sm">
          <legend className="px-1 text-xs font-medium">
            {agent.name} with other agents
          </legend>
          <div className="flex max-h-40 flex-wrap gap-x-4 gap-y-2 overflow-y-auto">
            {mates.map((one) => (
              <Check
                key={one.id}
                checked={others.includes(one.id)}
                disabled={others.length >= 9 && !others.includes(one.id)}
                onChange={(yes) =>
                  setOthers(
                    yes
                      ? [...others, one.id]
                      : others.filter((o) => o !== one.id)
                  )
                }
              >
                {one.name}
              </Check>
            ))}
          </div>
        </fieldset>
      )}
      {choices.length < 2 && models.length < 2 && !checked && !others.length ? (
        <p className="text-sm">Nothing to compare yet.</p>
      ) : (
        <>
          {!others.length && (
            <div className="grid gap-3 sm:grid-cols-2">
              {choose("First", one, (to) => setSides([to, other]))}
              {choose("Second", other, (to) => setSides([one, to]))}
            </div>
          )}
          <TimesField value={times} onChange={setTimes} />
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <Button
              disabled={(same && !others.length) || props.busy}
              onClick={() =>
                others.length
                  ? props.onAgents(others, times)
                  : props.onStart([sideOf(one), sideOf(other)], times)
              }
            >
              Send {messages} messages
            </Button>
            <p
              className={cn(
                "text-sm",
                (!same || others.length > 0) && "text-warn"
              )}
            >
              {same && !others.length
                ? "Both sides are the same."
                : `This can cost money.${judged ? ` A model also judges ${judged} replies.` : ""}`}
            </p>
          </div>
        </>
      )}
    </section>
  )
}

const nameOf = ({ version, changed, model, unchecked, agent }: Side) =>
  agent
    ? agent.name
    : (changed ? "The change" : `Version ${version}`) +
      (model ? ` with ${model}` : "") +
      (unchecked ? ", without the check" : "")

const numbersOf = (s: {
  seconds: number | null
  tokens: number | null
  cost: TrialSide["cost"]
}) =>
  [
    s.seconds === null ? "" : duration(s.seconds),
    s.tokens === null ? "" : `${short.format(s.tokens)} tokens`,
    s.cost ? money(s.cost) : "",
  ].filter(Boolean)

/** Of all tries of one test. What is not known for one of them is left out. */
function sums(result: TrialSide["results"][number]) {
  const tries = (result.tries.length ? result.tries : [result]).filter(
    (r) => r.passed !== null && r.state !== "cancelled"
  )
  const add = (values: (number | null)[]) =>
    values.length && !values.includes(null)
      ? values.reduce<number>((sum, one) => sum + (one ?? 0), 0)
      : null
  const cost = add(
    tries.map((r) => (r.cost?.currency === "USD" ? r.cost.amount : null))
  )
  return {
    seconds: add(tries.map((r) => r.seconds)),
    tokens: add(
      tries.map((r) =>
        r.usage ? r.usage.input_tokens + r.usage.output_tokens : null
      )
    ),
    cost: cost === null ? null : { amount: cost, currency: "USD" },
  }
}

/** Several agents with the same tests, a line for each. */
function Totals({ sides }: { sides: TrialSide[] }) {
  const most = Math.max(...sides.map((s) => s.good))
  const known = (value: string | null | undefined) => value ?? "?"
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Agent</TableHead>
          {["Right", "Model calls", "Tokens", "Cost", "Time"].map((name) => (
            <TableHead key={name} className="text-right">
              {name}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody className="tabular-nums">
        {sides.map((side, at) => (
          <TableRow key={at}>
            <TableCell className="font-medium">{nameOf(side)}</TableCell>
            <TableCell
              className={cn(
                "text-right",
                side.good === most && most > 0 && "font-semibold text-ok"
              )}
            >
              {side.tries > side.of
                ? `${side.good} of ${side.tries}`
                : `${side.passed} of ${side.of}`}
            </TableCell>
            <TableCell className="text-right">
              {known(side.requests?.toString())}
            </TableCell>
            <TableCell className="text-right">
              {known(side.tokens === null ? null : short.format(side.tokens))}
            </TableCell>
            <TableCell className="text-right">
              {known(side.cost && money(side.cost))}
            </TableCell>
            <TableCell className="text-right">
              {known(side.seconds === null ? null : duration(side.seconds))}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export function SideResults(props: { agent: string; trial: Trial }) {
  const { agent, trial } = props
  const sides = (trial.sides ?? []).map((side, at, all) =>
    // Beside other agents this one is known by its name.
    !at && all.some((s) => s.agent)
      ? {
          ...side,
          agent: {
            id: agent,
            name: dock.agents.find((a) => a.id === agent)?.name ?? agent,
          },
        }
      : side
  )
  return (
    <div className="@container grid gap-3">
      <p role="status" className="text-sm font-medium">
        {trial.running ? (
          <Progress trial={trial} />
        ) : trial.sent < trial.messages ||
          sides.some((s) => s.results.some((r) => r.state === "cancelled")) ? (
          "Stopped"
        ) : (
          "Compared"
        )}
      </p>
      {sides.some((s) => s.agent) && <Totals sides={sides} />}
      <div
        className="grid gap-2 @md:grid-cols-2"
        hidden={sides.some((s) => s.agent)}
      >
        {sides.map((side, at) => (
          <div key={at} className="rounded-lg bg-well px-3 py-2">
            <p className="text-xs font-medium text-muted-foreground">
              {nameOf(side)}
            </p>
            <p className="text-sm font-semibold tabular-nums">
              {side.passed} of {side.of} passed
              {side.tries > side.of && `, ${side.good} of ${side.tries} tries`}
            </p>
            <p className="text-xs text-muted-foreground tabular-nums">
              {numbersOf(side).join(", ")}
            </p>
          </div>
        ))}
      </div>
      {trial.chance !== null &&
        sides[0].good !== sides[1].good &&
        trial.chance > LIKELY && (
          <p className="text-sm text-warn">
            This difference can be chance. More tries of each test show more.
          </p>
        )}
      <ul className="grid gap-3">
        {(sides[0]?.results ?? []).map((_, row) => {
          const pair = sides.map((s) => s.results[row])
          const over = pair.every(
            (r) => r.passed !== null && r.state !== "cancelled"
          )
          const better =
            over && pair.length === 2 && pair[0].passed !== pair[1].passed
              ? pair.findIndex((r) => r.passed)
              : -1
          return (
            <li key={row} className="grid gap-2 border-t pt-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                <span className="min-w-0 truncate font-medium">
                  {lineOf(pair[0].message)}
                </span>
                {better >= 0 && (
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-warn">
                    <TriangleAlertIcon aria-hidden className="size-3.5" />
                    Only {better ? "the second" : "the first"} passes
                  </span>
                )}
              </div>
              <div className="grid gap-2 @md:grid-cols-2">
                {pair.map((result, at) => (
                  <div
                    key={at}
                    role="group"
                    aria-label={nameOf(sides[at])}
                    className="grid min-w-0 content-start gap-1"
                  >
                    <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground tabular-nums">
                      <span className={cn(!sides[at].agent && "@md:hidden")}>
                        {nameOf(sides[at])}
                      </span>
                      <Mark result={result} />
                      {numbersOf(sums(result)).join(", ")}
                    </p>
                    <Findings agent={agent} result={result} />
                  </div>
                ))}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
