import { CheckIcon, KeyRoundIcon, LoaderCircleIcon, MessageSquareIcon, SparklesIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { AddKey } from "@/components/add-key"
import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { emptyAgent, idFrom, requestOf } from "@/lib/new-agent"
import { go, linkTo } from "@/lib/route"
import { CHATS, type Template } from "@/lib/templates"
import type { Key, Maker, Starter } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

type KeysData = {
  keys: Key[]
  makers: Maker[]
}

function providerFor(starter: Starter, keys: Key[], chosenKey: string) {
  if (chosenKey) {
    const exact = starter.providers.find((p) => p.key === chosenKey)
    if (exact) return exact
  }
  const set = new Set(keys.filter((k) => k.from).map((k) => k.name))
  return (
    starter.providers.find((p) => set.has(p.key)) ?? starter.providers[0]
  )
}

export function FirstStart() {
  const { starters } = useWatched(dock)
  const [data, setData] = useState<KeysData | null>(null)
  const [chosenKey, setChosenKey] = useState("")
  const [skippedKey, setSkippedKey] = useState(false)
  const [addingKey, setAddingKey] = useState(false)
  const [busy, setBusy] = useState("")
  const [problem, setProblem] = useState("")

  const loadKeys = useCallback(async () => {
    try {
      const found = await get<KeysData>("/keys")
      setData(found)
    } catch (error) {
      setProblem(messageOf(error))
    }
  }, [])

  useEffect(() => {
    void loadKeys()
  }, [loadKeys])

  const keys = data?.keys ?? []
  const makers = data?.makers ?? []
  const makerVars = new Set(makers.map((m) => m.variable))
  const hasModelKey = keys.some((k) => k.from && makerVars.has(k.name))
  const step = !data
    ? 1
    : addingKey || (!hasModelKey && !skippedKey)
      ? 1
      : 2

  const promptStarter =
    starters.find((s) => s.form === "prompt" && !s.folder) ??
    starters.find((s) => s.form === "prompt")
  const harnessStarter = starters.find((s) => s.id === "deepagents")

  async function createExample(
    starter: Starter,
    name: string,
    description: string,
    template?: Template
  ) {
    setBusy(name)
    setProblem("")
    try {
      const base = emptyAgent(starters)
      const provider = providerFor(starter, keys, chosenKey)
      const filled = template ? template.fill() : {}
      const form = {
        ...base,
        ...filled,
        kind: starter.id,
        name,
        id: idFrom(name),
        description,
        provider: provider?.id ?? base.provider,
        model: provider?.model ?? base.model,
        key: chosenKey || provider?.key || base.key,
      }
      const { id } = await send<{ id: string }>(
        "POST",
        "/agents",
        requestOf(form, starter)
      )
      await dock.refresh()
      dock.showChat(true)
      go(linkTo(id))
      requestAnimationFrame(() =>
        document.querySelector<HTMLElement>("#message")?.focus()
      )
    } catch (error) {
      setProblem(messageOf(error))
      setBusy("")
    }
  }

  const steps = [
    { n: 1, label: "Add a key", done: hasModelKey, icon: KeyRoundIcon },
    { n: 2, label: "Choose an example", done: false, icon: SparklesIcon },
    { n: 3, label: "Chat", done: false, icon: MessageSquareIcon },
  ]

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-2xl gap-6 p-6">
        <h1 className="text-lg font-semibold tracking-tight">
          Welcome to Agent dock
        </h1>
        <div className="flex flex-wrap items-center gap-3">
          {steps.map(({ n, label, done, icon: Icon }) => {
            const cls = cn(
              "flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium",
              step === n
                ? "border-primary bg-primary/10 text-primary"
                : done
                  ? "border-border bg-muted/50 text-foreground"
                  : "border-border text-muted-foreground"
            )
            const inner = (
              <>
                {done ? (
                  <CheckIcon className="size-3.5" />
                ) : (
                  <Icon className="size-3.5" />
                )}
                <span>
                  {n}. {label}
                </span>
              </>
            )
            return n === 1 && step === 2 ? (
              <button
                key={n}
                type="button"
                disabled={!!busy}
                onClick={() => setAddingKey(true)}
                className={cn(cls, "cursor-pointer hover:border-primary/60")}
              >
                {inner}
              </button>
            ) : (
              <div key={n} className={cls}>
                {inner}
              </div>
            )
          })}
        </div>

        <Problem>{problem}</Problem>

        {!data && !problem && (
          <p className="text-sm text-muted-foreground">Loading…</p>
        )}

        {step === 1 && data && (
          <div className="grid gap-3">
            <AddKey
              keys={keys}
              makers={makers}
              closeLabel="Skip for now"
              onAdded={async (name) => {
                setChosenKey(name)
                setAddingKey(false)
                await loadKeys()
              }}
              onClose={() => {
                setAddingKey(false)
                setSkippedKey(true)
              }}
            />
          </div>
        )}

        {step === 2 && (
          <div className="grid gap-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold tracking-tight">
                Choose an example
              </h2>
              <div className="flex gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={!!busy}
                  onClick={() => setAddingKey(true)}
                >
                  <KeyRoundIcon className="size-3.5" /> Add a key
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!!busy}
                  onClick={() => go("#/new")}
                >
                  Custom / Import
                </Button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              {promptStarter &&
                CHATS.map((template) => (
                  <button
                    key={template.name}
                    type="button"
                    disabled={!!busy}
                    aria-busy={busy === template.name}
                    onClick={() =>
                      void createExample(
                        promptStarter,
                        template.name,
                        template.description,
                        template
                      )
                    }
                    className={cn(
                      "grid cursor-pointer gap-1 rounded-xl border bg-card p-4 text-left transition-colors outline-none hover:border-primary/60 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60",
                      busy === template.name && "border-primary"
                    )}
                  >
                    <span className="flex items-center gap-2 font-medium">
                      {template.name}
                      {busy === template.name && (
                        <span
                          role="status"
                          className="inline-flex items-center gap-1 text-xs font-normal text-primary"
                        >
                          <LoaderCircleIcon className="size-3.5 animate-spin motion-reduce:animate-none" />
                          Creating…
                        </span>
                      )}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {template.description}
                    </span>
                  </button>
                ))}

              {harnessStarter && (
                <button
                  type="button"
                  disabled={!!busy}
                  aria-busy={busy === "Helper"}
                  onClick={() =>
                    void createExample(
                      harnessStarter,
                      "Helper",
                      "Reads files, runs commands, and remembers between chats"
                    )
                  }
                  className={cn(
                    "grid cursor-pointer gap-1 rounded-xl border bg-card p-4 text-left transition-colors outline-none hover:border-primary/60 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60 sm:col-span-2",
                    busy === "Helper" && "border-primary"
                  )}
                >
                  <span className="flex items-center gap-2 font-medium">
                    Helper
                    {busy === "Helper" && (
                      <span
                        role="status"
                        className="inline-flex items-center gap-1 text-xs font-normal text-primary"
                      >
                        <LoaderCircleIcon className="size-3.5 animate-spin motion-reduce:animate-none" />
                        Creating…
                      </span>
                    )}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    Reads files, runs commands, remembers between chats, and exports as a CLI
                  </span>
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
