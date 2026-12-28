// How another program uses the agents here: lines to copy, without the token.
import { PlugIcon } from "lucide-react"
import { useState } from "react"

import { BrandIcon } from "@/components/brand-icon"
import { AppTokens } from "@/components/app-tokens"
import { Line } from "@/components/copy-line"
import { Skills } from "@/components/skills"
import { Card } from "@/components/form"
import { dock } from "@/lib/dock"
import { useWatched } from "@/lib/watched"

type App = {
  id: string
  name: string
  note: string
  line: (address: string) => string
  skills?: string // where it looks for them
}
const TERMINAL = "Run once in a terminal where DOCK_TOKEN is set"
const APPS: App[] = [
  {
    id: "claude",
    name: "Claude Code",
    note: TERMINAL,
    line: (to) =>
      `claude mcp add --transport http agent-dock ${to} --header "Authorization: Bearer $DOCK_TOKEN"`,
    skills: "~/.claude/skills",
  },
  {
    id: "codex",
    name: "Codex",
    note: "Run once in a terminal. Codex needs DOCK_TOKEN each time",
    line: (to) =>
      `codex mcp add agent-dock --url ${to} --bearer-token-env-var DOCK_TOKEN`,
    skills: "~/.agents/skills",
  },
  {
    id: "opencode",
    name: "OpenCode",
    note: TERMINAL,
    line: (to) =>
      `opencode mcp add agent-dock --global --url ${to} --header "Authorization=Bearer $DOCK_TOKEN"`,
    skills: "~/.claude/skills",
  },
  {
    id: "gemini",
    name: "Gemini CLI",
    note: TERMINAL,
    line: (to) =>
      `gemini mcp add --scope user --transport http agent-dock ${to} --header "Authorization: Bearer $DOCK_TOKEN"`,
    skills: "~/.agents/skills",
  },
  {
    id: "other",
    name: "Agentry or another app",
    note: "Add an MCP server over HTTP with this address, and the header Authorization: Bearer with your token.",
    line: (to) => to,
  },
]

export function Connect() {
  const { canEdit } = useWatched(dock)
  const [chosen, setChosen] = useState(APPS[0].id)
  const app = APPS.find((a) => a.id === chosen)!
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-6 p-6">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">
            Connect other apps
          </h2>
          <p className="text-sm text-muted-foreground">
            Your own coding agent, or Agentry, can{" "}
            {canEdit
              ? "build, repair and use the agents here."
              : "look at the agents here and use them. To let it change them, start agent-dock with DOCK_EDIT=1."}
          </p>
        </div>
        <fieldset>
          <legend className="mb-2 text-sm font-medium">
            Which app do you use?
          </legend>
          <div className="flex flex-wrap gap-2">
            {APPS.map((a) => (
              <label
                key={a.id}
                className="flex h-10 cursor-pointer items-center gap-2 rounded-lg border border-transparent bg-well px-3 text-sm transition-colors hover:bg-muted has-checked:border-primary has-checked:bg-accent has-checked:font-medium has-focus-visible:ring-2 has-focus-visible:ring-ring"
              >
                <input
                  type="radio"
                  name="app"
                  className="sr-only"
                  checked={a.id === chosen}
                  onChange={() => setChosen(a.id)}
                />
                {a.id === "other" ? (
                  <PlugIcon aria-hidden className="size-4" />
                ) : (
                  <BrandIcon name={a.id} />
                )}
                {a.name}
              </label>
            ))}
          </div>
        </fieldset>
        <Card
          key={app.id}
          title={`Connect ${app.id === "other" ? "it" : app.name}`}
          note={app.note}
        >
          <Line text={app.line(`${location.origin}/mcp`)} />
        </Card>
        {app.skills && (
          <Card
            key={`${app.id} skills`}
            title={`Teach ${app.name} how agents are made`}
            note="Optional. Run in the agent-dock folder, again after each update"
          >
            <Line text={`uv run dock skills ${app.skills}`} />
          </Card>
        )}
        <Skills />
        <p className="text-sm text-muted-foreground">
          Whoever has DOCK_TOKEN can use every agent
          {canEdit && ", and can write code that runs as you"}. Keep it to
          programs you trust.
        </p>
        <AppTokens />
      </div>
    </div>
  )
}
