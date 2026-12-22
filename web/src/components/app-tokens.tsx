// Tokens for a person's own apps. Each opens only talking to the agents it was made for.
import { useEffect, useState } from "react"

import { Line } from "@/components/copy-line"
import { Card, Check, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { clock } from "@/lib/format"
import { useWatched } from "@/lib/watched"

type App = {
  id: string
  name: string
  agents: string[]
  used: number | null
}

export function AppTokens() {
  const { agents, canEdit } = useWatched(dock)
  const [apps, setApps] = useState<App[] | null>(null)
  const [name, setName] = useState("")
  const [chosen, setChosen] = useState<string[]>([])
  const [made, setMade] = useState<{ name: string; token: string } | null>(null)
  const [asked, setAsked] = useState("") // the app that a person wants to switch off
  const [problem, setProblem] = useState("")
  const load = () =>
    get<{ apps: App[] }>("/apps").then(
      (found) => setApps(found.apps),
      (error) => setProblem(messageOf(error))
    )
  useEffect(() => {
    void load()
  }, [])
  const act = async (work: () => Promise<void>) => {
    setProblem("")
    try {
      await work()
    } catch (error) {
      setProblem(messageOf(error))
    }
    await load()
  }
  const nameOf = (id: string) => dock.agent(id)?.name ?? id
  return (
    <Card
      title="Your own app"
      note="A token that can only send messages to the agents you choose, and see only the conversations it began. For your website, a script or a bot."
    >
      {apps && apps.length > 0 && (
        <ul className="grid gap-1">
          {apps.map((app) => (
            <li
              key={app.id}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
            >
              <span className="font-medium">{app.name}</span>
              <span className="min-w-0 grow basis-40 text-muted-foreground">
                {app.agents.map(nameOf).join(", ")}
              </span>
              <span className="text-xs text-muted-foreground tabular-nums">
                {app.used ? `Used ${clock(app.used)}` : "Not used yet"}
              </span>
              {canEdit &&
                (asked === app.id ? (
                  <>
                    <Button
                      variant="destructive"
                      size="sm"
                      onClick={() =>
                        void act(async () => {
                          await send("DELETE", `/apps/${app.id}`, {})
                          setAsked("")
                        })
                      }
                    >
                      Switch it off
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setAsked("")}
                    >
                      Keep it
                    </Button>
                  </>
                ) : (
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Switch off ${app.name}`}
                    onClick={() => setAsked(app.id)}
                  >
                    Switch off
                  </Button>
                ))}
            </li>
          ))}
        </ul>
      )}
      {made && (
        <div role="status" className="grid gap-1.5">
          <p className="text-sm">
            The token of {made.name}. Copy it now, it is shown only once.
          </p>
          <Line text={made.token} />
        </div>
      )}
      {canEdit ? (
        <form
          autoComplete="off"
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            void act(async () => {
              const { token } = await send<{ token: string }>("POST", "/apps", {
                name,
                agents: chosen,
              })
              setMade({ name, token })
              setName("")
              setChosen([])
            })
          }}
        >
          <Field label="Name of the app" className="max-w-xs">
            {(at) => (
              <Input
                id={at}
                required
                maxLength={80}
                placeholder="Shop page"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            )}
          </Field>
          <fieldset>
            <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
              It may talk to
            </legend>
            <div className="flex max-h-48 flex-wrap gap-x-5 gap-y-1.5 overflow-y-auto">
              {agents.map((a) => (
                <Check
                  key={a.id}
                  checked={chosen.includes(a.id)}
                  onChange={(yes) =>
                    setChosen(
                      yes ? [...chosen, a.id] : chosen.filter((c) => c !== a.id)
                    )
                  }
                >
                  {a.name}
                </Check>
              ))}
            </div>
          </fieldset>
          <Problem>{problem}</Problem>
          <Button
            type="submit"
            className="justify-self-start"
            disabled={!name.trim() || !chosen.length}
          >
            Make a token
          </Button>
        </form>
      ) : (
        <>
          <Problem>{problem}</Problem>
          <Line text='uv run dock app add "Shop page" the-agent' />
        </>
      )}
    </Card>
  )
}
