import { useEffect, useState } from "react"

import { Card, Field, Problem, Quiet } from "@/components/form"
import { AgentKeys } from "@/components/keys"
import { ModelPicker } from "@/components/model-picker"
import { FolderField, Path } from "@/components/folder-field"
import { Naming } from "@/components/naming"
import { ToolServers } from "@/components/tool-servers"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock, type Form } from "@/lib/dock"
import { idFrom, inFolder } from "@/lib/new-agent"
import { go, linkTo } from "@/lib/route"
import type { Agent, Inside } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Loaded = Form["loaded"]
/** As in agent.yaml. */
const written = (e: Inside["env"][number]) =>
  e.key === e.name ? e.name : `${e.name}=${e.key}`
const LISTS = ["models", "env"]
const listOf = (text: string) =>
  text
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean)
/** As in agent.yaml: `deepseek`, or `deepseek=OTHER_KEY`. */
const connectionOf = (c: Inside["connection"]) =>
  !c ? "" : c.key === c.variable ? c.id : `${c.id}=${c.key}`

export function SettingsTab({ agent }: { agent: Agent }) {
  useWatched(dock)
  const look = dock.look(agent.id)
  const inside = look?.busy ? null : look?.inside
  const [fresh, setLoaded] = useState<Loaded | null>(null)
  const [problem, setProblem] = useState("")
  // What a person is typing is not taken away, also not by a look at another part.
  const typed = dock.forms.get(agent.id)
  const loaded = typed?.loaded ?? fresh
  useEffect(() => {
    if (!inside) return
    let current = true
    get<{ version: string }>(filePath(agent.id, "agent.yaml")).then(
      ({ version }) => current && setLoaded({ agent, inside, version }),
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
      <div className="grid max-w-4xl gap-4 p-4">
        <Settings key={loaded.version} {...loaded} />
        <AgentKeys
          key={`${agent.id} keys`}
          id={agent.id}
          version={agent.version}
          env={loaded.inside.env}
          connection={loaded.inside.connection}
        />
        <ToolServers key={`${agent.id} mcp`} agent={agent} />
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

function Settings(loaded: Loaded) {
  const { agent, inside, version } = loaded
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
    env: inside.env.map(written).join(", "),
    connection: connectionOf(inside.connection),
    runs_in: inside.runs_in ?? "",
    ...Object.fromEntries(
      extra.map(({ name }) => [
        name,
        String((inside as Record<string, unknown>)[name] ?? ""),
      ])
    ),
  }))
  const values = dock.forms.get(agent.id)?.values ?? before
  const [problem, setProblem] = useState("")
  const [saving, setSaving] = useState(false)
  const changed = Object.keys(values).filter((k) => values[k] !== before[k])
  const set = (name: string, value: string) => change({ [name]: value })
  const change = (some: Record<string, string>) => {
    const next = { ...values, ...some }
    const differs = Object.keys(next).some((k) => next[k] !== before[k])
    dock.keepForm(agent.id, differs ? { loaded, values: next } : null)
  }
  const [connected, connectedKey] = values.connection.split("=")
  /** The key goes along: a connection has it instead of the agent, or the other way round. */
  const connect = (id: string) => {
    const variableOf = (id: string) =>
      dock.connections.find((p) => p.id === id)?.variable
    const before = variableOf(connected)
    let env = listOf(values.env)
    if (before) env.push(connectedKey ? `${before}=${connectedKey}` : before)
    const variable = variableOf(id)
    const mine = env.find((e) => e.split("=")[0] === variable)
    env = env.filter((e) => e !== mine)
    const key = mine?.split("=")[1]
    change({ connection: key ? `${id}=${key}` : id, env: env.join(", ") })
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
            LISTS.includes(k) ? listOf(values[k]) : values[k],
          ])
        )
        try {
          await send("PUT", of(agent.id, "/settings"), {
            version,
            values: wanted,
          })
          setProblem("")
          dock.keepForm(agent.id, null)
          await dock.refresh()
        } catch (error) {
          setProblem(messageOf(error))
        }
        setSaving(false)
      }}
    >
      <Group title="About">
        {text("name", "Name", { placeholder: agent.id, plain: true })}
        {text("description", "Description", { plain: true })}
        <Field
          label="Runs in"
          note={
            values.runs_in
              ? "It cannot reach your files. It needs Agentry Sandbox and its key"
              : "It can do whatever you can"
          }
        >
          {(id) => (
            <NativeSelect
              id={id}
              className="w-full"
              value={values.runs_in}
              disabled={!canEdit}
              onChange={(e) => set("runs_in", e.target.value)}
            >
              <NativeSelectOption value="">This computer</NativeSelectOption>
              {dock.places.map((p) => (
                <NativeSelectOption key={p.id} value={p.id}>
                  {p.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </Field>
      </Group>
      {extra.length > 0 && (
        <Group title={kind.name}>
          {extra.map(({ name, label, hint, choices, folder }) =>
            choices.length ? (
              <Field key={name} label={label}>
                {(id) => (
                  <NativeSelect
                    id={id}
                    className="w-full"
                    value={values[name]}
                    disabled={!canEdit}
                    onChange={(e) => set(name, e.target.value)}
                  >
                    {choices.map((c) => (
                      <NativeSelectOption key={c.id} value={c.id}>
                        {c.name}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                )}
              </Field>
            ) : folder ? (
              <Field key={name} label={label} className="sm:col-span-2">
                {(id) => (
                  <FolderField
                    id={id}
                    disabled={!canEdit}
                    value={values[name]}
                    onChange={(path) => set(name, path)}
                    base={inFolder(dock.agentsDir, agent.id)}
                    empty={
                      <>
                        Empty, so it works in{" "}
                        <Path>{inFolder(dock.agentsDir, agent.id, hint)}</Path>
                      </>
                    }
                  />
                )}
              </Field>
            ) : (
              text(name, label, { placeholder: hint })
            )
          )}
        </Group>
      )}
      <Group title="Model and keys">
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
        {text("env", "Key variables", {
          note: "Names of environment variables, not the keys",
        })}
        {kind.connects && (
          <Field
            label="Connection"
            note={
              connected
                ? "agent-dock keeps the key, passes on what the agent asks its model, and counts the tokens"
                : "The agent gets its keys and asks its model itself"
            }
          >
            {(id) => (
              <NativeSelect
                id={id}
                className="w-full"
                value={connected}
                disabled={!canEdit}
                onChange={(e) => connect(e.target.value)}
              >
                <NativeSelectOption value="">None</NativeSelectOption>
                {dock.connections.map((p) => (
                  <NativeSelectOption key={p.id} value={p.id}>
                    {p.name}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            )}
          </Field>
        )}
      </Group>
      {kind.input_label && (
        <Group title="Messages">
          {text("input", kind.input_label, { placeholder: inside.input })}
          {text("output", "Field the reply comes from", {
            placeholder: inside.output,
            off: !kind.output,
          })}
        </Group>
      )}
      <Problem>{problem}</Problem>
      {canEdit && (
        <div className="flex gap-2">
          <Button type="submit" disabled={!changed.length || saving}>
            Save
          </Button>
          {changed.length > 0 && (
            <Button
              variant="ghost"
              disabled={saving}
              onClick={() => {
                setProblem("")
                dock.keepForm(agent.id, null)
              }}
            >
              Undo changes
            </Button>
          )}
        </div>
      )}
    </form>
  )
}

const Group = (props: { title: string; children: React.ReactNode }) => (
  <Card title={props.title} className="sm:grid-cols-2">
    {props.children}
  </Card>
)

function Facts({ agent, inside }: { agent: Agent; inside: Inside }) {
  const { code, settings } = dock.kindOf(agent)
  const python = code && !settings?.some((s) => s.name === "command") // its packages are ours to install
  const fact = (name: string, value: React.ReactNode) => (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="min-w-0 font-mono text-xs leading-5 wrap-anywhere">
        {value}
      </dd>
    </>
  )
  return (
    <Card title="What it has">
      <dl className="grid grid-cols-[6rem_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
        {fact("Folder", inFolder(dock.agentsDir, agent.id))}
        {python && fact("Entry", inside.entry || "–")}
        {python &&
          fact(
            "Packages",
            inside.packages
              ? inside.packages.map((p) => <div key={p}>{p}</div>)
              : "those of agent-dock"
          )}
      </dl>
    </Card>
  )
}

function Copy({ agent }: { agent: Agent }) {
  const [form, setForm] = useState(() => {
    const name = `${agent.name} copy`
    return { name, id: idFrom(name), idTyped: false }
  })
  const [problem, setProblem] = useState("")
  return (
    <Card title="Duplicate">
      <form
        autoComplete="off"
        className="grid gap-4"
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
        <Naming value={form} onChange={setForm} />
        <Problem>{problem}</Problem>
        <Button type="submit" variant="outline" className="justify-self-start">
          Duplicate
        </Button>
      </form>
    </Card>
  )
}

function Delete({ agent }: { agent: Agent }) {
  const [typed, setTyped] = useState("")
  const [problem, setProblem] = useState("")
  return (
    <Card title="Delete">
      <form
        autoComplete="off"
        className="grid gap-4"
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
    </Card>
  )
}
