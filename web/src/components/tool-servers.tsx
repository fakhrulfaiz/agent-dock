import { CheckIcon, Plus, Trash2 } from "lucide-react"
import { useEffect, useState } from "react"

import { Card, ConfirmInline, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Offer = { name: string; description: string; reads: boolean }
type Offered = { problem: string | null; offers: Offer[] }
type Settings = {
  url: string
  token: string
  command: string[]
  env: string[]
  tools: string[]
  ask: string[]
}
type Server = Settings & Offered & { name: string }
type State = "off" | "ask" | "allow"

const STATES: [State, string][] = [
  ["off", "Off"],
  ["ask", "Ask first"],
  ["allow", "Allow"],
]
type Where = "address" | "program" | "firecrawl"
const WHERE: [Where, string][] = [
  ["address", "At an address"],
  ["program", "A program on this computer"],
  ["firecrawl", "Firecrawl, to search and read the web"],
]
const FIRECRAWL = "https://mcp.firecrawl.dev/v2/mcp"
const settingsOf = ({ url, token, command, env, tools, ask }: Server) => ({
  url,
  token,
  command,
  env,
  tools,
  ask,
})

const written = (list: Server[]) =>
  JSON.stringify(list.map((s) => [s.name, settingsOf(s)]))

/** The MCP servers of an agent, and what it may do with each of their tools. */
export function ToolServers({ agent }: { agent: Agent }) {
  const [saved, setSaved] = useState<{
    version: string
    screen: boolean
    servers: Server[]
  } | null>(null)
  useWatched(dock)
  const key = `${agent.id} mcp`
  // What was changed and not saved is kept when another tab is opened.
  const servers =
    (dock.typing.get(key) as Server[] | undefined) ?? saved?.servers ?? []
  const setServers = (next: Server[]) =>
    dock.keepTyping(
      key,
      saved && written(next) === written(saved.servers) ? null : next
    )
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [savedOk, setSavedOk] = useState(false)
  const [problem, setProblem] = useState("")
  const [round, setRound] = useState(0)
  const changed = saved !== null && written(servers) !== written(saved.servers)

  useEffect(() => {
    if (!savedOk) return
    const t = setTimeout(() => setSavedOk(false), 2500)
    return () => clearTimeout(t)
  }, [savedOk])

  useEffect(() => {
    if (!dock.canEdit || !changed || adding) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "s" || e.shiftKey || e.altKey) return
      if (!(e.metaKey || e.ctrlKey)) return
      e.preventDefault()
      if (!busy) void save()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [changed, busy, adding])

  useEffect(() => {
    let current = true
    get<{ version: string; screen: boolean; servers: Server[] }>(
      of(agent.id, "/mcp")
    ).then(
      (found) => {
        if (!current) return
        setSaved(found)
        setProblem("")
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, round])

  const save = async () => {
    setBusy(true)
    try {
      await send("PUT", of(agent.id, "/mcp"), {
        version: saved!.version,
        servers: Object.fromEntries(
          servers.map((s) => [s.name, settingsOf(s)])
        ),
      })
      setProblem("")
      dock.keepTyping(key, null)
      setRound(round + 1)
      setSavedOk(true)
      await dock.refresh()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const note = dock.kindOf(agent).tools_note

  return (
    <Card title="MCP servers">
      {!saved && !problem && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}
      {saved?.screen && (
        <p className="text-sm text-muted-foreground">
          The agent can see and use the screen of its sandbox: the server{" "}
          <code>screen</code>, always allowed. It needs a model that can see.
        </p>
      )}
      {saved && !servers.length && !adding && (
        <p className="text-sm text-muted-foreground">No servers yet.</p>
      )}
      {servers.map((server) => (
        <One
          key={server.name}
          server={server}
          onChange={(next) =>
            setServers(servers.map((s) => (s === server ? next : s)))
          }
          onRemove={() => setServers(servers.filter((s) => s !== server))}
        />
      ))}
      {(servers.length > 0 || saved?.screen) && note && (
        <p className="text-xs text-muted-foreground">{note}</p>
      )}
      {adding && (
        <Add
          agent={agent}
          taken={servers.map((s) => s.name)}
          onClose={() => setAdding(false)}
          onAdd={(server) => {
            setServers([...servers, server])
            setAdding(false)
          }}
        />
      )}
      <Problem>{problem}</Problem>
      {dock.canEdit && saved && !adding && (
        <div className="flex flex-wrap items-center gap-2">
          {changed && (
            <>
              <Button disabled={busy} onClick={save}>
                {busy ? "Saving…" : "Save"}
              </Button>
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => {
                  setServers(saved.servers)
                  setProblem("")
                }}
              >
                Undo changes
              </Button>
            </>
          )}
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => setAdding(true)}
          >
            <Plus /> Add server
          </Button>
          {savedOk && !changed && (
            <span
              role="status"
              className="inline-flex items-center gap-1 text-xs text-ok"
            >
              <CheckIcon aria-hidden className="size-3.5" />
              Saved
            </span>
          )}
        </div>
      )}
    </Card>
  )
}

function One(props: {
  server: Server
  onChange: (server: Server) => void
  onRemove: () => void
}) {
  const { server, onChange } = props
  const [words, setWords] = useState("")
  const [sure, setSure] = useState(false)
  const known = new Set(server.offers.map((o) => o.name))
  // What agent.yaml allows is shown also while the server cannot be reached.
  const others = [...server.tools, ...server.ask].filter((n) => !known.has(n))
  const all = [
    ...server.offers,
    ...others.map((name) => ({
      name,
      description: server.problem ? "" : "The server no longer has this tool",
      reads: false,
    })),
  ]
  const shown = all.filter((o) =>
    `${o.name} ${o.description}`.toLowerCase().includes(words.toLowerCase())
  )
  const stateOf = (name: string): State =>
    server.tools.includes(name)
      ? "allow"
      : server.ask.includes(name)
        ? "ask"
        : "off"
  const set = (name: string, state: State) => {
    const without = (list: string[]) => list.filter((n) => n !== name)
    onChange({
      ...server,
      tools: [...without(server.tools), ...(state === "allow" ? [name] : [])],
      ask: [...without(server.ask), ...(state === "ask" ? [name] : [])],
    })
  }
  const on = server.tools.length + server.ask.length
  return (
    <section
      aria-label={server.name}
      className="overflow-hidden rounded-lg bg-well"
    >
      <header className="flex items-center gap-3 px-3 py-2">
        <div className="min-w-0 flex-1">
          <h4 className="text-sm font-semibold">
            {server.name}{" "}
            <span className="font-normal text-muted-foreground">
              {on} of {all.length} tools on
            </span>
          </h4>
          <p className="truncate font-mono text-xs text-muted-foreground">
            {server.url || server.command.join(" ")}
          </p>
        </div>
        {dock.canEdit &&
          (sure ? (
            <ConfirmInline
              label={`Remove ${server.name}?`}
              verb="Remove"
              onConfirm={() => {
                setSure(false)
                props.onRemove()
              }}
              onCancel={() => setSure(false)}
            />
          ) : (
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Remove ${server.name}`}
              title="Remove"
              onClick={() => setSure(true)}
            >
              <Trash2 />
            </Button>
          ))}
      </header>
      {server.problem && (
        <p role="alert" className="border-t px-3 py-2 text-sm text-destructive">
          {server.problem}
        </p>
      )}
      {all.length > 8 && (
        <div className="border-t p-2">
          <Input
            type="search"
            aria-label={`Search the tools of ${server.name}`}
            placeholder="Search tools"
            value={words}
            onChange={(e) => setWords(e.target.value)}
          />
        </div>
      )}
      {words.trim() && shown.length === 0 ? (
        <div className="flex items-center justify-between gap-2 border-t px-3 py-3 text-sm text-muted-foreground">
          <span>No tools match &ldquo;{words.trim()}&rdquo;.</span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setWords("")}
          >
            Clear
          </Button>
        </div>
      ) : (
        <ul className="max-h-96 divide-y overflow-y-auto border-t empty:hidden">
        {shown.map(({ name, description, reads }) => (
          <li
            key={name}
            className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-2"
          >
            <div className="min-w-48 flex-1">
              <p className="font-mono text-xs font-medium wrap-anywhere">
                {name}
              </p>
              <p
                className="line-clamp-2 text-xs text-muted-foreground"
                title={description}
              >
                {reads && "Only reads, says the server. "}
                {description}
              </p>
            </div>
            <fieldset
              className="flex shrink-0 rounded-md bg-field p-0.5"
              disabled={!dock.canEdit}
            >
              <legend className="sr-only">{name}</legend>
              {STATES.map(([state, label]) => (
                <label
                  key={state}
                  className="cursor-pointer rounded-sm px-2 py-1 text-xs text-muted-foreground transition-colors select-none hover:text-foreground has-checked:bg-primary has-checked:text-primary-foreground has-focus-visible:ring-2 has-focus-visible:ring-ring has-disabled:cursor-default"
                >
                  <input
                    type="radio"
                    className="sr-only"
                    name={`${server.name} ${name}`}
                    checked={stateOf(name) === state}
                    onChange={() => set(name, state)}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
          </li>
        ))}
        </ul>
      )}
    </section>
  )
}

function Add(props: {
  agent: Agent
  taken: string[]
  onAdd: (server: Server) => void
  onClose: () => void
}) {
  const [where, setWhere] = useState<Where>("address")
  const local = where === "program"
  const firecrawl = where === "firecrawl"
  const [form, setForm] = useState({
    name: "",
    url: "",
    token: "",
    command: "",
    env: "",
  })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const field = (
    name: keyof typeof form,
    label: string,
    placeholder: string,
    note?: string,
    required = false
  ) => (
    <Field label={label} note={note}>
      {(id) => (
        <Input
          id={id}
          required={required}
          autoFocus={name === "name"}
          value={form[name]}
          placeholder={placeholder}
          className="font-mono text-xs"
          onChange={(e) => setForm({ ...form, [name]: e.target.value })}
        />
      )}
    </Field>
  )
  return (
    <form
      autoComplete="off"
      className="from-below grid gap-4 rounded-lg bg-well p-3"
      onSubmit={async (e) => {
        e.preventDefault()
        const name = form.name.trim()
        if (props.taken.includes(name))
          return setProblem(`There is already a server ${name}`)
        setBusy(true)
        try {
          const about = local
            ? {
                command: form.command,
                env: form.env
                  .split(",")
                  .map((v) => v.trim())
                  .filter(Boolean),
              }
            : {
                url: firecrawl ? FIRECRAWL : form.url.trim(),
                token: form.token.trim(),
              }
          const found = await send<Offered & { server: Settings }>(
            "POST",
            of(props.agent.id, "/mcp/try"),
            { name, server: about }
          )
          if (!found.problem)
            return props.onAdd({ name, ...found.server, ...found })
          setProblem(found.problem)
        } catch (error) {
          setProblem(messageOf(error))
        }
        setBusy(false)
      }}
    >
      <fieldset className="flex flex-wrap gap-4 text-sm">
        <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
          Where it is
        </legend>
        {WHERE.map(([value, label]) => (
          <label key={value} className="flex items-center gap-2">
            <input
              type="radio"
              name="where"
              className="size-4 accent-primary"
              checked={where === value}
              onChange={() => {
                setWhere(value)
                setProblem("")
                if (value === "firecrawl")
                  setForm({
                    ...form,
                    name: form.name || "firecrawl",
                    token: "",
                  })
              }}
            />
            {label}
          </label>
        ))}
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-2">
        {field("name", "Name", "github", "Small letters and numbers", true)}
        {local
          ? field("env", "Key variables", "SHOP_KEY", "Commas in between")
          : field(
              "token",
              "Token variable",
              firecrawl ? "FIRECRAWL_API_KEY" : "GITHUB_TOKEN",
              firecrawl
                ? "Empty: free, with a daily limit"
                : "Name of the variable, not the token"
            )}
      </div>
      {local
        ? field(
            "command",
            "Command",
            "npx -y @modelcontextprotocol/server-filesystem /home/me/notes",
            "Runs as you. Only use programs you trust.",
            true
          )
        : !firecrawl &&
          field("url", "Address", "https://example.com/mcp", undefined, true)}
      {firecrawl && (
        <p className="text-sm text-muted-foreground">
          Searches and pages go to Firecrawl.
        </p>
      )}
      <Problem>{problem}</Problem>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>
          {busy
            ? "Connecting…"
            : local
              ? "Start and see its tools"
              : "Connect and see its tools"}
        </Button>
        <Button variant="ghost" disabled={busy} onClick={props.onClose}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
