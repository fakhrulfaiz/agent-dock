// The other agents that an agent may ask.
import { Trash2 } from "lucide-react"
import { useEffect, useState } from "react"

import { BrandIcon } from "@/components/brand-icon"
import { Card, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Mates = Record<string, { ask: boolean; about: string }>
type Found = {
  version: string
  agents: Mates
  others: {
    id: string
    name: string
    icon: string
    framework: string
    description: string
    circle: boolean // it asks this one already
  }[]
}

export function OtherAgents({ agent }: { agent: Agent }) {
  useWatched(dock)
  const key = `${agent.id} mates`
  const [saved, setSaved] = useState<Found | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [round, setRound] = useState(0)
  const typed = dock.typing.get(key) as Mates | undefined
  useEffect(() => {
    let current = true
    get<Found>(of(agent.id, "/mates")).then(
      (found) => current && setSaved(found),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, round])

  const mates = typed ?? saved?.agents ?? {}
  const set = (next: Mates) =>
    dock.keepTyping(
      key,
      JSON.stringify(next) === JSON.stringify(saved?.agents) ? null : next
    )
  const save = async () => {
    setBusy(true)
    try {
      await send("PUT", of(agent.id, "/mates"), {
        version: saved!.version,
        agents: mates,
      })
      setProblem("")
      dock.keepTyping(key, null)
      setRound(round + 1)
      await dock.refresh()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const free = (saved?.others ?? []).filter((o) => !(o.id in mates))
  const able = free.filter((o) => !o.circle)
  const note = dock.kindOf(agent).asks_note
  return (
    <Card
      title="Other agents"
      note="It can ask them for help. Each answers in a new conversation, with its own model, tools and limits."
    >
      {!saved && !problem && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}
      {saved && !Object.keys(mates).length && (
        <p className="text-sm text-muted-foreground">
          {saved.others.length
            ? "It asks no other agent yet."
            : "There is no other agent yet."}
        </p>
      )}
      {Object.entries(mates).map(([id, mate]) => {
        const other = saved?.others.find((o) => o.id === id)
        const change = (some: Partial<typeof mate>) =>
          set({ ...mates, [id]: { ...mate, ...some } })
        return (
          <section
            key={id}
            aria-label={other?.name ?? id}
            className="grid gap-3 rounded-lg bg-well p-3 sm:grid-cols-[minmax(0,1fr)_10rem]"
          >
            <header className="flex items-center gap-2 sm:col-span-2">
              {other && <BrandIcon name={other.icon || other.framework} />}
              <h4 className="min-w-0 flex-1 truncate text-sm font-semibold">
                {other ? (
                  <a className="hover:underline" href={linkTo(id)}>
                    {other.name}
                  </a>
                ) : (
                  <>
                    {id}{" "}
                    <span className="font-normal text-destructive">
                      is no longer there
                    </span>
                  </>
                )}
              </h4>
              {dock.canEdit && (
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove ${other?.name ?? id}`}
                  title="Remove"
                  onClick={() =>
                    set(
                      Object.fromEntries(
                        Object.entries(mates).filter(([one]) => one !== id)
                      )
                    )
                  }
                >
                  <Trash2 />
                </Button>
              )}
            </header>
            <Field label="When to ask it">
              {(at) => (
                <Input
                  id={at}
                  value={mate.about}
                  placeholder={
                    other?.description || "In words for the model that decides"
                  }
                  disabled={!dock.canEdit}
                  onChange={(e) => change({ about: e.target.value })}
                />
              )}
            </Field>
            <Field label="Before each time">
              {(at) => (
                <NativeSelect
                  id={at}
                  className="w-full"
                  value={mate.ask ? "ask" : ""}
                  disabled={!dock.canEdit}
                  onChange={(e) => change({ ask: e.target.value === "ask" })}
                >
                  <NativeSelectOption value="">Allow</NativeSelectOption>
                  <NativeSelectOption value="ask">Ask me</NativeSelectOption>
                </NativeSelect>
              )}
            </Field>
          </section>
        )
      })}
      {Object.keys(mates).length > 0 && note && (
        <p className="text-xs text-muted-foreground">{note}</p>
      )}
      {dock.canEdit && able.length > 0 && (
        <Field
          label="Add an agent"
          note={
            able.length < free.length
              ? `Not in the list: ${free
                  .filter((o) => o.circle)
                  .map((o) => o.name)
                  .join(", ")}. They ask this agent already`
              : ""
          }
        >
          {(at) => (
            <NativeSelect
              id={at}
              className="w-full max-w-sm"
              value=""
              onChange={(e) =>
                set({ ...mates, [e.target.value]: { ask: false, about: "" } })
              }
            >
              <NativeSelectOption value="">Choose…</NativeSelectOption>
              {able.map((o) => (
                <NativeSelectOption key={o.id} value={o.id}>
                  {o.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </Field>
      )}
      <Problem>{problem}</Problem>
      {typed && (
        <div className="flex gap-2">
          <Button disabled={busy} onClick={() => void save()}>
            {busy ? "Saving…" : "Save"}
          </Button>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() => {
              dock.keepTyping(key, null)
              setProblem("")
            }}
          >
            Undo changes
          </Button>
        </div>
      )}
    </Card>
  )
}
