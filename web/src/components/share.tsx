// A chat with this agent for other people: who may open it, how much they may send, and its address.
import { ExternalLinkIcon, XIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Line } from "@/components/copy-line"
import { Card, Field, Problem, Quiet } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"

type Who = "password" | "anyone"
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
}

const NAMES: [Who, string][] = [
  ["password", "With a password"],
  ["anyone", "Anyone"],
]
const HERE = /^https?:\/\/(localhost|127\.|\[::1\])/

export function Share({ agent }: { agent: Agent }) {
  const { id, name, version } = agent
  const [found, setFound] = useState<State | null>(null)
  const [chosen, setChosen] = useState<Who | null>(null)
  const [password, setPassword] = useState("")
  const [visitor, setVisitor] = useState("")
  const [day, setDay] = useState("")
  const [tokens, setTokens] = useState("200000")
  const [base, setBase] = useState<string | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const inside = dock.look(id)?.inside
  const load = useCallback(
    () =>
      get<State>(of(id, "/share")).then(setFound, (error) =>
        setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => void load(), [load, version])
  if (!found) return <Quiet>{problem || "Loading…"}</Quiet>

  const who = chosen ?? found.who ?? "password"
  const reason = found.not_for[who]
  const unlimited =
    who === "anyone" &&
    !!inside &&
    !(inside.limits.tokens ?? inside.limits.usual.tokens) &&
    !(inside.limits.money ?? inside.limits.usual.money)
  const act = async (todo: () => Promise<unknown>) => {
    setBusy(true)
    setProblem("")
    try {
      await todo()
      setPassword("")
      setChosen(null)
      setVisitor("")
      setDay("")
      setBase(null)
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
      who,
      visitor: Number(visitor || found.visitor),
      day: Number(day || found.day),
      ...(password && { password }),
    })
  }
  const asks = inside?.graph?.nodes.some((node) => node.asks)
  const local = !!found.address && HERE.test(found.address)
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-4 p-4">
        <div className="flex items-center gap-2">
          <h3 className="flex-1 text-base font-semibold">Share {name}</h3>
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
        <Problem>{problem}</Problem>
        {found.who && (
          <Card title="Address">
            {found.address ? (
              <>
                <Line text={found.address} />
                {local && (
                  <p className="text-sm text-warn">
                    Only this computer can open it
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="outline"
                    render={
                      <a href={found.address} target="_blank" rel="noreferrer" />
                    }
                    nativeButton={false}
                  >
                    <ExternalLinkIcon /> Open
                  </Button>
                  <Button
                    variant="outline"
                    disabled={busy}
                    onClick={() =>
                      void act(() => send("DELETE", of(id, "/share"), {}))
                    }
                  >
                    Stop sharing
                  </Button>
                  <span className="text-sm text-muted-foreground">
                    {found.used} of {found.day} messages today
                  </span>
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
              void act(save)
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
                  onClick={() => setChosen(value)}
                >
                  {label}
                </Button>
              ))}
            </div>
            {reason && !unlimited && (
              <p className="text-sm text-warn">{reason}</p>
            )}
            {asks && (
              <p className="text-sm text-warn">
                Visitors answer its questions, also those that approve something
              </p>
            )}
            <div className="grid gap-3 sm:grid-cols-3">
              {who === "password" && (
                <Field label={found.who === who ? "New password" : "Password"}>
                  {(field) => (
                    <Input
                      id={field}
                      minLength={8}
                      required={found.who !== who}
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
                      onChange={(event) => setTokens(event.target.value)}
                    />
                  )}
                </Field>
              )}
              <Field label="Messages a day, each visitor">
                {(field) => (
                  <Input
                    id={field}
                    type="number"
                    min={1}
                    value={visitor || found.visitor}
                    onChange={(event) => setVisitor(event.target.value)}
                  />
                )}
              </Field>
              <Field label="Messages a day, all visitors">
                {(field) => (
                  <Input
                    id={field}
                    type="number"
                    min={1}
                    value={day || found.day}
                    onChange={(event) => setDay(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <Button
              type="submit"
              className="w-fit"
              disabled={busy || !dock.canEdit || (!!reason && !unlimited)}
            >
              {found.who ? "Save" : "Share"}
            </Button>
          </form>
        </Card>
        <Card title="Your own address">
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              void act(() =>
                send("PUT", "/share-address", { address: base ?? found.base })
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
                Save
              </Button>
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
