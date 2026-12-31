// Another model than the one in an agent's code. agent-dock puts it into the requests, so the code stays as it is.
import { PlusIcon, ReplaceIcon, Trash2Icon } from "lucide-react"
import { useEffect, useId, useState } from "react"

import { Card, Field, Problem } from "@/components/form"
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
  base?: string
  custom?: boolean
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
  const [adding, setAdding] = useState(false)
  const [confirmDel, setConfirmDel] = useState("")
  const [pid, setPid] = useState("")
  const [pname, setPname] = useState("")
  const [pbase, setPbase] = useState("")
  const [pvar, setPvar] = useState("")
  if (!swaps) return <Problem>{problem}</Problem>
  const before = swaps.usual ?? ""
  const value = typed ?? before
  const custom = swaps.providers.filter((p) => p.custom)
  const save = async () => {
    setWrong("")
    try {
      setSwaps(await send<Swaps>("PUT", "/swaps", { usual: value }))
      setTyped(null)
    } catch (error) {
      setWrong(messageOf(error))
    }
  }
  const addProvider = async () => {
    setWrong("")
    try {
      const slug =
        pid.trim() ||
        pname
          .trim()
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-|-$/g, "")
      setSwaps(
        await send<Swaps>("PUT", "/swaps/providers", {
          id: slug,
          name: pname.trim() || slug,
          base: pbase.trim(),
          variable: pvar.trim() || null,
        })
      )
      setPid("")
      setPname("")
      setPbase("")
      setPvar("")
      setAdding(false)
    } catch (error) {
      setWrong(messageOf(error))
    }
  }
  const delProvider = async (id: string) => {
    setWrong("")
    try {
      setSwaps(await send<Swaps>("DELETE", "/swaps/providers", { id }))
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
      {custom.length > 0 && (
        <ul className="divide-y rounded-lg bg-well">
          {custom.map((one) => (
            <li
              key={one.id}
              className="flex flex-wrap items-center gap-2 px-3 py-2 text-xs"
            >
              <span className="font-medium">{one.name}</span>
              <span className="font-mono text-muted-foreground">
                {one.id}
              </span>
              <span className="min-w-0 flex-1 truncate font-mono text-muted-foreground">
                {one.base}
                {one.variable ? ` · ${one.variable}` : ""}
              </span>
              {dock.canEdit &&
                (confirmDel === one.id ? (
                  <span className="flex items-center gap-1">
                    <Button
                      variant="destructive"
                      size="sm"
                      onClick={() => {
                        setConfirmDel("")
                        void delProvider(one.id)
                      }}
                    >
                      Remove
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setConfirmDel("")}
                    >
                      Cancel
                    </Button>
                  </span>
                ) : (
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    title="Remove"
                    aria-label={`Remove ${one.name}`}
                    onClick={() => setConfirmDel(one.id)}
                  >
                    <Trash2Icon />
                  </Button>
                ))}
            </li>
          ))}
        </ul>
      )}
      {dock.canEdit &&
        (adding ? (
          <form
            className="grid max-w-xl gap-3 rounded-lg bg-well p-3"
            onSubmit={(e) => {
              e.preventDefault()
              void addProvider()
            }}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name">
                {(id) => (
                  <Input
                    id={id}
                    required
                    placeholder="LM Studio"
                    value={pname}
                    onChange={(e) => setPname(e.target.value)}
                  />
                )}
              </Field>
              <Field label="Key variable">
                {(id) => (
                  <Input
                    id={id}
                    className="font-mono text-xs"
                    placeholder="Optional, e.g. TOGETHER_API_KEY"
                    value={pvar}
                    onChange={(e) => setPvar(e.target.value)}
                  />
                )}
              </Field>
            </div>
            <Field label="OpenAI-compatible address">
              {(id) => (
                <Input
                  id={id}
                  required
                  className="font-mono text-xs"
                  placeholder="https://api.example.com/v1"
                  value={pbase}
                  onChange={(e) => setPbase(e.target.value)}
                />
              )}
            </Field>
            <div className="flex gap-2">
              <Button type="submit" size="sm">
                Add provider
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setAdding(false)}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <Button
            variant="outline"
            size="sm"
            className="justify-self-start"
            onClick={() => setAdding(true)}
          >
            <PlusIcon /> Add OpenAI-compatible provider
          </Button>
        ))}
      <Problem>{wrong}</Problem>
    </Card>
  )
}
