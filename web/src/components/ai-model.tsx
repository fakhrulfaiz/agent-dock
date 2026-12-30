// Another model than the one in an agent's code. agent-dock puts it into the requests, so the code stays as it is.
import { ReplaceIcon } from "lucide-react"
import { useEffect, useId, useState } from "react"

import { Card, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"

type Provider = {
  id: string
  name: string
  variable: string | null
  ready: boolean
}
type Swaps = { providers: Provider[]; usual: string | null }
/** As in agent.yaml: one for all, or by the model in the code. */
export type SwapTo = string | Record<string, string>

const EVERY = "*"
const split = (value: string) => {
  const at = value.indexOf("/")
  return at < 0 ? [value, ""] : [value.slice(0, at), value.slice(at + 1)]
}
export const isWhole = (value: string) => !!split(value)[1]?.trim()

export function useSwaps() {
  const [swaps, setSwaps] = useState<Swaps>()
  const [problem, setProblem] = useState("")
  useEffect(() => {
    get<Swaps>("/swaps").then(setSwaps, (e) => setProblem(messageOf(e)))
  }, [])
  return { swaps, setSwaps, problem }
}

/** A provider and one of its models. The value is `provider/model`. */
export function ModelChoice(props: {
  label: string
  value: string
  empty: string // what no choice means
  providers: Provider[]
  disabled?: boolean
  onChange: (value: string) => void
}) {
  const { value, providers } = props
  const [provider, model] = split(value)
  const [models, setModels] = useState<Record<string, string[]>>({})
  const list = useId()
  const one = providers.find((p) => p.id === provider)
  const known = models[provider]
  const look = () => {
    if (!provider || known) return
    get<{ models: string[] }>(`/swaps/${provider}/models`).then(
      (found) => setModels((all) => ({ ...all, [provider]: found.models })),
      () => {} // then a person types the name
    )
  }
  return (
    <div className="grid min-w-0 gap-1">
      <div className="flex min-w-0 gap-2">
        <NativeSelect
          aria-label={props.label}
          className="min-w-32 shrink-0"
          value={provider}
          disabled={props.disabled}
          onChange={(e) =>
            props.onChange(e.target.value && `${e.target.value}/`)
          }
        >
          <NativeSelectOption value="">{props.empty}</NativeSelectOption>
          {providers.map((p) => (
            <NativeSelectOption key={p.id} value={p.id}>
              {p.name}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        {provider && (
          <Input
            aria-label={`${props.label}: name`}
            className="min-w-0 flex-1 font-mono text-xs"
            value={model}
            list={list}
            placeholder="Name of the model"
            disabled={props.disabled}
            onFocus={look}
            onChange={(e) =>
              props.onChange(`${provider}/${e.target.value.trim()}`)
            }
          />
        )}
        <datalist id={list}>
          {known?.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
      </div>
      {one && !one.ready && (
        <p className="text-xs text-warn">
          Needs {one.variable}.{" "}
          <a className="underline underline-offset-3" href="#/keys">
            Add key
          </a>
        </p>
      )}
    </div>
  )
}

/** In Settings: one for all models of the code, or one for each. */
export function ModelSwap(props: {
  value: SwapTo
  seen: string[] // the models its code has asked
  disabled?: boolean
  onChange: (value: SwapTo) => void
}) {
  const { value, onChange } = props
  const { swaps, problem } = useSwaps()
  const all: Record<string, string> =
    typeof value === "string" ? (value ? { [EVERY]: value } : {}) : value
  const names = [
    ...new Set([
      ...Object.keys(all).filter((name) => name !== EVERY),
      ...(props.seen.length > 1 ? props.seen : []),
    ]),
  ]
  const set = (name: string, to: string) => {
    const next = { ...all, [name]: to }
    if (!to) delete next[name]
    const left = Object.keys(next)
    onChange(
      !left.length ? "" : left.length === 1 && next[EVERY] ? next[EVERY] : next
    )
  }
  if (!swaps) return <Problem>{problem}</Problem>
  return (
    <div className="grid min-w-0 gap-3">
      <ModelChoice
        label="Model that answers"
        value={all[EVERY] ?? ""}
        empty="As in its code"
        providers={swaps.providers}
        disabled={props.disabled}
        onChange={(to) => set(EVERY, to)}
      />
      {names.map((name) => (
        <div key={name} className="grid min-w-0 gap-1">
          <span className="font-mono text-xs wrap-anywhere text-muted-foreground">
            {name}
          </span>
          <ModelChoice
            label={`In place of ${name}`}
            value={all[name] ?? ""}
            empty={all[EVERY] ? "The same" : "As in its code"}
            providers={swaps.providers}
            disabled={props.disabled}
            onChange={(to) => set(name, to)}
          />
        </div>
      ))}
    </div>
  )
}

/** Beside the line that says which key is missing. */
export function UseAnotherModel({ id }: { id: string }) {
  const { swaps } = useSwaps()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState("")
  if (!swaps) return null
  const value = typed ?? swaps.usual ?? ""
  const save = async () => {
    setSaving(true)
    setProblem("")
    try {
      const { version } = await get<{ version: string }>(
        filePath(id, "agent.yaml")
      )
      await send("PUT", of(id, "/settings"), {
        version,
        values: { swap: value },
      })
      setOpen(false)
      await dock.refresh()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setSaving(false)
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<Button size="sm" />}>
        <ReplaceIcon /> Use another model
      </PopoverTrigger>
      <PopoverContent className="grid w-96 max-w-[90vw] gap-3" align="start">
        <ModelChoice
          label="Model that answers"
          value={value}
          empty="Choose"
          providers={swaps.providers}
          onChange={setTyped}
        />
        <Problem>{problem}</Problem>
        <div className="flex items-center justify-between gap-2">
          <a
            className="text-xs underline underline-offset-3"
            href={linkTo(id, "settings")}
          >
            Settings
          </a>
          <Button
            size="sm"
            disabled={saving || !isWhole(value)}
            onClick={() => void save()}
          >
            Use
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** On the page of keys: the one to offer first. */
export function UsualModel() {
  const { swaps, setSwaps, problem } = useSwaps()
  const [typed, setTyped] = useState<string | null>(null)
  const [wrong, setWrong] = useState("")
  if (!swaps) return <Problem>{problem}</Problem>
  const before = swaps.usual ?? ""
  const value = typed ?? before
  const save = async () => {
    setWrong("")
    try {
      setSwaps(await send<Swaps>("PUT", "/swaps", { usual: value }))
      setTyped(null)
    } catch (error) {
      setWrong(messageOf(error))
    }
  }
  return (
    <Card title="Default model">
      <div className="flex max-w-xl flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <ModelChoice
            label="Default model"
            value={value}
            empty="None"
            providers={swaps.providers}
            disabled={!dock.canEdit}
            onChange={setTyped}
          />
        </div>
        {value !== before && (
          <Button
            disabled={!!value && !isWhole(value)}
            onClick={() => void save()}
          >
            Save
          </Button>
        )}
      </div>
      <Problem>{wrong}</Problem>
    </Card>
  )
}
