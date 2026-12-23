// The form for an agent that runs somewhere else: its address, and what it says about itself.
import { LoaderCircleIcon } from "lucide-react"
import { useState } from "react"

import { Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { messageOf, send } from "@/lib/api"
import { idFrom, type NewAgent } from "@/lib/new-agent"

type Card = {
  url: string
  host: string
  name: string
  description: string
  needs_key: boolean
  skills: { name: string; about: string }[]
}

export function Elsewhere(props: {
  form: NewAgent
  set: (change: Partial<NewAgent>) => void
  secret: string
  onSecret: (value: string) => void
}) {
  const { form, set } = props
  const [card, setCard] = useState<Card | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const look = async () => {
    if (!form.address.trim() || busy) return
    setBusy(true)
    setProblem("")
    try {
      const found = await send<Card>("POST", "/elsewhere/look", {
        url: form.address,
        secret: props.secret,
      })
      setCard(found)
      set({
        address: found.url,
        ...(!form.name.trim() && { name: found.name, id: idFrom(found.name) }),
        ...(!form.description.trim() && { description: found.description }),
      })
    } catch (error) {
      setCard(null)
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  return (
    <>
      <Field
        label="Address"
        note="In another agent-dock: its address, then /agents/ and the name of the folder"
      >
        {(id) => (
          <div className="flex gap-2">
            <Input
              id={id}
              required
              autoCapitalize="none"
              spellCheck={false}
              placeholder="https://agents.example.com/writer"
              className="min-w-0 flex-1 font-mono text-xs"
              value={form.address}
              onChange={(e) => {
                setCard(null)
                set({ address: e.target.value })
              }}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return
                e.preventDefault() // it would create the agent
                void look()
              }}
            />
            <Button
              variant={card ? "outline" : "default"}
              disabled={busy || !form.address.trim()}
              onClick={() => void look()}
            >
              {busy && (
                <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
              )}
              {busy ? "Looking…" : "Look at it"}
            </Button>
          </div>
        )}
      </Field>
      <Field
        label={card?.needs_key ? "Token" : "Token, if it needs one"}
        note="Saved encrypted, and sent only to this address"
      >
        {(id) => (
          <Input
            id={id}
            type="password"
            autoComplete="new-password"
            className="font-mono text-xs"
            value={props.secret}
            onChange={(e) => props.onSecret(e.target.value)}
          />
        )}
      </Field>
      <Problem>{problem}</Problem>
      {card && (
        <section
          aria-label="What it says about itself"
          className="grid gap-2 rounded-lg border bg-card p-3"
        >
          <p className="text-sm font-medium wrap-anywhere">{card.name}</p>
          {card.description && (
            <p className="text-sm wrap-anywhere text-muted-foreground">
              {card.description}
            </p>
          )}
          {card.skills.length > 0 && (
            <ul className="grid gap-1 text-xs">
              {card.skills.map((skill, i) => (
                <li key={i} className="wrap-anywhere">
                  <span className="font-medium">{skill.name}</span>{" "}
                  <span className="text-muted-foreground">{skill.about}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      <p className="text-sm text-muted-foreground">
        What you send to this agent goes to that address. It has its own model,
        keys and tools there, so there is no code or graph to show here.
      </p>
    </>
  )
}
