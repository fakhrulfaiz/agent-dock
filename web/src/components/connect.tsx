// How another program uses the agents here: lines to copy, without the token.
import { CheckIcon, CopyIcon } from "lucide-react"
import { useState } from "react"

import { Card } from "@/components/form"
import { Button } from "@/components/ui/button"
import { dock } from "@/lib/dock"
import { useWatched } from "@/lib/watched"

/** Something to copy. */
export function Line({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="flex items-start gap-2 rounded-md border bg-card p-2">
      <pre className="min-w-0 flex-1 py-1 font-mono text-xs break-all whitespace-pre-wrap">
        {text}
      </pre>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label={copied ? "Copied" : "Copy"}
        title="Copy"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text)
            setCopied(true)
            setTimeout(() => setCopied(false), 1500)
          } catch {
            // The text can still be selected.
          }
        }}
      >
        {copied ? <CheckIcon /> : <CopyIcon />}
      </Button>
    </div>
  )
}

export function Connect() {
  const { canEdit } = useWatched(dock)
  const address = `${location.origin}/mcp`
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-6 p-6">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Connect</h2>
          <p className="text-sm text-muted-foreground">
            Your own coding agent, or Agentry, can{" "}
            {canEdit
              ? "build, repair and use the agents here."
              : "look at the agents here and use them. To let it change them, start agent-dock with DOCK_EDIT=1."}
          </p>
        </div>
        <Card
          title="Agentry and other MCP clients"
          note="Add an MCP server over HTTP with this address, and the header Authorization: Bearer with your token."
        >
          <Line text={address} />
        </Card>
        <Card
          title="Claude Code"
          note="Type these in a terminal where DOCK_TOKEN is set."
        >
          <Line
            text={`claude mcp add --transport http agent-dock ${address} --header "Authorization: Bearer $DOCK_TOKEN"`}
          />
        </Card>
        <Card
          title="OpenCode"
          note="Type this in a terminal where DOCK_TOKEN is set."
        >
          <Line
            text={`opencode mcp add agent-dock --global --url ${address} --header "Authorization=Bearer $DOCK_TOKEN"`}
          />
        </Card>
        <Card
          title="Skills"
          note="They teach a coding agent how agents are made here, one for each framework. Type this in the agent-dock folder; Claude Code and OpenCode both read this place."
        >
          <Line text="uv run dock skills ~/.claude/skills" />
        </Card>
        <p className="text-sm text-muted-foreground">
          Whoever has the token can use every agent
          {canEdit && ", and can write code that runs as you"}. Keep it to
          programs you trust.
        </p>
      </div>
    </div>
  )
}
