import { useEffect, useRef, useState } from "react"

import { Card, Check, Field, Problem, Quiet } from "@/components/form"
import { isWhole, ModelSwap, type SwapTo } from "@/components/ai-model"
import { AgentKeys } from "@/components/keys"
import { ModelPicker } from "@/components/model-picker"
import { FolderField, Path } from "@/components/folder-field"
import { FieldTable } from "@/components/object-form"
import { Naming } from "@/components/naming"
import { OtherAgents } from "@/components/mates"
import { PageTools } from "@/components/page-settings"
import { SiteList } from "@/components/site-list"
import { ToolServers } from "@/components/tool-servers"
import { Variables } from "@/components/variables"
import { Needs } from "@/components/needs"
import { Skills } from "@/components/skills"
import { WebServer } from "@/components/web-server"
import { PartChoice } from "@/components/parts"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { sizeOf } from "@/lib/attachments"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock, type Form } from "@/lib/dock"
import { money } from "@/lib/format"
import { idFrom, inFolder } from "@/lib/new-agent"
import { rowsOf, yamlOf, type Row } from "@/lib/objects"
import { pageToolsOf, pageToolsYaml, type PageTool } from "@/lib/page-tools"
import { go, linkTo } from "@/lib/route"
import type { Agent, Inside, Limits } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Loaded = Form["loaded"]
/** As in agent.yaml. */
const written = (e: Inside["env"][number]) =>
  e.key === e.name ? e.name : `${e.name}=${e.key}`
const SEEN = [
  { type: "image/*", name: "Pictures" },
  { type: "application/pdf", name: "PDF" },
]
const LISTS = ["models", "env", "accepts"]
const LIMITS = ["minutes", "tokens", "money", "at_once", "waiting"]
const OBJECTS = ["takes", "returns", "page_state"] as const
const NETWORK = ["network", "sites"]
const CHECK = ["check_on", "check_judge", "check_rounds"]
const SHOWS = ["shows_state", "shows_tools", "shows_reasoning"]
const listOf = (text: string) =>
  text
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean)
/** As in agent.yaml: `deepseek`, or `deepseek=OTHER_KEY`. */
const connectionOf = (c: Inside["connection"]) =>
  !c ? "" : c.key === c.variable ? c.id : `${c.id}=${c.key}`

export function SettingsTab({ agent, part }: { agent: Agent; part?: string }) {
  useWatched(dock)
  const look = dock.look(agent.id)
  const full = look?.busy ? null : look?.inside
  const [fresh, setLoaded] = useState<Loaded | null>(null)
  const [problem, setProblem] = useState("")
  // What a person is typing is not taken away, also not by a look at another part.
  const typed = dock.forms.get(agent.id)
  const loaded = typed?.loaded ?? fresh
  useEffect(() => {
    let current = true
    // What agent.yaml says comes at once, also while the agent installs, loads or cannot load.
    Promise.all([
      get<Inside>(of(agent.id, "/inside?about=1")),
      get<{ version: string }>(filePath(agent.id, "agent.yaml")),
    ]).then(
      ([about, { version }]) =>
        current &&
        setLoaded({
          agent,
          inside: { ...full, ...about, ok: full?.ok ?? about.ok },
          version,
        }),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
    // `agent` is a new object every two seconds; its version says when it changed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent.id, agent.version, full])

  if (!loaded) return <Quiet>{problem || "Loading…"}</Quiet>
  return <SettingsSections agent={agent} loaded={loaded} part={part} />
}

type Section = "general" | "tools" | "keys" | "manage"
const SECTIONS: Section[] = ["general", "tools", "keys", "manage"]

function SettingsSections({
  agent,
  loaded,
  part,
}: {
  agent: Agent
  loaded: Loaded
  part?: string
}) {
  const kind = dock.kindOf(agent)
  const hasTools = kind.here !== false || kind.code !== false
  const fromPart = (p?: string): Section | null => {
    if (p === "variables") return "general"
    if (p === "app" && hasTools) return "tools"
    if (p && SECTIONS.includes(p as Section)) return p as Section
    return null
  }
  const [section, setSection] = useState<Section>(
    () => fromPart(part) ?? "general"
  )
  useEffect(() => {
    const next = fromPart(part)
    if (next) setSection(next)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [part, hasTools])

  const generalDirty = dock.forms.has(agent.id)
  const mcpDirty = dock.typing.has(`${agent.id} mcp`)
  const tabs: { id: Section; label: string; dirty?: boolean }[] = [
    { id: "general", label: "General & model", dirty: generalDirty },
    ...(hasTools
      ? [{ id: "tools" as const, label: "Tools & integrations", dirty: mcpDirty }]
      : []),
    { id: "keys", label: "Keys & facts" },
    ...(dock.canEdit ? [{ id: "manage" as const, label: "Manage" }] : []),
  ]
  const active = tabs.some((t) => t.id === section) ? section : "general"
  const pick = (next: Section) => {
    setSection(next)
    go(linkTo(agent.id, "settings", next === "general" ? undefined : next), true)
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 border-b px-4 py-2">
        <div
          role="tablist"
          aria-label="Settings sections"
          className="flex flex-wrap items-center gap-1"
          onKeyDown={(e) => {
            const i = tabs.findIndex((t) => t.id === active)
            if (i < 0) return
            let next = -1
            if (e.key === "ArrowRight") next = (i + 1) % tabs.length
            else if (e.key === "ArrowLeft")
              next = (i - 1 + tabs.length) % tabs.length
            else if (e.key === "Home") next = 0
            else if (e.key === "End") next = tabs.length - 1
            if (next < 0) return
            e.preventDefault()
            const target = tabs[next].id
            pick(target)
            document.getElementById(`settings-tab-${target}`)?.focus()
          }}
        >
          {tabs.map((t) => (
            <Button
              key={t.id}
              id={`settings-tab-${t.id}`}
              type="button"
              role="tab"
              tabIndex={active === t.id ? 0 : -1}
              aria-selected={active === t.id}
              aria-controls={`settings-panel-${t.id}`}
              variant={active === t.id ? "secondary" : "ghost"}
              size="sm"
              onClick={() => pick(t.id)}
            >
              {t.label}
              {t.dirty && (
                <span
                  role="img"
                  aria-label="Unsaved"
                  title="Unsaved"
                  className="ml-1 size-1.5 rounded-full bg-warn"
                />
              )}
            </Button>
          ))}
        </div>
      </div>
      <div
        id={`settings-panel-${active}`}
        role="tabpanel"
        aria-labelledby={`settings-tab-${active}`}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        <div className="grid max-w-4xl gap-4 p-4">
          {active === "general" && (
            <>
              <Variables
                key={`${agent.id} env`}
                id={agent.id}
                version={agent.version}
                open={part === "variables"}
              />
              <Settings key={loaded.version} {...loaded} />
            </>
          )}
          {active === "tools" && (
            <>
              {kind.here !== false && (
                <>
                  <ToolServers key={`${agent.id} mcp`} agent={agent} />
                  <OtherAgents key={`${agent.id} mates`} agent={agent} />
                </>
              )}
              {kind.code !== false && (
                <Skills id={agent.id} version={agent.version} />
              )}
              {kind.code !== false && kind.here !== false && (
                <>
                  <Needs
                    key={`${agent.id} needs`}
                    id={agent.id}
                    name={agent.name}
                    version={agent.version}
                  />
                  <WebServer
                    key={`${agent.id} server`}
                    id={agent.id}
                    shown={part === "app"}
                    version={agent.version}
                  />
                </>
              )}
            </>
          )}
          {active === "keys" && (
            <>
              <AgentKeys
                key={`${agent.id} keys`}
                id={agent.id}
                version={agent.version}
                env={loaded.inside.env}
                connection={loaded.inside.connection}
              />
              <Facts agent={loaded.agent} inside={loaded.inside} />
            </>
          )}
          {active === "manage" && dock.canEdit && (
            <>
              {agent.linked && <CopyIn agent={agent} />}
              <Copy key={agent.name} agent={agent} />
              <Delete agent={agent} />
            </>
          )}
        </div>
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
    model: inside.code_model ?? (inside.swap ? "" : (agent.model ?? "")),
    swap: JSON.stringify(inside.swap?.to ?? ""),
    models: agent.models.join(", "),
    input: inside.input_setting ?? "",
    output: inside.output_setting ?? "",
    env: [...inside.env.map(written), ...(inside.swap?.held ?? [])].join(", "),
    connection: connectionOf(inside.connection),
    runs_in: inside.runs_in ?? "",
    network: !inside.network ? "" : inside.network.length ? "some" : "none",
    sites: (inside.network ?? []).join(", "),
    shows_state: inside.shows.state.join(", "),
    shows_tools: inside.shows.tools.join(", "),
    shows_reasoning: inside.shows.reasoning ? "yes" : "",
    page_state: JSON.stringify(rowsOf(inside.page_state.fields)),
    page_tools: JSON.stringify(pageToolsOf(inside)),
    minutes: String(inside.limits.minutes ?? ""),
    tokens: String(inside.limits.tokens ?? ""),
    money: String(inside.limits.money ?? ""),
    at_once: String(inside.limits.at_once ?? ""),
    waiting: String(inside.limits.waiting ?? ""),
    record: inside.record ? "yes" : "",
    memory:
      inside.memory === "memdock" ||
      (typeof inside.memory === "object" &&
        inside.memory !== null &&
        inside.memory.backend === "memdock")
        ? "memdock"
        : inside.memory
          ? "yes"
          : "",
    memdock_url:
      typeof inside.memory === "object" && inside.memory !== null
        ? (inside.memory.url ?? "")
        : "",
    memdock_namespace:
      typeof inside.memory === "object" && inside.memory !== null
        ? (inside.memory.namespace ?? "")
        : "",
    memdock_token:
      typeof inside.memory === "object" && inside.memory !== null
        ? (inside.memory.token ?? "")
        : "",
    check_on: inside.check ? "yes" : "",
    check_judge: inside.check?.judge ?? "",
    check_rounds: String(inside.check?.rounds ?? 3),
    accepts: inside.accepts.join(", "),
    takes: JSON.stringify(rowsOf(inside.takes.fields)),
    returns: JSON.stringify(rowsOf(inside.returns.fields)),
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
  const [saved, setSaved] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const problemRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!saved) return
    const t = setTimeout(() => setSaved(false), 2500)
    return () => clearTimeout(t)
  }, [saved])
  const changed = Object.keys(values).filter((k) => values[k] !== before[k])
  useEffect(() => {
    if (!canEdit || !changed.length) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "s" || e.shiftKey || e.altKey) return
      if (!(e.metaKey || e.ctrlKey)) return
      e.preventDefault()
      if (!saving) formRef.current?.requestSubmit()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [canEdit, changed.length, saving])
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
  const objects = (
    name: (typeof OBJECTS)[number],
    label: string,
    empty: string
  ) =>
    inside[name].short ? (
      <FieldTable
        label={label}
        empty={empty}
        loose={name === "page_state"}
        rows={JSON.parse(values[name]) as Row[]}
        disabled={!canEdit}
        onChange={(rows) => set(name, JSON.stringify(rows))}
      />
    ) : (
      <div className="grid content-start gap-1.5">
        <p className="text-xs font-medium text-muted-foreground">{label}</p>
        <p className="text-sm">
          {inside[name].fields.map((f) => f.name).join(", ")}. This is a JSON
          Schema in{" "}
          <a
            className="underline underline-offset-3"
            href={linkTo(agent.id, "code", "agent.yaml")}
          >
            agent.yaml
          </a>
          . Change it there.
        </p>
      </div>
    )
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
  const fenced = values.runs_in === "fence"
  const place = dock.places.find((p) => p.id === values.runs_in)
  const fenceOff = dock.places.find((p) => p.id === "fence")?.off
  return (
    <form
      ref={formRef}
      autoComplete="off"
      className="grid gap-4"
      onSubmit={async (e) => {
        e.preventDefault()
        const wanted: Record<string, unknown> = {}
        try {
          for (const name of OBJECTS)
            if (changed.includes(name))
              wanted[name] = yamlOf(JSON.parse(values[name]) as Row[])
          if (changed.includes("page_tools"))
            wanted.page_tools = pageToolsYaml(
              JSON.parse(values.page_tools) as PageTool[]
            )
          if (changed.some((k) => [...NETWORK, "runs_in"].includes(k))) {
            const sites = listOf(values.sites)
            const fenced = values.runs_in === "fence"
            const some = !fenced && values.network === "some"
            if (values.runs_in && some && !sites.length)
              throw new Error("Name at least one address it may reach")
            wanted.network = !values.runs_in
              ? ""
              : values.network === "none"
                ? "none"
                : fenced
                  ? sites.length
                    ? sites
                    : ""
                  : some
                    ? sites
                    : ""
          }
          if (changed.some((k) => CHECK.includes(k))) {
            // What only agent.yaml can say stays.
            const more = Object.fromEntries(
              Object.entries(inside.check ?? {}).filter(
                ([name]) => !["judge", "rounds"].includes(name)
              )
            )
            const judge = values.check_judge.trim()
            if (values.check_on && !judge && !Object.keys(more).length)
              throw new Error("Say what a right answer does")
            wanted.check = values.check_on
              ? {
                  ...(judge ? { judge } : {}),
                  ...more,
                  rounds: Number(values.check_rounds),
                }
              : {}
          }
          if (changed.includes("swap")) {
            const to = JSON.parse(values.swap) as SwapTo
            const named = typeof to === "string" ? [to] : Object.values(to)
            if (to && !named.every(isWhole))
              throw new Error("Choose the name of the model too")
            wanted.swap = to
          }
          if (changed.some((k) => SHOWS.includes(k))) {
            const state = listOf(values.shows_state)
            const tools = listOf(values.shows_tools)
            wanted.shows = {
              ...(state.length ? { state } : {}),
              ...(tools.length ? { tools } : {}),
              ...(values.shows_reasoning ? { reasoning: true } : {}),
            }
          }
        } catch (error) {
          setProblem(messageOf(error))
          requestAnimationFrame(() =>
            problemRef.current?.scrollIntoView({ block: "nearest" })
          )
          return
        }
        const MEMORY_KEYS = [
          "memory",
          "memdock_url",
          "memdock_namespace",
          "memdock_token",
        ]
        if (changed.some((k) => MEMORY_KEYS.includes(k))) {
          if (values.memory === "memdock") {
            const url = values.memdock_url.trim()
            const ns = values.memdock_namespace.trim()
            const tok = values.memdock_token.trim()
            if (
              (!url || url === "http://127.0.0.1:8765") &&
              (!ns || ns === agent.id) &&
              !tok
            ) {
              wanted.memory = "memdock"
            } else {
              const cfg: Record<string, string> = {
                backend: "memdock",
                url: url || "http://127.0.0.1:8765",
              }
              if (ns) cfg.namespace = ns
              if (tok) cfg.token = tok
              wanted.memory = cfg
            }
          } else {
            wanted.memory = values.memory === "yes"
          }
        }
        setSaving(true)
        const rest: Record<string, unknown> = Object.fromEntries(
          changed
            .filter(
              (k) =>
                ![
                  ...LIMITS,
                  ...NETWORK,
                  ...SHOWS,
                  ...CHECK,
                  ...MEMORY_KEYS,
                ].includes(k) && !(k in wanted)
            )
            .map((k) => [
              k,
              LISTS.includes(k)
                ? listOf(values[k])
                : k === "record"
                  ? !!values[k]
                  : values[k],
            ])
        )
        Object.assign(wanted, rest)
        if (changed.some((k) => LIMITS.includes(k)))
          wanted.limits = Object.fromEntries(
            LIMITS.filter((k) => values[k].trim()).map((k) => [
              k,
              Number(values[k]),
            ])
          )
        try {
          await send("PUT", of(agent.id, "/settings"), {
            version,
            values: wanted,
          })
          setProblem("")
          dock.keepForm(agent.id, null)
          setSaved(true)
          await dock.refresh()
        } catch (error) {
          setProblem(messageOf(error))
          requestAnimationFrame(() =>
            problemRef.current?.scrollIntoView({ block: "nearest" })
          )
        }
        setSaving(false)
      }}
    >
      <Group title="About">
        {text("name", "Name", { placeholder: agent.id, plain: true })}
        {text("description", "Description", { plain: true })}
        {kind.here !== false && (
          <Field
            label="Runs in"
            note={
              place?.off ??
              (fenced
                ? null
                : values.runs_in
                  ? null
                  : "It can do whatever you can")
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
                  <NativeSelectOption
                    key={p.id}
                    value={p.id}
                    disabled={!!p.off}
                  >
                    {p.name}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            )}
          </Field>
        )}
        {/* Why the fence cannot be chosen. */}
        {kind.here !== false && !place?.off && fenceOff && (
          <p className="self-end text-xs text-muted-foreground sm:col-span-2">
            {fenceOff}
          </p>
        )}
        {values.runs_in && (
          <Field
            label="It can reach"
            note={
              fenced
                ? null
                : values.network
                  ? null
                  : "Never this computer or your own network"
            }
          >
            {(id) => (
              <NativeSelect
                id={id}
                className="w-full"
                value={
                  fenced && values.network !== "none" ? "" : values.network
                }
                disabled={!canEdit}
                onChange={(e) => set("network", e.target.value)}
              >
                {fenced ? (
                  <NativeSelectOption value="">
                    Listed, asks for others
                  </NativeSelectOption>
                ) : (
                  <>
                    <NativeSelectOption value="">
                      The internet
                    </NativeSelectOption>
                    <NativeSelectOption value="some">
                      Only some addresses
                    </NativeSelectOption>
                  </>
                )}
                <NativeSelectOption value="none">Nothing</NativeSelectOption>
              </NativeSelect>
            )}
          </Field>
        )}
        {values.runs_in &&
          (fenced ? values.network !== "none" : values.network === "some") && (
            <div className="sm:col-span-2">
              <SiteList
                sites={listOf(values.sites)}
                disabled={!canEdit}
                onChange={(sites) => set("sites", sites.join(", "))}
              />
            </div>
          )}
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
      {kind.here !== false && (
        <Group title="Model and keys">
          {program ? (
            <Field label="Default model" group>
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
            text("model", "Default model in its code")
          )}
          {text("models", "Models to choose from", {
            note: program ? "Empty: all" : "Commas in between",
            placeholder:
              values.swap === '""' ? undefined : "deepseek/deepseek-chat",
          })}
          {text("env", "Variable names", { placeholder: "OPENAI_API_KEY" })}
          {kind.connects && (
            <Field
              label="Model that answers"
              group
              note={
                connected
                  ? "Disabled while a Connection is selected below."
                  : undefined
              }
              className="sm:col-span-2"
            >
              {() => (
                <ModelSwap
                  value={JSON.parse(values.swap) as SwapTo}
                  seen={inside.swap?.seen ?? []}
                  disabled={!canEdit || !!connected}
                  onChange={(to) => set("swap", JSON.stringify(to))}
                />
              )}
            </Field>
          )}
          {kind.connects && (
            <Field
              label="Connection"
              note={
                values.swap !== '""'
                  ? "Disabled while Model that answers is set above."
                  : undefined
              }
            >
              {(id, describedBy) => (
                <NativeSelect
                  id={id}
                  aria-describedby={describedBy}
                  className="w-full"
                  value={connected}
                  disabled={!canEdit || values.swap !== '""'}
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
      )}
      <Group title="Limits" folds>
        <Most
          name="minutes"
          label="Minutes per message"
          value={values.minutes}
          usual={inside.limits.usual.minutes}

          onChange={set}
        />
        <Most
          name="tokens"
          label="Tokens per day"
          value={values.tokens}
          usual={inside.limits.usual.tokens}
          note={<Used id={agent.id} connects={!!kind.connects} />}
          onChange={set}
        />
        <Most
          name="money"
          label="US dollars per month"
          value={values.money}
          usual={inside.limits.usual.money}
          note={<Paid id={agent.id} />}
          onChange={set}
        />
        <Most
          name="at_once"
          label="Messages at once"
          value={values.at_once}
          usual={inside.limits.usual.at_once}

          onChange={set}
        />
        <Most
          name="waiting"
          label="Messages that may wait"
          value={values.waiting}
          usual={null}

          onChange={set}
        />
      </Group>
      <Group title="Check each answer" folds>
        <div className="grid gap-1 text-sm sm:col-span-2">
          <Check
            checked={Boolean(values.check_on)}
            disabled={!canEdit || inside.takes.fields.length > 0}
            onChange={(yes) => set("check_on", yes ? "yes" : "")}
          >
            Send a wrong answer back
          </Check>
          {inside.takes.fields.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Not available for agents with structured input fields.
            </p>
          )}
        </div>
        {values.check_on && (
          <>
            <Field
              label="What a right answer does"
              className="sm:col-span-2"
              note={
                !inside.judge
                  ? "Needs a connection and a model"
                  : inside.judge.missing
                    ? `It needs ${inside.judge.missing}`
                    : `${inside.judge.model} of ${inside.judge.provider} reads each answer. This costs money`
              }
            >
              {(id) => (
                <Input
                  id={id}
                  value={values.check_judge}
                  placeholder="It names a source for every number"
                  disabled={!canEdit}
                  onChange={(e) => set("check_judge", e.target.value)}
                />
              )}
            </Field>
            <Field label="Answers at most" note="Tools may run again">
              {(id) => (
                <NativeSelect
                  id={id}
                  className="w-full"
                  value={values.check_rounds}
                  disabled={!canEdit}
                  onChange={(e) => set("check_rounds", e.target.value)}
                >
                  {[2, 3, 4, 5].map((n) => (
                    <NativeSelectOption key={n} value={String(n)}>
                      {n}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              )}
            </Field>
            {Object.keys(inside.check ?? {}).some(
              (k) => !["judge", "rounds"].includes(k)
            ) && (
              <p className="self-center text-xs text-muted-foreground">
                More of it is in{" "}
                <a
                  className="underline underline-offset-3"
                  href={linkTo(agent.id, "code", "agent.yaml")}
                >
                  agent.yaml
                </a>
              </p>
            )}
          </>
        )}
      </Group>
      {kind.input_label && (
        <Group title="Messages" folds>
          {text("input", kind.input_label, { placeholder: inside.input })}
          {text("output", "Field the reply comes from", {
            placeholder: inside.output,
            off: !kind.output,
          })}
        </Group>
      )}
      {kind.code && (
        <Group title="Input and output" folds>
          {objects("takes", "Fields of a message", "Text")}
          {objects("returns", "Fields of the reply", "Text")}
        </Group>
      )}
      {kind.here !== false && (
        <Group title="Web page" folds>
          {kind.state &&
            text("shows_state", "Values it sees", {
              placeholder: "plan, sources",
              note: "Commas in between",
            })}
          {text("shows_tools", "Tools it sees", {
            placeholder: "search",
            note: "Commas in between",
          })}
          {kind.state && objects("page_state", "Values it can change", "None")}
          <div className="text-sm sm:col-span-2">
            <Check
              checked={Boolean(values.shows_reasoning)}
              disabled={!canEdit}
              onChange={(yes) => set("shows_reasoning", yes ? "yes" : "")}
            >
              Show what the model thinks
            </Check>
          </div>
          <PageTools
            agent={agent.id}
            tools={JSON.parse(values.page_tools) as PageTool[]}
            disabled={!canEdit}
            onChange={(tools) => set("page_tools", JSON.stringify(tools))}
          />
        </Group>
      )}
      {kind.sees && kind.sees.length > 0 && (
        <Group title="Files" folds>
          <fieldset className="grid gap-2 text-sm sm:col-span-2">
            <legend className="mb-2 text-xs text-muted-foreground">
              Needs a model that can see
            </legend>
            {SEEN.filter((one) => kind.sees?.includes(one.type)).map((one) => {
              const now = listOf(values.accepts)
              return (
                <Check
                  key={one.type}
                  checked={now.includes(one.type)}
                  disabled={!canEdit}
                  onChange={(yes) =>
                    set(
                      "accepts",
                      (yes
                        ? [...now, one.type]
                        : now.filter((type) => type !== one.type)
                      ).join(", ")
                    )
                  }
                >
                  {one.name}
                </Check>
              )
            })}
          </fieldset>
        </Group>
      )}
      {kind.code && (
        <Group title="Runs" folds>
          <Field
            label="Input and output of steps, models and tools"
            note={values.record ? "Can hold private messages" : null}
          >
            {(id) => (
              <NativeSelect
                id={id}
                className="w-full"
                value={values.record}
                disabled={!canEdit}
                onChange={(e) => set("record", e.target.value)}
              >
                <NativeSelectOption value="">Not kept</NativeSelectOption>
                <NativeSelectOption value="yes">
                  Kept for some days
                </NativeSelectOption>
              </NativeSelect>
            )}
          </Field>
          <Field label="Memory">
            {(id) => (
              <NativeSelect
                id={id}
                className="w-full"
                value={values.memory}
                disabled={!canEdit}
                onChange={(e) => set("memory", e.target.value)}
              >
                <NativeSelectOption value="">Off</NativeSelectOption>
                <NativeSelectOption value="yes">
                  On (SQLite store)
                </NativeSelectOption>
                <NativeSelectOption value="memdock">
                  On (Memdock)
                </NativeSelectOption>
              </NativeSelect>
            )}
          </Field>
          {values.memory === "memdock" && (
            <>
              {text("memdock_url", "Memdock URL", {
                placeholder: "http://127.0.0.1:8765",
              })}
              {text("memdock_namespace", "Memdock namespace", {
                placeholder: agent.id,
              })}
              {text("memdock_token", "Memdock API key variable", {
                placeholder: "MEMDOCK_API_KEY (optional)",
              })}
            </>
          )}
          {canEdit && <Forget id={agent.id} />}
        </Group>
      )}
      <div ref={problemRef} />
      {canEdit && (changed.length > 0 || saved || problem) && (
        <div
          role="status"
          className="sticky bottom-0 z-10 grid gap-2 rounded-lg border bg-card px-4 py-3 shadow-panel"
        >
          <Problem>{problem}</Problem>
          <div className="flex flex-wrap items-center gap-2">
            {changed.length > 0 ? (
              <>
                <p className="mr-auto text-sm font-medium">
                  {changed.length === 1
                    ? "1 unsaved agent.yaml setting"
                    : `${changed.length} unsaved agent.yaml settings`}
                </p>
                <Button
                  type="button"
                  variant="ghost"
                  disabled={saving}
                  onClick={() => {
                    setProblem("")
                    dock.keepForm(agent.id, null)
                  }}
                >
                  Discard
                </Button>
                <Button type="submit" disabled={saving}>
                  {saving ? "Saving…" : "Save settings"}
                </Button>
              </>
            ) : (
              saved && <p className="text-sm text-ok">Saved</p>
            )}
          </div>
        </div>
      )}
    </form>
  )
}

/** Deletes what was kept of the steps. The runs stay. */
function Forget({ id }: { id: string }) {
  const [asked, setAsked] = useState(false)
  const [said, setSaid] = useState("")
  const [size, setSize] = useState(0)
  useEffect(() => {
    let current = true
    get<{ size: number }>(of(id, "/recorded")).then(
      (found) => current && setSize(found.size),
      () => {}
    )
    return () => {
      current = false
    }
  }, [id, said])
  const forget = async () => {
    try {
      const { runs } = await send<{ runs: number }>(
        "DELETE",
        of(id, "/recorded"),
        {}
      )
      setSaid(
        runs
          ? `Deleted from ${runs} ${runs === 1 ? "run" : "runs"}`
          : "Nothing was kept"
      )
    } catch (error) {
      setSaid(messageOf(error))
    }
    setAsked(false)
  }
  return (
    <div className="flex flex-wrap items-center gap-2 self-center">
      {asked ? (
        <>
          <Button
            type="button"
            size="sm"
            variant="destructive"
            onClick={() => void forget()}
          >
            Delete it
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => setAsked(false)}
          >
            Keep it
          </Button>
        </>
      ) : (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => {
            setSaid("")
            setAsked(true)
          }}
        >
          Delete what was kept{size > 0 && ` (${sizeOf(size)})`}
        </Button>
      )}
      <span role="status" className="text-xs text-muted-foreground">
        {said}
      </span>
    </div>
  )
}

/** A limit. Empty is the usual one, 0 is none. */
const Most = (props: {
  name: string
  label: string
  value: string
  usual: number | null
  note?: React.ReactNode
  onChange: (name: string, value: string) => void
}) => (
  <Field label={props.label} note={props.note}>
    {(id) => (
      <Input
        id={id}
        type="number"
        min={props.name === "at_once" ? 1 : 0}
        step={["minutes", "money"].includes(props.name) ? "any" : 1}
        value={props.value}
        placeholder={
          props.usual
            ? `${props.usual.toLocaleString()}, as usual here`
            : "No limit"
        }
        disabled={!dock.canEdit}
        onChange={(e) => props.onChange(props.name, e.target.value)}
      />
    )}
  </Field>
)

/** As they are now: it used more when a run ended. */
function useLimits(id: string) {
  const { runs } = useWatched(dock)
  const working = runs.filter((r) => r.agent === id).length
  const [limits, setLimits] = useState<Limits | null>(null)
  useEffect(() => {
    let current = true
    get<Inside>(of(id, "/inside")).then(
      (found) => current && setLimits(found.limits),
      () => {} // the rest of the page already says what is wrong
    )
    return () => {
      current = false
    }
  }, [id, working])
  return limits
}

function Paid({ id }: { id: string }) {
  const limits = useLimits(id)
  if (!limits) return "…"
  return (
    <>
      {money({ amount: limits.paid, currency: "USD" })} used this month. Counted
      with the prices under{" "}
      <a className="underline underline-offset-3" href="#/keys">
        Keys and accounts
      </a>
    </>
  )
}

/** What was used today, and when that is compared with the limit. */
function Used({ id, connects }: { id: string; connects: boolean }) {
  const limits = useLimits(id)
  if (!limits) return "…"
  const hint = connects ? ". With a connection, each request is checked" : ""
  const used = `${limits.used.toLocaleString()} used today`
  if (!limits.checked) return used
  return {
    call: `${used}. Each request to its model is checked. One that has begun may finish`,
    message: `${used}. Known only after a message, so then the next one is refused${hint}`,
    never: `Has no effect: this agent does not say how many tokens it uses${hint}`,
  }[limits.checked]
}

const Group = (props: {
  title: string
  folds?: boolean
  children: React.ReactNode
}) => (
  <Card title={props.title} folds={props.folds} className="sm:grid-cols-2">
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
        {fact("Folder", agent.linked ?? inFolder(dock.agentsDir, agent.id))}
        {python &&
          fact(
            "Entry",
            <span className="flex flex-wrap items-center gap-2">
              {inside.entry || "–"}
              <PartChoice agent={agent} />
            </span>
          )}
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

/** Its code is in a folder of the person. */
function CopyIn({ agent }: { agent: Agent }) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  return (
    <Card title="Its folder">
      <p className="text-sm">
        <Path>{agent.linked}</Path>
      </p>
      <Problem>{problem}</Problem>
      <Button
        variant="outline"
        className="justify-self-start"
        disabled={busy}
        onClick={async () => {
          setBusy(true)
          setProblem("")
          try {
            await send("POST", of(agent.id, "/copy-in"), {})
            await dock.refresh()
          } catch (error) {
            setProblem(messageOf(error))
          }
          setBusy(false)
        }}
      >
        {busy ? "Copying…" : "Copy its files into Agent dock"}
      </Button>
    </Card>
  )
}

function Copy({ agent }: { agent: Agent }) {
  const [form, setForm] = useState(() => {
    const name = `${agent.name} copy`
    return { name, id: idFrom(name), idTyped: false }
  })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  return (
    <Card title="Duplicate">
      <form
        autoComplete="off"
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault()
          const { id, name } = form
          setBusy(true)
          setProblem("")
          try {
            await send("POST", of(agent.id, "/duplicate"), { id, name })
            await dock.refresh()
            go(linkTo(id))
          } catch (error) {
            setProblem(messageOf(error))
            setBusy(false)
          }
        }}
      >
        <Naming value={form} onChange={setForm} />
        <Problem>{problem}</Problem>
        <Button
          type="submit"
          variant="outline"
          className="justify-self-start"
          disabled={busy}
        >
          {busy ? "Duplicating…" : "Duplicate"}
        </Button>
      </form>
    </Card>
  )
}

function Delete({ agent }: { agent: Agent }) {
  const [typed, setTyped] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  return (
    <Card title="Delete">
      <form
        autoComplete="off"
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setProblem("")
          try {
            await send("DELETE", of(agent.id), { confirm: typed })
            dock.forget(agent.id)
            go("#/")
            await dock.refresh()
          } catch (error) {
            setProblem(messageOf(error))
            setBusy(false)
          }
        }}
      >
        <Field
          label={`Type ${agent.name}`}
          note={
            agent.linked
              ? "Your folder and its files stay"
              : "Moves to the trash folder"
          }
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
          disabled={busy || typed !== agent.name}
        >
          {busy ? "Deleting…" : "Delete agent"}
        </Button>
      </form>
    </Card>
  )
}
