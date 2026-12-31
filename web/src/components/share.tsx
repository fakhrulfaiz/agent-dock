// What other people may open of this agent, a chat or its own page: who, how much they may send, and the address.
import { CheckIcon, ExternalLinkIcon, XIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Line } from "@/components/copy-line"
import { Card, ConfirmInline, Field, Problem, Quiet } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input, SecretInput } from "@/components/ui/input"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { go, linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Who = "password" | "anyone"
type What = "chat" | "page"
type Page = {
  who: Who | null
  address: string | null
  ready: boolean // its command is known
  state: "stopped" | "starting" | "running" | "ended"
  problem: string
  pages: boolean
  limited: boolean // its model is asked through agent-dock
  not_for: Record<Who, string | null>
}
type State = {
  who: Who | null
  visitor: number
  day: number
  used: number
  address: string | null
  base: string // what was set for people elsewhere
  fixed: boolean // by DOCK_WEB_URL
  port: number
  not_for: Record<Who, string | null>
  page: Page | null // null: its code has none
}

const NAMES: [Who, string][] = [
  ["password", "With a password"],
  ["anyone", "Anyone"],
]
const HERE = /^https?:\/\/(localhost|127\.|\[::1\])/

type ShareDraft = {
  picked?: What | null
  chosen?: Who | null
  visitor?: string
  day?: string
  tokens?: string
}

export function Share({ agent }: { agent: Agent }) {
  useWatched(dock)
  const { id, name, version } = agent
  const draftKey = `${id} share`
  const baseKey = `${id} share-base`
  const draft = (dock.typing.get(draftKey) as ShareDraft | undefined) ?? {}
  const setDraft = (patch: Partial<ShareDraft>) => {
    const next = { ...draft, ...patch }
    const empty =
      !next.picked &&
      !next.chosen &&
      !next.visitor &&
      !next.day &&
      (next.tokens === undefined || next.tokens === "200000")
    dock.keepTyping(draftKey, empty ? null : next)
  }
  const base = (dock.typing.get(baseKey) as string | undefined) ?? null
  const setBase = (next: string | null) => dock.keepTyping(baseKey, next)
  const [found, setFound] = useState<State | null>(null)
  const picked = draft.picked ?? null
  const chosen = draft.chosen ?? null
  const [password, setPassword] = useState("")
  const visitor = draft.visitor ?? ""
  const day = draft.day ?? ""
  const tokens = draft.tokens ?? "200000"
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [savedWho, setSavedWho] = useState(false)
  const [savedBase, setSavedBase] = useState(false)
  const [stopping, setStopping] = useState(false)
  useEffect(() => {
    if (!savedWho) return
    const t = setTimeout(() => setSavedWho(false), 2500)
    return () => clearTimeout(t)
  }, [savedWho])
  useEffect(() => {
    if (!savedBase) return
    const t = setTimeout(() => setSavedBase(false), 2500)
    return () => clearTimeout(t)
  }, [savedBase])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return
      const target = e.target as HTMLElement | null
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      )
        return
      if (stopping) {
        setStopping(false)
        return
      }
      go(linkTo(id))
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [id, stopping])
  const inside = dock.look(id)?.inside
  const load = useCallback(
    () =>
      get<State>(of(id, "/share")).then(setFound, (error) =>
        setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => void load(), [load, version])
  const starts = found?.page?.state === "starting"
  useEffect(() => {
    if (!starts) return
    const timer = setInterval(() => !document.hidden && void load(), 1000)
    return () => clearInterval(timer)
  }, [starts, load])
  if (!found) return <Quiet>{problem || "Loading…"}</Quiet>

  const { page } = found
  // Its own page can do more than a chat, so it comes first, unless only the chat is shared.
  const what: What =
    picked ?? (page?.ready && (page.who || !found.who) ? "page" : "chat")
  const own = what === "page" ? page : null
  const now = own ?? found // of the one that is picked
  const who = chosen ?? now.who ?? "password"
  const reason = now.not_for[who]
  const unlimited =
    who === "anyone" &&
    !!inside &&
    !(inside.limits.tokens ?? inside.limits.usual.tokens) &&
    !(inside.limits.money ?? inside.limits.usual.money)
  const act = async (
    todo: () => Promise<unknown>,
    which: "who" | "base" | "other" = "other"
  ) => {
    setBusy(true)
    setProblem("")
    try {
      await todo()
      if (which === "who") {
        setPassword("")
        dock.keepTyping(draftKey, null)
        setSavedWho(true)
      } else if (which === "base") {
        setBase(null)
        setSavedBase(true)
      }
    } catch (error) {
      setProblem(messageOf(error))
    }
    await load()
    setBusy(false)
  }
  const save = async () => {
    if (unlimited) {
      const { version } = await get<{ version: string }>(
        filePath(id, "agent.yaml")
      )
      const { minutes, at_once, waiting } = inside.limits
      const kept = Object.fromEntries(
        Object.entries({ minutes, at_once, waiting }).filter(
          ([, value]) => value != null
        )
      )
      await send("PUT", of(id, "/settings"), {
        version,
        values: { limits: { ...kept, tokens: Number(tokens) } },
      })
      void dock.refresh()
    }
    await send("PUT", of(id, "/share"), {
      what,
      who,
      visitor: Number(visitor || found.visitor),
      day: Number(day || found.day),
      ...(password && { password }),
    })
  }
  const asks = !own && inside?.graph?.nodes.some((node) => node.asks)
  const local = !!now.address && HERE.test(now.address)
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-4 p-4">
        <div className="flex items-center gap-2">
          <h2 className="flex-1 text-base font-semibold">Share {name}</h2>
          <Button
            variant="ghost"
            size="icon-sm"
            title="Close"
            aria-label="Close"
            render={<a href={linkTo(id)} />}
            nativeButton={false}
          >
            <XIcon />
          </Button>
        </div>
        <Problem>{problem || own?.problem}</Problem>
        {page && (
          <div
            role="group"
            aria-label="What to share"
            className="flex w-fit gap-1 rounded-lg bg-field p-1"
          >
            {(
              [
                ["page", "Its own page", page.who],
                ["chat", "Chat", found.who],
              ] as const
            ).map(([value, label, shared]) => (
              <Button
                key={value}
                size="sm"
                variant={what === value ? "outline" : "ghost"}
                aria-pressed={what === value}
                onClick={() => {
                  setDraft({ picked: value, chosen: null })
                  setPassword("")
                  setProblem("")
                }}
              >
                {label}
                {shared && (
                  <span
                    role="img"
                    aria-label="Shared"
                    title="Shared"
                    className="size-1.5 rounded-full bg-ok"
                  />
                )}
              </Button>
            ))}
          </div>
        )}
        {now.who && (
          <Card title="Address">
            {now.address ? (
              <>
                <Line text={now.address} />
                {own && own.state !== "running" && (
                  <p role="status" className="text-sm text-warn">
                    {starts ? "Starting…" : "It is not running"}
                  </p>
                )}
                {own?.state === "running" && !own.pages && (
                  <p className="text-sm text-warn">
                    Only an API: there is no page at its address
                  </p>
                )}
                {local && (
                  <p className="text-sm text-warn">
                    Only this computer can open it
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="outline"
                    render={
                      <a href={now.address} target="_blank" rel="noreferrer" />
                    }
                    nativeButton={false}
                  >
                    <ExternalLinkIcon /> Open
                  </Button>
                  {stopping ? (
                    <ConfirmInline
                      label="Stop sharing?"
                      verb="Stop"
                      busy={busy}
                      onConfirm={() => {
                        setStopping(false)
                        void act(() =>
                          send("DELETE", of(id, "/share"), { what })
                        )
                      }}
                      onCancel={() => setStopping(false)}
                    />
                  ) : (
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() => setStopping(true)}
                    >
                      Stop sharing
                    </Button>
                  )}
                  {own && ["stopped", "ended"].includes(own.state) && (
                    <Button
                      disabled={busy || !dock.canEdit}
                      onClick={() =>
                        void act(() => send("POST", of(id, "/server"), {}))
                      }
                    >
                      Start
                    </Button>
                  )}
                  {!own && (
                    <span className="text-sm text-muted-foreground">
                      {found.used} of {found.day} messages today
                    </span>
                  )}
                </div>
              </>
            ) : (
              <p className="text-sm text-warn">Set an address below</p>
            )}
          </Card>
        )}
        <Card title="Who can open it">
          <form
            autoComplete="off"
            className="grid gap-4"
            onSubmit={(event) => {
              event.preventDefault()
              void act(save, "who")
            }}
          >
            <div
              role="group"
              aria-label="Who can open it"
              className="flex w-fit gap-1 rounded-lg bg-field p-1"
            >
              {NAMES.map(([value, label]) => (
                <Button
                  key={value}
                  size="sm"
                  type="button"
                  variant={who === value ? "outline" : "ghost"}
                  aria-pressed={who === value}
                  onClick={() => setDraft({ chosen: value })}
                >
                  {label}
                </Button>
              ))}
            </div>
            {reason && !unlimited && (
              <p className="text-sm text-warn">{reason}</p>
            )}
            {own && who === "anyone" && (
              <p className="text-sm text-warn">
                Visitors can do everything this page offers
                {!own.limited &&
                  ". It asks its model itself, so the limits do not stop it"}
              </p>
            )}
            {asks && (
              <p className="text-sm text-warn">
                Visitors answer its questions, also those that approve something
              </p>
            )}
            <div className="grid gap-3 sm:grid-cols-3">
              {who === "password" && (
                <Field label={now.who === who ? "New password" : "Password"}>
                  {(field) => (
                    <SecretInput
                      id={field}
                      minLength={8}
                      required={now.who !== who}
                      autoComplete="new-password"
                      placeholder="At least 8 letters"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                    />
                  )}
                </Field>
              )}
              {unlimited && (
                <Field label="Tokens a day, for this agent">
                  {(field) => (
                    <Input
                      id={field}
                      type="number"
                      min={1}
                      required
                      value={tokens}
                      onChange={(event) =>
                        setDraft({ tokens: event.target.value })
                      }
                    />
                  )}
                </Field>
              )}
              {!own && (
                <Field label="Messages a day, each visitor">
                  {(field) => (
                    <Input
                      id={field}
                      type="number"
                      min={1}
                      value={visitor || found.visitor}
                      onChange={(event) =>
                        setDraft({ visitor: event.target.value })
                      }
                    />
                  )}
                </Field>
              )}
              {!own && (
                <Field label="Messages a day, all visitors">
                  {(field) => (
                    <Input
                      id={field}
                      type="number"
                      min={1}
                      value={day || found.day}
                      onChange={(event) =>
                        setDraft({ day: event.target.value })
                      }
                    />
                  )}
                </Field>
              )}
            </div>
            {own && !own.ready && (
              <p className="text-sm">
                Its command is not saved yet.{" "}
                <a
                  className="font-medium text-primary underline underline-offset-3"
                  href={linkTo(id, "settings", "app")}
                >
                  Start it once
                </a>
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="submit"
                className="w-fit"
                disabled={
                  busy ||
                  !dock.canEdit ||
                  (!!reason && !unlimited) ||
                  own?.ready === false
                }
              >
                {busy
                  ? now.who
                    ? "Saving…"
                    : "Sharing…"
                  : now.who
                    ? "Save"
                    : "Share"}
              </Button>
              {savedWho && !busy && (
                <span
                  role="status"
                  className="inline-flex items-center gap-1 text-xs text-ok"
                >
                  <CheckIcon aria-hidden className="size-3.5" />
                  Saved
                </span>
              )}
            </div>
          </form>
        </Card>
        <Card title="Your own address">
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              void act(
                () =>
                  send("PUT", "/share-address", { address: base ?? found.base }),
                "base"
              )
            }}
          >
            <Input
              aria-label="Address, for all agents"
              placeholder="https://chat.example.com"
              className="min-w-0 flex-1 basis-60"
              value={base ?? found.base}
              disabled={found.fixed || !dock.canEdit}
              title={found.fixed ? "Set with DOCK_WEB_URL" : undefined}
              onChange={(event) => setBase(event.target.value)}
            />
            {!found.fixed && dock.canEdit && (
              <Button
                type="submit"
                variant="outline"
                disabled={busy || base === null || base === found.base}
              >
                {busy ? "Saving…" : "Save"}
              </Button>
            )}
            {savedBase && !busy && (
              <span
                role="status"
                className="inline-flex items-center gap-1 text-xs text-ok"
              >
                <CheckIcon aria-hidden className="size-3.5" />
                Saved
              </span>
            )}
          </form>
          {!found.base && <Ways port={found.port} />}
        </Card>
      </div>
    </div>
  )
}

/** How other computers get to the port. */
function Ways({ port }: { port: number }) {
  const [way, setWay] = useState("tailscale")
  const here = `http://127.0.0.1:${port}`
  const lines: Record<string, string[]> = {
    tailscale: [`tailscale serve --bg --https=8445 ${here}`],
    cloudflare: [
      "cloudflared tunnel login",
      "cloudflared tunnel create agents",
      "cloudflared tunnel route dns agents chat.example.com",
      `cloudflared tunnel run --url ${here} agents`,
    ],
    server: [`chat.example.com {\n\treverse_proxy 127.0.0.1:${port}\n}`],
  }
  return (
    <div className="grid gap-2">
      <div
        role="group"
        aria-label="How people reach it"
        className="flex w-fit gap-1 rounded-lg bg-field p-1"
      >
        {[
          ["tailscale", "My devices"],
          ["cloudflare", "My domain"],
          ["server", "On a server"],
        ].map(([value, label]) => (
          <Button
            key={value}
            size="sm"
            variant={way === value ? "outline" : "ghost"}
            aria-pressed={way === value}
            onClick={() => setWay(value)}
          >
            {label}
          </Button>
        ))}
      </div>
      <p className="text-sm">
        {way === "tailscale"
          ? "Tailscale"
          : way === "cloudflare"
            ? "Cloudflare Tunnel. The domain has to use Cloudflare's nameservers"
            : "Caddy. The domain needs an A record with the address of the server"}
      </p>
      {lines[way].map((text) => (
        <Line key={text} text={text} />
      ))}
    </div>
  )
}
