import { useEffect, useRef, useState } from "react"

import { Field, Problem, Quiet } from "@/components/form"
import { ModelPicker } from "@/components/model-picker"
import { Naming } from "@/components/naming"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { idFrom } from "@/lib/new-agent"
import { go, linkTo } from "@/lib/route"
import type { Agent, Inside } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Loaded = { agent: Agent; inside: Inside; version: string }
const LISTS = ["models", "env"]

export function SettingsTab({ agent }: { agent: Agent }) {
  useWatched(dock)
  const look = dock.look(agent.id)
  const inside = look?.busy ? null : look?.inside
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [problem, setProblem] = useState("")
  const typing = useRef(false)
  useEffect(() => {
    // What a person is typing is not taken away.
    if (!inside || typing.current) return
    let current = true
    get<{ version: string }>(filePath(agent.id, "agent.yaml")).then(
      ({ version }) =>
        current && !typing.current && setLoaded({ agent, inside, version }),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
    // `agent` is a new object every two seconds; its version says when it changed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent.id, agent.version, inside])

  if (!loaded) return <Quiet>{problem || look?.problem || "Loading…"}</Quiet>
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-8 p-4">
        <Settings
          key={loaded.version}
          {...loaded}
          onTyping={(on) => (typing.current = on)}
        />
        <Facts agent={loaded.agent} inside={loaded.inside} />
        {dock.canEdit && (
          <>
            <Copy key={agent.name} agent={agent} />
            <Delete agent={agent} />
          </>
        )}
      </div>
    </div>
  )
}

function Settings(props: Loaded & { onTyping: (on: boolean) => void }) {
  const { agent, inside, version } = props
  const { canEdit } = dock
  const kind = dock.kindOf(agent)
  const extra = kind.settings ?? []
  const [before] = useState<Record<string, string>>(() => ({
    name: agent.name === agent.id ? "" : agent.name,
    description: agent.description,
    model: agent.model ?? "",
    models: agent.models.join(", "),
    input: inside.input_setting ?? "",
    output: inside.output_setting ?? "",
    env: inside.env.map((e) => e.name).join(", "),
    ...Object.fromEntries(
      extra.map(({ name }) => [
        name,
        String((inside as Record<string, unknown>)[name] ?? ""),
      ])
    ),
  }))
  const [values, setValues] = useState(before)
  const [problem, setProblem] = useState("")
  const [saving, setSaving] = useState(false)
  const changed = Object.keys(values).filter((k) => values[k] !== before[k])
  const set = (name: string, value: string) => {
    const next = { ...values, [name]: value }
    setValues(next)
    props.onTyping(Object.keys(next).some((k) => next[k] !== before[k]))
  }
  const text = (
    name: string,
    label: string,
    more: {
      note?: string | null
      placeholder?: string
      plain?: boolean
      off?: boolean
    } = {}
  ) => (
    <Field key={name} label={label} note={more.note}>
      {(id) => (
        <Input
          id={id}
          value={values[name]}
          placeholder={more.placeholder}
          disabled={!canEdit || more.off}
          className={more.plain ? undefined : "font-mono text-xs"}
          onChange={(e) => set(name, e.target.value)}
        />
      )}
    </Field>
  )
  const program = inside.models?.length ? inside.models : null
  return (
    <form
      autoComplete="off"
      className="grid gap-4"
      onSubmit={async (e) => {
        e.preventDefault()
        setSaving(true)
        const wanted = Object.fromEntries(
          changed.map((k) => [
            k,
            LISTS.includes(k)
              ? values[k]
                  .split(",")
                  .map((v) => v.trim())
                  .filter(Boolean)
              : values[k],
          ])
        )
        try {
          await send("PUT", of(agent.id, "/settings"), {
            version,
            values: wanted,
          })
          props.onTyping(false)
          setProblem("")
          await dock.refresh()
        } catch (error) {
          setProblem(messageOf(error))
        }
        setSaving(false)
      }}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {text("name", "Name", { placeholder: agent.id, plain: true })}
        {text("description", "Description", { plain: true })}
        {program ? (
          <Field label="Default model">
            {() => (
              <ModelPicker
                variant="outline"
                models={program}
                value={values.model}
                empty="What the program chooses"
                disabled={!canEdit}
                onChange={(id) => set("model", id)}
              />
            )}
          </Field>
        ) : (
          text("model", "Default model")
        )}
        {text("models", "Models to choose from", {
          note: program
            ? "Empty: all that the program has"
            : "With commas in between",
        })}
        {kind.input_label &&
          text("input", kind.input_label, { placeholder: inside.input })}
        {kind.input_label &&
          text("output", "Field the reply comes from", {
            placeholder: inside.output,
            off: !kind.output,
          })}
        {extra.map(({ name, label, hint }) =>
          text(name, label, { placeholder: hint })
        )}
        {text("env", "Key variables", {
          note: "Names of environment variables, not the keys",
        })}
      </div>
      <Problem>{problem}</Problem>
      {canEdit && (
        <Button
          type="submit"
          className="justify-self-start"
          disabled={!changed.length || saving}
        >
          Save
        </Button>
      )}
    </form>
  )
}

function Facts({ agent, inside }: { agent: Agent; inside: Inside }) {
  const { code } = dock.kindOf(agent)
  const fact = (name: string, value: React.ReactNode) => (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="min-w-0 font-mono text-xs leading-5 wrap-anywhere">
        {value}
      </dd>
    </>
  )
  return (
    <dl className="grid grid-cols-[6rem_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
      {fact(
        "Keys",
        inside.env.length
          ? inside.env.map((e) => (
              <div key={e.name}>
                {e.name}{" "}
                <span className={e.set ? "text-ok" : "text-warn"}>
                  {e.set ? "set" : "not set"}
                </span>
              </div>
            ))
          : "none"
      )}
      {fact("Folder", `agents/${agent.id}`)}
      {code && fact("Entry", inside.entry || "–")}
      {code &&
        fact(
          "Packages",
          inside.packages
            ? inside.packages.map((p) => <div key={p}>{p}</div>)
            : "those of agent-dock"
        )}
    </dl>
  )
}

function Copy({ agent }: { agent: Agent }) {
  const [form, setForm] = useState(() => {
    const name = `${agent.name} copy`
    return { name, id: idFrom(name), idTyped: false }
  })
  const [problem, setProblem] = useState("")
  return (
    <form
      autoComplete="off"
      className="grid gap-4 border-t pt-6"
      onSubmit={async (e) => {
        e.preventDefault()
        const { id, name } = form
        try {
          await send("POST", of(agent.id, "/duplicate"), { id, name })
          await dock.refresh()
          go(linkTo(id))
        } catch (error) {
          setProblem(messageOf(error))
        }
      }}
    >
      <h3 className="text-sm font-semibold">Duplicate</h3>
      <Naming value={form} onChange={setForm} />
      <Problem>{problem}</Problem>
      <Button type="submit" variant="outline" className="justify-self-start">
        Duplicate
      </Button>
    </form>
  )
}

function Delete({ agent }: { agent: Agent }) {
  const [typed, setTyped] = useState("")
  const [problem, setProblem] = useState("")
  return (
    <form
      autoComplete="off"
      className="grid gap-4 border-t pt-6"
      onSubmit={async (e) => {
        e.preventDefault()
        try {
          await send("DELETE", of(agent.id), { confirm: typed })
          dock.forget(agent.id)
          go("#/")
          await dock.refresh()
        } catch (error) {
          setProblem(messageOf(error))
        }
      }}
    >
      <h3 className="text-sm font-semibold">Delete</h3>
      <Field
        label={`Type ${agent.name}`}
        note="The folder and its conversations move to the trash folder in the state folder."
      >
        {(id) => (
          <Input
            id={id}
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
        )}
      </Field>
      <Problem>{problem}</Problem>
      <Button
        type="submit"
        variant="destructive"
        className="justify-self-start"
        disabled={typed !== agent.name}
      >
        Delete agent
      </Button>
    </form>
  )
}
